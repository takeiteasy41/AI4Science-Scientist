import json
import os
import re
import sys
import time
from copy import deepcopy
from typing import Any, Dict
from termcolor import colored as _termcolor_colored
from concurrent.futures import ThreadPoolExecutor, as_completed
from agents.benchmark_context_builder import build_literature_benchmark_context
from agents.generator import GeneratorAgent
from agents.critic import CriticAgent
from agents.judge import TournamentJudgeAgent
from core.paper_gate_judge import PaperGateJudge
from agents.librarian import LibrarianAgent
from agents.math_verifier import MathVerifierAgent
from agents.domain_adapter import DomainAdapter, build_legacy_domain_context_v2
from agents.hypothesis_validator import HypothesisQualityValidator
from agents.experiment_coordinator import ExperimentCoordinator
from agents.cross_debate import CrossDebateAgent
from agents.hypothesis_grafting import HypothesisGraftingAgent
from core.benchmark_protocol import (
    normalize_benchmark_evidence_bundle_payload,
    normalize_benchmark_protocol_payload,
)
from core.benchmark_profiles import DEFAULT_BENCHMARK_PROFILE_REGISTRY
from core.domain_context import (
    DomainContextValidationError,
    assert_domain_context_contract_compatibility,
    build_framework_migration_shadow,
    is_usable_legacy_domain_context,
    normalize_framework_migration_shadow,
)
from core.hypothesis_domain_packs import resolve_hypothesis_domain_pack
from core.hypothesis_evidence_engine import (
    annotate_hypothesis_evidence_tier,
    classify_hypothesis_evidence_tier,
)
from core.hypothesis_stage_brief import (
    build_hypothesis_stage_brief,
    summarize_hypothesis_stage_brief,
)
from core.paper_stage_v2 import prepare_and_run_paper_stage_v2
from core.memory import FindingsMemory
from core.stage_registry import EXPERIMENT_SUBSTAGE_ORDER, normalize_stage
from core.settings import AI4SFrameworkConfig, Config, ExperimentConfig, HypothesisConfig, LiteratureSearchConfig, PaperConfig, WorkflowConfig


def _configure_console_streams() -> None:
    """Prefer UTF-8 console IO on Windows and avoid crashes on rich status lines."""
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            pass

    stdin_stream = getattr(sys, "stdin", None)
    if stdin_stream is not None and hasattr(stdin_stream, "reconfigure"):
        try:
            stdin_stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            continue


_configure_console_streams()

_CONSOLE_TEXT_REPLACEMENTS = (
    ("\u9983\u6b8c ", "[START] "),
    ("\u9983\u5e46 ", "[INFO] "),
    ("\u9983\u6437 ", "[INFO] "),
    ("\u9241?", "[OK] "),
    ("\u9983\u6351 ", "[CHECKPOINT] "),
    ("\u9983\ue765 ", "[INFO] "),
    ("\u9983\u644e ", "[INFO] "),
    ("\u9983\u6450 ", "[INFO] "),
    ("\u9983\u6433 ", "[INFO] "),
    ("\u9234\ue168\u7b0d ", "[SKIP] "),
    ("\u923f\u72c5\u7b0d ", "[WARN] "),
    ("\u9242?", "[ERROR] "),
    ("\u9983\u6315 ", "[INFO] "),
    ("\u9983\u6533 ", "[INFO] "),
    ("\u9983\u6527 ", "[INFO] "),
    ("\u9983\u6451 ", "[INFO] "),
    ("\u9983\u5c21 ", "[INFO] "),
    ("\u9229\u7678\u7b0d ", "[INFO] "),
    ("\u9983\u5f33 ", "[INFO] "),
    ("\u9983\u6558 ", "[INFO] "),
    ("\u9983\u041a ", "[INFO] "),
    ("\u9983\u6569 ", "[STAGE] "),
    ("\u9983\u041b ", "[INFO] "),
    ("\u9983\u6d03 ", "[BLOCKED] "),
    ("\u9983\ue755 ", "[INFO] "),
    ("\u9983\u6463 ", "[INFO] "),
    ("\u9241\u5d8f\u7b0d ", "[INFO] "),
    ("\u9983\u6537 ", "[INFO] "),
)


def _sanitize_console_text(text: Any) -> str:
    normalized = str(text or "")
    for source, target in _CONSOLE_TEXT_REPLACEMENTS:
        normalized = normalized.replace(source, target)
    normalized = normalized.replace("[CHECKPOINT] [CHECKPOINT] ", "[CHECKPOINT] ")
    return normalized


def colored(text: Any, *args: Any, **kwargs: Any) -> str:
    return _termcolor_colored(_sanitize_console_text(text), *args, **kwargs)


def _emit_stage_entry(stage_name: str, context: str = "") -> None:
    normalized_stage = str(stage_name or "").strip()
    if not normalized_stage:
        return
    detail = f" [{context}]" if str(context or "").strip() else ""
    print(
        colored(
            f"\n[STAGE] Entering stage: {normalized_stage}{detail}",
            "cyan",
            attrs=["bold"],
        )
    )

class DiscoveryWorkflow:
    STATE_AWARE_STAGE_CONTRACT_BLOCKERS = {
        "real_dataset_stage_not_reached",
        "stage2_exit_criteria_not_satisfied",
        "required_paper_entry_stage_not_reached",
    }
    MAIN_SECTION_ORDER = [
        "Abstract",
        "Introduction",
        "Related Work",
        "Methodology",
        "Experiments",
        "Conclusion",
        "References",
    ]
    SECTION_NUMBER_MAP = {
        "Introduction": 1,
        "Related Work": 2,
        "Methodology": 3,
        "Experiments": 4,
        "Conclusion": 5,
    }
    IDEATION_MUTATION_FAMILY_PRIORITY = (
        "architecture_and_representation",
        "retrieval_and_external_context",
        "objective_and_loss",
        "data_and_input_processing",
        "inference_and_decoding",
        "training_and_optimization",
    )
    IDEATION_DOMINANT_MUTATION_FAMILY_PRIORITY = (
        "retrieval_and_external_context",
        "objective_and_loss",
        "data_and_input_processing",
        "inference_and_decoding",
        "training_and_optimization",
        "architecture_and_representation",
    )
    IDEATION_MUTATION_FAMILY_KEYWORDS = {
        "architecture_and_representation": (
            "adapter",
            "architecture",
            "attention",
            "backbone",
            "decoder",
            "encoder",
            "graph",
            "head",
            "latent",
            "module",
            "representation",
            "router",
            "slot",
            "trunk",
        ),
        "retrieval_and_external_context": (
            "database",
            "external context",
            "memory",
            "nearest neighbor",
            "rag",
            "retrieval",
            "search",
            "template",
        ),
        "objective_and_loss": (
            "calibration",
            "contrastive",
            "distillation",
            "energy",
            "loss",
            "objective",
            "ranking loss",
            "regularization",
            "supervision",
        ),
        "data_and_input_processing": (
            "augmentation",
            "dataset",
            "embedding",
            "feature",
            "input",
            "pairing",
            "preprocess",
            "preprocessing",
            "ptm",
            "token",
        ),
        "inference_and_decoding": (
            "beam",
            "decode",
            "decoding",
            "deterministic forward pass",
            "ensemble",
            "inference",
            "iterative",
            "oracle",
            "ranker",
            "ranking head",
            "sampler",
            "sampling",
            "selection",
        ),
        "training_and_optimization": (
            "budget",
            "curriculum",
            "fine tune",
            "fine-tune",
            "finetune",
            "freeze",
            "frozen",
            "optimizer",
            "parameter efficient",
            "schedule",
            "train only",
            "training",
        ),
    }
    IDEATION_STRATEGY_FAMILY_PRIORITY = {
        "first_principles": (
            "architecture_and_representation",
            "objective_and_loss",
            "inference_and_decoding",
            "training_and_optimization",
            "data_and_input_processing",
            "retrieval_and_external_context",
        ),
        "data_driven": (
            "data_and_input_processing",
            "objective_and_loss",
            "training_and_optimization",
            "inference_and_decoding",
            "architecture_and_representation",
            "retrieval_and_external_context",
        ),
        "cross_domain": (
            "retrieval_and_external_context",
            "data_and_input_processing",
            "objective_and_loss",
            "inference_and_decoding",
            "training_and_optimization",
            "architecture_and_representation",
        ),
    }
    IDEATION_MUTATION_FAMILY_GUIDANCE = {
        "architecture_and_representation": (
            "Keep the main baseline family recognizable, and place the novelty in a different structural module or representation path.",
            "Do not satisfy diversity with another retrieval-style or data-only variant.",
        ),
        "retrieval_and_external_context": (
            "Keep the core backbone close to the accepted drafts, and make the novelty come from retrieval, memory, or external-context conditioning.",
            "Do not satisfy diversity with another loss-only or optimizer-only variant.",
        ),
        "objective_and_loss": (
            "Keep the backbone and baseline family close to the accepted drafts when possible, and force the novelty into the loss, objective, or supervision signal.",
            "Do not satisfy diversity with another module swap that leaves the training objective unchanged.",
        ),
        "data_and_input_processing": (
            "Keep the backbone close to the accepted drafts, and force the novelty into input representation, preprocessing, pairing, or data curation.",
            "Do not satisfy diversity with another retrieval or architecture rename.",
        ),
        "inference_and_decoding": (
            "Keep the training recipe close to the accepted drafts, and place the novelty in decoding, ranking, selection, or inference-time structure recovery.",
            "Do not satisfy diversity with another backbone-only change.",
        ),
        "training_and_optimization": (
            "Keep the architecture close to the accepted drafts, and place the novelty in optimization, freezing, curriculum, or budget-aware training strategy.",
            "Do not satisfy diversity with another baseline module addition alone.",
        ),
    }
    IDEATION_TRACK_SEQUENCE = (
        "anchor",
        "orthogonal",
        "wildcard",
    )
    IDEATION_TRACK_STRATEGY_PREFERENCE = {
        "anchor": (
            "first_principles",
            "data_driven",
            "cross_domain",
            "general",
        ),
        "orthogonal": (
            "data_driven",
            "first_principles",
            "cross_domain",
            "general",
        ),
        "wildcard": (
            "cross_domain",
            "first_principles",
            "data_driven",
            "general",
        ),
    }

    @staticmethod
    def _checkpoint_reuse_entry_stage(stage: Any) -> str:
        normalized_stage = normalize_stage(stage) or ""
        if normalized_stage in EXPERIMENT_SUBSTAGE_ORDER:
            return "experiment"
        return normalized_stage

    @classmethod
    def _should_reuse_checkpoint_literature(cls, stage: Any) -> bool:
        return cls._checkpoint_reuse_entry_stage(stage) in {
            "hypothesis_gen",
            "experiment",
            "paper",
        }

    @classmethod
    def _should_reuse_checkpoint_hypothesis(cls, stage: Any) -> bool:
        return cls._checkpoint_reuse_entry_stage(stage) in {"experiment", "paper"}

    @staticmethod
    def _configured_experiment_start_stage() -> str:
        configured_stage = normalize_stage(
            ExperimentConfig.EXPERIMENT_START_STAGE
        ) or ""
        if configured_stage in EXPERIMENT_SUBSTAGE_ORDER:
            return configured_stage
        return ""

    @classmethod
    def _resolve_requested_start_stage(cls, stage: Any) -> str | None:
        normalized_stage = normalize_stage(stage)
        if normalized_stage in EXPERIMENT_SUBSTAGE_ORDER:
            return normalized_stage
        if normalized_stage == "experiment":
            configured_stage = cls._configured_experiment_start_stage()
            if configured_stage:
                return configured_stage
        return normalized_stage

    @staticmethod
    def _split_literature_search_keywords(search_keywords: Any) -> list[str]:
        if isinstance(search_keywords, (list, tuple, set)):
            raw_parts = list(search_keywords)
        else:
            text = str(search_keywords or "").strip()
            if not text:
                return []
            if re.search(r"[,;\n]", text):
                raw_parts = re.split(r"[,;\n]+", text)
            else:
                raw_parts = re.split(r"\s+", text)

        keyword_terms: list[str] = []
        for part in raw_parts:
            normalized = " ".join(str(part or "").strip().strip(",;").split())
            if normalized and normalized not in keyword_terms:
                keyword_terms.append(normalized)
        return keyword_terms

    @classmethod
    def _build_literature_search_queries(
        cls,
        *,
        search_keywords: Any,
        goal: str = "",
        max_queries: int = 5,
    ) -> list[str]:
        try:
            query_limit = max(1, int(max_queries))
        except (TypeError, ValueError):
            query_limit = 5

        keyword_terms = cls._split_literature_search_keywords(search_keywords)
        structured_keywords = not isinstance(search_keywords, str) or bool(
            re.search(r"[,;\n]", str(search_keywords or ""))
        )
        query_candidates: list[str] = []

        if keyword_terms:
            query_candidates.append(" ".join(keyword_terms))
            if structured_keywords:
                query_candidates.extend(keyword_terms)
            else:
                if len(keyword_terms) >= 4:
                    query_candidates.append(" ".join(keyword_terms[:4]))
                if len(keyword_terms) >= 6:
                    mid = max(0, len(keyword_terms) // 2 - 2)
                    query_candidates.append(" ".join(keyword_terms[mid : mid + 4]))
                if len(keyword_terms) >= 3:
                    query_candidates.append(" ".join(keyword_terms[-3:]))

        normalized_goal = " ".join(str(goal or "").split())
        if normalized_goal:
            query_candidates.append(normalized_goal)

        explicit_queries: list[str] = []
        for query in query_candidates:
            normalized_query = " ".join(str(query or "").split())
            if normalized_query and normalized_query not in explicit_queries:
                explicit_queries.append(normalized_query)
            if len(explicit_queries) >= query_limit:
                break
        return explicit_queries

    @staticmethod
    def _is_usable_literature_review(literature_review: Any) -> bool:
        if not isinstance(literature_review, str):
            return False

        normalized_review = literature_review.strip()
        if not normalized_review:
            return False

        unusable_prefixes = (
            "\u672a\u627e\u5230",
            "\u68c0\u7d22\u6587\u732e\u65f6\u53d1\u751f\u9519\u8bef",
            "妫€绱㈡枃鐚椂鍙戠敓閿欒",
        )
        if normalized_review.startswith(unusable_prefixes):
            return False

        casefolded_review = normalized_review.casefold()
        unusable_casefolded_prefixes = (
            "no relevant",
            "no literature",
            "literature retrieval failed",
            "literature retrieval error",
            "literature search error",
            "retrieval error",
            "search error",
            "error:",
        )
        return not casefolded_review.startswith(unusable_casefolded_prefixes)

    def _restore_current_domain_info_from_checkpoint_payload(
        self,
        *,
        checkpoint_payload: Dict[str, Any] | None,
        migration_shadow: Dict[str, Any] | None = None,
        fallback_user_goal: str = "",
        fallback_goal: str = "",
        domain: str = "",
    ) -> Dict[str, Any]:
        payload = checkpoint_payload if isinstance(checkpoint_payload, dict) else {}

        def _payload_text(key: str, fallback: str = "") -> str:
            value = payload.get(key, "")
            if isinstance(value, str) and value.strip():
                return value.strip()
            return str(fallback or "").strip()

        resolved_domain = (
            str(
                domain
                or _payload_text("domain")
                or _payload_text("domain_key")
                or "unknown"
            ).strip()
            or "unknown"
        )
        checkpoint_domain_context = (
            payload.get("domain_context", {})
            if isinstance(payload.get("domain_context", {}), dict)
            else {}
        )
        domain_context = (
            deepcopy(checkpoint_domain_context)
            if is_usable_legacy_domain_context(checkpoint_domain_context)
            else {}
        )
        if not domain_context and callable(
            getattr(self.domain_adapter, "get_domain_context", None)
        ):
            domain_context = self.domain_adapter.get_domain_context(resolved_domain) or {}
        if not is_usable_legacy_domain_context(domain_context) and callable(
            getattr(self.domain_adapter, "get_domain_context", None)
        ):
            domain_context = self.domain_adapter.get_domain_context("unknown") or {}
        if not is_usable_legacy_domain_context(domain_context):
            domain_context = {
                "name": "General AI for Science",
                "focus": "General scientific discovery and validation",
                "key_gaps": [],
            }

        raw_migration_shadow = (
            migration_shadow if isinstance(migration_shadow, dict) else {}
        )
        if raw_migration_shadow:
            try:
                normalized_shadow = normalize_framework_migration_shadow(
                    raw_migration_shadow
                )
                shadow_legacy_domain = normalized_shadow["domain_context_v2"][
                    "legacy_projection"
                ]["domain_key"]
                if shadow_legacy_domain != resolved_domain:
                    raise DomainContextValidationError(
                        "migration shadow does not match checkpoint legacy domain"
                    )
                self.current_domain_migration_shadow = normalized_shadow
            except ValueError:
                self.current_domain_migration_shadow = (
                    self._build_current_domain_migration_shadow(
                        legacy_domain_key=resolved_domain,
                        task_descriptor=_payload_text(
                            "goal",
                            fallback_goal or fallback_user_goal,
                        ),
                    )
                )
        else:
            self.current_domain_migration_shadow = (
                self._build_current_domain_migration_shadow(
                    legacy_domain_key=resolved_domain,
                    task_descriptor=_payload_text(
                        "goal",
                        fallback_goal or fallback_user_goal,
                    ),
                )
            )

        return {
            "user_goal": _payload_text("user_goal", fallback_user_goal),
            "goal": _payload_text(
                "goal",
                fallback_goal or fallback_user_goal,
            ),
            # ``resolved_domain`` is the single legacy routing authority for
            # both the live projection and its migration shadow. Returning an
            # unchecked, conflicting payload.domain_key here would make the
            # next checkpoint disagree with the shadow we just validated.
            "domain_key": resolved_domain,
            "domain_context": domain_context,
            "domain_keywords": _payload_text("domain_keywords"),
            "search_keywords": _payload_text("search_keywords"),
            "detected_language": _payload_text(
                "detected_language",
                "Unknown",
            ),
        }

    @staticmethod
    def _build_current_domain_migration_shadow(
        *,
        legacy_domain_key: str,
        task_descriptor: str,
    ) -> Dict[str, Any]:
        contract_mode = AI4SFrameworkConfig.CONTRACT_MODE
        if contract_mode == "legacy":
            return {}
        assert_domain_context_contract_compatibility(contract_mode)
        domain_context_v2 = build_legacy_domain_context_v2(
            legacy_domain_key=legacy_domain_key,
            task_descriptor=task_descriptor,
            activation_state=contract_mode,
        )
        return build_framework_migration_shadow(
            domain_context_v2,
            contract_mode=contract_mode,
        )

    def _current_domain_migration_shadow(self) -> Dict[str, Any]:
        shadow = getattr(self, "current_domain_migration_shadow", {})
        if not isinstance(shadow, dict) or not shadow:
            return {}
        try:
            return normalize_framework_migration_shadow(shadow)
        except ValueError:
            return {}

    @staticmethod
    def _build_codex_stage_loop_policy(experiment_agent: Any) -> dict[str, Any]:
        backend_resolution = getattr(experiment_agent, "backend_resolution", {})
        if not isinstance(backend_resolution, dict):
            return {}
        if str(backend_resolution.get("effective_backend", "") or "").strip() != "codex":
            return {}
        return {
            "codex_stage_loop_mode": "host_auto_transition",
        }

    @staticmethod
    def _resolve_experiment_runtime_label(experiment_agent: Any) -> str:
        backend_resolution = getattr(experiment_agent, "backend_resolution", {})
        if not isinstance(backend_resolution, dict):
            return "Experiment"
        effective_backend = str(
            backend_resolution.get("effective_backend", "") or ""
        ).strip().lower()
        if effective_backend == "codex":
            return "Codex"
        return "Experiment"

    @staticmethod
    def _build_lightweight_preflight_experiment_results(
        *,
        experiment_id: str,
        hypothesis: str,
        domain: str,
        user_goal: str,
        requested_stage: str,
        benchmark_evidence_bundle: Dict[str, Any] | None,
        literature_stage_payload: Dict[str, Any] | None,
        follow_up_experiment_plan: Dict[str, Any] | None,
        sandbox_mode: str,
        sandbox_strategy: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        normalized_stage = normalize_stage(requested_stage) or "stage1_basic_validation"
        benchmark_bundle = (
            dict(benchmark_evidence_bundle)
            if isinstance(benchmark_evidence_bundle, dict)
            else {}
        )
        literature_payload = (
            dict(literature_stage_payload)
            if isinstance(literature_stage_payload, dict)
            else {}
        )
        follow_up_plan = (
            dict(follow_up_experiment_plan)
            if isinstance(follow_up_experiment_plan, dict)
            else {}
        )
        sandbox_strategy_payload = (
            dict(sandbox_strategy) if isinstance(sandbox_strategy, dict) else {}
        )
        return {
            "hypothesis": str(hypothesis or ""),
            "domain": str(domain or "unknown"),
            "user_goal": str(user_goal or ""),
            "experiment_id": str(experiment_id or ""),
            "experiment_backend": "codex",
            "benchmark_evidence_bundle": benchmark_bundle,
            "resume_context": {
                "resume_requested": bool(str(experiment_id or "").strip()),
                "resume_from": str(experiment_id or "").strip(),
                "requested_stage": normalized_stage,
                "sandbox_mode": str(sandbox_mode or "").strip(),
                "follow_up_context": follow_up_plan,
            },
            "sandbox_session_strategy": sandbox_strategy_payload,
            "stages": {
                "literature": literature_payload,
                "execution": {
                    "status": "preflight_pending",
                    "runtime_status": "not_started",
                    "artifact_status": "pending",
                    "metric_status": "pending",
                    "latest_message": "Pre-execution snapshot captured before Codex launch.",
                },
            },
            "key_findings": [
                "Pre-execution snapshot captured before Codex launch."
            ],
            "stage_snapshot": {
                "current_stage": normalized_stage,
                "requested_stage": normalized_stage,
                "candidate_next_stage": "",
                "next_action": "",
                "stage_transition_candidate": False,
                "completed_stages": [],
            },
            "experiment_state": {
                "current_stage": normalized_stage,
                "next_recommended_action": "",
                "stage_transition_candidate": False,
                "host_transition_gate": {
                    "current_stage": normalized_stage,
                    "candidate_next_stage": "",
                    "next_action": "",
                    "stage_transition_candidate": False,
                    "gate_status": "pending",
                    "route_reason": "pre_execution_snapshot",
                    "missing_required_phase_records": [
                        "implementation_review",
                        "artifact_validation",
                        "stage_transition",
                    ],
                },
            },
            "final_closure": {},
        }

    def __init__(self):
        self.memory = FindingsMemory()
        self.generator = GeneratorAgent()
        self.critic = CriticAgent()
        self.judge = TournamentJudgeAgent()
        
        # Paper generation retry mechanism
        self.max_retries = WorkflowConfig.GENERATION_MAX_RETRIES
        self.retry_delay = WorkflowConfig.GENERATION_RETRY_DELAY

        self.verifier = MathVerifierAgent()
        self.librarian = LibrarianAgent()
        
        # New components
        self.domain_adapter = DomainAdapter()
        self.hypothesis_validator = HypothesisQualityValidator()
        self.experiment_agent = ExperimentCoordinator()
        self.paper_gate_judge = PaperGateJudge()
        
        self.cross_debate = CrossDebateAgent()
        self.hypothesis_grafting = HypothesisGraftingAgent()
        
        # Current task domain
        self.current_domain = "unknown"
        self.current_domain_info: Dict[str, Any] = {}
        self.current_domain_migration_shadow: Dict[str, Any] = {}
        self._last_hypothesis_stage_brief: Dict[str, Any] = {}
        
    def _retry_generate(self, func, *args, task_name="generation task", **kwargs):
        for attempt in range(self.max_retries):
            try:
                result = func(*args, **kwargs)
                if result and isinstance(result, str) and result.strip():
                    return result
                if not result:
                    print(colored(f"   鈿狅笍 {task_name} returned an empty value, attempt {attempt+1}/{self.max_retries}", "yellow"))
            except Exception as e:
                print(colored(f"   鈿狅笍 {task_name} raised an exception: {str(e)[:50]}, attempt {attempt+1}/{self.max_retries}", "yellow"))
            
            if attempt < self.max_retries - 1:
                time.sleep(self.retry_delay)
        
        print(colored(f"   鉂?{task_name} failed after reaching the maximum retry count", "red"))
        return None

    def _build_literature_stage_payload(
        self,
        *,
        user_goal: str,
        goal: str = "",
        literature_review: str,
        extraction_db: Dict[str, Any] | None,
        domain: str,
        existing_payload: Dict[str, Any] | None = None,
        hypothesis: str = "",
    ) -> Dict[str, Any]:
        canonical_goal = str(goal or user_goal or "").strip()
        normalized_extraction_db = (
            extraction_db if isinstance(extraction_db, dict) else {}
        )
        stage_payload = {
            "review": str(literature_review or ""),
            "extraction_db": normalized_extraction_db,
            "domain": str(domain or "unknown") or "unknown",
        }

        if isinstance(existing_payload, dict) and not str(hypothesis or "").strip():
            try:
                existing_bundle = normalize_benchmark_evidence_bundle_payload(
                    existing_payload.get("benchmark_evidence_bundle")
                )
            except Exception:
                existing_bundle = {}

            existing_resolution_status = str(
                existing_bundle.get("resolution_status", "") or ""
            ).strip()
            if existing_resolution_status in {"resolved", "fallback"}:
                try:
                    benchmark_protocol = normalize_benchmark_protocol_payload(
                        existing_payload.get("benchmark_protocol")
                    )
                except Exception:
                    benchmark_protocol = existing_bundle.get("protocol", {})
                stage_payload["benchmark_protocol"] = benchmark_protocol
                stage_payload["benchmark_evidence_bundle"] = existing_bundle
                return stage_payload

        def _load_structured_leaderboard_candidates(
            benchmark_protocol: Dict[str, Any],
        ) -> list[Dict[str, Any]]:
            candidate_loader = getattr(
                self.librarian,
                "search_wizwand_benchmark_candidates",
                None,
            )
            if not callable(candidate_loader):
                return []
            try:
                candidates = candidate_loader(
                    user_goal=canonical_goal,
                    domain=stage_payload["domain"],
                    benchmark_protocol=benchmark_protocol,
                    literature_review=stage_payload["review"],
                    extraction_db=normalized_extraction_db,
                )
            except Exception:
                return []
            return candidates if isinstance(candidates, list) else []

        bootstrap_context = build_literature_benchmark_context(
            user_goal=canonical_goal,
            domain=stage_payload["domain"],
            literature_review=stage_payload["review"],
            extraction_db=normalized_extraction_db,
            hypothesis=hypothesis,
            structured_leaderboard_candidate_provider=_load_structured_leaderboard_candidates,
        )

        benchmark_protocol = bootstrap_context["benchmark_protocol"]
        benchmark_evidence_bundle = bootstrap_context["benchmark_evidence_bundle"]
        if isinstance(existing_payload, dict):
            existing_bundle = {}
            try:
                existing_bundle = normalize_benchmark_evidence_bundle_payload(
                    existing_payload.get("benchmark_evidence_bundle")
                )
            except Exception:
                existing_bundle = {}

            existing_resolution_status = str(
                existing_bundle.get("resolution_status", "") or ""
            ).strip()
            preserve_existing_protocol = not str(hypothesis or "").strip() and existing_resolution_status in {
                "resolved",
                "fallback",
            }
            if preserve_existing_protocol:
                benchmark_evidence_bundle = existing_bundle
            try:
                existing_protocol = normalize_benchmark_protocol_payload(
                    existing_payload.get("benchmark_protocol")
                )
                if preserve_existing_protocol:
                    benchmark_protocol = existing_protocol
            except Exception:
                pass

        stage_payload["benchmark_protocol"] = benchmark_protocol
        stage_payload["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        return stage_payload

    def _summarize_final_objective_status(self, experiment_results: Dict) -> Dict:
        stages = experiment_results.get("stages", {}) if isinstance(experiment_results, dict) else {}
        execution_stage = stages.get("execution", {}) if isinstance(stages.get("execution", {}), dict) else {}
        analysis_stage = stages.get("analysis", {}) if isinstance(stages.get("analysis", {}), dict) else {}
        tuning_stage = stages.get("parameter_tuning", {}) if isinstance(stages.get("parameter_tuning", {}), dict) else {}
        objective_contract = experiment_results.get("experiment_objective", {}) if isinstance(experiment_results.get("experiment_objective", {}), dict) else {}
        experiment_state = experiment_results.get("experiment_state", {}) if isinstance(experiment_results.get("experiment_state", {}), dict) else {}
        supervision_decision = experiment_results.get("supervision_decision", {}) if isinstance(experiment_results.get("supervision_decision", {}), dict) else {}
        failure_packet = experiment_results.get("failure_packet", {}) if isinstance(experiment_results.get("failure_packet", {}), dict) else {}

        execution_objective = analysis_stage.get("objective_assessment", {}) if isinstance(analysis_stage.get("objective_assessment", {}), dict) else {}
        best_objective = tuning_stage.get("best_objective_assessment", {}) if isinstance(tuning_stage.get("best_objective_assessment", {}), dict) else {}

        runtime_status = execution_stage.get("runtime_status", "unknown")
        artifact_status = execution_stage.get("artifact_status", "unavailable")
        metric_status = str(
            execution_stage.get("metric_status", "unavailable") or "unavailable"
        ).strip().lower()
        if metric_status == "validated":
            metric_status = "valid"
        stage_snapshot = (
            experiment_results.get("stage_snapshot", {})
            if isinstance(experiment_results.get("stage_snapshot", {}), dict)
            else (
                execution_stage.get("stage_snapshot", {})
                if isinstance(execution_stage.get("stage_snapshot", {}), dict)
                else {}
            )
        )
        objective_type = str(
            objective_contract.get("objective_type", "unknown") or "unknown"
        ).strip()
        paper_gate = self._assess_paper_readiness(
            execution_stage={
                **execution_stage,
                "metric_status": metric_status,
            },
            analysis_stage=analysis_stage,
            stage_snapshot=stage_snapshot,
            experiment_state=experiment_state,
            supervision_decision=supervision_decision,
        )
        technical_ready = bool(
            str(runtime_status or "").strip().lower() == "completed"
            and str(artifact_status or "").strip().lower() == "schema_valid"
            and metric_status == "valid"
        )

        final_status = tuning_stage.get("final_objective_status")
        if self._is_technical_failure_outcome(
            execution_stage={
                **execution_stage,
                "metric_status": metric_status,
            },
            failure_packet=failure_packet,
        ):
            final_status = "technical_failure"
        elif not final_status:
            if best_objective.get("status"):
                final_status = best_objective.get("status")
            elif execution_objective.get("status"):
                final_status = execution_objective.get("status")
            elif (
                objective_type == "analyze_behavior"
                and technical_ready
                and bool(paper_gate.get("ready", False))
            ):
                final_status = "satisfied"
            elif technical_ready:
                final_status = "unmet"
            else:
                final_status = "technical_failure"

        objective_exhausted = bool(tuning_stage.get("objective_exhausted", False))
        tuning_exhausted = bool(tuning_stage.get("tuning_exhausted", False))

        if final_status == "satisfied":
            gate_decision = "allow_paper" if paper_gate.get("ready", False) else "structured_failure"
        elif final_status in {"blocked", "technical_failure"}:
            gate_decision = "structured_failure"
        elif final_status == "objective_exhausted" or objective_exhausted or tuning_exhausted or final_status in {"unmet", "partial"}:
            gate_decision = "failure_summary"
        else:
            gate_decision = "structured_failure"

        best_assessment = best_objective or execution_objective
        best_gap_to_target = tuning_stage.get("best_gap_to_target")
        if best_gap_to_target is None and isinstance(best_assessment, dict):
            best_gap_to_target = best_assessment.get("gap_to_target")

        best_blocking_issues = tuning_stage.get("best_blocking_issues")
        if not isinstance(best_blocking_issues, list):
            best_blocking_issues = best_assessment.get("blocking_issues", []) if isinstance(best_assessment, dict) else []
        normalized_best_blockers = [
            str(item).strip() for item in best_blocking_issues if str(item).strip()
        ]
        failure_type = str(failure_packet.get("failure_type", "") or "").strip()
        host_transition_gate = (
            execution_stage.get("host_transition_gate", {})
            if isinstance(execution_stage.get("host_transition_gate", {}), dict)
            else {}
        )
        host_transition_gate_next_action = str(
            host_transition_gate.get("next_action", "") or ""
        ).strip()
        state_aware_route = self._resolve_state_aware_outcome_route(
            blocking_issues=normalized_best_blockers,
            failure_type=failure_type,
        )
        if (
            state_aware_route == "generic_objective_route"
            and str(host_transition_gate.get("gate_status", "") or "").strip().lower()
            == "blocked"
            and host_transition_gate_next_action
        ):
            state_aware_route = "stage_contract_incomplete"
        requires_stage_contract_completion = (
            state_aware_route == "stage_contract_incomplete"
        )

        recommended_next_action = tuning_stage.get("recommended_next_action")
        if (
            not recommended_next_action
            and requires_stage_contract_completion
            and host_transition_gate_next_action
        ):
            recommended_next_action = host_transition_gate_next_action
        if not recommended_next_action:
            if requires_stage_contract_completion:
                recommended_next_action = self._resolve_stage_contract_next_action(
                    stage_snapshot=stage_snapshot,
                    experiment_state=experiment_state,
                    blocking_issues=normalized_best_blockers,
                    failure_packet=failure_packet,
                    paper_gate=paper_gate,
                )
            elif gate_decision == "allow_paper":
                recommended_next_action = "proceed_to_paper_generation"
            elif final_status == "satisfied" and not paper_gate.get("ready", False):
                blockers = paper_gate.get("blocking_issues", [])
                if "supervisor_has_not_allowed_paper_entry" in blockers:
                    recommended_next_action = "complete_supervised_stage_contract_before_paper"
                elif "stage2_real_dataset_validation_not_completed" in blockers:
                    recommended_next_action = "finish_stage2_real_dataset_validation"
                elif any(
                    str(item).startswith("required_paper_entry_stage_not_completed:")
                    for item in blockers
                ):
                    required_stage = next(
                        (
                            str(item).split(":", 1)[1]
                            for item in blockers
                            if str(item).startswith(
                                "required_paper_entry_stage_not_completed:"
                            )
                        ),
                        "",
                    )
                    stage_to_action = {
                        "stage3_systematic_tuning": "complete_stage3_systematic_tuning",
                        "stage4_research_exploration": "complete_stage4_research_exploration",
                        "stage5_component_ablation": "complete_stage5_component_ablation",
                    }
                    recommended_next_action = stage_to_action.get(
                        required_stage,
                        "complete_supervised_stage_contract_before_paper",
                    )
                elif "analysis_stage_not_completed" in blockers:
                    recommended_next_action = "complete_analysis_stage"
                else:
                    recommended_next_action = "repair_structured_experiment_evidence_before_paper"
            elif final_status == "technical_failure":
                recommended_next_action = "return_to_execution_fix_chain"
            elif final_status == "blocked":
                recommended_next_action = "resolve_objective_blockers_before_retry"
            else:
                recommended_next_action = "summarize_gap_and_plan_next_iteration"

        return {
            "final_objective_status": final_status,
            "gate_decision": gate_decision,
            "objective_exhausted": objective_exhausted,
            "tuning_exhausted": tuning_exhausted,
            "best_gap_to_target": best_gap_to_target,
            "best_blocking_issues": normalized_best_blockers,
            "recommended_next_action": recommended_next_action,
            "execution_status": execution_stage.get("status", "unknown"),
            "runtime_status": runtime_status,
            "artifact_status": artifact_status,
            "metric_status": metric_status,
            "objective_summary": objective_contract.get("summary", ""),
            "objective_type": objective_type,
            "best_objective_assessment": best_assessment,
            "stop_reason": tuning_stage.get("stop_reason") or best_assessment.get("reason", "objective_not_met"),
            "paper_readiness": paper_gate,
            "failure_packet": failure_packet,
            "state_aware_route": state_aware_route,
            "requires_stage_contract_completion": requires_stage_contract_completion,
        }

    def _is_technical_failure_outcome(
        self,
        *,
        execution_stage: Dict,
        failure_packet: Dict,
    ) -> bool:
        execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
        failure_packet = failure_packet if isinstance(failure_packet, dict) else {}

        execution_status = str(
            execution_stage.get("status", "unknown") or "unknown"
        ).strip().lower()
        runtime_status = str(
            execution_stage.get("runtime_status", "unknown") or "unknown"
        ).strip().lower()
        artifact_status = str(
            execution_stage.get("artifact_status", "unavailable") or "unavailable"
        ).strip().lower()
        metric_status = str(
            execution_stage.get("metric_status", "unavailable") or "unavailable"
        ).strip().lower()
        failure_type = str(
            failure_packet.get("failure_type", "") or ""
        ).strip().lower()

        if failure_type in {
            "runtime_failure",
            "artifact_validation_failure",
            "metric_validation_failure",
        }:
            return True
        if execution_status in {"failed", "failed_validation"}:
            return True
        if runtime_status in {"error", "failed", "stuck", "unknown", "incomplete"}:
            return True
        if execution_status not in {"running", "pending", "skipped"}:
            if artifact_status not in {"schema_valid", "pending", "unavailable"}:
                return True
            if metric_status not in {"valid", "pending", "unavailable"}:
                return True
        return False

    def _build_terminal_key_findings(
        self,
        discovery_result_view: Dict,
    ) -> list[str]:
        result_view = (
            discovery_result_view if isinstance(discovery_result_view, dict) else {}
        )
        findings = [
            str(item).strip()
            for item in (
                result_view.get("key_findings", [])
                if isinstance(result_view.get("key_findings", []), list)
                else []
            )
            if str(item).strip()
        ]
        host_status = (
            result_view.get("host_status", {})
            if isinstance(result_view.get("host_status", {}), dict)
            else {}
        )
        artifact_validation = (
            result_view.get("artifact_validation", {})
            if isinstance(result_view.get("artifact_validation", {}), dict)
            else {}
        )
        artifact_probe = (
            host_status.get("artifact_probe", {})
            if isinstance(host_status.get("artifact_probe", {}), dict)
            else {}
        )
        invalid_artifacts = [
            str(item).strip()
            for item in (
                artifact_probe.get("invalid", [])
                if isinstance(artifact_probe.get("invalid", []), list)
                else (
                    artifact_validation.get("invalid", [])
                    if isinstance(artifact_validation.get("invalid", []), list)
                    else []
                )
            )
            if str(item).strip()
        ]
        if invalid_artifacts:
            findings.append(f"invalid artifacts: {', '.join(invalid_artifacts)}")

        host_details = (
            artifact_probe.get("details", {})
            if isinstance(artifact_probe.get("details", {}), dict)
            else {}
        )
        validation_details = (
            artifact_validation.get("details", {})
            if isinstance(artifact_validation.get("details", {}), dict)
            else {}
        )
        run_manifest_detail = (
            host_details.get("run_manifest_json", {})
            if isinstance(host_details.get("run_manifest_json", {}), dict)
            else (
                validation_details.get("run_manifest_json", {})
                if isinstance(validation_details.get("run_manifest_json", {}), dict)
                else {}
            )
        )
        run_manifest_error = str(run_manifest_detail.get("error", "") or "").strip()
        if not run_manifest_error:
            validation_payload = (
                run_manifest_detail.get("validation", {})
                if isinstance(run_manifest_detail.get("validation", {}), dict)
                else {}
            )
            validation_errors = [
                str(item).strip()
                for item in (
                    validation_payload.get("errors", [])
                    if isinstance(validation_payload.get("errors", []), list)
                    else []
                )
                if str(item).strip()
            ]
            if validation_errors:
                run_manifest_error = validation_errors[0]
        if run_manifest_error:
            findings.append(f"run_manifest_json blocker: {run_manifest_error}")

        return list(dict.fromkeys(findings))

    def _build_host_run_status_lines(
        self,
        host_status: Dict,
    ) -> list[str]:
        status = host_status if isinstance(host_status, dict) else {}
        lines = [
            f"run_id: {status.get('run_id', 'unknown')}",
            f"conversation_id: {status.get('conversation_id', 'unknown')}",
            f"sandbox_id: {status.get('sandbox_id', 'unknown')}",
            f"current_stage: {status.get('current_stage', 'unknown')}",
            f"status: {status.get('status', 'unknown')}",
            f"runtime_status: {status.get('runtime_status', 'unknown')}",
            f"artifact_status: {status.get('artifact_status', 'unknown')}",
            f"metric_status: {status.get('metric_status', 'unknown')}",
            f"latest_error: {status.get('latest_error', '') or 'none'}",
            f"status_file: {status.get('status_file', 'N/A')}",
            f"latest_status_file: {status.get('latest_status_file', 'N/A')}",
        ]
        host_next_action = str(status.get("host_next_action", "") or "").strip()
        if host_next_action:
            lines.append(f"host_next_action: {host_next_action}")
        host_transition_gate_status = str(
            status.get("host_transition_gate_status", "") or ""
        ).strip()
        if host_transition_gate_status:
            lines.append(
                f"host_transition_gate_status: {host_transition_gate_status}"
            )
        implementation_review_gate_status = str(
            status.get("implementation_review_gate_status", "") or ""
        ).strip()
        if implementation_review_gate_status:
            lines.append(
                "implementation_review_gate_status: "
                f"{implementation_review_gate_status}"
            )
        return lines

    def _build_paper_gate_mode_line(
        self,
        objective_summary: Dict,
    ) -> str:
        summary = objective_summary if isinstance(objective_summary, dict) else {}
        paper_readiness = (
            summary.get("paper_readiness", {})
            if isinstance(summary.get("paper_readiness", {}), dict)
            else {}
        )
        mode = str(
            paper_readiness.get("paper_gate_mode", "strict") or "strict"
        ).strip() or "strict"
        ignored_blockers = [
            str(item).strip()
            for item in (
                paper_readiness.get("ignored_blocking_issues", [])
                if isinstance(paper_readiness.get("ignored_blocking_issues", []), list)
                else []
            )
            if str(item).strip()
        ]
        if ignored_blockers:
            return (
                f"paper_gate_mode: {mode} "
                f"(ignored blockers: {', '.join(ignored_blockers)})"
            )
        return f"paper_gate_mode: {mode}"

    def _resolve_state_aware_outcome_route(
        self,
        *,
        blocking_issues: list[str],
        failure_type: str,
    ) -> str:
        blocker_set = {str(item).strip() for item in blocking_issues if str(item).strip()}
        if (
            failure_type == "stage_contract_incomplete"
            or blocker_set.intersection(self.STATE_AWARE_STAGE_CONTRACT_BLOCKERS)
            or any(
                item.startswith("required_paper_entry_stage_not_completed:")
                for item in blocker_set
            )
        ):
            return "stage_contract_incomplete"
        if failure_type == "scientific_credibility_failure":
            return "scientific_credibility_failure"
        if failure_type == "runtime_failure":
            return "runtime_failure"
        if failure_type == "artifact_validation_failure":
            return "artifact_validation_failure"
        return "generic_objective_route"

    def _resolve_stage_contract_next_action(
        self,
        *,
        stage_snapshot: Dict,
        experiment_state: Dict,
        blocking_issues: list[str],
        failure_packet: Dict,
        paper_gate: Dict,
    ) -> str:
        stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
        snapshot_next_action = str(
            stage_snapshot.get("next_action", "") or ""
        ).strip()
        if snapshot_next_action:
            return snapshot_next_action

        experiment_state = experiment_state if isinstance(experiment_state, dict) else {}
        state_next_action = str(
            experiment_state.get("next_recommended_action", "") or ""
        ).strip()
        if state_next_action:
            return state_next_action

        if isinstance(failure_packet, dict):
            packet_next_action = str(failure_packet.get("next_action", "") or "").strip()
            if packet_next_action:
                return packet_next_action

        blocker_set = {str(item).strip() for item in blocking_issues if str(item).strip()}
        if "real_dataset_stage_not_reached" in blocker_set:
            return "continue_stage2_real_dataset_validation"
        if "stage2_exit_criteria_not_satisfied" in blocker_set:
            return "complete_stage2_real_dataset_validation"

        paper_gate = paper_gate if isinstance(paper_gate, dict) else {}
        paper_gate_blockers = {
            str(item).strip()
            for item in paper_gate.get("blocking_issues", [])
            if str(item).strip()
        }
        if "stage2_real_dataset_validation_not_completed" in paper_gate_blockers:
            return "finish_stage2_real_dataset_validation"
        for stage_name, action in (
            ("stage3_systematic_tuning", "complete_stage3_systematic_tuning"),
            ("stage4_research_exploration", "complete_stage4_research_exploration"),
            ("stage5_component_ablation", "complete_stage5_component_ablation"),
        ):
            if (
                f"required_paper_entry_stage_not_completed:{stage_name}"
                in paper_gate_blockers
            ):
                return action
        return "complete_supervised_stage_contract_before_retry"

    def _resolve_non_paper_publication_branch(
        self,
        publication_view: Dict,
    ) -> Dict[str, str]:
        publication_view = publication_view if isinstance(publication_view, dict) else {}
        recommended_next_action = str(
            publication_view.get("recommended_next_action", "") or ""
        ).strip() or "summarize_gap_and_plan_next_iteration"

        if publication_view.get("requires_stage_contract_retry", False):
            return {
                "branch_type": "stage_contract_retry",
                "memory_code": "Stage Contract Retry Summary Generated",
                "console_message": (
                    "\nStage-aware route requires completing the supervised stage contract before retrying paper generation."
                    f" Next action: {recommended_next_action}"
                ),
                "result_suffix": f" Next action: {recommended_next_action}",
            }

        if publication_view.get("requires_failure_summary", False):
            return {
                "branch_type": "failure_summary",
                "memory_code": "Objective Summary Generated",
                "console_message": (
                    "\nObjective target not satisfied; routed into failure-summary mode and skipped paper generation."
                ),
                "result_suffix": f" Next action: {recommended_next_action}",
            }

        return {
            "branch_type": "structured_failure",
            "memory_code": "Objective Summary Generated",
            "console_message": (
                "\nObjective gate blocked paper generation; structured failure summary written instead."
            ),
            "result_suffix": f" Next action: {recommended_next_action}",
        }

    def _assess_paper_readiness(
        self,
        *,
        execution_stage: Dict,
        analysis_stage: Dict,
        stage_snapshot: Dict,
        experiment_state: Dict,
        supervision_decision: Dict,
    ) -> Dict:
        return self._get_paper_gate_judge().judge(
            execution_stage=execution_stage,
            analysis_stage=analysis_stage,
            stage_snapshot=stage_snapshot,
            experiment_state_summary=experiment_state,
            supervision_decision=supervision_decision,
        )

    def _get_paper_gate_judge(self) -> PaperGateJudge:
        judge = getattr(self, "paper_gate_judge", None)
        if isinstance(judge, PaperGateJudge):
            return judge
        judge = PaperGateJudge()
        self.paper_gate_judge = judge
        return judge

    def _build_objective_summary_markdown(self, hypothesis: str, experiment_results: Dict, objective_summary: Dict) -> str:
        findings = experiment_results.get("key_findings", []) if isinstance(experiment_results.get("key_findings", []), list) else []
        best_assessment = objective_summary.get("best_objective_assessment", {}) if isinstance(objective_summary.get("best_objective_assessment", {}), dict) else {}
        paper_readiness = (
            objective_summary.get("paper_readiness", {})
            if isinstance(objective_summary.get("paper_readiness", {}), dict)
            else {}
        )
        lines = [
            "# Objective Outcome Summary",
            "",
            f"- Final objective status: {objective_summary.get('final_objective_status', 'unknown')}",
            f"- Gate decision: {objective_summary.get('gate_decision', 'unknown')}",
            f"- Objective type: {objective_summary.get('objective_type', 'unknown')}",
            f"- Objective summary: {objective_summary.get('objective_summary', 'N/A')}",
            f"- Execution status: {objective_summary.get('execution_status', 'unknown')}",
            f"- Runtime status: {objective_summary.get('runtime_status', 'unknown')}",
            f"- Artifact status: {objective_summary.get('artifact_status', 'unknown')}",
            f"- Metric status: {objective_summary.get('metric_status', 'unknown')}",
            f"- Paper readiness: {paper_readiness.get('ready', False)}",
            f"- Paper gate mode: {paper_readiness.get('paper_gate_mode', 'strict')}",
            f"- Objective exhausted: {objective_summary.get('objective_exhausted', False)}",
            f"- Tuning exhausted: {objective_summary.get('tuning_exhausted', False)}",
            f"- Best gap to target: {objective_summary.get('best_gap_to_target', 'N/A')}",
            f"- Blocking issues: {', '.join(objective_summary.get('best_blocking_issues', [])) or 'none'}",
            f"- Stop reason: {objective_summary.get('stop_reason', 'N/A')}",
            f"- Recommended next action: {objective_summary.get('recommended_next_action', 'N/A')}",
            f"- State-aware route: {objective_summary.get('state_aware_route', 'generic_objective_route')}",
            f"- Requires stage contract completion: {objective_summary.get('requires_stage_contract_completion', False)}",
            f"- Follow-up experiment plan: {json.dumps(objective_summary.get('follow_up_experiment_plan', {}), ensure_ascii=False)}",
            f"- Paper gate blockers: {', '.join(paper_readiness.get('blocking_issues', [])) or 'none'}",
            f"- Paper gate ignored blockers: {', '.join(paper_readiness.get('ignored_blocking_issues', [])) or 'none'}",
            f"- Failure packet summary: {objective_summary.get('failure_packet', {}).get('summary', 'none') if isinstance(objective_summary.get('failure_packet', {}), dict) else 'none'}",
            "",
            "## Hypothesis",
            hypothesis or "N/A",
            "",
            "## Key Findings",
        ]

        if findings:
            lines.extend([f"- {item}" for item in findings])
        else:
            lines.append("- No key findings recorded.")

        lines.extend([
            "",
            "## Best Objective Assessment",
            "```json",
            json.dumps(best_assessment, indent=2, ensure_ascii=False),
            "```",
            "",
            "## Experiment Objective Contract",
            "```json",
            json.dumps(experiment_results.get("experiment_objective", {}), indent=2, ensure_ascii=False),
            "```",
            "",
            "## Failure Packet",
            "```json",
            json.dumps(objective_summary.get("failure_packet", {}), indent=2, ensure_ascii=False),
            "```",
        ])
        return "\n".join(lines)

    def _clean_heading_title(self, title: str) -> str:
        cleaned = re.sub(r"\*", "", title or "").strip()
        cleaned = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", cleaned)
        cleaned = re.sub(r"\(revised\)", "", cleaned, flags=re.IGNORECASE).strip()
        return cleaned

    def _canonical_section_name(self, title: str) -> str:
        t = self._clean_heading_title(title).lower()
        if "abstract" in t:
            return "Abstract"
        if "introduction" in t:
            return "Introduction"
        if "method" in t or "materials and methods" in t:
            return "Methodology"
        if "experiment" in t or "experimental" in t:
            return "Experiments"
        if "related work" in t or t == "background":
            return "Related Work"
        if "conclusion" in t:
            return "Conclusion"
        if "reference" in t or "bibliography" in t:
            return "References"
        return ""

    def _renumber_heading_prefix(self, heading_title: str, section_name: str) -> str:
        section_idx = self.SECTION_NUMBER_MAP.get(section_name)
        if not section_idx:
            return heading_title

        raw = (heading_title or "").strip()
        number_match = re.match(r"^\**\s*(\d+(?:\.\d+)*)\.?\s+(.*)$", raw)
        if not number_match:
            return raw

        number_tokens = number_match.group(1).split(".")
        number_tokens[0] = str(section_idx)
        new_prefix = ".".join(number_tokens)
        suffix = number_match.group(2).strip()
        return f"{new_prefix} {suffix}".strip()

    def _normalize_section_body(self, content: str, section_name: str) -> str:
        if not content:
            return ""

        normalized_lines = []
        for line in (content or "").splitlines():
            heading_match = re.match(r"^(#{1,6})\s+(.*)$", line)
            if not heading_match:
                normalized_lines.append(line)
                continue

            level = len(heading_match.group(1))
            heading_title = heading_match.group(2).strip()
            canonical = self._canonical_section_name(heading_title)
            heading_title_clean = self._clean_heading_title(heading_title).lower()

            if canonical == section_name:
                continue
            if canonical in self.MAIN_SECTION_ORDER and canonical != section_name:
                continue
            if heading_title_clean in {"supplementary materials", "internal peer review report", "senior area chair review"}:
                continue

            normalized_level = max(3, level)
            renumbered = self._renumber_heading_prefix(heading_title, section_name)
            normalized_lines.append(f"{'#' * normalized_level} {renumbered}".rstrip())

        result = "\n".join(normalized_lines).strip()
        return result

    def _merge_section_content(self, old_content: str, new_content: str, section_name: str) -> str:
        old_normalized = self._normalize_section_body(old_content or "", section_name)
        new_normalized = self._normalize_section_body(new_content or "", section_name)

        if not old_normalized:
            return new_normalized
        if not new_normalized:
            return old_normalized
        if new_normalized in old_normalized:
            return old_normalized
        if old_normalized in new_normalized:
            return new_normalized
        return f"{old_normalized}\n\n{new_normalized}".strip()

    def _parse_level2_sections(self, paper_text: str):
        title = "Untitled"
        sections = []
        current_title = None
        current_content = []

        for line in (paper_text or "").splitlines():
            if line.startswith("# ") and title == "Untitled":
                title = line[2:].strip()
                continue

            m = re.match(r"^##\s+(.*)$", line)
            if m:
                if current_title is not None:
                    sections.append((current_title, "\n".join(current_content).strip()))
                current_title = m.group(1).strip()
                current_content = []
            elif current_title is not None:
                current_content.append(line)

        if current_title is not None:
            sections.append((current_title, "\n".join(current_content).strip()))

        return title, sections

    def _format_final_paper_layout(self, paper_text: str, fallback_sections=None, supplementary_items=None) -> str:
        fallback_sections = fallback_sections or {}
        supplementary_items = supplementary_items or []

        title, parsed_sections = self._parse_level2_sections(paper_text)
        main_map = {name: "" for name in self.MAIN_SECTION_ORDER}
        extras = []

        for raw_title, content in parsed_sections:
            canonical = self._canonical_section_name(raw_title)
            clean_title = self._clean_heading_title(raw_title)
            if canonical:
                if content:
                    main_map[canonical] = self._merge_section_content(main_map[canonical], content, canonical)
            elif content:
                extras.append((clean_title, content))

        for sec in self.MAIN_SECTION_ORDER:
            if not main_map[sec] and fallback_sections.get(sec):
                main_map[sec] = self._normalize_section_body((fallback_sections.get(sec) or "").strip(), sec)

        if not main_map["References"]:
            main_map["References"] = "- [To be added]"

        normalized_extras = []
        seen_titles = set()
        for t, c in extras + supplementary_items:
            t_clean = self._clean_heading_title(t)
            if not t_clean or not c:
                continue
            if self._canonical_section_name(t_clean):
                continue
            key = t_clean.lower()
            if key in seen_titles:
                continue
            seen_titles.add(key)
            normalized_extras.append((t_clean, self._normalize_section_body(c.strip(), "")))

        output_lines = [f"# {title}", ""]
        for sec in self.MAIN_SECTION_ORDER:
            output_lines.append(f"## {sec}")
            output_lines.append(main_map[sec].strip() if main_map[sec].strip() else "[To be completed]")
            output_lines.append("")

        if normalized_extras:
            output_lines.append("## Supplementary Materials")
            output_lines.append("")
            for idx, (extra_title, extra_content) in enumerate(normalized_extras, 1):
                output_lines.append(f"### {idx}. {extra_title}")
                output_lines.append(extra_content)
                output_lines.append("")

        return "\n".join(output_lines).strip()

    def _determine_hypothesis_type(self, hypothesis):
        """Determine the hypothesis type: theoretical proposal or empirical study."""
        prompt = f"""
        Analyze the following research hypothesis and determine its type.

        HYPOTHESIS:
        {hypothesis}

        TYPES:
        - "theoretical": The hypothesis proposes a new theory, method, or framework without direct empirical validation. Focus on mathematical derivations, theoretical proofs, or conceptual frameworks.
        - "empirical": The hypothesis proposes experiments or validates through data. Focus on measurable outcomes, experiments, or real-world validation.

        OUTPUT:
        Just output one word: "theoretical" or "empirical"
        """
        result = self.generator.llm.chat(
            system_prompt="Research type classifier",
            user_prompt=prompt,
            temperature=0.1
        )
        if result:
            result = result.strip().lower()
            if "theoretical" in result:
                return "theoretical"
            elif "empirical" in result:
                return "empirical"
        return "theoretical"

    def _build_ideation_benchmark_contract_context(
        self,
        benchmark_evidence_bundle: Dict[str, Any] | None,
    ) -> str:
        bundle = (
            benchmark_evidence_bundle
            if isinstance(benchmark_evidence_bundle, dict)
            else {}
        )
        if not bundle:
            return ""

        protocol = bundle.get("protocol", {})
        protocol = protocol if isinstance(protocol, dict) else {}
        selected_target = bundle.get("selected_target", {})
        selected_target = (
            selected_target if isinstance(selected_target, dict) else {}
        )

        resolution_status = str(bundle.get("resolution_status", "") or "").strip()
        resolution_reason = str(bundle.get("resolution_reason", "") or "").strip()
        task = str(protocol.get("task", "") or "").strip()
        benchmark_name = str(
            protocol.get("dataset_or_benchmark", "") or ""
        ).strip()
        metric = str(protocol.get("metric", "") or "").strip()
        model_name = str(selected_target.get("model_name", "") or "").strip()
        comparability = str(selected_target.get("comparability", "") or "").strip()

        if not any(
            [
                resolution_status,
                resolution_reason,
                task,
                benchmark_name,
                metric,
                model_name,
                comparability,
            ]
        ):
            return ""

        lines = [
            "[Benchmark Contract]",
            f"- Resolution status: {resolution_status or 'unknown'}",
        ]
        if resolution_reason:
            lines.append(f"- Resolution reason: {resolution_reason}")
        if task:
            lines.append(f"- Task: {task}")
        if benchmark_name:
            lines.append(f"- Dataset or benchmark: {benchmark_name}")
        if metric:
            lines.append(f"- Target metric: {metric}")
        if model_name:
            lines.append(f"- Comparable baseline target: {model_name}")
        if comparability:
            lines.append(f"- Evidence comparability: {comparability}")
        if resolution_status and resolution_status != "resolved":
            lines.append(
                "- Guardrail: do not present adjacent or fallback benchmark evidence as an exact success target."
            )

        return "\n".join(lines)

    def _normalize_ideation_contract_token(self, value: Any) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower())
        normalized = re.sub(r"_+", "_", normalized)
        return normalized.strip("_")

    def _normalize_ideation_metric_family(self, value: Any) -> str:
        domain_pack = resolve_hypothesis_domain_pack(self.current_domain or "unknown")
        return domain_pack.normalize_metric_family(value)

    def _build_ideation_benchmark_contract_snapshot(
        self,
        benchmark_evidence_bundle: Dict[str, Any] | None,
    ) -> Dict[str, str]:
        bundle = (
            benchmark_evidence_bundle
            if isinstance(benchmark_evidence_bundle, dict)
            else {}
        )
        protocol = bundle.get("protocol", {})
        protocol = protocol if isinstance(protocol, dict) else {}
        snapshot = {
            "task": self._normalize_ideation_contract_token(protocol.get("task", "")),
            "dataset_or_benchmark": self._normalize_ideation_contract_token(
                protocol.get("dataset_or_benchmark", "")
            ),
            "metric": self._normalize_ideation_contract_token(protocol.get("metric", "")),
            "metric_family": self._normalize_ideation_metric_family(
                protocol.get("metric", "")
            ),
        }
        selected_target = bundle.get("selected_target", {})
        selected_target = selected_target if isinstance(selected_target, dict) else {}
        snapshot["baseline_family"] = self._normalize_ideation_contract_token(
            selected_target.get("model_name", "")
        )
        if any(snapshot.values()):
            return snapshot
        return {}

    def _build_ideation_adjacent_protocol_candidates(
        self,
        track_profile: Dict[str, Any] | None,
        hypothesis_stage_brief: Dict[str, Any] | None,
        benchmark_contract_snapshot: Dict[str, str] | None,
    ) -> list[Dict[str, str]]:
        profile = track_profile if isinstance(track_profile, dict) else {}
        if str(profile.get("track_id", "") or "").strip().lower() == "anchor":
            return []

        stage_brief = (
            hypothesis_stage_brief
            if isinstance(hypothesis_stage_brief, dict)
            else {}
        )
        benchmark_frame = (
            stage_brief.get("benchmark_frame", {})
            if isinstance(stage_brief.get("benchmark_frame", {}), dict)
            else {}
        )
        benchmark_bundle = (
            benchmark_frame.get("benchmark_evidence_bundle", {})
            if isinstance(benchmark_frame.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        contract_strength = str(
            benchmark_frame.get("contract_strength", "") or ""
        ).strip().lower()
        resolution_status = str(
            benchmark_frame.get("resolution_status", "") or ""
        ).strip().lower()
        weak_contract = contract_strength in {"adjacent", "fallback", "unknown"} or resolution_status in {
            "fallback",
            "unresolved",
        }
        if not weak_contract:
            return []

        snapshot = (
            benchmark_contract_snapshot
            if isinstance(benchmark_contract_snapshot, dict)
            else {}
        )
        protocol = (
            benchmark_bundle.get("protocol", {})
            if isinstance(benchmark_bundle.get("protocol", {}), dict)
            else {}
        )
        current_task = (
            str(snapshot.get("task", "") or "").strip()
            or self._normalize_ideation_contract_token(protocol.get("task", ""))
        )
        if not current_task:
            return []

        resolved_domain = str(self.current_domain or "unknown").strip() or "unknown"
        domain_pack = resolve_hypothesis_domain_pack(resolved_domain)
        goal_frame = (
            stage_brief.get("goal_frame", {})
            if isinstance(stage_brief.get("goal_frame", {}), dict)
            else {}
        )
        goal_text = "\n".join(
            text
            for text in (
                str(goal_frame.get("user_goal", "") or "").strip(),
                str(goal_frame.get("goal", "") or "").strip(),
            )
            if text
        )
        explicit_goal_task = self._normalize_ideation_contract_token(
            domain_pack.infer_candidate_task(
                user_goal=goal_text,
                literature_text="",
                hypothesis_text="",
            )
        )
        if explicit_goal_task and explicit_goal_task == current_task:
            return []
        if domain_pack.should_lock_hypothesis_primary_protocol(
            task=current_task,
            hypothesis_text=goal_text,
        ):
            return []

        benchmark_profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(resolved_domain)
        if benchmark_profile is None:
            return []

        task_shortlist = domain_pack.build_task_shortlist(
            inferred_task=current_task,
            profile=benchmark_profile,
        )
        current_dataset_family = (
            str(snapshot.get("dataset_or_benchmark", "") or "").strip()
            or self._normalize_ideation_contract_token(
                protocol.get("dataset_or_benchmark", "")
            )
        )
        current_metric_family = (
            str(snapshot.get("metric_family", "") or "").strip()
            or self._normalize_ideation_metric_family(protocol.get("metric", ""))
        )

        candidates: list[Dict[str, str]] = []
        seen_candidates: set[tuple[str, str, str]] = set()
        for task_name in task_shortlist:
            normalized_task = self._normalize_ideation_contract_token(task_name)
            if not normalized_task:
                continue
            if normalized_task == current_task:
                dataset_family = current_dataset_family
                metric_family = current_metric_family
            else:
                dataset_family = self._normalize_ideation_contract_token(
                    domain_pack.default_benchmark_for_task(task_name)
                )
                metric_family = self._normalize_ideation_metric_family(
                    domain_pack.default_metric_for_task(task_name)
                )
            if not dataset_family or not metric_family:
                continue
            candidate_key = (normalized_task, dataset_family, metric_family)
            if candidate_key in seen_candidates:
                continue
            seen_candidates.add(candidate_key)
            candidates.append(
                {
                    "task_family": normalized_task,
                    "dataset_family": dataset_family,
                    "metric_family": metric_family,
                }
            )
        if len(candidates) <= 1:
            return []
        return candidates

    def _infer_goal_task_from_stage_brief(
        self,
        hypothesis_stage_brief: Dict[str, Any] | None,
    ) -> str:
        stage_brief = (
            hypothesis_stage_brief
            if isinstance(hypothesis_stage_brief, dict)
            else {}
        )
        goal_frame = (
            stage_brief.get("goal_frame", {})
            if isinstance(stage_brief.get("goal_frame", {}), dict)
            else {}
        )
        goal_text = "\n".join(
            text
            for text in (
                str(goal_frame.get("user_goal", "") or "").strip(),
                str(goal_frame.get("goal", "") or "").strip(),
            )
            if text
        )
        if not goal_text:
            return ""
        domain_pack = resolve_hypothesis_domain_pack(self.current_domain or "unknown")
        return self._normalize_ideation_contract_token(
            domain_pack.infer_candidate_task(
                user_goal=goal_text,
                literature_text="",
                hypothesis_text="",
            )
        )

    def _select_adjacent_protocol_candidate_for_track(
        self,
        *,
        track_profile: Dict[str, Any] | None,
        hypothesis_stage_brief: Dict[str, Any] | None,
        adjacent_protocol_candidates: list[Dict[str, str]] | None,
        slot_policy_state: Dict[str, Any] | None = None,
    ) -> Dict[str, str]:
        profile = track_profile if isinstance(track_profile, dict) else {}
        candidates = [
            candidate
            for candidate in (adjacent_protocol_candidates or [])
            if isinstance(candidate, dict)
        ]
        if not candidates or str(profile.get("track_id", "") or "").strip().lower() == "anchor":
            return {}
        if len(candidates) == 1:
            return candidates[0]

        nearest_candidate = candidates[1]
        track_id = str(profile.get("track_id", "") or "").strip().lower()
        if track_id == "orthogonal":
            return nearest_candidate

        if track_id == "wildcard":
            policy = slot_policy_state if isinstance(slot_policy_state, dict) else {}
            if bool(policy.get("wildcard_nearer_protocol_on_overflow", False)):
                return nearest_candidate

            explicit_goal_task = self._infer_goal_task_from_stage_brief(
                hypothesis_stage_brief
            )
            if explicit_goal_task:
                for candidate in candidates[1:]:
                    if (
                        str(candidate.get("task_family", "") or "").strip()
                        == explicit_goal_task
                    ):
                        return candidate
            return nearest_candidate

        return nearest_candidate

    def _build_ideation_runtime_benchmark_contract(
        self,
        hypothesis_stage_brief: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        *,
        default_contract: str = "",
    ) -> str:
        stage_brief = (
            hypothesis_stage_brief
            if isinstance(hypothesis_stage_brief, dict)
            else {}
        )
        frame = stable_frame if isinstance(stable_frame, dict) else {}
        if not frame:
            return default_contract

        benchmark_frame = (
            stage_brief.get("benchmark_frame", {})
            if isinstance(stage_brief.get("benchmark_frame", {}), dict)
            else {}
        )
        benchmark_bundle = (
            benchmark_frame.get("benchmark_evidence_bundle", {})
            if isinstance(benchmark_frame.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        selected_target = (
            benchmark_frame.get("selected_target", {})
            if isinstance(benchmark_frame.get("selected_target", {}), dict)
            else {}
        )
        synthetic_bundle: Dict[str, Any] = {
            "resolution_status": (
                str(benchmark_frame.get("resolution_status", "") or "").strip()
                or str(benchmark_bundle.get("resolution_status", "") or "").strip()
            ),
            "resolution_reason": str(
                benchmark_bundle.get("resolution_reason", "") or ""
            ).strip(),
            "protocol": {
                "task": str(frame.get("task_family", "") or "").strip(),
                "dataset_or_benchmark": str(
                    frame.get("dataset_family", "") or ""
                ).strip(),
                "metric": str(frame.get("metric_family", "") or "").strip(),
            },
            "selected_target": {},
        }
        baseline_family = str(frame.get("baseline_family", "") or "").strip()
        if baseline_family:
            synthetic_bundle["selected_target"] = {
                "model_name": baseline_family,
                "comparability": str(
                    selected_target.get("comparability", "") or ""
                ).strip(),
            }
        benchmark_contract = self._build_ideation_benchmark_contract_context(
            synthetic_bundle
        )
        return benchmark_contract or default_contract

    def _build_ideation_candidate_stable_frame(
        self,
        *,
        slot_index: int,
        track_profile: Dict[str, Any] | None = None,
        benchmark_contract_snapshot: Dict[str, str] | None = None,
        hypothesis_stage_brief: Dict[str, Any] | None = None,
        scientific_lens: str = "",
        slot_policy_state: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        profile = track_profile if isinstance(track_profile, dict) else {}
        snapshot = (
            benchmark_contract_snapshot
            if isinstance(benchmark_contract_snapshot, dict)
            else {}
        )
        stage_brief = (
            hypothesis_stage_brief
            if isinstance(hypothesis_stage_brief, dict)
            else {}
        )
        benchmark_frame = (
            stage_brief.get("benchmark_frame", {})
            if isinstance(stage_brief.get("benchmark_frame", {}), dict)
            else {}
        )
        benchmark_bundle = (
            benchmark_frame.get("benchmark_evidence_bundle", {})
            if isinstance(benchmark_frame.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        protocol = (
            benchmark_bundle.get("protocol", {})
            if isinstance(benchmark_bundle.get("protocol", {}), dict)
            else {}
        )
        selected_target = (
            benchmark_frame.get("selected_target", {})
            if isinstance(benchmark_frame.get("selected_target", {}), dict)
            else {}
        )
        track_id = str(profile.get("track_id", "") or "").strip() or "general"
        adjacent_protocol_candidates = [
            candidate
            for candidate in profile.get("adjacent_protocol_exploration_candidates", [])
            if isinstance(candidate, dict)
        ]
        if not adjacent_protocol_candidates:
            adjacent_protocol_candidates = self._build_ideation_adjacent_protocol_candidates(
                profile,
                stage_brief,
                snapshot,
            )
        selected_protocol_candidate = self._select_adjacent_protocol_candidate_for_track(
            track_profile=profile,
            hypothesis_stage_brief=stage_brief,
            adjacent_protocol_candidates=adjacent_protocol_candidates,
            slot_policy_state=slot_policy_state,
        )
        repair_budget = 0
        if track_id == "anchor":
            repair_budget = 1
        elif bool(profile.get("rescue_eligible", False)):
            repair_budget = 1

        task_family = (
            str(selected_protocol_candidate.get("task_family", "") or "").strip()
            or str(snapshot.get("task", "") or "").strip()
            or self._normalize_ideation_contract_token(protocol.get("task", ""))
        )
        dataset_family = (
            str(selected_protocol_candidate.get("dataset_family", "") or "").strip()
            or str(snapshot.get("dataset_or_benchmark", "") or "").strip()
            or self._normalize_ideation_contract_token(
                protocol.get("dataset_or_benchmark", "")
            )
        )
        metric_family = (
            str(selected_protocol_candidate.get("metric_family", "") or "").strip()
            or str(snapshot.get("metric_family", "") or "").strip()
            or self._normalize_ideation_metric_family(protocol.get("metric", ""))
        )
        baseline_family = (
            str(snapshot.get("baseline_family", "") or "").strip()
            or self._normalize_ideation_contract_token(
                selected_target.get("model_name", "")
            )
        )
        if selected_protocol_candidate and (
            task_family != str(snapshot.get("task", "") or "").strip()
            or dataset_family
            != str(snapshot.get("dataset_or_benchmark", "") or "").strip()
            or metric_family != str(snapshot.get("metric_family", "") or "").strip()
        ):
            baseline_family = ""

        return {
            "slot_id": f"slot_{max(0, int(slot_index)) + 1}_{track_id}",
            "slot_index": max(0, int(slot_index)),
            "track_id": track_id,
            "task_family": task_family,
            "dataset_family": dataset_family,
            "metric_family": metric_family,
            "baseline_family": baseline_family,
            "mechanism_family_target": str(
                profile.get("target_mutation_family", "") or ""
            ).strip(),
            "mechanism_family_enforcement_mode": str(
                profile.get("target_mutation_family_enforcement_mode", "") or ""
            ).strip(),
            "scientific_lens": str(scientific_lens or "").strip(),
            "evidence_requirement": (
                "benchmark_grounded" if track_id == "anchor" else "frame_aligned"
            ),
            "risk_budget": "bounded" if track_id != "wildcard" else "bounded_wildcard",
            "repair_budget": repair_budget,
        }

    def _build_ideation_guard_frame_from_draft(
        self,
        draft: Dict[str, Any] | None,
        *,
        track_profile: Dict[str, Any] | None = None,
        slot_index: int = 0,
        scientific_lens: str = "",
    ) -> Dict[str, Any]:
        draft_data = draft if isinstance(draft, dict) else {}
        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        profile = track_profile if isinstance(track_profile, dict) else {}
        return {
            "slot_id": f"slot_{max(0, int(slot_index)) + 1}_{str(profile.get('track_id', '') or 'general').strip() or 'general'}_guard",
            "slot_index": max(0, int(slot_index)),
            "track_id": str(profile.get("track_id", "") or "").strip() or "general",
            "task_family": self._normalize_ideation_contract_token(benchmark_plan.get("task", "")),
            "dataset_family": self._normalize_ideation_contract_token(
                benchmark_plan.get("dataset_or_benchmark", "")
            ),
            "metric_family": self._normalize_ideation_metric_family(
                benchmark_plan.get("metric", "")
            ),
            "baseline_family": self._normalize_ideation_contract_token(
                draft_data.get("primary_baseline", "")
            ),
            "mechanism_family_target": str(profile.get("target_mutation_family", "") or "").strip(),
            "mechanism_family_enforcement_mode": str(
                profile.get("target_mutation_family_enforcement_mode", "") or ""
            ).strip(),
            "scientific_lens": str(scientific_lens or "").strip(),
            "evidence_requirement": "frame_aligned",
            "risk_budget": str(profile.get("risk_budget", "") or "bounded").strip() or "bounded",
            "repair_budget": max(0, int(profile.get("repair_budget", 0) or 0)),
        }

    def _stable_frame_has_contract_guards(
        self,
        stable_frame: Dict[str, Any] | None,
    ) -> bool:
        frame = stable_frame if isinstance(stable_frame, dict) else {}
        return any(
            str(frame.get(field_name, "") or "").strip()
            for field_name in ("task_family", "dataset_family", "metric_family")
        )

    def _text_conflicts_with_ideation_frame_family(
        self,
        text: str,
        *,
        expected_family: str,
        family_kind: str,
    ) -> bool:
        normalized_text = self._normalize_ideation_contract_token(text)
        expected = self._normalize_ideation_contract_token(expected_family)
        if not normalized_text or not expected:
            return False

        domain_pack = resolve_hypothesis_domain_pack(self.current_domain or "unknown")
        for cue in domain_pack.family_conflict_cues(
            expected_family=expected,
            family_kind=family_kind,
        ):
            if cue and cue in normalized_text:
                return True
        return False

    def _structured_draft_matches_stable_frame(
        self,
        draft: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
    ) -> tuple[bool, str]:
        frame = stable_frame if isinstance(stable_frame, dict) else {}
        if not frame:
            return True, ""
        if not isinstance(draft, dict) or not draft:
            return False, "invalid_draft"

        benchmark_plan = (
            draft.get("benchmark_plan", {})
            if isinstance(draft.get("benchmark_plan", {}), dict)
            else {}
        )
        comparisons = (
            (
                "task_mismatch",
                self._normalize_ideation_contract_token(benchmark_plan.get("task", "")),
                str(frame.get("task_family", "") or "").strip(),
            ),
            (
                "dataset_or_benchmark_mismatch",
                self._normalize_ideation_contract_token(
                    benchmark_plan.get("dataset_or_benchmark", "")
                ),
                str(frame.get("dataset_family", "") or "").strip(),
            ),
        )
        for violation_reason, current_value, expected_value in comparisons:
            if expected_value and current_value != expected_value:
                return False, violation_reason

        expected_metric_family = str(frame.get("metric_family", "") or "").strip()
        current_metric_family = self._normalize_ideation_metric_family(
            benchmark_plan.get("metric", "")
        )
        if expected_metric_family and current_metric_family != expected_metric_family:
            return False, "metric_family_mismatch"

        expected_baseline_family = self._normalize_ideation_contract_token(
            frame.get("baseline_family", "")
        )
        current_baseline_family = self._normalize_ideation_contract_token(
            draft.get("primary_baseline", "")
        )
        if expected_baseline_family and current_baseline_family != expected_baseline_family:
            return False, "baseline_family_mismatch"

        target_mechanism_family = str(
            frame.get("mechanism_family_target", "") or ""
        ).strip().lower()
        enforcement_mode = str(
            frame.get("mechanism_family_enforcement_mode", "") or ""
        ).strip().lower()
        risk_budget = str(frame.get("risk_budget", "") or "").strip().lower()
        current_mechanism_families = {
            str(item).strip().lower()
            for item in self._infer_ideation_mutation_families(draft)
            if str(item).strip()
        }
        if target_mechanism_family and enforcement_mode not in {"", "disabled", "none", "awaiting_reference_pool"}:
            if not current_mechanism_families:
                return False, "mechanism_family_missing"
            # For host-enforced orthogonal tracks, allow the draft to reach the existing
            # bounded target-sector realignment path before grounding instead of hard
            # rejecting at the generic frame-check step.
            if (
                enforcement_mode != "host_enforced_required"
                and target_mechanism_family not in current_mechanism_families
            ):
                return False, "mechanism_family_target_mismatch"

        if risk_budget == "bounded" and enforcement_mode != "host_enforced_required":
            dominant_mechanism_family = (
                self._infer_ideation_dominant_mutation_family(draft).strip().lower()
            )
            if (
                target_mechanism_family
                and dominant_mechanism_family
                and dominant_mechanism_family != target_mechanism_family
            ):
                return False, "risk_budget_mechanism_family_mismatch"

        text_fields = (
            ("title", str(draft.get("title", "") or "")),
            ("short_hypothesis", str(draft.get("short_hypothesis", "") or "")),
        )
        family_fields = (
            ("task_family", str(frame.get("task_family", "") or "").strip()),
            ("dataset_family", str(frame.get("dataset_family", "") or "").strip()),
            ("metric_family", str(frame.get("metric_family", "") or "").strip()),
        )
        for text_field_name, text_value in text_fields:
            for family_kind, expected_family in family_fields:
                if self._text_conflicts_with_ideation_frame_family(
                    text_value,
                    expected_family=expected_family,
                    family_kind=family_kind,
                ):
                    return False, f"{text_field_name}_{family_kind}_mismatch"
        return True, ""

    def _structured_draft_matches_benchmark_contract(
        self,
        draft: Dict[str, Any] | None,
        contract_snapshot: Dict[str, str] | None,
        stable_frame: Dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        if isinstance(stable_frame, dict) and stable_frame:
            return self._structured_draft_matches_stable_frame(draft, stable_frame)

        snapshot = contract_snapshot if isinstance(contract_snapshot, dict) else {}
        if not snapshot:
            return True, ""
        if not isinstance(draft, dict) or not draft:
            return False, "invalid_draft"

        benchmark_plan = (
            draft.get("benchmark_plan", {})
            if isinstance(draft.get("benchmark_plan", {}), dict)
            else {}
        )
        comparisons = (
            (
                "task_mismatch",
                self._normalize_ideation_contract_token(benchmark_plan.get("task", "")),
                str(snapshot.get("task", "") or "").strip(),
            ),
            (
                "dataset_or_benchmark_mismatch",
                self._normalize_ideation_contract_token(
                    benchmark_plan.get("dataset_or_benchmark", "")
                ),
                str(snapshot.get("dataset_or_benchmark", "") or "").strip(),
            ),
        )
        for violation_reason, current_value, expected_value in comparisons:
            if expected_value and current_value != expected_value:
                return False, violation_reason

        expected_metric_family = str(snapshot.get("metric_family", "") or "").strip()
        current_metric_family = self._normalize_ideation_metric_family(
            benchmark_plan.get("metric", "")
        )
        if expected_metric_family and current_metric_family != expected_metric_family:
            return False, "metric_family_mismatch"
        return True, ""

    def _build_generation_literature_context(
        self,
        *,
        original_goal: str = "",
        goal: str = "",
        literature_review: str,
        hypothesis_memory_context: str = "",
        benchmark_evidence_bundle: Dict[str, Any] | None = None,
        include_benchmark_contract: bool = False,
    ) -> tuple[str, Dict[str, Any]]:
        benchmark_contract = ""
        if include_benchmark_contract:
            benchmark_contract = self._build_ideation_benchmark_contract_context(
                benchmark_evidence_bundle
            )

        stage_brief = build_hypothesis_stage_brief(
            user_goal=original_goal or goal,
            goal=goal or original_goal,
            domain_key=self.current_domain,
            domain_context=(
                self.domain_adapter.get_domain_context(self.current_domain)
                if callable(getattr(self.domain_adapter, "get_domain_context", None))
                else {}
            ),
            literature_review=literature_review,
            hypothesis_memory_context=hypothesis_memory_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
            benchmark_contract_text=benchmark_contract,
        )
        self._last_hypothesis_stage_brief = deepcopy(stage_brief)
        generation_literature_context = summarize_hypothesis_stage_brief(stage_brief)
        return generation_literature_context, stage_brief

    def _current_domain_payload(self, *, user_goal: str = "", goal: str = "") -> Dict[str, Any]:
        domain_info = (
            dict(self.current_domain_info)
            if isinstance(getattr(self, "current_domain_info", {}), dict)
            else {}
        )
        domain_key = str(
            domain_info.get("domain_key", "") or self.current_domain or "unknown"
        ).strip() or "unknown"
        domain_context = (
            domain_info.get("domain_context", {})
            if isinstance(domain_info.get("domain_context", {}), dict)
            else {}
        )
        if not domain_context and callable(getattr(self.domain_adapter, "get_domain_context", None)):
            domain_context = self.domain_adapter.get_domain_context(domain_key) or {}
        return {
            "user_goal": str(domain_info.get("user_goal", "") or user_goal or "").strip(),
            "goal": str(domain_info.get("goal", "") or goal or "").strip(),
            "domain": domain_key,
            "domain_key": domain_key,
            "domain_context": domain_context,
            "domain_keywords": str(domain_info.get("domain_keywords", "") or "").strip(),
            "search_keywords": str(domain_info.get("search_keywords", "") or "").strip(),
            "detected_language": str(domain_info.get("detected_language", "") or "Unknown").strip(),
        }

    def _parse_hypotheses_from_generation_output(self, hypotheses_raw: str) -> list[str]:
        if not hypotheses_raw or not isinstance(hypotheses_raw, str):
            return []

        try:
            hypotheses = re.split(r"--- Hypothesis \d+ ---", hypotheses_raw)[1:]
            hypotheses = [h.strip() for h in hypotheses if h.strip()]
        except Exception:
            hypotheses = []

        if hypotheses:
            return hypotheses

        alt_patterns = [
            r"Hypothesis\s*1[:\s]+(.*?)(?=Hypothesis\s*2|$)",
            r"1\.\s+(.*?)(?=2\.|$)",
        ]
        for pattern in alt_patterns:
            matches = re.findall(pattern, hypotheses_raw, re.DOTALL | re.IGNORECASE)
            if matches:
                return [m.strip() for m in matches if m.strip()]

        return []

    def _render_generation_output_from_hypotheses(
        self,
        hypotheses: list[str],
    ) -> str:
        rendered = []
        for idx, hypothesis in enumerate(hypotheses if isinstance(hypotheses, list) else []):
            hypothesis_text = str(hypothesis or "").strip()
            if not hypothesis_text:
                continue
            rendered.append(f"--- Hypothesis {idx + 1} ---\n{hypothesis_text}")
        return "\n\n".join(rendered).strip()

    def _build_ideation_archive_context(
        self,
        accepted_drafts: list[Dict[str, Any]],
        strategy: Dict[str, Any] | None = None,
        track_profile: Dict[str, Any] | None = None,
        literature_review: str = "",
        scientific_lens: str = "",
    ) -> str:
        if not accepted_drafts:
            return ""

        recent_limit = max(1, int(HypothesisConfig.IDEATION_ARCHIVE_RECENT_ITEMS))
        lines = [
            "Avoid reusing the same mechanism family, baseline delta, or claim framing as the accepted drafts below.",
        ]
        for idx, draft in enumerate(accepted_drafts[-recent_limit:], start=1):
            if not isinstance(draft, dict):
                continue
            lines.append(f"- Accepted draft {idx}: {str(draft.get('title', '') or '').strip()}")
            mechanism_tags = ", ".join(
                [
                    str(item).strip()
                    for item in draft.get("mechanism_tags", [])
                    if str(item).strip()
                ][:4]
            )
            implementation_diff = "; ".join(
                [
                    str(item).strip()
                    for item in draft.get("implementation_diff", [])
                    if str(item).strip()
                ][:3]
            )
            baseline = str(draft.get("primary_baseline", "") or "").strip()
            if mechanism_tags:
                lines.append(f"  Mechanism tags already used: {mechanism_tags}")
            if implementation_diff:
                lines.append(f"  Implementation deltas already used: {implementation_diff}")
            if baseline:
                lines.append(f"  Baseline already used: {baseline}")
            mutation_families = ", ".join(self._infer_ideation_mutation_families(draft))
            if mutation_families:
                lines.append(f"  Mutation families already used: {mutation_families}")
        orthogonal_contract = self._build_ideation_orthogonal_mutation_contract(
            accepted_drafts,
            strategy=strategy,
        )
        if orthogonal_contract:
            lines.append("")
            lines.extend(orthogonal_contract)
        scientific_lens_contract = self._build_ideation_scientific_lens_contract(
            accepted_drafts,
            scientific_lens=scientific_lens,
        )
        if scientific_lens_contract:
            lines.append("")
            lines.extend(scientific_lens_contract)
        return "\n".join(lines)

    def _apply_stage_brief_guardrails_to_track_profile(
        self,
        track_profile: Dict[str, Any] | None,
        hypothesis_stage_brief: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        profile = dict(track_profile) if isinstance(track_profile, dict) else {}
        stage_brief = (
            hypothesis_stage_brief
            if isinstance(hypothesis_stage_brief, dict)
            else {}
        )
        generation_guardrails = (
            stage_brief.get("generation_guardrails", {})
            if isinstance(stage_brief.get("generation_guardrails", {}), dict)
            else {}
        )
        if not profile or not generation_guardrails:
            return profile

        benchmark_frame = (
            stage_brief.get("benchmark_frame", {})
            if isinstance(stage_brief.get("benchmark_frame", {}), dict)
            else {}
        )
        adjacent_protocol_candidates = self._build_ideation_adjacent_protocol_candidates(
            profile,
            stage_brief,
            (
                self._build_ideation_benchmark_contract_snapshot(
                    benchmark_frame.get("benchmark_evidence_bundle", {})
                )
                if benchmark_frame
                else {}
            ),
        )
        if adjacent_protocol_candidates:
            profile["adjacent_protocol_exploration_candidates"] = deepcopy(
                adjacent_protocol_candidates
            )

        requirements = [
            str(item).strip()
            for item in profile.get("requirements", [])
            if str(item).strip()
        ]
        existing_requirements_lower = {item.lower() for item in requirements}

        if adjacent_protocol_candidates:
            candidate_text = "; ".join(
                f"{candidate.get('task_family', '')} / {candidate.get('dataset_family', '')} / {candidate.get('metric_family', '')}"
                for candidate in adjacent_protocol_candidates[1:4]
                if isinstance(candidate, dict)
            )
            if candidate_text:
                exploration_requirement = (
                    "Exploratory non-anchor slots may use one of these benchmark-grounded protocol candidates: "
                    + candidate_text
                    + ". Keep the chosen task, dataset, metric, and comparator explicit and internally consistent."
                )
                if exploration_requirement.lower() not in existing_requirements_lower:
                    requirements.append(exploration_requirement)
                    existing_requirements_lower.add(exploration_requirement.lower())
            profile["stage_brief_forbidden_drifts"] = []
            profile["stage_brief_minimum_mvp_requirements"] = []
        else:
            must_preserve_anchors = [
                str(item).strip()
                for item in generation_guardrails.get("must_preserve_anchors", [])
                if str(item).strip()
            ]
            if must_preserve_anchors:
                anchor_requirement = (
                    "Preserve these stage-brief anchors when concretizing the draft: "
                    + "; ".join(must_preserve_anchors[:4])
                    + "."
                )
                if anchor_requirement.lower() not in existing_requirements_lower:
                    requirements.append(anchor_requirement)
                    existing_requirements_lower.add(anchor_requirement.lower())

            forbidden_drifts = [
                str(item).strip()
                for item in generation_guardrails.get("forbidden_drifts", [])
                if str(item).strip()
            ]
            if forbidden_drifts:
                profile["stage_brief_forbidden_drifts"] = forbidden_drifts

            minimum_mvp_requirements = [
                str(item).strip()
                for item in generation_guardrails.get("minimum_mvp_requirements", [])
                if str(item).strip()
            ]
            if minimum_mvp_requirements:
                mvp_requirement = (
                    "Honor these stage-brief MVP requirements: "
                    + "; ".join(minimum_mvp_requirements[:3])
                    + "."
                )
                if mvp_requirement.lower() not in existing_requirements_lower:
                    requirements.append(mvp_requirement)
                    existing_requirements_lower.add(mvp_requirement.lower())
                profile["stage_brief_minimum_mvp_requirements"] = minimum_mvp_requirements

        evidence_policy = str(
            generation_guardrails.get("evidence_policy", "") or ""
        ).strip()
        if evidence_policy:
            evidence_requirement = f"Follow this stage-brief evidence policy: {evidence_policy}"
            if evidence_requirement.lower() not in existing_requirements_lower:
                requirements.append(evidence_requirement)

        profile["requirements"] = requirements
        return profile

    def _append_stage_brief_forbidden_drift_guidance(
        self,
        guidance_lines: list[str],
        track_profile: Dict[str, Any] | None,
    ) -> list[str]:
        lines = list(guidance_lines or [])
        profile = track_profile if isinstance(track_profile, dict) else {}
        forbidden_drifts = [
            str(item).strip()
            for item in profile.get("stage_brief_forbidden_drifts", [])
            if str(item).strip()
        ]
        if not forbidden_drifts:
            return lines
        lines.append("Stage-brief forbidden drifts:")
        lines.extend(f"- {item}" for item in forbidden_drifts[:4])
        return lines

    def _build_ideation_rejected_draft_record(
        self,
        draft: Dict[str, Any] | None,
        *,
        rejection_stage: str,
        rejection_reason: str,
    ) -> Dict[str, Any]:
        if not isinstance(draft, dict) or not draft:
            return {}

        title = str(draft.get("title", "") or "").strip() or "untitled"
        baseline = str(draft.get("primary_baseline", "") or "").strip() or "n/a"
        mechanism_tags = [
            str(item).strip()
            for item in draft.get("mechanism_tags", [])
            if str(item).strip()
        ][:3]
        mechanism_families = self._infer_ideation_mutation_families(draft)
        benchmark_plan = (
            draft.get("benchmark_plan", {})
            if isinstance(draft.get("benchmark_plan", {}), dict)
            else {}
        )
        benchmark_task = str(benchmark_plan.get("task", "") or "").strip() or "n/a"
        benchmark_dataset = (
            str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip() or "n/a"
        )
        benchmark_metric = str(benchmark_plan.get("metric", "") or "").strip() or "n/a"
        return {
            "title": title,
            "baseline": baseline,
            "mechanism_tags": mechanism_tags,
            "mechanism_families": mechanism_families,
            "benchmark_task": benchmark_task,
            "benchmark_dataset": benchmark_dataset,
            "benchmark_metric": benchmark_metric,
            "rejection_stage": str(rejection_stage or "").strip() or "unknown_stage",
            "rejection_reason": str(rejection_reason or "").strip() or "unknown_reason",
        }

    def _build_ideation_rejected_archive_context(
        self,
        rejected_draft_records: list[Dict[str, Any]],
        *,
        track_profile: Dict[str, Any] | None = None,
    ) -> str:
        normalized_records = [
            record
            for record in rejected_draft_records
            if isinstance(record, dict) and record
        ]
        if not normalized_records:
            return ""

        recent_limit = max(1, int(HypothesisConfig.IDEATION_ARCHIVE_RECENT_ITEMS))
        recent_records = normalized_records[-recent_limit:]
        profile = track_profile if isinstance(track_profile, dict) else {}
        track_id = str(profile.get("track_id", "") or "").strip().lower()

        lines = [
            "Same-run rejected-pattern guidance:",
            "- Do not repeat a recently rejected mechanism family, benchmark framing, or claim boundary unless the new candidate changes the bounded hypothesis materially.",
        ]
        if track_id == "anchor":
            lines.append(
                "- Because this is an anchor-style slot, prefer a narrower baseline-faithful delta instead of retrying a recently rejected family."
            )
        elif track_id == "orthogonal":
            lines.append(
                "- Because this is an orthogonal slot, move away from mechanism families that already failed in this run."
            )
        elif track_id == "wildcard":
            lines.append(
                "- Even in wildcard mode, do not recycle a rejected family unless you replace it with a more concrete and bounded alternative."
            )

        lines.append("- Recent rejected patterns:")
        observed_families: list[str] = []
        observed_reasons: list[str] = []
        observed_benchmarks: list[str] = []
        seen_families: set[str] = set()
        seen_reasons: set[str] = set()
        seen_benchmarks: set[str] = set()

        for idx, record in enumerate(recent_records, start=1):
            mechanism_families = [
                str(item).strip()
                for item in record.get("mechanism_families", [])
                if str(item).strip()
            ]
            family_text = ", ".join(mechanism_families) if mechanism_families else "n/a"
            benchmark_text = (
                f"{str(record.get('benchmark_task', '') or '').strip() or 'n/a'}"
                f"/{str(record.get('benchmark_dataset', '') or '').strip() or 'n/a'}"
                f"/{str(record.get('benchmark_metric', '') or '').strip() or 'n/a'}"
            )
            lines.append(
                f"- Rejected pattern {idx}: title={str(record.get('title', '') or '').strip() or 'untitled'} | "
                f"baseline={str(record.get('baseline', '') or '').strip() or 'n/a'} | "
                f"mechanism_families={family_text} | "
                f"benchmark={benchmark_text} | "
                f"stage={str(record.get('rejection_stage', '') or '').strip() or 'unknown_stage'} | "
                f"reason={str(record.get('rejection_reason', '') or '').strip() or 'unknown_reason'}"
            )
            for family in mechanism_families:
                normalized_family = family.lower()
                if normalized_family and normalized_family not in seen_families:
                    seen_families.add(normalized_family)
                    observed_families.append(family)
            reason = str(record.get("rejection_reason", "") or "").strip()
            normalized_reason = reason.lower()
            if normalized_reason and normalized_reason not in seen_reasons:
                seen_reasons.add(normalized_reason)
                observed_reasons.append(reason)
            normalized_benchmark = benchmark_text.lower()
            if normalized_benchmark and normalized_benchmark not in seen_benchmarks:
                seen_benchmarks.add(normalized_benchmark)
                observed_benchmarks.append(benchmark_text)

        if observed_families:
            lines.append(
                "- Mechanism families already rejected in this run: "
                + ", ".join(observed_families)
            )
        if observed_reasons:
            lines.append(
                "- Failure modes already observed: "
                + ", ".join(observed_reasons)
            )
        if observed_benchmarks:
            lines.append(
                "- Benchmark anchors already tied to rejected patterns: "
                + "; ".join(observed_benchmarks[:3])
            )
        return "\n".join(lines)

    def _summarize_ideation_quality_report(
        self,
        report,
    ) -> str:
        if report is None:
            return "grade=unknown | feasibility=0.0 | claim_clarity=0.0 | measurability=0.0"
        overall_grade = str(getattr(report, "overall_grade", "") or "unknown").strip() or "unknown"
        feasibility = float(getattr(report, "feasibility_score", 0.0) or 0.0)
        claim_clarity = float(getattr(report, "claim_clarity_score", 0.0) or 0.0)
        measurability = float(getattr(report, "measurability_score", 0.0) or 0.0)
        return (
            f"grade={overall_grade} | "
            f"feasibility={feasibility:.1f} | "
            f"claim_clarity={claim_clarity:.1f} | "
            f"measurability={measurability:.1f}"
        )

    def _evaluate_ideation_preaccept_quality_gate(
        self,
        report,
    ) -> Dict[str, Any]:
        minimum_overall_grade = str(HypothesisConfig.TARGET_GRADE or "B").strip().upper() or "B"
        overall_grade = str(getattr(report, "overall_grade", "") or "unknown").strip().upper() or "UNKNOWN"
        accepted_grades = {
            str(grade or "").strip().upper()
            for grade in self._get_accepted_grades_for_target()
            if str(grade or "").strip()
        }
        thresholds = {
            "feasibility": float(HypothesisConfig.IDEATION_PREACCEPT_MIN_FEASIBILITY),
            "claim_clarity": float(HypothesisConfig.IDEATION_PREACCEPT_MIN_CLAIM_CLARITY),
            "measurability": float(HypothesisConfig.IDEATION_PREACCEPT_MIN_MEASURABILITY),
        }
        scores = {
            "feasibility": float(getattr(report, "feasibility_score", 0.0) or 0.0),
            "claim_clarity": float(getattr(report, "claim_clarity_score", 0.0) or 0.0),
            "measurability": float(getattr(report, "measurability_score", 0.0) or 0.0),
        }
        failed_dimensions: list[str] = []
        for dimension_name in ("feasibility", "claim_clarity"):
            if scores[dimension_name] < thresholds[dimension_name]:
                failed_dimensions.append(dimension_name)
        if thresholds["measurability"] > 0.0 and scores["measurability"] < thresholds["measurability"]:
            failed_dimensions.append("measurability")
        if accepted_grades and overall_grade not in accepted_grades:
            failed_dimensions.append("overall_grade")
        return {
            "passed": not failed_dimensions,
            "failed_dimensions": failed_dimensions,
            "thresholds": thresholds,
            "scores": scores,
            "minimum_overall_grade": minimum_overall_grade,
            "overall_grade": overall_grade,
        }

    def _build_ideation_preaccept_quality_gate_guidance(
        self,
        report,
        evaluation: Dict[str, Any] | None = None,
        *,
        track_profile: Dict[str, Any] | None = None,
    ) -> str:
        gate_evaluation = evaluation if isinstance(evaluation, dict) else {}
        failed_dimensions = [
            str(item).strip()
            for item in gate_evaluation.get("failed_dimensions", [])
            if str(item).strip()
        ]
        thresholds = (
            gate_evaluation.get("thresholds", {})
            if isinstance(gate_evaluation.get("thresholds", {}), dict)
            else {}
        )
        scores = (
            gate_evaluation.get("scores", {})
            if isinstance(gate_evaluation.get("scores", {}), dict)
            else {}
        )
        feedback = [
            str(item).strip()
            for item in getattr(report, "feedback", [])
            if str(item).strip()
        ]
        weaknesses = [
            str(item).strip()
            for item in getattr(report, "weaknesses", [])
            if str(item).strip()
        ]
        critical_risks = [
            str(item).strip()
            for item in getattr(report, "critical_risks", [])
            if str(item).strip()
        ]
        lines = [
            "Repair this candidate only enough to satisfy the pre-accept quality floor without changing the baseline family, benchmark family, or core mechanism family unless the current draft is internally inconsistent.",
            "- Preserve the core benchmarked hypothesis, keep the MVP bounded, and prefer narrow wording repairs over new scope.",
        ]
        profile = track_profile if isinstance(track_profile, dict) else {}
        minimum_mvp_requirements = [
            str(item).strip()
            for item in profile.get("stage_brief_minimum_mvp_requirements", [])
            if str(item).strip()
        ]
        if minimum_mvp_requirements:
            lines.append("- Stage-brief minimum MVP requirements:")
            lines.extend(f"  - {item}" for item in minimum_mvp_requirements[:3])
        minimum_overall_grade = str(
            gate_evaluation.get("minimum_overall_grade", "") or ""
        ).strip().upper()
        current_overall_grade = str(
            gate_evaluation.get("overall_grade", "") or ""
        ).strip().upper()
        if "overall_grade" in failed_dimensions and minimum_overall_grade:
            lines.append(
                "- Minimum acceptable overall grade before pool acceptance: "
                f"{minimum_overall_grade} | current grade: {current_overall_grade or 'UNKNOWN'}"
            )
        if failed_dimensions:
            lines.append(
                "- Quality dimensions currently below the floor: "
                + ", ".join(failed_dimensions)
            )
        for dimension_name in failed_dimensions:
            if dimension_name == "overall_grade":
                continue
            lines.append(
                f"- Required floor for {dimension_name}: "
                f"{float(thresholds.get(dimension_name, 0.0) or 0.0):.1f} | "
                f"current score: {float(scores.get(dimension_name, 0.0) or 0.0):.1f}"
            )
        if feedback:
            lines.append("- Validator suggestions:")
            lines.extend(f"  - {item}" for item in feedback[:3])
        if weaknesses:
            lines.append("- Validator weaknesses:")
            lines.extend(f"  - {item}" for item in weaknesses[:3])
        if critical_risks:
            lines.append("- Critical risks to narrow or neutralize:")
            lines.extend(f"  - {item}" for item in critical_risks[:2])
        return "\n".join(lines)

    def _preaccept_repair_preserves_stage_brief_minimum_mvp_requirements(
        self,
        draft: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
    ) -> tuple[bool, str]:
        draft_data = draft if isinstance(draft, dict) else {}
        profile = track_profile if isinstance(track_profile, dict) else {}
        minimum_mvp_requirements = [
            str(item).strip()
            for item in profile.get("stage_brief_minimum_mvp_requirements", [])
            if str(item).strip()
        ]
        if not minimum_mvp_requirements:
            return True, ""

        semantic_fields = [
            str(draft_data.get("related_work_boundary", "") or "").strip(),
            str(draft_data.get("mvp_scope", "") or "").strip(),
            str(draft_data.get("short_hypothesis", "") or "").strip(),
            str(draft_data.get("falsifiability_test", "") or "").strip(),
            str(draft_data.get("title", "") or "").strip(),
        ]
        normalized_semantic_text = re.sub(
            r"\s+",
            " ",
            " | ".join(field.lower() for field in semantic_fields if field),
        ).strip()
        adjacent_comparator_required = any(
            "adjacent rather than exact" in item.lower()
            for item in minimum_mvp_requirements
        )
        comparator_context_cues = (
            "comparator",
            "baseline",
            "prior work",
            "prior-work",
            "nearest work",
            "closest prior work",
            "closest prior-work",
            "reference",
        )
        non_exact_status_cues = (
            "adjacent",
            "same family",
            "same-family",
            "reference comparator",
            "reference-only",
            "reference only",
            "not exact",
            "not an exact",
            "rather than exact",
            "rather than an exact",
            "family-level reference",
        )
        if (
            adjacent_comparator_required
            and not (
                any(cue in normalized_semantic_text for cue in comparator_context_cues)
                and any(cue in normalized_semantic_text for cue in non_exact_status_cues)
            )
        ):
            return False, "minimum_mvp_requirement_adjacent_comparator_status_missing"
        return True, ""

    def _populate_ideation_preaccept_quality_metrics(self, metrics: dict) -> None:
        branch_decisions = metrics.get("branch_decisions", {}) if isinstance(metrics, dict) else {}
        candidate_count_checked = int(
            branch_decisions.get("ideation_preaccept_candidate_count_checked", 0) or 0
        )
        validation_count = int(
            branch_decisions.get("ideation_preaccept_validation_count", 0) or 0
        )
        pass_count = int(
            branch_decisions.get("ideation_preaccept_pass_count", 0) or 0
        )
        repair_count = int(
            branch_decisions.get("ideation_preaccept_quality_repair_count", 0) or 0
        )
        repair_success_count = int(
            branch_decisions.get("ideation_preaccept_quality_repair_success_count", 0) or 0
        )
        rejection_count = int(
            branch_decisions.get("ideation_preaccept_quality_rejection_count", 0) or 0
        )

        pass_rate = (
            round(pass_count / candidate_count_checked, 3)
            if candidate_count_checked > 0
            else 0.0
        )
        rejection_rate = (
            round(rejection_count / candidate_count_checked, 3)
            if candidate_count_checked > 0
            else 0.0
        )
        repair_success_rate = (
            round(repair_success_count / repair_count, 3)
            if repair_count > 0
            else 0.0
        )

        self._record_stage_metric(metrics, "ideation_preaccept_candidate_count_checked", candidate_count_checked)
        self._record_stage_metric(metrics, "ideation_preaccept_validation_count", validation_count)
        self._record_stage_metric(metrics, "ideation_preaccept_pass_rate", pass_rate)
        self._record_stage_metric(metrics, "ideation_preaccept_rejection_rate", rejection_rate)
        self._record_stage_metric(metrics, "ideation_preaccept_quality_repair_count", repair_count)
        self._record_stage_metric(
            metrics,
            "ideation_preaccept_quality_repair_success_rate",
            repair_success_rate,
        )

    def _infer_ideation_mutation_families(
        self,
        draft: Dict[str, Any] | None,
    ) -> list[str]:
        if not isinstance(draft, dict):
            return []

        source_fragments: list[str] = []
        title = str(draft.get("title", "") or "").strip()
        if title:
            source_fragments.append(title.lower())

        for field_name in ("mechanism_tags", "implementation_diff"):
            values = draft.get(field_name, [])
            if isinstance(values, list):
                source_fragments.extend(
                    str(item).strip().lower()
                    for item in values
                    if str(item).strip()
                )

        benchmark_plan = draft.get("benchmark_plan", {})
        if isinstance(benchmark_plan, dict):
            source_fragments.extend(
                str(benchmark_plan.get(key, "") or "").strip().lower()
                for key in ("task", "dataset_or_benchmark", "metric")
                if str(benchmark_plan.get(key, "") or "").strip()
            )

        combined_text = " ".join(source_fragments)
        detected_families: list[str] = []
        for family in self.IDEATION_MUTATION_FAMILY_PRIORITY:
            keywords = self.IDEATION_MUTATION_FAMILY_KEYWORDS.get(family, ())
            if any(keyword in combined_text for keyword in keywords):
                detected_families.append(family)

        if detected_families:
            return detected_families
        if source_fragments:
            return ["architecture_and_representation"]
        return []

    def _infer_ideation_dominant_mutation_family(
        self,
        draft: Dict[str, Any] | None,
    ) -> str:
        if not isinstance(draft, dict):
            return ""

        weighted_fragments = (
            (
                4,
                [
                    str(item).strip().lower()
                    for item in draft.get("mechanism_tags", [])
                    if str(item).strip()
                ],
            ),
            (
                3,
                [
                    str(item).strip().lower()
                    for item in draft.get("implementation_diff", [])
                    if str(item).strip()
                ],
            ),
            (
                1,
                [str(draft.get("title", "") or "").strip().lower()],
            ),
        )

        family_scores = {
            family: 0
            for family in self.IDEATION_DOMINANT_MUTATION_FAMILY_PRIORITY
        }
        saw_any_fragment = False
        for weight, fragments in weighted_fragments:
            normalized_fragments = [fragment for fragment in fragments if fragment]
            if normalized_fragments:
                saw_any_fragment = True
            for fragment in normalized_fragments:
                for family in self.IDEATION_DOMINANT_MUTATION_FAMILY_PRIORITY:
                    keywords = self.IDEATION_MUTATION_FAMILY_KEYWORDS.get(family, ())
                    if any(keyword in fragment for keyword in keywords):
                        family_scores[family] += weight

        max_score = max(family_scores.values()) if family_scores else 0
        if max_score > 0:
            for family in self.IDEATION_DOMINANT_MUTATION_FAMILY_PRIORITY:
                if family_scores.get(family, 0) == max_score:
                    return family
        if saw_any_fragment:
            return "architecture_and_representation"
        return ""

    def _get_ideation_dominant_mutation_families(
        self,
        drafts: list[Dict[str, Any]] | None,
    ) -> list[str]:
        dominant_families: list[str] = []
        seen: set[str] = set()
        for draft in drafts or []:
            family = self._infer_ideation_dominant_mutation_family(draft)
            normalized_family = family.lower()
            if not family or normalized_family in seen:
                continue
            seen.add(normalized_family)
            dominant_families.append(family)
        return dominant_families

    def _resolve_ideation_target_mutation_family_state(
        self,
        accepted_drafts: list[Dict[str, Any]],
        *,
        strategy: Dict[str, Any] | None = None,
        track_profile: Dict[str, Any] | None = None,
    ) -> Dict[str, str]:
        profile = track_profile if isinstance(track_profile, dict) else {}
        orthogonal_pressure = str(
            profile.get("archive_orthogonal_pressure", "") or ""
        ).strip().lower()
        if orthogonal_pressure == "ignore_if_needed":
            return {
                "target_mutation_family": "",
                "target_mutation_family_enforcement_mode": "disabled",
            }
        if not accepted_drafts:
            return {
                "target_mutation_family": "",
                "target_mutation_family_enforcement_mode": "awaiting_reference_pool",
            }

        target_family = self._select_ideation_orthogonal_mutation_family(
            accepted_drafts,
            strategy=strategy,
        )
        if not target_family:
            return {
                "target_mutation_family": "",
                "target_mutation_family_enforcement_mode": "none",
            }

        if orthogonal_pressure == "required" and self._is_orthogonal_track_profile(profile):
            enforcement_mode = "host_enforced_required"
        elif orthogonal_pressure == "required":
            enforcement_mode = "prompt_only_required"
        elif orthogonal_pressure == "optional":
            enforcement_mode = "prompt_only_preferred"
        else:
            enforcement_mode = "prompt_only"
        return {
            "target_mutation_family": target_family,
            "target_mutation_family_enforcement_mode": enforcement_mode,
        }

    def _build_ideation_orthogonal_mutation_contract(
        self,
        accepted_drafts: list[Dict[str, Any]],
        strategy: Dict[str, Any] | None = None,
    ) -> list[str]:
        target_state = self._resolve_ideation_target_mutation_family_state(
            accepted_drafts,
            strategy=strategy,
        )
        target_family = str(target_state.get("target_mutation_family", "") or "").strip()
        if not target_family:
            return []

        guidance_lines = self.IDEATION_MUTATION_FAMILY_GUIDANCE.get(target_family, ())
        dominant_families = self._get_ideation_dominant_mutation_families(accepted_drafts)

        lines = [
            "Required orthogonal exploration contract for the next candidate:",
            f"- Required orthogonal exploration sector: {target_family}",
        ]
        if dominant_families:
            lines.append(
                "- Observed dominant sectors already covered: "
                + ", ".join(dominant_families)
            )
        lines.extend(f"- {guidance}" for guidance in guidance_lines if guidance)
        return lines

    def _select_ideation_orthogonal_mutation_family(
        self,
        accepted_drafts: list[Dict[str, Any]],
        strategy: Dict[str, Any] | None = None,
    ) -> str:
        if not accepted_drafts:
            return ""

        family_counts = {
            family: 0 for family in self.IDEATION_MUTATION_FAMILY_PRIORITY
        }
        for draft in accepted_drafts:
            dominant_family = self._infer_ideation_dominant_mutation_family(draft)
            if dominant_family in family_counts:
                family_counts[dominant_family] += 1

        angle = ""
        if isinstance(strategy, dict):
            angle = str(strategy.get("angle", "") or "").strip().lower()
        candidate_order = self.IDEATION_STRATEGY_FAMILY_PRIORITY.get(
            angle,
            self.IDEATION_MUTATION_FAMILY_PRIORITY,
        )
        minimum_count = min(family_counts.values()) if family_counts else 0
        for family in candidate_order:
            if family_counts.get(family, 0) == minimum_count:
                return family
        return candidate_order[0] if candidate_order else ""

    def _select_ideation_strategy_for_track(
        self,
        track_id: str,
        strategies: list[Dict[str, Any]] | None,
        *,
        slot_index: int = 0,
    ) -> Dict[str, Any]:
        available_strategies = [
            strategy
            for strategy in (strategies or [])
            if isinstance(strategy, dict)
        ]
        if not available_strategies:
            return {
                "angle": "general",
                "description": "Use a materially distinct mechanism.",
                "focus": "Avoid repeating prior accepted ideas.",
            }

        preferred_angles = self.IDEATION_TRACK_STRATEGY_PREFERENCE.get(
            track_id,
            ("general",),
        )
        for preferred_angle in preferred_angles:
            for strategy in available_strategies:
                angle = str(strategy.get("angle", "") or "").strip().lower()
                if angle == preferred_angle:
                    return dict(strategy)

        return dict(available_strategies[slot_index % len(available_strategies)])

    def _build_ideation_candidate_track_profile(
        self,
        slot_index: int,
        strategies: list[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        normalized_slot_index = max(0, int(slot_index))
        track_id = self.IDEATION_TRACK_SEQUENCE[
            normalized_slot_index % len(self.IDEATION_TRACK_SEQUENCE)
        ]
        strategy = self._select_ideation_strategy_for_track(
            track_id,
            strategies,
            slot_index=normalized_slot_index,
        )

        if track_id == "anchor":
            return {
                "track_id": "anchor",
                "label": "Anchor candidate",
                "strategy": strategy,
                "policy_summary": "Keep this candidate maximally conservative, execution-safe, and benchmark-grounded.",
                "requirements": [
                    "Stay close to a strong named baseline and prefer the smallest credible mechanism delta.",
                    "Optimize for execution realism, comparator clarity, and a clean first runnable MVP.",
                    "Do not spend this slot on a speculative mechanism-family jump.",
                ],
                "named_comparator_required": True,
                "bounded_compute_required": True,
                "falsifiability_required": True,
                "benchmark_plan_required": True,
                "archive_orthogonal_pressure": "ignore_if_needed",
                "target_mutation_family": "",
                "target_mutation_family_enforcement_mode": "disabled",
                "scientific_lens_mode": "none",
                "rescue_eligible": False,
            }

        if track_id == "orthogonal":
            return {
                "track_id": "orthogonal",
                "label": "Orthogonal candidate",
                "strategy": strategy,
                "policy_summary": "Keep this candidate aligned with archive-driven orthogonal exploration pressure.",
                "requirements": [
                    "Satisfy the required orthogonal exploration sector from the archive when one is present.",
                    "Change the mechanism family or scientific posture materially, while keeping the comparator and benchmark plan concrete.",
                    "Do not collapse back into the same mechanism family already covered by the anchor path.",
                ],
                "named_comparator_required": True,
                "bounded_compute_required": True,
                "falsifiability_required": True,
                "benchmark_plan_required": True,
                "archive_orthogonal_pressure": "required",
                "target_mutation_family": "",
                "target_mutation_family_enforcement_mode": "awaiting_reference_pool",
                "scientific_lens_mode": "required",
                "rescue_eligible": False,
            }

        return {
            "track_id": "wildcard",
            "label": "Wildcard candidate",
            "strategy": strategy,
            "policy_summary": "Allow more mechanism-family freedom here, but keep the story bounded, falsifiable, and downstream-compatible.",
            "requirements": [
                "This slot may take a broader mechanism-family leap than anchor or orthogonal.",
                "Even as a wildcard, it must still name a concrete comparator or baseline and remain executable as an MVP.",
                "Do not turn freedom into vague moonshot scope, undefined infrastructure, or missing benchmark anchors.",
            ],
            "named_comparator_required": True,
            "bounded_compute_required": True,
            "falsifiability_required": True,
            "benchmark_plan_required": True,
            "archive_orthogonal_pressure": "optional",
            "target_mutation_family": "",
            "target_mutation_family_enforcement_mode": "awaiting_reference_pool",
            "scientific_lens_mode": "required",
            "rescue_eligible": True,
        }

    def _get_ideation_scientific_lenses(
        self,
        accepted_drafts: list[Dict[str, Any]],
    ) -> list[str]:
        lenses: list[str] = []
        seen: set[str] = set()
        for draft in accepted_drafts:
            if not isinstance(draft, dict):
                continue
            lens = str(draft.get("scientific_lens", "") or "").strip()
            normalized_lens = lens.lower()
            if not lens or normalized_lens in seen:
                continue
            seen.add(normalized_lens)
            lenses.append(lens)
        return lenses

    def _select_ideation_scientific_lens(
        self,
        accepted_drafts: list[Dict[str, Any]],
        *,
        track_profile: Dict[str, Any] | None = None,
        literature_review: str = "",
    ) -> str:
        profile = track_profile if isinstance(track_profile, dict) else {}
        scientific_lens_mode = str(
            profile.get("scientific_lens_mode", "none") or "none"
        ).strip().lower()
        if scientific_lens_mode == "none":
            return ""

        selector = getattr(self.domain_adapter, "select_scientific_lens", None)
        if not callable(selector):
            return ""

        return str(
            selector(
                self.current_domain,
                literature_review=literature_review,
                covered_lenses=self._get_ideation_scientific_lenses(accepted_drafts),
            )
            or ""
        ).strip()

    def _build_ideation_scientific_lens_contract(
        self,
        accepted_drafts: list[Dict[str, Any]],
        *,
        scientific_lens: str = "",
    ) -> list[str]:
        normalized_lens = str(scientific_lens or "").strip()
        if not normalized_lens:
            return []

        covered_lenses = self._get_ideation_scientific_lenses(accepted_drafts)
        lines = [
            "Required scientific lens for this candidate:",
            f"- Required scientific lens: {normalized_lens}",
            "- The scientific lens should define the scientific question being answered, not just the engineering module being swapped.",
            "- Preserve benchmark realism, but make the mechanism and evaluation story reflect this lens explicitly.",
        ]
        if covered_lenses:
            lines.append(
                "- Scientific lenses already covered: "
                + ", ".join(covered_lenses)
            )
        return lines

    def _is_track_aware_rescue_eligible(
        self,
        track_profile: Dict[str, Any] | None,
    ) -> bool:
        profile = track_profile if isinstance(track_profile, dict) else {}
        return bool(profile.get("rescue_eligible", False))

    def _is_orthogonal_track_profile(
        self,
        track_profile: Dict[str, Any] | None,
    ) -> bool:
        profile = track_profile if isinstance(track_profile, dict) else {}
        return str(profile.get("track_id", "") or "").strip().lower() == "orthogonal"

    def _is_bounded_orthogonal_recovery_track_profile(
        self,
        track_profile: Dict[str, Any] | None,
    ) -> bool:
        profile = track_profile if isinstance(track_profile, dict) else {}
        return self._is_orthogonal_track_profile(profile) and bool(
            profile.get("bounded_orthogonal_recovery", False)
        )

    def _is_host_enforced_orthogonal_target_sector(
        self,
        track_profile: Dict[str, Any] | None,
    ) -> bool:
        profile = track_profile if isinstance(track_profile, dict) else {}
        return self._is_orthogonal_track_profile(profile) and (
            str(profile.get("target_mutation_family_enforcement_mode", "") or "").strip().lower()
            == "host_enforced_required"
        )

    def _evaluate_orthogonal_target_sector_alignment(
        self,
        draft: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        profile = track_profile if isinstance(track_profile, dict) else {}
        target_family = str(profile.get("target_mutation_family", "") or "").strip()
        enforcement_mode = str(
            profile.get("target_mutation_family_enforcement_mode", "") or ""
        ).strip()
        dominant_family = self._infer_ideation_dominant_mutation_family(draft)
        detected_families = self._infer_ideation_mutation_families(draft)
        enforcement_active = self._is_host_enforced_orthogonal_target_sector(profile)
        aligned = True
        violation_reason = ""
        if enforcement_active and target_family:
            if not dominant_family:
                aligned = False
                violation_reason = "dominant_family_missing"
            elif dominant_family != target_family:
                aligned = False
                violation_reason = "dominant_family_mismatch"
        return {
            "track_id": str(profile.get("track_id", "") or "").strip(),
            "target_mutation_family": target_family,
            "target_mutation_family_enforcement_mode": enforcement_mode,
            "dominant_mutation_family": dominant_family,
            "detected_mutation_families": detected_families,
            "enforcement_active": enforcement_active,
            "aligned": aligned,
            "violation_reason": violation_reason,
        }

    def _build_orthogonal_target_sector_repair_plan(
        self,
        *,
        draft: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        alignment_snapshot = self._evaluate_orthogonal_target_sector_alignment(
            draft,
            track_profile,
        )
        empty_plan = {
            "repair_allowed": False,
            "reason": "",
            "guidance": "",
            "alignment_snapshot": alignment_snapshot,
        }
        if not alignment_snapshot.get("enforcement_active", False):
            return empty_plan
        if alignment_snapshot.get("aligned", True):
            return empty_plan

        draft_data = draft if isinstance(draft, dict) else {}
        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        target_family = str(
            alignment_snapshot.get("target_mutation_family", "") or ""
        ).strip()
        current_family = str(
            alignment_snapshot.get("dominant_mutation_family", "") or ""
        ).strip() or "unknown"
        target_guidance = self.IDEATION_MUTATION_FAMILY_GUIDANCE.get(target_family, ())
        guidance_lines = [
            "Orthogonal target-sector realignment is required before grounding.",
            "Edit the current orthogonal draft in place instead of proposing a new candidate.",
            f"Current dominant mechanism family: {current_family}",
            f"Required target mechanism family: {target_family}",
            "Preserve the named comparator, benchmark task family, benchmark dataset family, metric family, and bounded MVP scope unless the current draft is internally inconsistent.",
            "Do not satisfy this repair with another retrieval or external-context rename when the required target sector is different.",
            "Keep the story concrete, execution-bounded, and benchmark-grounded.",
        ]
        title = str(draft_data.get("title", "") or "").strip()
        if title:
            guidance_lines.append(f"Current orthogonal draft to realign in place: {title}")
        baseline = str(draft_data.get("primary_baseline", "") or "").strip()
        if baseline:
            guidance_lines.append(f"Preserve primary baseline exactly: {baseline}")
        benchmark_task = str(benchmark_plan.get("task", "") or "").strip()
        benchmark_dataset = str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip()
        benchmark_metric = str(benchmark_plan.get("metric", "") or "").strip()
        if benchmark_task or benchmark_dataset or benchmark_metric:
            guidance_lines.append(
                "Preserve benchmark contract exactly: "
                f"{benchmark_task or 'n/a'} / {benchmark_dataset or 'n/a'} / {benchmark_metric or 'n/a'}"
            )
        if target_guidance:
            guidance_lines.append("Required target-sector guidance:")
            guidance_lines.extend(str(item).strip() for item in target_guidance if str(item).strip())
        return {
            "repair_allowed": True,
            "reason": str(alignment_snapshot.get("violation_reason", "") or "").strip(),
            "guidance": "\n".join(guidance_lines).strip(),
            "alignment_snapshot": alignment_snapshot,
        }

    def _is_anchor_track_profile(
        self,
        track_profile: Dict[str, Any] | None,
    ) -> bool:
        profile = track_profile if isinstance(track_profile, dict) else {}
        return str(profile.get("track_id", "") or "").strip().lower() == "anchor"

    def _grounding_report_is_known(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> bool:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "") or "unknown").strip().lower()
        return novelty_risk not in {"", "unknown"}

    def _grounding_report_is_low_confidence(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> bool:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        grounding_confidence = str(
            report.get("grounding_confidence", "") or "unknown"
        ).strip().lower()
        return grounding_confidence in {"low", "unknown"}

    def _is_filtered_unknown_raw_hit_grounding_report(
        self,
        grounding_report: Dict[str, Any] | None,
        *,
        require_no_warnings: bool = False,
    ) -> bool:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "") or "unknown").strip().lower()
        grounding_confidence = str(
            report.get("grounding_confidence", "") or "unknown"
        ).strip().lower()
        similar_papers = (
            report.get("similar_papers", [])
            if isinstance(report.get("similar_papers", []), list)
            else []
        )
        retrieval_hit_count_raw = report.get("retrieval_hit_count", len(similar_papers))
        try:
            retrieval_hit_count = max(0, int(retrieval_hit_count_raw or 0))
        except (TypeError, ValueError):
            retrieval_hit_count = len(similar_papers)
        warnings = [
            str(item).strip()
            for item in report.get("entity_normalization_warnings", [])
            if str(item).strip()
        ]
        if novelty_risk != "unknown":
            return False
        if grounding_confidence not in {"low", "unknown"}:
            return False
        if retrieval_hit_count <= 0 or similar_papers:
            return False
        if require_no_warnings and warnings:
            return False
        return True

    def _build_anchor_track_repair_plan(
        self,
        *,
        track_profile: Dict[str, Any] | None,
        prior_grounding_report: Dict[str, Any] | None,
        updated_grounding_report: Dict[str, Any] | None,
        draft: Dict[str, Any] | None,
        reference_draft: Dict[str, Any] | None,
        rescue_builder,
    ) -> Dict[str, Any]:
        empty_plan = {
            "repair_allowed": False,
            "repair_actions": [],
            "reason": "",
            "guidance": "",
            "contract_snapshot": {},
        }
        if not self._is_anchor_track_profile(track_profile):
            return empty_plan
        if not callable(rescue_builder):
            return empty_plan
        if not self._grounding_report_is_known(prior_grounding_report):
            return empty_plan
        updated_report = (
            updated_grounding_report
            if isinstance(updated_grounding_report, dict)
            else {}
        )
        updated_novelty_risk = str(
            updated_report.get("novelty_risk", "") or "unknown"
        ).strip().lower()
        updated_low_confidence = self._grounding_report_is_low_confidence(
            updated_grounding_report
        )
        if updated_novelty_risk != "unknown" and not updated_low_confidence:
            return empty_plan
        if self._is_high_overlap_grounding_report(updated_grounding_report):
            return empty_plan

        raw_plan = rescue_builder(
            draft if isinstance(draft, dict) else {},
            updated_report,
        )
        if not isinstance(raw_plan, dict) or not bool(raw_plan.get("rescue_allowed", False)):
            return empty_plan

        repair_actions = [
            str(item).strip()
            for item in raw_plan.get("repair_actions", [])
            if str(item).strip()
        ]
        allowed_actions = {
            "terminology_normalization",
            "anchor_restoration",
            "benchmark_concretization",
            "benchmark_canonicalization",
            "claim_narrowing",
        }
        if not repair_actions or any(action not in allowed_actions for action in repair_actions):
            return empty_plan

        contract_snapshot = self._build_anchor_track_repair_contract_snapshot(
            reference_draft if isinstance(reference_draft, dict) else draft
        )
        if not contract_snapshot:
            return empty_plan

        raw_guidance = str(raw_plan.get("guidance", "") or "").strip()
        guidance_lines = [
            "Repair the anchor drift without changing the hypothesis family.",
            "Restore the original baseline family, benchmark task family, benchmark dataset family, metric family, and canonical mechanism vocabulary when still compatible with the current draft.",
            "Keep this bounded to terminology normalization, anchor restoration, benchmark canonicalization, or defensive claim narrowing. Do not introduce a new baseline, benchmark family, dataset family, metric family, mechanism family, or module.",
        ]
        if "claim_narrowing" in repair_actions:
            guidance_lines.append(
                "If claim narrowing is used, preserve the baseline family, benchmark family, and canonical mechanism family while only narrowing the scope or wording of the existing claim."
            )
        guidance_lines = self._append_stage_brief_forbidden_drift_guidance(
            guidance_lines,
            track_profile,
        )
        if raw_guidance:
            guidance_lines.append(raw_guidance)

        return {
            "repair_allowed": True,
            "repair_actions": repair_actions,
            "reason": str(raw_plan.get("reason", "") or "").strip(),
            "guidance": "\n".join(guidance_lines).strip(),
            "contract_snapshot": contract_snapshot,
        }

    def _build_bounded_orthogonal_recovery_plan(
        self,
        *,
        track_profile: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        draft: Dict[str, Any] | None,
        rescue_builder,
    ) -> Dict[str, Any]:
        empty_plan = {
            "rescue_allowed": False,
            "repair_actions": [],
            "reason": "",
            "guidance": "",
        }
        if not self._is_bounded_orthogonal_recovery_track_profile(track_profile):
            return empty_plan
        if not callable(rescue_builder):
            return empty_plan
        if self._is_high_overlap_grounding_report(grounding_report):
            return empty_plan

        report = grounding_report if isinstance(grounding_report, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "") or "unknown").strip().lower()
        if novelty_risk != "unknown":
            return empty_plan

        raw_plan = rescue_builder(
            draft if isinstance(draft, dict) else {},
            report,
        )
        if not isinstance(raw_plan, dict) or not bool(raw_plan.get("rescue_allowed", False)):
            return empty_plan

        repair_actions = [
            str(item).strip()
            for item in raw_plan.get("repair_actions", [])
            if str(item).strip()
        ]
        allowed_actions = {
            "terminology_normalization",
            "benchmark_concretization",
        }
        if not repair_actions or any(action not in allowed_actions for action in repair_actions):
            return empty_plan

        raw_guidance = str(raw_plan.get("guidance", "") or "").strip()
        guidance_lines = [
            "Orthogonal recovery is strictly bounded.",
            "Only normalize terminology and concretize the existing benchmark anchors for this slot.",
            "Do not introduce a new baseline, benchmark family, dataset family, metric family, mechanism family, or module.",
            "Do not weaken the grounding gate or accept broad overlap as evidence of novelty.",
        ]
        guidance_lines = self._append_stage_brief_forbidden_drift_guidance(
            guidance_lines,
            track_profile,
        )
        if raw_guidance:
            guidance_lines.append(raw_guidance)

        return {
            "rescue_allowed": True,
            "repair_actions": repair_actions,
            "reason": str(raw_plan.get("reason", "") or "").strip(),
            "guidance": "\n".join(guidance_lines).strip(),
        }

    def _build_bounded_anchor_first_pass_rescue_plan(
        self,
        *,
        track_profile: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        draft: Dict[str, Any] | None,
        rescue_builder,
    ) -> Dict[str, Any]:
        empty_plan = {
            "rescue_allowed": False,
            "repair_actions": [],
            "reason": "",
            "guidance": "",
            "contract_snapshot": {},
            "anchor_first_pass_rescue": False,
        }
        if not self._is_anchor_track_profile(track_profile):
            return empty_plan
        if not callable(rescue_builder):
            return empty_plan
        if self._is_high_overlap_grounding_report(grounding_report):
            return empty_plan
        if not self._is_filtered_unknown_raw_hit_grounding_report(
            grounding_report,
            require_no_warnings=True,
        ):
            return empty_plan

        report = grounding_report if isinstance(grounding_report, dict) else {}
        raw_plan = rescue_builder(
            draft if isinstance(draft, dict) else {},
            report,
        )
        if not isinstance(raw_plan, dict) or not bool(raw_plan.get("rescue_allowed", False)):
            return empty_plan

        repair_actions = [
            str(item).strip()
            for item in raw_plan.get("repair_actions", [])
            if str(item).strip()
        ]
        allowed_actions = {
            "terminology_normalization",
            "benchmark_concretization",
        }
        if not repair_actions or any(action not in allowed_actions for action in repair_actions):
            return empty_plan

        contract_snapshot = self._build_anchor_track_repair_contract_snapshot(draft)
        if not contract_snapshot:
            return empty_plan

        raw_guidance = str(raw_plan.get("guidance", "") or "").strip()
        guidance_lines = [
            "Anchor first-pass rescue is strictly bounded.",
            "Edit the current anchor draft in place instead of proposing a new candidate.",
            "Only normalize terminology and concretize the existing benchmark anchors for this slot.",
            "Preserve the baseline family, benchmark task family, benchmark dataset family, metric family, and mechanism family during rescue.",
            "Do not introduce a new baseline, benchmark family, dataset family, metric family, mechanism family, or module.",
            "Do not weaken the grounding gate or accept broad overlap as evidence of novelty.",
        ]
        guidance_lines = self._append_stage_brief_forbidden_drift_guidance(
            guidance_lines,
            track_profile,
        )
        guidance_lines.extend(
            self._build_anchor_first_pass_rescue_contract_guidance_lines(
                draft,
                contract_snapshot,
            )
        )
        if raw_guidance:
            guidance_lines.append(raw_guidance)

        return {
            "rescue_allowed": True,
            "repair_actions": repair_actions,
            "reason": str(raw_plan.get("reason", "") or "").strip(),
            "guidance": "\n".join(guidance_lines).strip(),
            "contract_snapshot": contract_snapshot,
            "anchor_first_pass_rescue": True,
        }

    def _classify_initial_grounding_repair_channel(
        self,
        rescue_plan: Dict[str, Any] | None,
    ) -> str:
        plan = rescue_plan if isinstance(rescue_plan, dict) else {}
        if not bool(plan.get("rescue_allowed", False)):
            return "none"
        if bool(plan.get("anchor_first_pass_rescue", False)):
            return "rescue"

        repair_actions = {
            str(item).strip()
            for item in plan.get("repair_actions", [])
            if str(item).strip()
        }
        if repair_actions and repair_actions == {"claim_narrowing"}:
            return "claim_narrowing"
        return "rescue"

    def _is_anchor_first_pass_contract_text_mismatch(
        self,
        violation_reason: str,
    ) -> bool:
        normalized_reason = str(violation_reason or "").strip().lower()
        return normalized_reason in {
            "title_task_family_mismatch",
            "title_dataset_family_mismatch",
            "title_metric_family_mismatch",
            "short_hypothesis_task_family_mismatch",
            "short_hypothesis_dataset_family_mismatch",
            "short_hypothesis_metric_family_mismatch",
        }

    def _humanize_ideation_contract_family(
        self,
        value: Any,
    ) -> str:
        return re.sub(r"\s+", " ", str(value or "").replace("_", " ")).strip()

    def _build_anchor_contract_rescue_deterministic_fallback_draft(
        self,
        draft: Dict[str, Any] | None,
        *,
        contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        draft_data = deepcopy(draft) if isinstance(draft, dict) else {}
        snapshot = contract_snapshot if isinstance(contract_snapshot, dict) else {}
        frame = stable_frame if isinstance(stable_frame, dict) else {}
        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        baseline_display = str(draft_data.get("primary_baseline", "") or "").strip()
        if not baseline_display:
            baseline_display = self._humanize_ideation_contract_family(
                snapshot.get("primary_baseline", "") or frame.get("baseline_family", "")
            )
        task_display = str(benchmark_plan.get("task", "") or "").strip() or self._humanize_ideation_contract_family(
            snapshot.get("benchmark_task", "") or frame.get("task_family", "")
        )
        dataset_display = str(
            benchmark_plan.get("dataset_or_benchmark", "") or ""
        ).strip() or self._humanize_ideation_contract_family(
            snapshot.get("benchmark_dataset", "") or frame.get("dataset_family", "")
        )
        metric_display = str(benchmark_plan.get("metric", "") or "").strip() or self._humanize_ideation_contract_family(
            snapshot.get("benchmark_metric", "") or frame.get("metric_family", "")
        )
        mechanism_tags = [
            str(item).strip()
            for item in draft_data.get("mechanism_tags", [])
            if str(item).strip()
        ]
        generic_tags = {"adapter", "module", "component", "baseline"}
        lead_mechanism = next(
            (
                tag
                for tag in mechanism_tags
                if self._normalize_ideation_contract_token(tag) not in generic_tags
            ),
            mechanism_tags[0] if mechanism_tags else "adapter refinement",
        )
        mechanism_display = self._humanize_ideation_contract_family(lead_mechanism)

        if baseline_display and task_display and dataset_display:
            draft_data["title"] = (
                f"{baseline_display} {mechanism_display} for {task_display} on {dataset_display}"
            ).strip()
            draft_data["short_hypothesis"] = (
                f"A {baseline_display} variant with {mechanism_display} can improve "
                f"{task_display} on {dataset_display} under bounded compute using {metric_display}."
            ).strip()
        return draft_data

    def _record_anchor_contract_rescue_outcome(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        attempted: bool,
        rescued: bool,
        violation_reason: str,
        failure_reason: str = "",
        fallback_used: bool = False,
    ) -> None:
        if not attempted:
            return
        branch_decisions = (
            hypothesis_stage_metrics.get("branch_decisions", {})
            if isinstance(hypothesis_stage_metrics, dict)
            else {}
        )
        attempt_count = int(
            branch_decisions.get("ideation_anchor_contract_rescue_attempt_count", 0)
            or 0
        ) + 1
        success_count = int(
            branch_decisions.get("ideation_anchor_contract_rescue_success_count", 0)
            or 0
        ) + int(bool(rescued))
        failure_count = int(
            branch_decisions.get("ideation_anchor_contract_rescue_failure_count", 0)
            or 0
        ) + int(not bool(rescued))
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_anchor_contract_rescue_attempt_count",
            attempt_count,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_anchor_contract_rescue_success_count",
            success_count,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_anchor_contract_rescue_failure_count",
            failure_count,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_anchor_contract_rescue_violation_reason",
            str(violation_reason or "").strip(),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_anchor_contract_rescue_failure_reason",
            "" if rescued else str(failure_reason or violation_reason or "").strip(),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_anchor_contract_rescue_fallback_used",
            bool(fallback_used),
        )

    def _attempt_anchor_first_pass_contract_rescue(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        violation_reason: str,
        track_profile: Dict[str, Any] | None,
        benchmark_contract: str,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        archive_context: str,
        slot_attempt_count: int,
        overflow_mode: bool,
    ) -> Dict[str, Any]:
        original_draft = draft if isinstance(draft, dict) else {}
        normalized_slot_attempt_count = max(0, int(slot_attempt_count or 0))
        if (
            not self._is_anchor_track_profile(track_profile)
            or not self._is_anchor_first_pass_contract_text_mismatch(
                violation_reason
            )
        ):
            return {
                "attempted": False,
                "rescued": False,
                "draft": original_draft,
                "violation_reason": str(violation_reason or "").strip(),
                "failure_reason": str(violation_reason or "").strip(),
                "fallback_used": False,
                "attempt_mode": "none",
            }

        contract_snapshot = self._build_anchor_track_repair_contract_snapshot(
            original_draft
        )
        if not contract_snapshot:
            return {
                "attempted": False,
                "rescued": False,
                "draft": original_draft,
                "violation_reason": str(violation_reason or "").strip(),
                "failure_reason": str(violation_reason or "").strip(),
                "fallback_used": False,
                "attempt_mode": "none",
            }

        attempt_mode = (
            "reflection_then_fallback"
            if not bool(overflow_mode) and normalized_slot_attempt_count <= 1
            else "deterministic_only"
        )

        working_draft = deepcopy(original_draft)
        fallback_used = False

        if attempt_mode == "reflection_then_fallback":
            guidance_lines = [
                "Anchor first-pass contract rescue is strictly bounded.",
                "The current anchor draft failed stable-frame text validation before grounding.",
                f"Observed stable-frame violation: {str(violation_reason or '').strip() or 'unknown_reason'}.",
                "Edit the current anchor draft in place instead of proposing a new candidate.",
                "Only repair title, short_hypothesis, related_work_boundary, falsifiability_test, and benchmark wording enough to restore the existing anchor contract.",
                "Preserve the baseline family, benchmark task family, benchmark dataset family, metric family, and mechanism family during rescue.",
                "Do not introduce a new baseline, benchmark family, dataset family, metric family, mechanism family, or module.",
            ]
            guidance_lines = self._append_stage_brief_forbidden_drift_guidance(
                guidance_lines,
                track_profile,
            )
            guidance_lines.extend(
                self._build_anchor_first_pass_rescue_contract_guidance_lines(
                    original_draft,
                    contract_snapshot,
                )
            )
            rescue_grounding_text = (
                "Pre-grounding stable-frame validation failed before grounding.\n"
                f"Violation: {str(violation_reason or '').strip() or 'unknown_reason'}.\n\n"
                "ANCHOR FIRST-PASS CONTRACT RESCUE DIRECTIVE:\n"
                + "\n".join(guidance_lines).strip()
            )

            reflection_start = time.time()
            repaired_draft = self.generator.reflect_structured_draft(
                original_draft,
                domain=self.current_domain,
                novelty_grounding=rescue_grounding_text,
                archive_context=archive_context,
                benchmark_contract=benchmark_contract,
                round_idx=0,
            )
            self._accumulate_stage_duration(
                hypothesis_stage_metrics,
                "ideation_reflection",
                time.time() - reflection_start,
            )
            working_draft = repaired_draft if isinstance(repaired_draft, dict) else {}

            if self._structured_draft_has_critical_mvp_fields(working_draft):
                within_bounds, bounds_violation_reason = (
                    self._anchor_track_repair_output_within_bounds(
                        working_draft,
                        contract_snapshot,
                    )
                )
                if within_bounds:
                    within_contract, repaired_violation_reason = (
                        self._structured_draft_matches_benchmark_contract(
                            working_draft,
                            benchmark_contract_snapshot,
                            stable_frame,
                        )
                    )
                    if within_contract:
                        return {
                            "attempted": True,
                            "rescued": True,
                            "draft": working_draft,
                            "violation_reason": "",
                            "failure_reason": "",
                            "fallback_used": False,
                            "attempt_mode": attempt_mode,
                        }
                else:
                    failure_reason = (
                        "anchor_first_pass_contract_rescue_"
                        f"{bounds_violation_reason or 'out_of_bounds'}"
                    )
            else:
                failure_reason = (
                    "missing_critical_mvp_fields_after_anchor_first_pass_contract_rescue"
                )

        fallback_draft = self._build_anchor_contract_rescue_deterministic_fallback_draft(
            original_draft,
            contract_snapshot=contract_snapshot,
            stable_frame=stable_frame,
        )
        fallback_used = True
        if not self._structured_draft_has_critical_mvp_fields(fallback_draft):
            return {
                "attempted": True,
                "rescued": False,
                "draft": fallback_draft,
                "violation_reason": "missing_critical_mvp_fields_after_anchor_contract_rescue_fallback",
                "failure_reason": "missing_critical_mvp_fields_after_anchor_contract_rescue_fallback",
                "fallback_used": fallback_used,
                "attempt_mode": attempt_mode,
            }

        within_bounds, bounds_violation_reason = (
            self._anchor_track_repair_output_within_bounds(
                fallback_draft,
                contract_snapshot,
            )
        )
        if not within_bounds:
            return {
                "attempted": True,
                "rescued": False,
                "draft": fallback_draft,
                "violation_reason": (
                    "anchor_contract_rescue_fallback_"
                    f"{bounds_violation_reason or 'out_of_bounds'}"
                ),
                "failure_reason": (
                    "anchor_contract_rescue_fallback_"
                    f"{bounds_violation_reason or 'out_of_bounds'}"
                ),
                "fallback_used": fallback_used,
                "attempt_mode": attempt_mode,
            }

        within_contract, repaired_violation_reason = (
            self._structured_draft_matches_benchmark_contract(
                fallback_draft,
                benchmark_contract_snapshot,
                stable_frame,
            )
        )
        return {
            "attempted": True,
            "rescued": bool(within_contract),
            "draft": fallback_draft,
            "violation_reason": (
                ""
                if within_contract
                else str(repaired_violation_reason or violation_reason).strip()
            ),
            "failure_reason": (
                ""
                if within_contract
                else str(repaired_violation_reason or violation_reason).strip()
            ),
            "fallback_used": fallback_used,
            "attempt_mode": attempt_mode,
        }

    def _run_ideation_initial_grounding_rescue_entry_handoff(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
        reflection_rounds: int,
    ) -> Dict[str, Any]:
        rescue_plan = {
            "rescue_allowed": False,
            "repair_actions": [],
            "reason": "",
            "guidance": "",
            "contract_snapshot": {},
            "anchor_first_pass_rescue": False,
        }
        rescue_builder = getattr(
            self.librarian,
            "build_structured_draft_track_rescue_plan",
            None,
        )
        if self._is_bounded_orthogonal_recovery_track_profile(track_profile):
            rescue_plan.update(
                self._build_bounded_orthogonal_recovery_plan(
                    track_profile=track_profile,
                    grounding_report=grounding_report,
                    draft=draft,
                    rescue_builder=rescue_builder,
                )
            )
        elif self._is_anchor_track_profile(track_profile):
            rescue_plan.update(
                self._build_bounded_anchor_first_pass_rescue_plan(
                    track_profile=track_profile,
                    grounding_report=grounding_report,
                    draft=draft,
                    rescue_builder=rescue_builder,
                )
            )
        elif self._is_track_aware_rescue_eligible(track_profile) and callable(
            rescue_builder
        ):
            built_rescue_plan = rescue_builder(
                draft if isinstance(draft, dict) else {},
                grounding_report if isinstance(grounding_report, dict) else {},
            )
            if isinstance(built_rescue_plan, dict):
                rescue_plan.update(built_rescue_plan)

        initial_repair_channel = self._classify_initial_grounding_repair_channel(
            rescue_plan
        )
        rescue_round_budget = (
            1
            if bool(rescue_plan.get("rescue_allowed", False))
            and initial_repair_channel == "rescue"
            and (
                self._is_track_aware_rescue_eligible(track_profile)
                or bool(rescue_plan.get("anchor_first_pass_rescue", False))
            )
            else 0
        )
        initial_grounding_summary = self._summarize_ideation_grounding_log_line(
            grounding_report
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_initial_grounding_summary",
            initial_grounding_summary,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_initial_grounding_snapshot",
            self._build_ideation_grounding_debug_snapshot(grounding_report),
        )
        print(
            colored(
                "[Ideation] Grounding complete | "
                f"{initial_grounding_summary} | "
                f"evidence_tier={str((grounding_report if isinstance(grounding_report, dict) else {}).get('evidence_tier', 'Tier D') or 'Tier D')} | "
                f"rescue_triggered={'yes' if rescue_round_budget > 0 else 'no'}",
                "magenta",
            )
        )
        try:
            normalized_reflection_rounds = max(0, int(reflection_rounds))
        except (TypeError, ValueError):
            normalized_reflection_rounds = 0
        round_plans: list[Dict[str, Any]] = []
        if initial_repair_channel == "claim_narrowing":
            round_plans.append(
                {
                    "kind": "claim_narrowing",
                    "guidance": str(rescue_plan.get("guidance", "") or "").strip(),
                }
            )
        elif rescue_round_budget > 0:
            round_plans.append({"kind": "rescue"})
        round_plans.extend(
            {"kind": "standard"} for _ in range(normalized_reflection_rounds)
        )
        return {
            "rescue_plan": deepcopy(rescue_plan),
            "rescue_round_budget": int(rescue_round_budget),
            "initial_grounding_summary": initial_grounding_summary,
            "round_plans": round_plans,
        }

    def _run_ideation_initial_grounding_post_entry_bootstrap(
        self,
        side_effect_state: Dict[str, Any],
        *,
        slot_index: int,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None = None,
        grounding_unknown_count: int,
        require_grounding: bool,
        rescue_round_budget: int,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        updated_grounding_unknown_count = int(grounding_unknown_count or 0)
        if str(report.get("novelty_risk", "") or "unknown").strip() == "unknown":
            updated_grounding_unknown_count += 1

        profile = track_profile if isinstance(track_profile, dict) else {}
        stable_frame = (
            profile.get("stable_frame", {})
            if isinstance(profile.get("stable_frame", {}), dict)
            else {}
        )
        adjacent_protocol_candidates = [
            candidate
            for candidate in profile.get("adjacent_protocol_exploration_candidates", [])
            if isinstance(candidate, dict)
        ]
        nearest_protocol_candidate = (
            adjacent_protocol_candidates[1]
            if len(adjacent_protocol_candidates) > 1
            else {}
        )
        current_task_family = str(stable_frame.get("task_family", "") or "").strip()
        nearer_task_family = str(
            nearest_protocol_candidate.get("task_family", "") or ""
        ).strip()
        wildcard_nearer_protocol_on_overflow = bool(
            str(profile.get("track_id", "") or "").strip().lower() == "wildcard"
            and current_task_family
            and nearer_task_family
            and current_task_family != nearer_task_family
            and str(report.get("evidence_tier", "Tier D") or "Tier D").strip()
            == "Tier D"
            and int(report.get("retrieval_hit_count", 0) or 0) <= 0
        )

        if (
            bool(require_grounding)
            and int(rescue_round_budget or 0) <= 0
            and str(report.get("evidence_tier", "Tier D") or "Tier D").strip()
            == "Tier D"
        ):
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                slot_index=slot_index,
                guarded_primary_pass_allowed=self._is_filtered_unknown_raw_hit_grounding_report(
                    report,
                    require_no_warnings=True,
                ),
                slot_policy_updates=(
                    {"wildcard_nearer_protocol_on_overflow": True}
                    if wildcard_nearer_protocol_on_overflow
                    else None
                ),
                grounding_rejection_delta=1,
                grounding_unknown_rejection_delta=(
                    1
                    if str(report.get("novelty_risk", "") or "unknown").strip()
                    == "unknown"
                    else 0
                ),
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                draft,
                rejection_stage="initial_grounding",
                rejection_reason="grounding_tier_d_no_rescue",
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Candidate rejected: evidence tier remained Tier D with no rescue path.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "grounding_unknown_count": updated_grounding_unknown_count,
                "grounding_text": "",
                "high_overlap_rounds": 0,
                "reflection_aborted": False,
                "rescue_rounds_used": 0,
                "anchor_repair_rounds_used": 0,
                "candidate_trajectory_history": [],
                "best_rollback_state": None,
            }

        grounding_text = self._render_ideation_grounding_report(report)
        high_overlap_rounds = 1 if self._is_high_overlap_grounding_report(report) else 0
        candidate_trajectory_history, best_rollback_state = (
            self._initialize_ideation_candidate_history(
                draft,
                report,
                source_stage="initial_grounding",
            )
        )
        return {
            "continue_outer_loop": False,
            "grounding_unknown_count": updated_grounding_unknown_count,
            "grounding_text": grounding_text,
            "high_overlap_rounds": high_overlap_rounds,
            "reflection_aborted": False,
            "rescue_rounds_used": 0,
            "anchor_repair_rounds_used": 0,
            "candidate_trajectory_history": candidate_trajectory_history,
            "best_rollback_state": best_rollback_state,
        }

    def _build_anchor_track_repair_contract_snapshot(
        self,
        draft: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        if not isinstance(draft, dict) or not draft:
            return {}

        benchmark_plan = (
            draft.get("benchmark_plan", {})
            if isinstance(draft.get("benchmark_plan", {}), dict)
            else {}
        )
        mechanism_families = self._infer_ideation_mutation_families(draft)
        mechanism_tags = [
            str(item).strip()
            for item in draft.get("mechanism_tags", [])
            if str(item).strip()
        ]
        implementation_diff = [
            str(item).strip()
            for item in draft.get("implementation_diff", [])
            if str(item).strip()
        ]
        return {
            "primary_baseline": str(draft.get("primary_baseline", "") or "").strip().lower(),
            "benchmark_task": str(benchmark_plan.get("task", "") or "").strip().lower(),
            "benchmark_dataset": str(
                benchmark_plan.get("dataset_or_benchmark", "") or ""
            ).strip().lower(),
            "benchmark_metric": str(benchmark_plan.get("metric", "") or "").strip().lower(),
            "mechanism_families": [
                str(item).strip().lower()
                for item in mechanism_families
                if str(item).strip()
            ],
            "mechanism_tags": mechanism_tags[:4],
            "implementation_diff": implementation_diff[:3],
        }

    def _build_anchor_first_pass_rescue_contract_guidance_lines(
        self,
        draft: Dict[str, Any] | None,
        contract_snapshot: Dict[str, Any] | None,
    ) -> list[str]:
        snapshot = contract_snapshot if isinstance(contract_snapshot, dict) else {}
        draft_data = draft if isinstance(draft, dict) else {}

        lines: list[str] = []
        title = str(draft_data.get("title", "") or "").strip()
        if title:
            lines.append(f"Current anchor draft to repair in place: {title}")

        primary_baseline = (
            str(draft_data.get("primary_baseline", "") or "").strip()
            or str(snapshot.get("primary_baseline", "") or "").strip()
        )
        if primary_baseline:
            lines.append(f"Preserve primary baseline exactly: {primary_baseline}")

        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        benchmark_task = (
            str(benchmark_plan.get("task", "") or "").strip()
            or str(snapshot.get("benchmark_task", "") or "").strip()
        )
        benchmark_dataset = (
            str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip()
            or str(snapshot.get("benchmark_dataset", "") or "").strip()
        )
        benchmark_metric = (
            str(benchmark_plan.get("metric", "") or "").strip()
            or str(snapshot.get("benchmark_metric", "") or "").strip()
        )
        if benchmark_task or benchmark_dataset or benchmark_metric:
            lines.append(
                "Preserve benchmark contract exactly: "
                f"{benchmark_task or 'n/a'} / {benchmark_dataset or 'n/a'} / {benchmark_metric or 'n/a'}"
            )

        mechanism_families = [
            str(item).strip()
            for item in snapshot.get("mechanism_families", [])
            if str(item).strip()
        ]
        if mechanism_families:
            lines.append(
                "Preserve mechanism families only: " + ", ".join(mechanism_families)
            )

        mechanism_tags = [
            str(item).strip()
            for item in snapshot.get("mechanism_tags", [])
            if str(item).strip()
        ]
        if mechanism_tags:
            lines.append(
                "Preserve or canonically rename these mechanism tags only: "
                + ", ".join(mechanism_tags)
            )

        implementation_diff = [
            str(item).strip()
            for item in snapshot.get("implementation_diff", [])
            if str(item).strip()
        ]
        if implementation_diff:
            lines.append(
                "Keep the same implementation deltas and only clarify wording: "
                + "; ".join(implementation_diff)
            )

        lines.extend(
            [
                "Focus rescue edits on title, short_hypothesis, related_work_boundary, falsifiability_test, and benchmark_plan so the preserved anchors become easier to ground.",
                "Make title and short_hypothesis explicitly name the preserved primary baseline plus the preserved benchmark task and dataset with canonical wording.",
                "Keep mechanism_tags and implementation_diff semantically fixed except for canonical wording cleanup.",
                "Use related_work_boundary to name the nearest prior-work family and the exact bounded delta without implying a broader new mechanism-family leap.",
            ]
        )

        lines.append(
            "If an edit would add a new mechanism tag, module, or family, revert to the current anchor draft instead of expanding scope."
        )
        return lines

    def _anchor_track_repair_output_within_bounds(
        self,
        repaired_draft: Dict[str, Any] | None,
        contract_snapshot: Dict[str, Any] | None,
    ) -> tuple[bool, str]:
        if not isinstance(contract_snapshot, dict) or not contract_snapshot:
            return False, "missing_contract_snapshot"
        if not isinstance(repaired_draft, dict) or not repaired_draft:
            return False, "invalid_repaired_draft"

        benchmark_plan = (
            repaired_draft.get("benchmark_plan", {})
            if isinstance(repaired_draft.get("benchmark_plan", {}), dict)
            else {}
        )
        comparisons = {
            "primary_baseline_changed": (
                str(repaired_draft.get("primary_baseline", "") or "").strip().lower(),
                str(contract_snapshot.get("primary_baseline", "") or "").strip().lower(),
            ),
            "benchmark_task_changed": (
                str(benchmark_plan.get("task", "") or "").strip().lower(),
                str(contract_snapshot.get("benchmark_task", "") or "").strip().lower(),
            ),
            "benchmark_dataset_changed": (
                str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip().lower(),
                str(contract_snapshot.get("benchmark_dataset", "") or "").strip().lower(),
            ),
            "benchmark_metric_changed": (
                str(benchmark_plan.get("metric", "") or "").strip().lower(),
                str(contract_snapshot.get("benchmark_metric", "") or "").strip().lower(),
            ),
        }
        for violation_reason, (current_value, expected_value) in comparisons.items():
            if expected_value and current_value != expected_value:
                return False, violation_reason

        original_mechanism_families = {
            str(item).strip().lower()
            for item in contract_snapshot.get("mechanism_families", [])
            if str(item).strip()
        }
        repaired_mechanism_families = {
            str(item).strip().lower()
            for item in self._infer_ideation_mutation_families(repaired_draft)
            if str(item).strip()
        }
        if original_mechanism_families:
            if not repaired_mechanism_families:
                return False, "mechanism_family_missing"
            if not repaired_mechanism_families.issubset(original_mechanism_families):
                return False, "new_mechanism_family_introduced"
            if repaired_mechanism_families.isdisjoint(original_mechanism_families):
                return False, "mechanism_family_changed"

        return True, ""

    def _render_ideation_grounding_report(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> str:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "unknown") or "unknown").strip()
        evidence_tier = str(report.get("evidence_tier", "") or "").strip()
        advice = str(report.get("novelty_adjustment_advice", "") or "").strip()
        grounding_queries = (
            report.get("grounding_queries", [])
            if isinstance(report.get("grounding_queries", []), list)
            else []
        )
        similar_papers = (
            report.get("similar_papers", [])
            if isinstance(report.get("similar_papers", []), list)
            else []
        )

        lines = [f"Novelty risk: {novelty_risk}"]
        if evidence_tier:
            lines.append(f"Evidence tier: {evidence_tier}")
        if grounding_queries:
            lines.append(
                "Grounding queries: "
                + " | ".join(
                    str(item).strip()
                    for item in grounding_queries
                    if str(item).strip()
                )
            )
        for idx, paper in enumerate(similar_papers[:3], start=1):
            if not isinstance(paper, dict):
                continue
            title = str(paper.get("title", "") or "").strip()
            if not title:
                continue
            line = f"{idx}. {title}"
            year = paper.get("year")
            if year:
                line += f" ({year})"
            overlap_terms = ", ".join(
                [
                    str(item).strip()
                    for item in paper.get("overlap_terms", [])
                    if str(item).strip()
                ][:4]
            )
            if overlap_terms:
                line += f" | overlap: {overlap_terms}"
            citation_count = int(paper.get("citation_count", 0) or 0)
            if citation_count:
                line += f" | citations: {citation_count}"
            lines.append(line)
        if advice:
            lines.append(f"Advice: {advice}")
        return "\n".join(lines)

    def _classify_ideation_evidence_tier(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> str:
        return classify_hypothesis_evidence_tier(grounding_report)

    def _annotate_ideation_evidence_tier(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        return annotate_hypothesis_evidence_tier(grounding_report)

    def _summarize_ideation_grounding_log_line(
        self,
        grounding_payload: Dict[str, Any] | None,
    ) -> str:
        report = grounding_payload if isinstance(grounding_payload, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "") or "unknown").strip() or "unknown"
        grounding_confidence = (
            str(report.get("grounding_confidence", "") or "unknown").strip() or "unknown"
        )
        similar_papers = (
            report.get("similar_papers", [])
            if isinstance(report.get("similar_papers", []), list)
            else []
        )
        retrieval_hit_count_raw = report.get("retrieval_hit_count", len(similar_papers))
        try:
            retrieval_hit_count = max(0, int(retrieval_hit_count_raw or 0))
        except (TypeError, ValueError):
            retrieval_hit_count = len(similar_papers)
        anchor_pass_count = sum(
            1
            for paper in similar_papers
            if isinstance(paper, dict) and bool(paper.get("anchor_gate_passed"))
        )
        top_overlap_title = ""
        for paper in similar_papers:
            if not isinstance(paper, dict):
                continue
            top_overlap_title = str(paper.get("title", "") or "").strip()
            if top_overlap_title:
                break
        warnings = [
            str(item).strip()
            for item in report.get("entity_normalization_warnings", [])
            if str(item).strip()
        ]
        return (
            f"novelty={novelty_risk} | confidence={grounding_confidence} | "
            f"retrieval_hits={retrieval_hit_count} | "
            f"kept_hits={len(similar_papers)} | "
            f"anchor_passed={anchor_pass_count} | "
            f"top_overlap={top_overlap_title or 'none'} | "
            f"entity_warnings={len(warnings)}"
        )

    def _build_ideation_grounding_debug_snapshot(
        self,
        grounding_payload: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        report = grounding_payload if isinstance(grounding_payload, dict) else {}
        similar_papers = (
            report.get("similar_papers", [])
            if isinstance(report.get("similar_papers", []), list)
            else []
        )
        retrieval_hit_count_raw = report.get("retrieval_hit_count", len(similar_papers))
        try:
            retrieval_hit_count = max(0, int(retrieval_hit_count_raw or 0))
        except (TypeError, ValueError):
            retrieval_hit_count = len(similar_papers)
        warnings = [
            str(item).strip()
            for item in report.get("entity_normalization_warnings", [])
            if str(item).strip()
        ]
        grounding_queries = [
            str(item).strip()
            for item in report.get("grounding_queries", [])
            if str(item).strip()
        ]
        top_overlap_title = ""
        anchor_pass_count = 0
        for paper in similar_papers:
            if not isinstance(paper, dict):
                continue
            if bool(paper.get("anchor_gate_passed")):
                anchor_pass_count += 1
            if not top_overlap_title:
                top_overlap_title = str(paper.get("title", "") or "").strip()
        return {
            "novelty_risk": str(report.get("novelty_risk", "") or "unknown").strip() or "unknown",
            "grounding_confidence": (
                str(report.get("grounding_confidence", "") or "unknown").strip() or "unknown"
            ),
            "retrieval_hit_count": retrieval_hit_count,
            "kept_hit_count": len(similar_papers),
            "anchor_pass_count": anchor_pass_count,
            "top_overlap_title": top_overlap_title or "none",
            "entity_warning_count": len(warnings),
            "entity_normalization_warnings": warnings[:3],
            "grounding_queries": grounding_queries[:3],
        }

    def _build_ideation_candidate_trajectory_state(
        self,
        draft_payload: Dict[str, Any] | None,
        grounding_payload: Dict[str, Any] | None,
        *,
        source_stage: str,
        round_kind: str = "",
        round_index: int = 0,
    ) -> Dict[str, Any]:
        report = grounding_payload if isinstance(grounding_payload, dict) else {}
        summary = self._summarize_ideation_grounding_log_line(report)
        snapshot = self._build_ideation_grounding_debug_snapshot(report)
        return {
            "draft": deepcopy(draft_payload) if isinstance(draft_payload, dict) else {},
            "grounding_report": deepcopy(report),
            "grounding_summary": summary,
            "grounding_snapshot": snapshot,
            "grounding_text": self._render_ideation_grounding_report(report),
            "source_stage": str(source_stage or "").strip() or "unknown_stage",
            "round_kind": str(round_kind or "").strip(),
            "round_index": max(0, int(round_index)),
            "rollback_eligible": (
                self._grounding_report_is_known(report)
                and not self._is_high_overlap_grounding_report(report)
            ),
        }

    def _rollback_ideation_candidate_to_best_state(
        self,
        best_state: Dict[str, Any] | None,
        *,
        reason: str,
    ) -> Dict[str, Any]:
        if not isinstance(best_state, dict):
            return {}
        return {
            "rollback_count_delta": 1,
            "rollback_reason": str(reason or "").strip() or "rollback",
            "rollback_summary": str(best_state.get("grounding_summary", "") or ""),
            "rollback_snapshot": deepcopy(best_state.get("grounding_snapshot", {})),
            "draft": deepcopy(best_state.get("draft", {})),
            "grounding_report": deepcopy(best_state.get("grounding_report", {})),
            "grounding_text": str(best_state.get("grounding_text", "") or ""),
        }

    def _apply_ideation_rollback_metrics(
        self,
        rollback_state: Dict[str, Any] | None,
        *,
        rollback_count: int,
        last_reason: str,
        last_summary: str,
        last_snapshot: Dict[str, Any] | None,
    ) -> tuple[int, str, str, Dict[str, Any]]:
        state = rollback_state if isinstance(rollback_state, dict) else {}
        updated_count = rollback_count + int(state.get("rollback_count_delta", 0) or 0)
        updated_reason = str(state.get("rollback_reason", "") or last_reason or "")
        updated_summary = str(state.get("rollback_summary", "") or last_summary or "")
        rollback_snapshot = state.get("rollback_snapshot", {})
        if isinstance(rollback_snapshot, dict) and rollback_snapshot:
            updated_snapshot = deepcopy(rollback_snapshot)
        else:
            updated_snapshot = deepcopy(last_snapshot if isinstance(last_snapshot, dict) else {})
        return updated_count, updated_reason, updated_summary, updated_snapshot

    def _initialize_ideation_candidate_history(
        self,
        draft_payload: Dict[str, Any] | None,
        grounding_payload: Dict[str, Any] | None,
        *,
        source_stage: str,
    ) -> tuple[list[Dict[str, Any]], Dict[str, Any] | None]:
        initial_state = self._build_ideation_candidate_trajectory_state(
            draft_payload,
            grounding_payload,
            source_stage=source_stage,
        )
        return [initial_state], (initial_state if initial_state.get("rollback_eligible", False) else None)

    def _append_ideation_candidate_history_state(
        self,
        candidate_history: list[Dict[str, Any]] | None,
        best_rollback_state: Dict[str, Any] | None,
        *,
        draft_payload: Dict[str, Any] | None,
        grounding_payload: Dict[str, Any] | None,
        source_stage: str,
        round_kind: str = "",
        round_index: int = 0,
    ) -> tuple[list[Dict[str, Any]], Dict[str, Any] | None, Dict[str, Any], int]:
        history = list(candidate_history or [])
        candidate_state = self._build_ideation_candidate_trajectory_state(
            draft_payload,
            grounding_payload,
            source_stage=source_stage,
            round_kind=round_kind,
            round_index=round_index,
        )
        history.append(candidate_state)
        updated_best_state = (
            candidate_state if candidate_state.get("rollback_eligible", False) else best_rollback_state
        )
        return history, updated_best_state, candidate_state, len(history)

    def _apply_reflection_round_plan_bridge(
        self,
        round_plans: list[Dict[str, Any]] | None,
        *,
        loop_round_idx: int,
        round_kind: str,
        anchor_repair_rounds_used: int,
        anchor_track_repair_plan: Dict[str, Any] | None,
    ) -> tuple[list[Dict[str, Any]], bool]:
        plans = list(round_plans or [])
        repair_plan = (
            anchor_track_repair_plan
            if isinstance(anchor_track_repair_plan, dict)
            else {}
        )
        should_attempt_anchor_repair = (
            str(round_kind or "").strip() != "anchor_repair"
            and max(0, int(anchor_repair_rounds_used)) < 1
            and bool(repair_plan.get("repair_allowed", False))
        )
        if not should_attempt_anchor_repair:
            return plans, False

        plans.insert(
            max(0, int(loop_round_idx)),
            {
                "kind": "anchor_repair",
                "guidance": repair_plan.get("guidance", ""),
                "repair_actions": list(repair_plan.get("repair_actions", [])),
                "reason": repair_plan.get("reason", ""),
                "contract_snapshot": deepcopy(
                    repair_plan.get("contract_snapshot", {})
                ),
            },
        )
        return plans, True

    def _run_ideation_reflection_round_preamble(
        self,
        round_plan: Dict[str, Any] | None,
        *,
        grounding_text: str,
        rescue_plan: Dict[str, Any] | None,
        loop_round_idx: int,
        total_rounds: int,
        rescue_rounds_used: int,
        anchor_repair_rounds_used: int,
        track_rescue_count: int,
        anchor_track_repair_count: int,
    ) -> Dict[str, Any]:
        plan = round_plan if isinstance(round_plan, dict) else {}
        normalized_round_kind = (
            str(plan.get("kind", "standard") or "standard").strip() or "standard"
        )
        round_label = "Reflection"
        if normalized_round_kind == "rescue":
            round_label = "Rescue"
        elif normalized_round_kind == "claim_narrowing":
            round_label = "Claim narrowing"
        elif normalized_round_kind == "anchor_repair":
            round_label = "Anchor repair"
        print(
            colored(
                "[Ideation] "
                f"{round_label} round "
                f"{max(0, int(loop_round_idx))}/{max(0, int(total_rounds))} starting.",
                "cyan",
            )
        )

        round_grounding_text = str(grounding_text or "")
        updated_rescue_rounds_used = max(0, int(rescue_rounds_used or 0))
        updated_anchor_repair_rounds_used = max(
            0, int(anchor_repair_rounds_used or 0)
        )
        updated_track_rescue_count = max(0, int(track_rescue_count or 0))
        updated_anchor_track_repair_count = max(
            0, int(anchor_track_repair_count or 0)
        )

        if normalized_round_kind == "rescue":
            updated_rescue_rounds_used += 1
            updated_track_rescue_count += 1
            rescue_guidance = str(
                (
                    rescue_plan
                    if isinstance(rescue_plan, dict)
                    else {}
                ).get("guidance", "")
                or ""
            ).strip()
            if rescue_guidance:
                round_grounding_text = (
                    round_grounding_text
                    + "\n\nTRACK-AWARE RESCUE DIRECTIVE:\n"
                    + rescue_guidance
                )
        elif normalized_round_kind == "claim_narrowing":
            narrowing_guidance = str(plan.get("guidance", "") or "").strip()
            if narrowing_guidance:
                round_grounding_text = (
                    round_grounding_text
                    + "\n\nCLAIM-NARROWING DIRECTIVE:\n"
                    + narrowing_guidance
                )
        elif normalized_round_kind == "anchor_repair":
            updated_anchor_repair_rounds_used += 1
            updated_anchor_track_repair_count += 1
            repair_guidance = str(plan.get("guidance", "") or "").strip()
            if repair_guidance:
                round_grounding_text = (
                    round_grounding_text
                    + "\n\nANCHOR-TRACK REPAIR DIRECTIVE:\n"
                    + repair_guidance
                )

        return {
            "round_kind": normalized_round_kind,
            "round_label": round_label,
            "round_grounding_text": round_grounding_text,
            "rescue_rounds_used": updated_rescue_rounds_used,
            "anchor_repair_rounds_used": updated_anchor_repair_rounds_used,
            "track_rescue_count": updated_track_rescue_count,
            "anchor_track_repair_count": updated_anchor_track_repair_count,
        }

    def _run_ideation_reflection_round_execution_bridge(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        round_grounding_text: str,
        archive_context: str,
        benchmark_contract: str,
        loop_round_idx: int,
        reflection_rounds_used: int,
    ) -> Dict[str, Any]:
        draft_before_reflection = (
            deepcopy(draft) if isinstance(draft, dict) else {}
        )
        reflection_start = time.time()
        reflected_draft = self.generator.reflect_structured_draft(
            draft,
            domain=self.current_domain,
            novelty_grounding=round_grounding_text,
            archive_context=archive_context,
            benchmark_contract=benchmark_contract,
            round_idx=loop_round_idx,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_reflection",
            time.time() - reflection_start,
        )
        return {
            "draft_before_reflection": draft_before_reflection,
            "draft": reflected_draft,
            "reflection_rounds_used": max(0, int(reflection_rounds_used or 0)) + 1,
        }

    def _run_ideation_reflection_result_validation_gate(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        side_effect_state: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        grounding_text: str,
        best_rollback_state: Dict[str, Any] | None,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
        round_kind: str,
        round_plan: Dict[str, Any] | None,
        rescue_plan: Dict[str, Any] | None,
        slot_index: int,
        high_overlap_rounds: int = 0,
        last_orthogonal_sector_alignment: Dict[str, Any] | None = None,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        updated_alignment = (
            deepcopy(last_orthogonal_sector_alignment)
            if isinstance(last_orthogonal_sector_alignment, dict)
            else {}
        )
        current_report = (
            grounding_report if isinstance(grounding_report, dict) else {}
        )
        current_text = str(grounding_text or "")

        def _result(
            *,
            proceed_to_grounding: bool,
            reflection_aborted: bool,
            draft_payload: Dict[str, Any] | None,
            grounding_payload: Dict[str, Any] | None = None,
            grounding_text_payload: str | None = None,
            overlap_rounds: int | None = None,
            rollback_count: int | None = None,
            rollback_reason: str | None = None,
            rollback_summary: str | None = None,
            rollback_snapshot: Dict[str, Any] | None = None,
            orthogonal_alignment: Dict[str, Any] | None = None,
        ) -> Dict[str, Any]:
            return {
                "proceed_to_grounding": bool(proceed_to_grounding),
                "reflection_aborted": bool(reflection_aborted),
                "draft": draft_payload if isinstance(draft_payload, dict) else {},
                "grounding_report": (
                    grounding_payload if isinstance(grounding_payload, dict) else {}
                ),
                "grounding_text": str(
                    grounding_text_payload if grounding_text_payload is not None else current_text
                ),
                "high_overlap_rounds": (
                    max(0, int(overlap_rounds))
                    if overlap_rounds is not None
                    else max(0, int(high_overlap_rounds or 0))
                ),
                "best_state_rollback_count": (
                    max(0, int(rollback_count))
                    if rollback_count is not None
                    else max(0, int(best_state_rollback_count or 0))
                ),
                "last_best_state_rollback_reason": str(
                    rollback_reason
                    if rollback_reason is not None
                    else last_best_state_rollback_reason or ""
                ),
                "last_best_state_rollback_summary": str(
                    rollback_summary
                    if rollback_summary is not None
                    else last_best_state_rollback_summary or ""
                ),
                "last_best_state_rollback_snapshot": deepcopy(
                    rollback_snapshot
                    if isinstance(rollback_snapshot, dict)
                    else (
                        last_best_state_rollback_snapshot
                        if isinstance(last_best_state_rollback_snapshot, dict)
                        else {}
                    )
                ),
                "last_orthogonal_sector_alignment": deepcopy(
                    orthogonal_alignment
                    if isinstance(orthogonal_alignment, dict)
                    else updated_alignment
                ),
            }

        if not isinstance(draft, dict) or not draft:
            (
                rollback_applied,
                updated_count,
                updated_reason,
                updated_summary,
                updated_snapshot,
                restored_draft,
                restored_grounding_report,
                restored_grounding_text,
                restored_high_overlap_rounds,
            ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                best_rollback_state,
                rollback_reason="reflection_invalid_revision",
                rollback_log_message=(
                    "[Ideation] Rolled back to best grounded state after reflection produced an empty or unparsable revision."
                ),
                rollback_count=best_state_rollback_count,
                last_reason=last_best_state_rollback_reason,
                last_summary=last_best_state_rollback_summary,
                last_snapshot=last_best_state_rollback_snapshot,
                current_draft=draft,
                current_grounding_report=current_report,
                current_grounding_text=current_text,
                high_overlap_rounds=0,
            )
            if rollback_applied:
                return _result(
                    proceed_to_grounding=False,
                    reflection_aborted=False,
                    draft_payload=restored_draft,
                    grounding_payload=restored_grounding_report,
                    grounding_text_payload=restored_grounding_text,
                    overlap_rounds=restored_high_overlap_rounds,
                    rollback_count=updated_count,
                    rollback_reason=updated_reason,
                    rollback_summary=updated_summary,
                    rollback_snapshot=updated_snapshot,
                )
            reflection_aborted = self._abort_ideation_reflection_candidate(
                draft,
                log_message=(
                    "[Ideation] Candidate aborted during reflection: empty or unparsable revision."
                ),
            )
            return _result(
                proceed_to_grounding=False,
                reflection_aborted=reflection_aborted,
                draft_payload=draft,
            )

        if not self._structured_draft_has_critical_mvp_fields(draft):
            (
                rollback_applied,
                updated_count,
                updated_reason,
                updated_summary,
                updated_snapshot,
                restored_draft,
                restored_grounding_report,
                restored_grounding_text,
                restored_high_overlap_rounds,
            ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                best_rollback_state,
                rollback_reason="reflection_missing_critical_mvp_fields",
                rollback_log_message=(
                    "[Ideation] Rolled back to best grounded state after reflection lost critical MVP fields."
                ),
                rollback_count=best_state_rollback_count,
                last_reason=last_best_state_rollback_reason,
                last_summary=last_best_state_rollback_summary,
                last_snapshot=last_best_state_rollback_snapshot,
                current_draft=draft,
                current_grounding_report=current_report,
                current_grounding_text=current_text,
                high_overlap_rounds=0,
            )
            if rollback_applied:
                return _result(
                    proceed_to_grounding=False,
                    reflection_aborted=False,
                    draft_payload=restored_draft,
                    grounding_payload=restored_grounding_report,
                    grounding_text_payload=restored_grounding_text,
                    overlap_rounds=restored_high_overlap_rounds,
                    rollback_count=updated_count,
                    rollback_reason=updated_reason,
                    rollback_summary=updated_summary,
                    rollback_snapshot=updated_snapshot,
                )
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                missing_mvp_discard_delta=1,
            )
            reflection_aborted = self._abort_ideation_reflection_candidate(
                draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="reflection_validation",
                rejection_reason="missing_critical_mvp_fields",
                log_message=(
                    "[Ideation] Candidate aborted during reflection: revised draft lost critical MVP fields."
                ),
            )
            return _result(
                proceed_to_grounding=False,
                reflection_aborted=reflection_aborted,
                draft_payload=draft,
            )

        within_contract, contract_violation_reason = (
            self._structured_draft_matches_benchmark_contract(
                draft,
                benchmark_contract_snapshot,
                stable_frame,
            )
        )
        if not within_contract:
            (
                rollback_applied,
                updated_count,
                updated_reason,
                updated_summary,
                updated_snapshot,
                restored_draft,
                restored_grounding_report,
                restored_grounding_text,
                restored_high_overlap_rounds,
            ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                best_rollback_state,
                rollback_reason=(
                    "reflection_benchmark_contract_violation_"
                    f"{contract_violation_reason or 'unknown_reason'}"
                ),
                rollback_log_message=(
                    "[Ideation] Rolled back to best grounded state after reflection drifted off the benchmark contract "
                    f"({contract_violation_reason or 'unknown_reason'})."
                ),
                rollback_count=best_state_rollback_count,
                last_reason=last_best_state_rollback_reason,
                last_summary=last_best_state_rollback_summary,
                last_snapshot=last_best_state_rollback_snapshot,
                current_draft=draft,
                current_grounding_report=current_report,
                current_grounding_text=current_text,
                high_overlap_rounds=0,
            )
            if rollback_applied:
                return _result(
                    proceed_to_grounding=False,
                    reflection_aborted=False,
                    draft_payload=restored_draft,
                    grounding_payload=restored_grounding_report,
                    grounding_text_payload=restored_grounding_text,
                    overlap_rounds=restored_high_overlap_rounds,
                    rollback_count=updated_count,
                    rollback_reason=updated_reason,
                    rollback_summary=updated_summary,
                    rollback_snapshot=updated_snapshot,
                )
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                benchmark_contract_rejection_delta=1,
                benchmark_contract_violation_reason=contract_violation_reason,
            )
            reflection_aborted = self._abort_ideation_reflection_candidate(
                draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="reflection_contract_validation",
                rejection_reason=(
                    "benchmark_contract_violation_"
                    f"{contract_violation_reason or 'unknown_reason'}"
                ),
                log_message=(
                    "[Ideation] Candidate aborted during reflection: "
                    f"revised draft violated the benchmark contract ({contract_violation_reason or 'unknown_reason'})."
                ),
            )
            return _result(
                proceed_to_grounding=False,
                reflection_aborted=reflection_aborted,
                draft_payload=draft,
            )

        alignment_snapshot = self._evaluate_orthogonal_target_sector_alignment(
            draft,
            track_profile,
        )
        if alignment_snapshot:
            updated_alignment = deepcopy(alignment_snapshot)
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_last_orthogonal_sector_alignment",
                alignment_snapshot,
            )
        if (
            alignment_snapshot.get("enforcement_active", False)
            and not alignment_snapshot.get("aligned", True)
        ):
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                orthogonal_sector_rejection_delta=1,
            )
            reflection_aborted = self._abort_ideation_reflection_candidate(
                draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason=(
                    "target_sector_mismatch_after_"
                    f"{round_kind or 'reflection'}_"
                    f"{str(alignment_snapshot.get('violation_reason', '') or 'unknown_reason').strip()}"
                ),
                log_message=(
                    "[Ideation] Orthogonal candidate rejected before grounding: revised draft drifted outside the required target sector."
                ),
            )
            return _result(
                proceed_to_grounding=False,
                reflection_aborted=reflection_aborted,
                draft_payload=draft,
                orthogonal_alignment=updated_alignment,
            )

        if round_kind == "rescue" and bool(
            (
                rescue_plan if isinstance(rescue_plan, dict) else {}
            ).get("anchor_first_pass_rescue", False)
        ):
            within_bounds, violation_reason = (
                self._anchor_track_repair_output_within_bounds(
                    draft,
                    (
                        rescue_plan if isinstance(rescue_plan, dict) else {}
                    ).get("contract_snapshot", {}),
                )
            )
            if not within_bounds:
                (
                    rollback_applied,
                    updated_count,
                    updated_reason,
                    updated_summary,
                    updated_snapshot,
                    restored_draft,
                    restored_grounding_report,
                    restored_grounding_text,
                    restored_high_overlap_rounds,
                ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                    best_rollback_state,
                    rollback_reason=(
                        "anchor_first_pass_rescue_contract_violation_"
                        f"{violation_reason}"
                    ),
                    rollback_log_message=(
                        "[Ideation] Rolled back to best grounded state after anchor first-pass rescue violated the bounded family contract "
                        f"({violation_reason})."
                    ),
                    rollback_count=best_state_rollback_count,
                    last_reason=last_best_state_rollback_reason,
                    last_summary=last_best_state_rollback_summary,
                    last_snapshot=last_best_state_rollback_snapshot,
                    current_draft=draft,
                    current_grounding_report=current_report,
                    current_grounding_text=current_text,
                    high_overlap_rounds=0,
                )
                if rollback_applied:
                    return _result(
                        proceed_to_grounding=False,
                        reflection_aborted=False,
                        draft_payload=restored_draft,
                        grounding_payload=restored_grounding_report,
                        grounding_text_payload=restored_grounding_text,
                        overlap_rounds=restored_high_overlap_rounds,
                        rollback_count=updated_count,
                        rollback_reason=updated_reason,
                        rollback_summary=updated_summary,
                        rollback_snapshot=updated_snapshot,
                        orthogonal_alignment=updated_alignment,
                    )
                self._apply_ideation_loop_side_effect_bookkeeping(
                    side_effect_state,
                    slot_index=slot_index,
                    guarded_primary_pass_allowed=self._is_filtered_unknown_raw_hit_grounding_report(
                        current_report,
                        require_no_warnings=True,
                    ),
                    candidate_discard_delta=1,
                )
                reflection_aborted = self._abort_ideation_reflection_candidate(
                    draft,
                    rejected_draft_records=rejected_draft_records,
                    rejection_stage="anchor_first_pass_rescue",
                    rejection_reason=(
                        "anchor_first_pass_rescue_contract_violation_"
                        f"{violation_reason}"
                    ),
                    log_message=(
                        "[Ideation] Candidate rejected during anchor first-pass rescue: "
                        f"repair output violated the bounded family contract ({violation_reason})."
                    ),
                )
                return _result(
                    proceed_to_grounding=False,
                    reflection_aborted=reflection_aborted,
                    draft_payload=draft,
                    orthogonal_alignment=updated_alignment,
                )

        if round_kind == "anchor_repair":
            within_bounds, violation_reason = (
                self._anchor_track_repair_output_within_bounds(
                    draft,
                    (
                        round_plan if isinstance(round_plan, dict) else {}
                    ).get("contract_snapshot", {}),
                )
            )
            if not within_bounds:
                (
                    rollback_applied,
                    updated_count,
                    updated_reason,
                    updated_summary,
                    updated_snapshot,
                    restored_draft,
                    restored_grounding_report,
                    restored_grounding_text,
                    restored_high_overlap_rounds,
                ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                    best_rollback_state,
                    rollback_reason=(
                        f"anchor_repair_contract_violation_{violation_reason}"
                    ),
                    rollback_log_message=(
                        "[Ideation] Rolled back to best grounded state after anchor-track repair violated the bounded narrowing contract "
                        f"({violation_reason})."
                    ),
                    rollback_count=best_state_rollback_count,
                    last_reason=last_best_state_rollback_reason,
                    last_summary=last_best_state_rollback_summary,
                    last_snapshot=last_best_state_rollback_snapshot,
                    current_draft=draft,
                    current_grounding_report=current_report,
                    current_grounding_text=current_text,
                    high_overlap_rounds=0,
                )
                if rollback_applied:
                    return _result(
                        proceed_to_grounding=False,
                        reflection_aborted=False,
                        draft_payload=restored_draft,
                        grounding_payload=restored_grounding_report,
                        grounding_text_payload=restored_grounding_text,
                        overlap_rounds=restored_high_overlap_rounds,
                        rollback_count=updated_count,
                        rollback_reason=updated_reason,
                        rollback_summary=updated_summary,
                        rollback_snapshot=updated_snapshot,
                        orthogonal_alignment=updated_alignment,
                    )
                self._apply_ideation_loop_side_effect_bookkeeping(
                    side_effect_state,
                    candidate_discard_delta=1,
                )
                reflection_aborted = self._abort_ideation_reflection_candidate(
                    draft,
                    rejected_draft_records=rejected_draft_records,
                    rejection_stage="anchor_track_repair",
                    rejection_reason=(
                        f"anchor_repair_contract_violation_{violation_reason}"
                    ),
                    log_message=(
                        "[Ideation] Candidate rejected during anchor-track repair: "
                        f"repair output violated the bounded narrowing contract ({violation_reason})."
                    ),
                )
                return _result(
                    proceed_to_grounding=False,
                    reflection_aborted=reflection_aborted,
                    draft_payload=draft,
                    orthogonal_alignment=updated_alignment,
                )

        return _result(
            proceed_to_grounding=True,
            reflection_aborted=False,
            draft_payload=draft,
            grounding_payload=current_report,
            grounding_text_payload=current_text,
            orthogonal_alignment=updated_alignment,
        )

    def _restore_ideation_working_state_from_rollback(
        self,
        rollback_state: Dict[str, Any] | None,
        *,
        high_overlap_rounds: int = 0,
    ) -> tuple[Dict[str, Any], Dict[str, Any], str, int]:
        state = rollback_state if isinstance(rollback_state, dict) else {}
        draft = deepcopy(state.get("draft", {})) if isinstance(state.get("draft", {}), dict) else {}
        grounding_report = (
            deepcopy(state.get("grounding_report", {}))
            if isinstance(state.get("grounding_report", {}), dict)
            else {}
        )
        grounding_text = str(state.get("grounding_text", "") or "")
        try:
            normalized_overlap_rounds = max(0, int(high_overlap_rounds))
        except (TypeError, ValueError):
            normalized_overlap_rounds = 0
        return draft, grounding_report, grounding_text, normalized_overlap_rounds

    def _apply_ideation_reflection_rollback_outcome_handoff(
        self,
        best_rollback_state: Dict[str, Any] | None,
        *,
        rollback_reason: str,
        rollback_log_message: str,
        rollback_count: int,
        last_reason: str,
        last_summary: str,
        last_snapshot: Dict[str, Any] | None,
        current_draft: Dict[str, Any] | None,
        current_grounding_report: Dict[str, Any] | None,
        current_grounding_text: str,
        high_overlap_rounds: int = 0,
    ) -> tuple[bool, int, str, str, Dict[str, Any], Dict[str, Any], Dict[str, Any], str, int]:
        rollback_state = (
            self._rollback_ideation_candidate_to_best_state(
                best_rollback_state,
                reason=rollback_reason,
            )
            if isinstance(best_rollback_state, dict)
            else {}
        )
        if not rollback_state:
            try:
                normalized_overlap_rounds = max(0, int(high_overlap_rounds))
            except (TypeError, ValueError):
                normalized_overlap_rounds = 0
            return (
                False,
                rollback_count,
                last_reason,
                last_summary,
                deepcopy(last_snapshot if isinstance(last_snapshot, dict) else {}),
                deepcopy(current_draft if isinstance(current_draft, dict) else {}),
                deepcopy(
                    current_grounding_report
                    if isinstance(current_grounding_report, dict)
                    else {}
                ),
                str(current_grounding_text or ""),
                normalized_overlap_rounds,
            )

        (
            updated_count,
            updated_reason,
            updated_summary,
            updated_snapshot,
        ) = self._apply_ideation_rollback_metrics(
            rollback_state,
            rollback_count=rollback_count,
            last_reason=last_reason,
            last_summary=last_summary,
            last_snapshot=last_snapshot,
        )
        (
            restored_draft,
            restored_grounding_report,
            restored_grounding_text,
            restored_high_overlap_rounds,
        ) = self._restore_ideation_working_state_from_rollback(
            rollback_state,
            high_overlap_rounds=high_overlap_rounds,
        )
        print(colored(rollback_log_message, "cyan"))
        return (
            True,
            updated_count,
            updated_reason,
            updated_summary,
            updated_snapshot,
            restored_draft,
            restored_grounding_report,
            restored_grounding_text,
            restored_high_overlap_rounds,
        )

    def _abort_ideation_reflection_candidate(
        self,
        draft: Dict[str, Any] | None,
        *,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
        rejection_stage: str = "",
        rejection_reason: str = "",
        log_message: str,
    ) -> bool:
        normalized_stage = str(rejection_stage or "").strip()
        normalized_reason = str(rejection_reason or "").strip()
        if normalized_stage and normalized_reason:
            rejected_record = self._build_ideation_rejected_draft_record(
                draft,
                rejection_stage=normalized_stage,
                rejection_reason=normalized_reason,
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
        print(colored(log_message, "yellow"))
        return True

    def _finalize_ideation_candidate(
        self,
        draft: Dict[str, Any] | None,
        *,
        benchmark_contract: str,
    ) -> tuple[str, Dict[str, Any]]:
        finalized_hypothesis = self.generator.finalize_structured_draft(
            draft,
            domain=self.current_domain,
            benchmark_contract=benchmark_contract,
        )
        finalized_text = str(finalized_hypothesis or "").strip()
        finalize_metadata = getattr(self.generator, "last_ideation_metadata", {})
        return finalized_text, finalize_metadata if isinstance(finalize_metadata, dict) else {}

    def _evaluate_and_record_ideation_preaccept_quality(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        quality_report: Any,
        *,
        log_prefix: str,
    ) -> tuple[Dict[str, Any], str]:
        preaccept_evaluation = self._evaluate_ideation_preaccept_quality_gate(
            quality_report
        )
        preaccept_quality_summary = self._summarize_ideation_quality_report(
            quality_report
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_preaccept_quality_summary",
            preaccept_quality_summary,
        )
        print(
            colored(
                f"{log_prefix}{preaccept_quality_summary} | "
                f"passed={'yes' if preaccept_evaluation.get('passed', False) else 'no'}",
                "magenta",
            )
        )
        return preaccept_evaluation, preaccept_quality_summary

    def _run_ideation_preaccept_repair_finalize(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        draft: Dict[str, Any] | None,
        *,
        benchmark_contract: str,
    ) -> tuple[str, Dict[str, Any]]:
        finalize_start = time.time()
        finalized_text, finalize_metadata = self._finalize_ideation_candidate(
            draft,
            benchmark_contract=benchmark_contract,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_finalize",
            time.time() - finalize_start,
        )
        return finalized_text, finalize_metadata

    def _run_ideation_finalize_stage_handoff(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        grounding_text: str,
        best_rollback_state: Dict[str, Any] | None,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        side_effect_state: Dict[str, Any],
        benchmark_contract: str,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        finalized_text = ""
        finalize_metadata: Dict[str, Any] = {}
        finalize_start = time.time()
        finalized_text, finalize_metadata = self._finalize_ideation_candidate(
            draft,
            benchmark_contract=benchmark_contract,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_finalize",
            time.time() - finalize_start,
        )
        if not finalized_text:
            print(
                colored(
                    "[Ideation] Finalization produced empty markdown; candidate left unresolved.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": draft if isinstance(draft, dict) else {},
                "grounding_report": (
                    grounding_report if isinstance(grounding_report, dict) else {}
                ),
                "grounding_text": str(grounding_text or ""),
                "finalized_text": "",
                "finalize_metadata": {},
                "best_state_rollback_count": int(best_state_rollback_count or 0),
                "last_best_state_rollback_reason": str(
                    last_best_state_rollback_reason or ""
                ),
                "last_best_state_rollback_summary": str(
                    last_best_state_rollback_summary or ""
                ),
                "last_best_state_rollback_snapshot": deepcopy(
                    last_best_state_rollback_snapshot
                    if isinstance(last_best_state_rollback_snapshot, dict)
                    else {}
                ),
            }

        if self._should_discard_after_finalize_drift(finalize_metadata):
            if isinstance(best_rollback_state, dict):
                rollback_state = self._rollback_ideation_candidate_to_best_state(
                    best_rollback_state,
                    reason="finalize_semantic_drift",
                )
                (
                    best_state_rollback_count,
                    last_best_state_rollback_reason,
                    last_best_state_rollback_summary,
                    last_best_state_rollback_snapshot,
                ) = self._apply_ideation_rollback_metrics(
                    rollback_state,
                    rollback_count=best_state_rollback_count,
                    last_reason=last_best_state_rollback_reason,
                    last_summary=last_best_state_rollback_summary,
                    last_snapshot=last_best_state_rollback_snapshot,
                )
                (
                    draft,
                    grounding_report,
                    grounding_text,
                    _,
                ) = self._restore_ideation_working_state_from_rollback(
                    rollback_state,
                )
                print(
                    colored(
                        "[Ideation] Rolled back to best grounded state after finalize drift; retrying finalization once.",
                        "cyan",
                    )
                )
                finalize_start = time.time()
                finalized_text, finalize_metadata = self._finalize_ideation_candidate(
                    draft,
                    benchmark_contract=benchmark_contract,
                )
                self._accumulate_stage_duration(
                    hypothesis_stage_metrics,
                    "ideation_finalize",
                    time.time() - finalize_start,
                )
                if finalized_text and not self._should_discard_after_finalize_drift(
                    finalize_metadata
                ):
                    finalize_metadata = dict(finalize_metadata)
                else:
                    if not finalized_text:
                        print(
                            colored(
                                "[Ideation] Finalization after rollback produced empty markdown; candidate left unresolved.",
                                "yellow",
                            )
                        )
                        return {
                            "continue_outer_loop": True,
                            "draft": draft if isinstance(draft, dict) else {},
                            "grounding_report": (
                                grounding_report
                                if isinstance(grounding_report, dict)
                                else {}
                            ),
                            "grounding_text": str(grounding_text or ""),
                            "finalized_text": "",
                            "finalize_metadata": {},
                            "best_state_rollback_count": int(
                                best_state_rollback_count or 0
                            ),
                            "last_best_state_rollback_reason": str(
                                last_best_state_rollback_reason or ""
                            ),
                            "last_best_state_rollback_summary": str(
                                last_best_state_rollback_summary or ""
                            ),
                            "last_best_state_rollback_snapshot": deepcopy(
                                last_best_state_rollback_snapshot
                                if isinstance(last_best_state_rollback_snapshot, dict)
                                else {}
                            ),
                        }
                    self._apply_ideation_loop_side_effect_bookkeeping(
                        side_effect_state,
                        candidate_discard_delta=1,
                        finalize_drift_discard_delta=1,
                    )
                    rejected_record = self._build_ideation_rejected_draft_record(
                        draft,
                        rejection_stage="finalize",
                        rejection_reason="finalize_semantic_drift_after_rollback",
                    )
                    if rejected_record and isinstance(rejected_draft_records, list):
                        rejected_draft_records.append(rejected_record)
                    print(
                        colored(
                            "[Ideation] Candidate discarded after finalize: rollback retry still showed semantic drift.",
                            "yellow",
                        )
                    )
                    return {
                        "continue_outer_loop": True,
                        "draft": draft if isinstance(draft, dict) else {},
                        "grounding_report": (
                            grounding_report
                            if isinstance(grounding_report, dict)
                            else {}
                        ),
                        "grounding_text": str(grounding_text or ""),
                        "finalized_text": str(finalized_text or ""),
                        "finalize_metadata": (
                            finalize_metadata
                            if isinstance(finalize_metadata, dict)
                            else {}
                        ),
                        "best_state_rollback_count": int(
                            best_state_rollback_count or 0
                        ),
                        "last_best_state_rollback_reason": str(
                            last_best_state_rollback_reason or ""
                        ),
                        "last_best_state_rollback_summary": str(
                            last_best_state_rollback_summary or ""
                        ),
                        "last_best_state_rollback_snapshot": deepcopy(
                            last_best_state_rollback_snapshot
                            if isinstance(last_best_state_rollback_snapshot, dict)
                            else {}
                        ),
                    }
            else:
                self._apply_ideation_loop_side_effect_bookkeeping(
                    side_effect_state,
                    candidate_discard_delta=1,
                    finalize_drift_discard_delta=1,
                )
                rejected_record = self._build_ideation_rejected_draft_record(
                    draft,
                    rejection_stage="finalize",
                    rejection_reason="finalize_semantic_drift",
                )
                if rejected_record and isinstance(rejected_draft_records, list):
                    rejected_draft_records.append(rejected_record)
                print(
                    colored(
                        "[Ideation] Candidate discarded after finalize: markdown fallback still showed semantic drift.",
                        "yellow",
                    )
                )
                return {
                    "continue_outer_loop": True,
                    "draft": draft if isinstance(draft, dict) else {},
                    "grounding_report": (
                        grounding_report if isinstance(grounding_report, dict) else {}
                    ),
                    "grounding_text": str(grounding_text or ""),
                    "finalized_text": str(finalized_text or ""),
                    "finalize_metadata": (
                        finalize_metadata if isinstance(finalize_metadata, dict) else {}
                    ),
                    "best_state_rollback_count": int(best_state_rollback_count or 0),
                    "last_best_state_rollback_reason": str(
                        last_best_state_rollback_reason or ""
                    ),
                    "last_best_state_rollback_summary": str(
                        last_best_state_rollback_summary or ""
                    ),
                    "last_best_state_rollback_snapshot": deepcopy(
                        last_best_state_rollback_snapshot
                        if isinstance(last_best_state_rollback_snapshot, dict)
                        else {}
                    ),
                }

        if self._should_discard_after_finalize_drift(finalize_metadata):
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                finalize_drift_discard_delta=1,
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                draft,
                rejection_stage="finalize",
                rejection_reason="finalize_semantic_drift",
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Candidate discarded after finalize: markdown fallback still showed semantic drift.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": draft if isinstance(draft, dict) else {},
                "grounding_report": (
                    grounding_report if isinstance(grounding_report, dict) else {}
                ),
                "grounding_text": str(grounding_text or ""),
                "finalized_text": str(finalized_text or ""),
                "finalize_metadata": (
                    finalize_metadata if isinstance(finalize_metadata, dict) else {}
                ),
                "best_state_rollback_count": int(best_state_rollback_count or 0),
                "last_best_state_rollback_reason": str(
                    last_best_state_rollback_reason or ""
                ),
                "last_best_state_rollback_summary": str(
                    last_best_state_rollback_summary or ""
                ),
                "last_best_state_rollback_snapshot": deepcopy(
                    last_best_state_rollback_snapshot
                    if isinstance(last_best_state_rollback_snapshot, dict)
                    else {}
                ),
            }

        return {
            "continue_outer_loop": False,
            "draft": draft if isinstance(draft, dict) else {},
            "grounding_report": (
                grounding_report if isinstance(grounding_report, dict) else {}
            ),
            "grounding_text": str(grounding_text or ""),
            "finalized_text": str(finalized_text or ""),
            "finalize_metadata": (
                finalize_metadata if isinstance(finalize_metadata, dict) else {}
            ),
            "best_state_rollback_count": int(best_state_rollback_count or 0),
            "last_best_state_rollback_reason": str(
                last_best_state_rollback_reason or ""
            ),
            "last_best_state_rollback_summary": str(
                last_best_state_rollback_summary or ""
            ),
            "last_best_state_rollback_snapshot": deepcopy(
                last_best_state_rollback_snapshot
                if isinstance(last_best_state_rollback_snapshot, dict)
                else {}
            ),
        }

    def _reject_ideation_preaccept_repair_candidate(
        self,
        draft: Dict[str, Any] | None,
        *,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
        rejection_stage: str,
        rejection_reason: str,
        log_message: str,
    ) -> Dict[str, Any]:
        rejected_record = self._build_ideation_rejected_draft_record(
            draft,
            rejection_stage=rejection_stage,
            rejection_reason=rejection_reason,
        )
        if rejected_record and isinstance(rejected_draft_records, list):
            rejected_draft_records.append(rejected_record)
        if rejected_record:
            print(colored(log_message, "yellow"))
        return {}

    def _validate_and_record_ideation_preaccept_quality(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        finalized_text: str,
        *,
        validation_count: int,
        log_prefix: str,
    ) -> tuple[Any, Dict[str, Any], str, int]:
        quality_validation_start = time.time()
        quality_report = self.hypothesis_validator.validate(
            finalized_text,
            self.current_domain,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_preaccept_validation",
            time.time() - quality_validation_start,
        )
        validation_count += 1
        evaluation, quality_summary = (
            self._evaluate_and_record_ideation_preaccept_quality(
                hypothesis_stage_metrics,
                quality_report,
                log_prefix=log_prefix,
            )
        )
        return quality_report, evaluation, quality_summary, validation_count

    def _rollback_ideation_preaccept_repair_candidate(
        self,
        best_rollback_state: Dict[str, Any] | None,
        *,
        rollback_reason: str,
        rollback_log_message: str,
        rollback_count: int,
        last_reason: str,
        last_summary: str,
        last_snapshot: Dict[str, Any] | None,
        benchmark_contract: str,
    ) -> tuple[bool, int, str, str, Dict[str, Any], Dict[str, Any], Dict[str, Any], str, str, Dict[str, Any]]:
        rollback_state = (
            self._rollback_ideation_candidate_to_best_state(
                best_rollback_state,
                reason=rollback_reason,
            )
            if isinstance(best_rollback_state, dict)
            else {}
        )
        if not rollback_state:
            return (
                False,
                rollback_count,
                last_reason,
                last_summary,
                deepcopy(last_snapshot if isinstance(last_snapshot, dict) else {}),
                {},
                {},
                "",
                "",
                {},
            )

        (
            updated_count,
            updated_reason,
            updated_summary,
            updated_snapshot,
        ) = self._apply_ideation_rollback_metrics(
            rollback_state,
            rollback_count=rollback_count,
            last_reason=last_reason,
            last_summary=last_summary,
            last_snapshot=last_snapshot,
        )
        (
            restored_draft,
            restored_grounding_report,
            restored_grounding_text,
            _,
        ) = self._restore_ideation_working_state_from_rollback(
            rollback_state,
        )
        finalized_text, finalize_metadata = self._finalize_ideation_candidate(
            restored_draft,
            benchmark_contract=benchmark_contract,
        )
        print(colored(rollback_log_message, "cyan"))
        return (
            True,
            updated_count,
            updated_reason,
            updated_summary,
            updated_snapshot,
            restored_draft,
            restored_grounding_report,
            restored_grounding_text,
            finalized_text,
            finalize_metadata,
        )

    def _attempt_ideation_preaccept_quality_repair(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        repair_state: Dict[str, Any],
        *,
        track_profile: Dict[str, Any] | None,
        archive_context: str,
        benchmark_contract: str,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        slot_index: int,
        scientific_lens: str,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
        require_grounding: bool,
        repair_round_idx: int,
    ) -> str:
        current_draft = (
            repair_state.get("draft", {})
            if isinstance(repair_state.get("draft", {}), dict)
            else {}
        )
        quality_guidance = self._build_ideation_preaccept_quality_gate_guidance(
            repair_state.get("preaccept_quality_report"),
            repair_state.get("preaccept_evaluation", {}),
            track_profile=track_profile,
        )
        print(
            colored(
                "[Ideation] Pre-accept quality repair scheduled | "
                f"failed_dimensions={', '.join(repair_state.get('preaccept_evaluation', {}).get('failed_dimensions', [])) or 'none'}",
                "cyan",
            )
        )
        quality_repair_start = time.time()
        repaired_draft = self.generator.reflect_structured_draft(
            current_draft,
            domain=self.current_domain,
            novelty_grounding=(
                str(repair_state.get("grounding_text", "") or "")
                + "\n\nPRE-ACCEPT QUALITY GATE DIRECTIVE:\n"
                + quality_guidance
            ),
            archive_context=archive_context,
            benchmark_contract=benchmark_contract,
            round_idx=repair_round_idx,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_preaccept_quality_repair",
            time.time() - quality_repair_start,
        )

        if not isinstance(repaired_draft, dict) or not repaired_draft:
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                current_draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="preaccept_quality_gate",
                rejection_reason="quality_repair_invalid_draft",
                log_message="[Ideation] Candidate rejected during pre-accept repair: empty or unparsable revision.",
            )
            return "rejected"

        if not self._structured_draft_has_critical_mvp_fields(repaired_draft):
            repair_state["candidate_discard_count"] = int(
                repair_state.get("candidate_discard_count", 0) or 0
            ) + 1
            repair_state["missing_mvp_discard_count"] = int(
                repair_state.get("missing_mvp_discard_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["orthogonal_sector_rejection_count"] = int(
                repair_state.get("orthogonal_sector_rejection_count", 0) or 0
            ) + int(self._is_host_enforced_orthogonal_target_sector(track_profile))
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                repaired_draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="preaccept_quality_gate",
                rejection_reason="quality_repair_missing_critical_mvp_fields",
                log_message="[Ideation] Candidate rejected during pre-accept repair: revised draft lost critical MVP fields.",
            )
            return "rejected"

        (
            minimum_mvp_requirements_preserved,
            minimum_mvp_requirement_violation_reason,
        ) = self._preaccept_repair_preserves_stage_brief_minimum_mvp_requirements(
            repaired_draft,
            track_profile,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_preaccept_repair_minimum_mvp_violation_reason",
            minimum_mvp_requirement_violation_reason,
        )
        if not minimum_mvp_requirements_preserved:
            repair_state["candidate_discard_count"] = int(
                repair_state.get("candidate_discard_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                repaired_draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="preaccept_quality_gate",
                rejection_reason=minimum_mvp_requirement_violation_reason,
                log_message="[Ideation] Candidate rejected during pre-accept repair: revised draft violated a stage-brief minimum MVP requirement.",
            )
            return "rejected"

        alignment_snapshot = self._evaluate_orthogonal_target_sector_alignment(
            repaired_draft,
            track_profile,
        )
        if alignment_snapshot:
            repair_state["last_orthogonal_sector_alignment"] = deepcopy(
                alignment_snapshot
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_last_orthogonal_sector_alignment",
                alignment_snapshot,
            )
        if (
            alignment_snapshot.get("enforcement_active", False)
            and not alignment_snapshot.get("aligned", True)
        ):
            repair_state["candidate_discard_count"] = int(
                repair_state.get("candidate_discard_count", 0) or 0
            ) + 1
            repair_state["orthogonal_sector_rejection_count"] = int(
                repair_state.get("orthogonal_sector_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                repaired_draft,
                rejected_draft_records=rejected_draft_records,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason=(
                    "target_sector_mismatch_after_preaccept_quality_repair_"
                    f"{str(alignment_snapshot.get('violation_reason', '') or 'unknown_reason').strip()}"
                ),
                log_message="[Ideation] Orthogonal candidate rejected during pre-accept repair: revised draft drifted outside the required target sector.",
            )
            return "rejected"

        repair_guard_frame = (
            stable_frame
            if self._stable_frame_has_contract_guards(stable_frame)
            else self._build_ideation_guard_frame_from_draft(
                current_draft,
                track_profile=track_profile,
                slot_index=slot_index,
                scientific_lens=scientific_lens,
            )
        )
        within_contract, contract_violation_reason = (
            self._structured_draft_matches_benchmark_contract(
                repaired_draft,
                benchmark_contract_snapshot,
                repair_guard_frame,
            )
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_preaccept_repair_contract_violation_reason",
            contract_violation_reason,
        )
        if not within_contract:
            repair_state["benchmark_contract_rejection_count"] = int(
                repair_state.get("benchmark_contract_rejection_count", 0) or 0
            ) + 1
            repair_state["last_benchmark_contract_violation_reason"] = (
                contract_violation_reason
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                repaired_draft,
                rejection_stage="preaccept_quality_gate",
                rejection_reason=(
                    "quality_repair_benchmark_contract_violation_"
                    f"{contract_violation_reason or 'unknown_reason'}"
                ),
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            (
                rollback_applied,
                repair_state["best_state_rollback_count"],
                repair_state["last_best_state_rollback_reason"],
                repair_state["last_best_state_rollback_summary"],
                repair_state["last_best_state_rollback_snapshot"],
                repair_state["draft"],
                repair_state["grounding_report"],
                repair_state["grounding_text"],
                repair_state["finalized_text"],
                repair_state["finalize_metadata"],
            ) = self._rollback_ideation_preaccept_repair_candidate(
                repair_state.get("best_rollback_state"),
                rollback_reason=(
                    "preaccept_quality_repair_benchmark_contract_violation_"
                    f"{contract_violation_reason or 'unknown_reason'}"
                ),
                rollback_log_message=(
                    "[Ideation] Rolled back to best grounded state during pre-accept repair after contract drift."
                ),
                rollback_count=int(
                    repair_state.get("best_state_rollback_count", 0) or 0
                ),
                last_reason=str(
                    repair_state.get("last_best_state_rollback_reason", "") or ""
                ),
                last_summary=str(
                    repair_state.get("last_best_state_rollback_summary", "") or ""
                ),
                last_snapshot=repair_state.get("last_best_state_rollback_snapshot"),
                benchmark_contract=benchmark_contract,
            )
            if rollback_applied:
                return "rollback_break"
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            print(
                colored(
                    "[Ideation] Candidate rejected during pre-accept repair: revised draft drifted off the benchmark contract.",
                    "yellow",
                )
            )
            repair_state["draft"] = {}
            return "rejected"

        repair_state["draft"] = repaired_draft
        print(
            colored(
                f"[Ideation] Pre-accept repaired draft ready | {self._summarize_ideation_draft_log_line(repair_state['draft'])}",
                "blue",
            )
        )
        (
            repair_state["finalized_text"],
            repair_state["finalize_metadata"],
        ) = self._run_ideation_preaccept_repair_finalize(
            hypothesis_stage_metrics,
            repair_state["draft"],
            benchmark_contract=benchmark_contract,
        )
        if not repair_state["finalized_text"]:
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                repair_state["draft"],
                rejected_draft_records=rejected_draft_records,
                rejection_stage="preaccept_quality_gate",
                rejection_reason="quality_repair_empty_finalize",
                log_message="[Ideation] Candidate rejected during pre-accept repair: finalization produced empty markdown.",
            )
            return "rejected"

        repair_state["finalize_metadata"] = getattr(
            self.generator,
            "last_ideation_metadata",
            {},
        )
        if self._should_discard_after_finalize_drift(
            repair_state["finalize_metadata"]
        ):
            repair_state["candidate_discard_count"] = int(
                repair_state.get("candidate_discard_count", 0) or 0
            ) + 1
            repair_state["finalize_drift_discard_count"] = int(
                repair_state.get("finalize_drift_discard_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            repair_state["draft"] = self._reject_ideation_preaccept_repair_candidate(
                repair_state["draft"],
                rejected_draft_records=rejected_draft_records,
                rejection_stage="preaccept_quality_gate",
                rejection_reason="quality_repair_finalize_semantic_drift",
                log_message="[Ideation] Candidate rejected during pre-accept repair: finalize drift remained after repair.",
            )
            return "rejected"

        grounding_start = time.time()
        updated_grounding_report = self.librarian.ground_structured_draft_novelty(
            repair_state["draft"],
            top_k=HypothesisConfig.IDEATION_GROUNDING_TOP_K,
            domain=self.current_domain,
        )
        updated_grounding_report = self._annotate_ideation_evidence_tier(
            updated_grounding_report
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_grounding",
            time.time() - grounding_start,
        )
        repair_state["grounding_report"] = updated_grounding_report
        repair_state["grounding_text"] = self._render_ideation_grounding_report(
            repair_state["grounding_report"]
        )
        (
            repair_state["candidate_trajectory_history"],
            repair_state["best_rollback_state"],
            _,
            repair_state["last_candidate_history_state_count"],
        ) = self._append_ideation_candidate_history_state(
            repair_state.get("candidate_trajectory_history", []),
            repair_state.get("best_rollback_state"),
            draft_payload=repair_state["draft"],
            grounding_payload=repair_state["grounding_report"],
            source_stage="preaccept_quality_repair_grounding",
        )
        if (
            require_grounding
            and str(
                repair_state["grounding_report"].get("evidence_tier", "Tier D")
                or "Tier D"
            ).strip()
            == "Tier D"
        ):
            repair_state["grounding_rejection_count"] = int(
                repair_state.get("grounding_rejection_count", 0) or 0
            ) + 1
            rejected_record = self._build_ideation_rejected_draft_record(
                repair_state["draft"],
                rejection_stage="preaccept_quality_gate",
                rejection_reason="quality_repair_grounding_tier_d",
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            (
                rollback_applied,
                repair_state["best_state_rollback_count"],
                repair_state["last_best_state_rollback_reason"],
                repair_state["last_best_state_rollback_summary"],
                repair_state["last_best_state_rollback_snapshot"],
                repair_state["draft"],
                repair_state["grounding_report"],
                repair_state["grounding_text"],
                repair_state["finalized_text"],
                repair_state["finalize_metadata"],
            ) = self._rollback_ideation_preaccept_repair_candidate(
                repair_state.get("best_rollback_state"),
                rollback_reason="preaccept_quality_repair_grounding_tier_d",
                rollback_log_message=(
                    "[Ideation] Rolled back to best grounded state during pre-accept repair after evidence tier fell to Tier D."
                ),
                rollback_count=int(
                    repair_state.get("best_state_rollback_count", 0) or 0
                ),
                last_reason=str(
                    repair_state.get("last_best_state_rollback_reason", "") or ""
                ),
                last_summary=str(
                    repair_state.get("last_best_state_rollback_summary", "") or ""
                ),
                last_snapshot=repair_state.get("last_best_state_rollback_snapshot"),
                benchmark_contract=benchmark_contract,
            )
            if rollback_applied:
                return "rollback_break"
            repair_state["preaccept_quality_rejection_count"] = int(
                repair_state.get("preaccept_quality_rejection_count", 0) or 0
            ) + 1
            repair_state["preaccept_quality_rejected"] = True
            print(
                colored(
                    "[Ideation] Candidate rejected during pre-accept repair: evidence tier remained Tier D.",
                    "yellow",
                )
            )
            repair_state["draft"] = {}
            return "rejected"

        (
            repair_state["preaccept_quality_report"],
            repair_state["preaccept_evaluation"],
            repair_state["preaccept_quality_summary"],
            repair_state["preaccept_validation_count"],
        ) = self._validate_and_record_ideation_preaccept_quality(
            hypothesis_stage_metrics,
            repair_state["finalized_text"],
            validation_count=int(
                repair_state.get("preaccept_validation_count", 0) or 0
            ),
            log_prefix="[Ideation] Pre-accept quality gate after repair | ",
        )
        if repair_state["preaccept_evaluation"].get("passed", False):
            return "passed"
        return "retry"

    def _run_ideation_preaccept_quality_repair_loop(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        repair_loop_state: Dict[str, Any],
        *,
        track_profile: Dict[str, Any] | None,
        archive_context: str,
        benchmark_contract: str,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        slot_index: int,
        scientific_lens: str,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
        require_grounding: bool,
        preaccept_repair_rounds: int,
        reflection_rounds_used: int,
    ) -> None:
        repair_loop_state["preaccept_candidate_count_checked"] = int(
            repair_loop_state.get("preaccept_candidate_count_checked", 0) or 0
        ) + 1
        repair_loop_state["preaccept_quality_rejected"] = False
        quality_repair_rounds_used = 0
        (
            repair_loop_state["preaccept_quality_report"],
            repair_loop_state["preaccept_evaluation"],
            repair_loop_state["preaccept_quality_summary"],
            repair_loop_state["preaccept_validation_count"],
        ) = self._validate_and_record_ideation_preaccept_quality(
            hypothesis_stage_metrics,
            str(repair_loop_state.get("finalized_text", "") or ""),
            validation_count=int(
                repair_loop_state.get("preaccept_validation_count", 0) or 0
            ),
            log_prefix="[Ideation] Pre-accept quality gate | ",
        )

        while (
            not repair_loop_state["preaccept_evaluation"].get("passed", False)
            and quality_repair_rounds_used < preaccept_repair_rounds
        ):
            quality_repair_rounds_used += 1
            repair_loop_state["preaccept_quality_repair_count"] = int(
                repair_loop_state.get("preaccept_quality_repair_count", 0) or 0
            ) + 1
            repair_outcome = self._attempt_ideation_preaccept_quality_repair(
                hypothesis_stage_metrics,
                repair_loop_state,
                track_profile=track_profile,
                archive_context=archive_context,
                benchmark_contract=benchmark_contract,
                benchmark_contract_snapshot=benchmark_contract_snapshot,
                stable_frame=stable_frame,
                slot_index=slot_index,
                scientific_lens=scientific_lens,
                rejected_draft_records=rejected_draft_records,
                require_grounding=require_grounding,
                repair_round_idx=reflection_rounds_used
                + int(repair_loop_state["preaccept_quality_repair_count"]),
            )
            if repair_outcome == "passed":
                repair_loop_state["preaccept_quality_repair_success_count"] = int(
                    repair_loop_state.get(
                        "preaccept_quality_repair_success_count", 0
                    )
                    or 0
                ) + 1
                break
            if repair_outcome in {"rejected", "rollback_break"}:
                break

        if repair_loop_state.get("preaccept_quality_rejected", False) or not isinstance(
            repair_loop_state.get("draft", {}), dict
        ) or not repair_loop_state.get("draft"):
            repair_loop_state["continue_outer_loop"] = True
            return

        if not repair_loop_state.get("preaccept_evaluation", {}).get("passed", False):
            failed_dimensions = [
                str(item).strip()
                for item in repair_loop_state.get("preaccept_evaluation", {}).get(
                    "failed_dimensions", []
                )
                if str(item).strip()
            ]
            repair_loop_state["preaccept_quality_rejection_count"] = (
                self._reject_ideation_candidate_by_preaccept_quality_floor(
                    repair_loop_state.get("draft"),
                    (
                        rejected_draft_records
                        if isinstance(rejected_draft_records, list)
                        else []
                    ),
                    preaccept_quality_rejection_count=int(
                        repair_loop_state.get(
                            "preaccept_quality_rejection_count", 0
                        )
                        or 0
                    ),
                    failed_dimensions=failed_dimensions,
                )
            )
            repair_loop_state["continue_outer_loop"] = True
            return

        repair_loop_state["preaccept_pass_count"] = int(
            repair_loop_state.get("preaccept_pass_count", 0) or 0
        ) + 1
        repair_loop_state["continue_outer_loop"] = False

    def _build_ideation_preaccept_loop_state(
        self,
        *,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        grounding_text: str,
        finalized_text: str,
        finalize_metadata: Dict[str, Any] | None,
        preaccept_quality_report: Any,
        preaccept_validation_count: int,
        preaccept_quality_rejection_count: int,
        preaccept_candidate_count_checked: int,
        preaccept_quality_repair_count: int,
        preaccept_quality_repair_success_count: int,
        preaccept_pass_count: int,
        candidate_discard_count: int,
        missing_mvp_discard_count: int,
        orthogonal_sector_rejection_count: int,
        last_orthogonal_sector_alignment: Dict[str, Any] | None,
        benchmark_contract_rejection_count: int,
        last_benchmark_contract_violation_reason: str,
        best_rollback_state: Dict[str, Any] | None,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        finalize_drift_discard_count: int,
        grounding_rejection_count: int,
        candidate_trajectory_history: list[Dict[str, Any]] | None,
        last_candidate_history_state_count: int,
    ) -> Dict[str, Any]:
        return {
            "draft": draft if isinstance(draft, dict) else {},
            "grounding_report": (
                grounding_report if isinstance(grounding_report, dict) else {}
            ),
            "grounding_text": str(grounding_text or ""),
            "finalized_text": str(finalized_text or ""),
            "finalize_metadata": (
                finalize_metadata if isinstance(finalize_metadata, dict) else {}
            ),
            "preaccept_quality_report": preaccept_quality_report,
            "preaccept_validation_count": int(preaccept_validation_count or 0),
            "preaccept_quality_rejection_count": int(
                preaccept_quality_rejection_count or 0
            ),
            "preaccept_candidate_count_checked": int(
                preaccept_candidate_count_checked or 0
            ),
            "preaccept_quality_repair_count": int(
                preaccept_quality_repair_count or 0
            ),
            "preaccept_quality_repair_success_count": int(
                preaccept_quality_repair_success_count or 0
            ),
            "preaccept_pass_count": int(preaccept_pass_count or 0),
            "candidate_discard_count": int(candidate_discard_count or 0),
            "missing_mvp_discard_count": int(missing_mvp_discard_count or 0),
            "orthogonal_sector_rejection_count": int(
                orthogonal_sector_rejection_count or 0
            ),
            "last_orthogonal_sector_alignment": deepcopy(
                last_orthogonal_sector_alignment
                if isinstance(last_orthogonal_sector_alignment, dict)
                else {}
            ),
            "benchmark_contract_rejection_count": int(
                benchmark_contract_rejection_count or 0
            ),
            "last_benchmark_contract_violation_reason": str(
                last_benchmark_contract_violation_reason or ""
            ),
            "best_rollback_state": deepcopy(best_rollback_state)
            if isinstance(best_rollback_state, dict)
            else best_rollback_state,
            "best_state_rollback_count": int(best_state_rollback_count or 0),
            "last_best_state_rollback_reason": str(
                last_best_state_rollback_reason or ""
            ),
            "last_best_state_rollback_summary": str(
                last_best_state_rollback_summary or ""
            ),
            "last_best_state_rollback_snapshot": deepcopy(
                last_best_state_rollback_snapshot
                if isinstance(last_best_state_rollback_snapshot, dict)
                else {}
            ),
            "finalize_drift_discard_count": int(finalize_drift_discard_count or 0),
            "grounding_rejection_count": int(grounding_rejection_count or 0),
            "candidate_trajectory_history": deepcopy(
                candidate_trajectory_history
                if isinstance(candidate_trajectory_history, list)
                else []
            ),
            "last_candidate_history_state_count": int(
                last_candidate_history_state_count or 0
            ),
        }

    def _apply_ideation_preaccept_loop_state_handoff(
        self,
        repair_loop_state: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        state = repair_loop_state if isinstance(repair_loop_state, dict) else {}
        return {
            "draft": state.get("draft", {}),
            "grounding_report": state.get("grounding_report", {}),
            "grounding_text": str(state.get("grounding_text", "") or ""),
            "finalized_text": str(state.get("finalized_text", "") or ""),
            "finalize_metadata": (
                state.get("finalize_metadata", {})
                if isinstance(state.get("finalize_metadata", {}), dict)
                else {}
            ),
            "preaccept_quality_report": state.get("preaccept_quality_report"),
            "preaccept_evaluation": (
                state.get("preaccept_evaluation", {})
                if isinstance(state.get("preaccept_evaluation", {}), dict)
                else {}
            ),
            "preaccept_quality_summary": str(
                state.get("preaccept_quality_summary", "") or ""
            ),
            "preaccept_validation_count": int(
                state.get("preaccept_validation_count", 0) or 0
            ),
            "preaccept_quality_rejection_count": int(
                state.get("preaccept_quality_rejection_count", 0) or 0
            ),
            "preaccept_candidate_count_checked": int(
                state.get("preaccept_candidate_count_checked", 0) or 0
            ),
            "preaccept_quality_repair_count": int(
                state.get("preaccept_quality_repair_count", 0) or 0
            ),
            "preaccept_quality_repair_success_count": int(
                state.get("preaccept_quality_repair_success_count", 0) or 0
            ),
            "preaccept_pass_count": int(state.get("preaccept_pass_count", 0) or 0),
            "candidate_discard_count": int(
                state.get("candidate_discard_count", 0) or 0
            ),
            "missing_mvp_discard_count": int(
                state.get("missing_mvp_discard_count", 0) or 0
            ),
            "orthogonal_sector_rejection_count": int(
                state.get("orthogonal_sector_rejection_count", 0) or 0
            ),
            "last_orthogonal_sector_alignment": deepcopy(
                state.get("last_orthogonal_sector_alignment", {})
            )
            if isinstance(state.get("last_orthogonal_sector_alignment", {}), dict)
            else {},
            "benchmark_contract_rejection_count": int(
                state.get("benchmark_contract_rejection_count", 0) or 0
            ),
            "last_benchmark_contract_violation_reason": str(
                state.get("last_benchmark_contract_violation_reason", "") or ""
            ),
            "best_rollback_state": deepcopy(state.get("best_rollback_state"))
            if isinstance(state.get("best_rollback_state"), dict)
            else state.get("best_rollback_state"),
            "best_state_rollback_count": int(
                state.get("best_state_rollback_count", 0) or 0
            ),
            "last_best_state_rollback_reason": str(
                state.get("last_best_state_rollback_reason", "") or ""
            ),
            "last_best_state_rollback_summary": str(
                state.get("last_best_state_rollback_summary", "") or ""
            ),
            "last_best_state_rollback_snapshot": deepcopy(
                state.get("last_best_state_rollback_snapshot", {})
            )
            if isinstance(state.get("last_best_state_rollback_snapshot", {}), dict)
            else {},
            "finalize_drift_discard_count": int(
                state.get("finalize_drift_discard_count", 0) or 0
            ),
            "grounding_rejection_count": int(
                state.get("grounding_rejection_count", 0) or 0
            ),
            "candidate_trajectory_history": deepcopy(
                state.get("candidate_trajectory_history", [])
            )
            if isinstance(state.get("candidate_trajectory_history", []), list)
            else [],
            "last_candidate_history_state_count": int(
                state.get("last_candidate_history_state_count", 0) or 0
            ),
            "continue_outer_loop": bool(state.get("continue_outer_loop", False)),
        }

    def _run_ideation_post_finalize_preaccept_handoff(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        preaccept_quality_gate_enabled: bool,
        draft: Dict[str, Any] | None,
        grounding_report: Dict[str, Any] | None,
        grounding_text: str,
        finalized_text: str,
        finalize_metadata: Dict[str, Any] | None,
        preaccept_quality_report: Any,
        preaccept_validation_count: int,
        preaccept_quality_rejection_count: int,
        preaccept_candidate_count_checked: int,
        preaccept_quality_repair_count: int,
        preaccept_quality_repair_success_count: int,
        preaccept_pass_count: int,
        side_effect_state: Dict[str, Any],
        last_orthogonal_sector_alignment: Dict[str, Any] | None,
        best_rollback_state: Dict[str, Any] | None,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        candidate_trajectory_history: list[Dict[str, Any]] | None,
        last_candidate_history_state_count: int,
        track_profile: Dict[str, Any] | None,
        archive_context: str,
        benchmark_contract: str,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        slot_index: int,
        scientific_lens: str,
        rejected_draft_records: list[Dict[str, Any]] | None,
        require_grounding: bool,
        preaccept_repair_rounds: int,
        reflection_rounds_used: int,
    ) -> Dict[str, Any]:
        repair_loop_state = self._build_ideation_preaccept_loop_state(
            draft=draft,
            grounding_report=grounding_report,
            grounding_text=grounding_text,
            finalized_text=finalized_text,
            finalize_metadata=finalize_metadata,
            preaccept_quality_report=preaccept_quality_report,
            preaccept_validation_count=preaccept_validation_count,
            preaccept_quality_rejection_count=preaccept_quality_rejection_count,
            preaccept_candidate_count_checked=preaccept_candidate_count_checked,
            preaccept_quality_repair_count=preaccept_quality_repair_count,
            preaccept_quality_repair_success_count=preaccept_quality_repair_success_count,
            preaccept_pass_count=preaccept_pass_count,
            candidate_discard_count=side_effect_state["candidate_discard_count"],
            missing_mvp_discard_count=side_effect_state["missing_mvp_discard_count"],
            orthogonal_sector_rejection_count=side_effect_state["orthogonal_sector_rejection_count"],
            last_orthogonal_sector_alignment=last_orthogonal_sector_alignment,
            benchmark_contract_rejection_count=side_effect_state["benchmark_contract_rejection_count"],
            last_benchmark_contract_violation_reason=side_effect_state["last_benchmark_contract_violation_reason"],
            best_rollback_state=best_rollback_state,
            best_state_rollback_count=best_state_rollback_count,
            last_best_state_rollback_reason=last_best_state_rollback_reason,
            last_best_state_rollback_summary=last_best_state_rollback_summary,
            last_best_state_rollback_snapshot=last_best_state_rollback_snapshot,
            finalize_drift_discard_count=side_effect_state["finalize_drift_discard_count"],
            grounding_rejection_count=side_effect_state["grounding_rejection_count"],
            candidate_trajectory_history=candidate_trajectory_history,
            last_candidate_history_state_count=last_candidate_history_state_count,
        )
        if not preaccept_quality_gate_enabled:
            repair_loop_state["preaccept_evaluation"] = {}
            repair_loop_state["preaccept_quality_summary"] = ""
            repair_loop_state["continue_outer_loop"] = False
            return self._apply_ideation_preaccept_loop_state_handoff(
                repair_loop_state
            )

        self._run_ideation_preaccept_quality_repair_loop(
            hypothesis_stage_metrics,
            repair_loop_state,
            track_profile=track_profile,
            archive_context=archive_context,
            benchmark_contract=benchmark_contract,
            benchmark_contract_snapshot=benchmark_contract_snapshot,
            stable_frame=stable_frame,
            slot_index=slot_index,
            scientific_lens=scientific_lens,
            rejected_draft_records=rejected_draft_records,
            require_grounding=require_grounding,
            preaccept_repair_rounds=preaccept_repair_rounds,
            reflection_rounds_used=reflection_rounds_used,
        )
        return self._apply_ideation_preaccept_loop_state_handoff(
            repair_loop_state
        )

    def _apply_ideation_preaccept_to_acceptance_handoff(
        self,
        preaccept_handoff: Dict[str, Any] | None,
        *,
        current_slot_index: int,
        final_pool_duplicate_rejection_count: int,
    ) -> Dict[str, Any]:
        state = preaccept_handoff if isinstance(preaccept_handoff, dict) else {}
        acceptance_state = {
            "draft": state.get("draft", {}),
            "finalized_text": str(state.get("finalized_text", "") or ""),
            "candidate_discard_count": int(
                state.get("candidate_discard_count", 0) or 0
            ),
            "final_pool_duplicate_rejection_count": int(
                final_pool_duplicate_rejection_count or 0
            ),
            "current_slot_index": int(current_slot_index or 0),
        }
        return {
            "draft": state.get("draft", {}),
            "grounding_report": state.get("grounding_report", {}),
            "grounding_text": str(state.get("grounding_text", "") or ""),
            "finalized_text": str(state.get("finalized_text", "") or ""),
            "finalize_metadata": (
                state.get("finalize_metadata", {})
                if isinstance(state.get("finalize_metadata", {}), dict)
                else {}
            ),
            "preaccept_quality_report": state.get("preaccept_quality_report"),
            "preaccept_evaluation": (
                state.get("preaccept_evaluation", {})
                if isinstance(state.get("preaccept_evaluation", {}), dict)
                else {}
            ),
            "preaccept_quality_summary": str(
                state.get("preaccept_quality_summary", "") or ""
            ),
            "preaccept_validation_count": int(
                state.get("preaccept_validation_count", 0) or 0
            ),
            "preaccept_quality_rejection_count": int(
                state.get("preaccept_quality_rejection_count", 0) or 0
            ),
            "preaccept_candidate_count_checked": int(
                state.get("preaccept_candidate_count_checked", 0) or 0
            ),
            "preaccept_quality_repair_count": int(
                state.get("preaccept_quality_repair_count", 0) or 0
            ),
            "preaccept_quality_repair_success_count": int(
                state.get("preaccept_quality_repair_success_count", 0) or 0
            ),
            "preaccept_pass_count": int(state.get("preaccept_pass_count", 0) or 0),
            "side_effect_state": {
                "candidate_discard_count": int(
                    state.get("candidate_discard_count", 0) or 0
                ),
                "missing_mvp_discard_count": int(
                    state.get("missing_mvp_discard_count", 0) or 0
                ),
                "orthogonal_sector_rejection_count": int(
                    state.get("orthogonal_sector_rejection_count", 0) or 0
                ),
                "benchmark_contract_rejection_count": int(
                    state.get("benchmark_contract_rejection_count", 0) or 0
                ),
                "last_benchmark_contract_violation_reason": str(
                    state.get("last_benchmark_contract_violation_reason", "") or ""
                ),
                "finalize_drift_discard_count": int(
                    state.get("finalize_drift_discard_count", 0) or 0
                ),
                "grounding_rejection_count": int(
                    state.get("grounding_rejection_count", 0) or 0
                ),
            },
            "last_orthogonal_sector_alignment": deepcopy(
                state.get("last_orthogonal_sector_alignment", {})
            )
            if isinstance(state.get("last_orthogonal_sector_alignment", {}), dict)
            else {},
            "best_rollback_state": deepcopy(state.get("best_rollback_state"))
            if isinstance(state.get("best_rollback_state"), dict)
            else state.get("best_rollback_state"),
            "best_state_rollback_count": int(
                state.get("best_state_rollback_count", 0) or 0
            ),
            "last_best_state_rollback_reason": str(
                state.get("last_best_state_rollback_reason", "") or ""
            ),
            "last_best_state_rollback_summary": str(
                state.get("last_best_state_rollback_summary", "") or ""
            ),
            "last_best_state_rollback_snapshot": deepcopy(
                state.get("last_best_state_rollback_snapshot", {})
            )
            if isinstance(state.get("last_best_state_rollback_snapshot", {}), dict)
            else {},
            "candidate_trajectory_history": deepcopy(
                state.get("candidate_trajectory_history", [])
            )
            if isinstance(state.get("candidate_trajectory_history", []), list)
            else [],
            "last_candidate_history_state_count": int(
                state.get("last_candidate_history_state_count", 0) or 0
            ),
            "continue_outer_loop": bool(state.get("continue_outer_loop", False)),
            "acceptance_state": acceptance_state,
        }

    def _accept_ideation_candidate_into_slot(
        self,
        accepted_drafts_by_slot: list[Dict[str, Any] | None],
        finalized_hypotheses_by_slot: list[str | None],
        *,
        slot_index: int,
        draft: Dict[str, Any] | None,
        finalized_text: str,
        scientific_lens: str,
        track_id: str,
        current_slot_index: int,
        target_count: int,
    ) -> tuple[int, int]:
        accepted_draft = dict(draft) if isinstance(draft, dict) else {}
        if scientific_lens:
            accepted_draft["scientific_lens"] = scientific_lens
        accepted_drafts_by_slot[slot_index] = accepted_draft
        finalized_hypotheses_by_slot[slot_index] = finalized_text
        finalized_count = sum(
            1
            for item in finalized_hypotheses_by_slot
            if str(item or "").strip()
        )
        print(
            colored(
                "[Ideation] Candidate accepted | "
                f"title={str(accepted_draft.get('title', '') or '').strip() or 'untitled'} | "
                f"track={str(track_id or '').strip() or 'unknown'} | "
                f"finalized_count={finalized_count}/{target_count}",
                "green",
            )
        )
        updated_slot_index = current_slot_index
        if current_slot_index == slot_index:
            updated_slot_index += 1
        return updated_slot_index, finalized_count

    def _apply_ideation_final_pool_acceptance(
        self,
        accepted_drafts_by_slot: list[Dict[str, Any] | None],
        finalized_hypotheses_by_slot: list[str | None],
        rejected_draft_records: list[Dict[str, Any]] | None,
        acceptance_state: Dict[str, Any],
        *,
        slot_index: int,
        scientific_lens: str,
        track_id: str,
        target_count: int,
    ) -> bool:
        finalized_text = str(acceptance_state.get("finalized_text", "") or "").strip()
        draft = (
            acceptance_state.get("draft", {})
            if isinstance(acceptance_state.get("draft", {}), dict)
            else {}
        )
        accepted_drafts = [
            accepted_draft
            for accepted_slot_index, accepted_draft in enumerate(accepted_drafts_by_slot)
            if accepted_slot_index != slot_index and isinstance(accepted_draft, dict)
        ]
        existing_finalized_hypotheses = [
            hypothesis
            for accepted_slot_index, hypothesis in enumerate(finalized_hypotheses_by_slot)
            if accepted_slot_index != slot_index and str(hypothesis or "").strip()
        ]
        if self._is_semantically_duplicate_in_final_pool(
            finalized_text,
            existing_finalized_hypotheses,
        ) or self._is_structurally_duplicate_in_final_pool(
            draft,
            accepted_drafts,
        ):
            (
                acceptance_state["candidate_discard_count"],
                acceptance_state["final_pool_duplicate_rejection_count"],
            ) = self._reject_ideation_candidate_by_final_pool_diversity(
                draft,
                (
                    rejected_draft_records
                    if isinstance(rejected_draft_records, list)
                    else []
                ),
                candidate_discard_count=int(
                    acceptance_state.get("candidate_discard_count", 0) or 0
                ),
                final_pool_duplicate_rejection_count=int(
                    acceptance_state.get("final_pool_duplicate_rejection_count", 0)
                    or 0
                ),
            )
            acceptance_state["accepted"] = False
            return False

        acceptance_state["current_slot_index"], _ = (
            self._accept_ideation_candidate_into_slot(
                accepted_drafts_by_slot,
                finalized_hypotheses_by_slot,
                slot_index=slot_index,
                draft=draft,
                finalized_text=finalized_text,
                scientific_lens=scientific_lens,
                track_id=track_id,
                current_slot_index=int(acceptance_state.get("current_slot_index", 0) or 0),
                target_count=target_count,
            )
        )
        acceptance_state["accepted"] = True
        return True

    def _run_ideation_acceptance_outcome_handoff(
        self,
        accepted_drafts_by_slot: list[Dict[str, Any] | None],
        finalized_hypotheses_by_slot: list[str | None],
        rejected_draft_records: list[Dict[str, Any]] | None,
        acceptance_state: Dict[str, Any],
        *,
        slot_index: int,
        scientific_lens: str,
        track_id: str,
        target_count: int,
    ) -> Dict[str, Any]:
        accepted = self._apply_ideation_final_pool_acceptance(
            accepted_drafts_by_slot,
            finalized_hypotheses_by_slot,
            rejected_draft_records,
            acceptance_state,
            slot_index=slot_index,
            scientific_lens=scientific_lens,
            track_id=track_id,
            target_count=target_count,
        )
        return {
            "accepted": bool(accepted),
            "continue_outer_loop": not bool(accepted),
            "candidate_discard_count": int(
                acceptance_state.get("candidate_discard_count", 0) or 0
            ),
            "final_pool_duplicate_rejection_count": int(
                acceptance_state.get("final_pool_duplicate_rejection_count", 0) or 0
            ),
            "current_slot_index": int(
                acceptance_state.get("current_slot_index", 0) or 0
            ),
        }

    def _build_ideation_loop_pool_state(
        self,
        *,
        attempts_used: int,
        slot_attempt_budgets: list[int] | None,
        slot_attempt_counts: list[int] | None,
        overflow_attempts_used: int,
        grounding_unknown_count: int,
        rejected_draft_records: list[Dict[str, Any]] | None,
        rejected_guidance_injected_count: int,
        preaccept_candidate_count_checked: int,
        preaccept_validation_count: int,
        preaccept_pass_count: int,
        preaccept_quality_repair_count: int,
        preaccept_quality_repair_success_count: int,
        preaccept_quality_rejection_count: int,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        last_candidate_history_state_count: int,
        draft_parse_failures: int,
        track_state_snapshots: list[Dict[str, Any]] | None,
        orthogonal_sector_repair_count: int,
        last_orthogonal_sector_alignment: Dict[str, Any] | None,
        reflection_rounds_used: int,
        track_rescue_count: int,
        anchor_track_repair_count: int,
        side_effect_state: Dict[str, Any],
        final_pool_duplicate_rejection_count: int,
    ) -> Dict[str, Any]:
        state = side_effect_state if isinstance(side_effect_state, dict) else {}
        return {
            "attempts_used": int(attempts_used or 0),
            "slot_attempt_budgets": list(slot_attempt_budgets or []),
            "slot_attempt_counts": list(slot_attempt_counts or []),
            "overflow_attempts_used": int(overflow_attempts_used or 0),
            "grounding_unknown_count": int(grounding_unknown_count or 0),
            "grounding_rejection_count": int(
                state.get("grounding_rejection_count", 0) or 0
            ),
            "rejected_draft_records": list(rejected_draft_records or []),
            "rejected_guidance_injected_count": int(
                rejected_guidance_injected_count or 0
            ),
            "preaccept_candidate_count_checked": int(
                preaccept_candidate_count_checked or 0
            ),
            "preaccept_validation_count": int(preaccept_validation_count or 0),
            "preaccept_pass_count": int(preaccept_pass_count or 0),
            "preaccept_quality_repair_count": int(
                preaccept_quality_repair_count or 0
            ),
            "preaccept_quality_repair_success_count": int(
                preaccept_quality_repair_success_count or 0
            ),
            "preaccept_quality_rejection_count": int(
                preaccept_quality_rejection_count or 0
            ),
            "best_state_rollback_count": int(best_state_rollback_count or 0),
            "last_best_state_rollback_reason": str(
                last_best_state_rollback_reason or ""
            ),
            "last_best_state_rollback_summary": str(
                last_best_state_rollback_summary or ""
            ),
            "last_best_state_rollback_snapshot": deepcopy(
                last_best_state_rollback_snapshot
                if isinstance(last_best_state_rollback_snapshot, dict)
                else {}
            ),
            "last_candidate_history_state_count": int(
                last_candidate_history_state_count or 0
            ),
            "draft_parse_failures": int(draft_parse_failures or 0),
            "track_state_snapshots": deepcopy(
                track_state_snapshots if isinstance(track_state_snapshots, list) else []
            ),
            "orthogonal_sector_repair_count": int(
                orthogonal_sector_repair_count or 0
            ),
            "orthogonal_sector_rejection_count": int(
                state.get("orthogonal_sector_rejection_count", 0) or 0
            ),
            "last_orthogonal_sector_alignment": deepcopy(
                last_orthogonal_sector_alignment
                if isinstance(last_orthogonal_sector_alignment, dict)
                else {}
            ),
            "reflection_rounds_used": int(reflection_rounds_used or 0),
            "track_rescue_count": int(track_rescue_count or 0),
            "anchor_track_repair_count": int(anchor_track_repair_count or 0),
            "final_pool_duplicate_rejection_count": int(
                final_pool_duplicate_rejection_count or 0
            ),
            "candidate_discard_count": int(
                state.get("candidate_discard_count", 0) or 0
            ),
            "high_overlap_discard_count": int(
                state.get("high_overlap_discard_count", 0) or 0
            ),
            "benchmark_contract_rejection_count": int(
                state.get("benchmark_contract_rejection_count", 0) or 0
            ),
            "last_benchmark_contract_violation_reason": str(
                state.get("last_benchmark_contract_violation_reason", "") or ""
            ),
            "finalize_drift_discard_count": int(
                state.get("finalize_drift_discard_count", 0) or 0
            ),
            "missing_mvp_discard_count": int(
                state.get("missing_mvp_discard_count", 0) or 0
            ),
        }

    def _select_ideation_runtime_slot(
        self,
        finalized_hypotheses_by_slot: list[str | None],
        slot_attempt_counts: list[int],
        slot_attempt_budgets: list[int],
        *,
        current_slot_index: int,
        overflow_attempts_used: int,
        overflow_attempt_budget: int,
        target_count: int,
    ) -> Dict[str, Any]:
        updated_current_slot_index = max(0, int(current_slot_index))
        updated_overflow_attempts_used = max(0, int(overflow_attempts_used))
        while updated_current_slot_index < target_count:
            if str(
                finalized_hypotheses_by_slot[updated_current_slot_index] or ""
            ).strip():
                updated_current_slot_index += 1
                continue
            if (
                slot_attempt_counts[updated_current_slot_index]
                >= slot_attempt_budgets[updated_current_slot_index]
            ):
                updated_current_slot_index += 1
                continue
            return {
                "selected": True,
                "slot_index": updated_current_slot_index,
                "overflow_mode": False,
                "current_slot_index": updated_current_slot_index,
                "overflow_attempts_used": updated_overflow_attempts_used,
            }

        if updated_overflow_attempts_used >= max(0, int(overflow_attempt_budget)):
            return {
                "selected": False,
                "slot_index": -1,
                "overflow_mode": False,
                "current_slot_index": updated_current_slot_index,
                "overflow_attempts_used": updated_overflow_attempts_used,
            }

        missing_slots = [
            idx
            for idx, finalized_text in enumerate(finalized_hypotheses_by_slot)
            if not str(finalized_text or "").strip()
        ]
        if not missing_slots:
            return {
                "selected": False,
                "slot_index": -1,
                "overflow_mode": False,
                "current_slot_index": updated_current_slot_index,
                "overflow_attempts_used": updated_overflow_attempts_used,
            }

        slot_index = missing_slots[updated_overflow_attempts_used % len(missing_slots)]
        return {
            "selected": True,
            "slot_index": slot_index,
            "overflow_mode": True,
            "current_slot_index": updated_current_slot_index,
            "overflow_attempts_used": updated_overflow_attempts_used + 1,
        }

    def _initialize_ideation_loop_side_effect_state(self) -> Dict[str, Any]:
        return {
            "grounding_rejection_count": 0,
            "orthogonal_sector_rejection_count": 0,
            "candidate_discard_count": 0,
            "benchmark_contract_rejection_count": 0,
            "high_overlap_discard_count": 0,
            "finalize_drift_discard_count": 0,
            "missing_mvp_discard_count": 0,
            "grounding_unknown_rejections_by_slot": {},
            "slot_failure_policy_state_by_slot": {},
            "last_benchmark_contract_violation_reason": "",
        }

    def _apply_ideation_loop_side_effect_bookkeeping(
        self,
        side_effect_state: Dict[str, Any] | None,
        *,
        slot_index: int | None = None,
        guarded_primary_pass_allowed: bool | None = None,
        slot_policy_updates: Dict[str, Any] | None = None,
        grounding_unknown_rejection_delta: int = 0,
        candidate_discard_delta: int = 0,
        grounding_rejection_delta: int = 0,
        orthogonal_sector_rejection_delta: int = 0,
        benchmark_contract_rejection_delta: int = 0,
        high_overlap_discard_delta: int = 0,
        finalize_drift_discard_delta: int = 0,
        missing_mvp_discard_delta: int = 0,
        benchmark_contract_violation_reason: str | None = None,
    ) -> Dict[str, Any]:
        state = (
            side_effect_state
            if isinstance(side_effect_state, dict)
            else self._initialize_ideation_loop_side_effect_state()
        )
        for key, delta in (
            ("candidate_discard_count", candidate_discard_delta),
            ("grounding_rejection_count", grounding_rejection_delta),
            ("orthogonal_sector_rejection_count", orthogonal_sector_rejection_delta),
            ("benchmark_contract_rejection_count", benchmark_contract_rejection_delta),
            ("high_overlap_discard_count", high_overlap_discard_delta),
            ("finalize_drift_discard_count", finalize_drift_discard_delta),
            ("missing_mvp_discard_count", missing_mvp_discard_delta),
        ):
            try:
                normalized_delta = int(delta or 0)
            except (TypeError, ValueError):
                normalized_delta = 0
            state[key] = max(0, int(state.get(key, 0) or 0) + normalized_delta)

        normalized_reason = str(benchmark_contract_violation_reason or "").strip()
        if normalized_reason:
            state["last_benchmark_contract_violation_reason"] = normalized_reason
        else:
            state["last_benchmark_contract_violation_reason"] = str(
                state.get("last_benchmark_contract_violation_reason", "") or ""
            )

        try:
            normalized_slot_index = (
                max(0, int(slot_index)) if slot_index is not None else None
            )
        except (TypeError, ValueError):
            normalized_slot_index = None

        slot_failure_policy_state_by_slot = (
            state.get("slot_failure_policy_state_by_slot", {})
            if isinstance(state.get("slot_failure_policy_state_by_slot", {}), dict)
            else {}
        )
        state["slot_failure_policy_state_by_slot"] = slot_failure_policy_state_by_slot
        normalized_slot_policy_updates = (
            {
                str(key): value
                for key, value in slot_policy_updates.items()
                if str(key).strip()
            }
            if isinstance(slot_policy_updates, dict)
            else {}
        )
        if normalized_slot_index is not None and (
            guarded_primary_pass_allowed is not None or normalized_slot_policy_updates
        ):
            existing_slot_policy = (
                slot_failure_policy_state_by_slot.get(normalized_slot_index, {})
                if isinstance(
                    slot_failure_policy_state_by_slot.get(normalized_slot_index, {}),
                    dict,
                )
                else {}
            )
            merged_slot_policy = dict(existing_slot_policy)
            if guarded_primary_pass_allowed is not None:
                merged_slot_policy["guarded_primary_pass_allowed"] = bool(
                    guarded_primary_pass_allowed
                )
            merged_slot_policy.update(normalized_slot_policy_updates)
            slot_failure_policy_state_by_slot[normalized_slot_index] = merged_slot_policy

        grounding_unknown_rejections_by_slot = (
            state.get("grounding_unknown_rejections_by_slot", {})
            if isinstance(state.get("grounding_unknown_rejections_by_slot", {}), dict)
            else {}
        )
        state["grounding_unknown_rejections_by_slot"] = (
            grounding_unknown_rejections_by_slot
        )
        try:
            normalized_unknown_delta = int(grounding_unknown_rejection_delta or 0)
        except (TypeError, ValueError):
            normalized_unknown_delta = 0
        if normalized_slot_index is not None and normalized_unknown_delta:
            grounding_unknown_rejections_by_slot[normalized_slot_index] = (
                int(
                    grounding_unknown_rejections_by_slot.get(
                        normalized_slot_index,
                        0,
                    )
                    or 0
                )
                + normalized_unknown_delta
            )
        return state

    def _build_ideation_runtime_track_profile(
        self,
        *,
        slot_index: int,
        strategies: list[Dict[str, Any]] | None,
        finalized_hypotheses_by_slot: list[str | None] | None,
        slot_attempt_counts: list[int] | None,
        slot_failure_policy_state_by_slot: Dict[str, Any] | None,
        grounding_unknown_rejections_by_slot: Dict[str, Any] | None,
        accepted_drafts: list[Dict[str, Any]] | None = None,
        overflow_mode: bool = False,
    ) -> Dict[str, Any]:
        normalized_slot_index = max(0, int(slot_index))
        runtime_profile = dict(
            self._build_ideation_candidate_track_profile(
                normalized_slot_index,
                strategies,
            )
        )
        finalized_hypotheses = list(finalized_hypotheses_by_slot or [])
        attempt_counts = list(slot_attempt_counts or [])
        slot_failure_state = (
            slot_failure_policy_state_by_slot
            if isinstance(slot_failure_policy_state_by_slot, dict)
            else {}
        )
        grounding_unknown_rejections = (
            grounding_unknown_rejections_by_slot
            if isinstance(grounding_unknown_rejections_by_slot, dict)
            else {}
        )
        missing_prior_slots = [
            prior_slot
            for prior_slot in range(normalized_slot_index)
            if prior_slot >= len(finalized_hypotheses)
            or not str(finalized_hypotheses[prior_slot] or "").strip()
        ]
        missing_prior_slot = bool(missing_prior_slots)
        current_slot_attempt_count = (
            attempt_counts[normalized_slot_index]
            if normalized_slot_index < len(attempt_counts)
            else 0
        )
        guarded_primary_pass_allowed = (
            normalized_slot_index > 0
            and not overflow_mode
            and current_slot_attempt_count <= 1
            and missing_prior_slot
            and all(
                bool(
                    slot_failure_state.get(prior_slot, {}).get(
                        "guarded_primary_pass_allowed",
                        False,
                    )
                )
                for prior_slot in missing_prior_slots
            )
        )
        runtime_profile["construction_mode"] = "primary"
        runtime_profile["orthogonality_basis_missing"] = False
        if (
            normalized_slot_index > 0
            and missing_prior_slot
            and not guarded_primary_pass_allowed
        ):
            runtime_profile["construction_mode"] = "conservative_backfill"
            runtime_profile["orthogonality_basis_missing"] = True
            runtime_profile["policy_summary"] = (
                "Earlier candidate slots are still empty, so this slot must backfill "
                "with a conservative, benchmark-grounded candidate instead of assuming "
                "orthogonal exploration pressure."
            )
            runtime_profile["requirements"] = [
                "Earlier ideation slots remain unfilled. Backfill with a conservative, benchmark-grounded candidate rather than forcing orthogonality.",
                "Keep the mechanism delta narrow, the comparator explicit, and the MVP executable.",
                "Do not assume archive-driven orthogonal pressure or a distinct scientific lens until earlier slots are grounded.",
            ]
            runtime_profile["archive_orthogonal_pressure"] = "ignore_if_needed"
            runtime_profile["scientific_lens_mode"] = "none"
        elif guarded_primary_pass_allowed:
            runtime_profile["orthogonality_basis_missing"] = True
            runtime_profile["policy_summary"] = (
                str(runtime_profile.get("policy_summary", "") or "").strip()
                + " Preserve one guarded native-track pass because the earlier empty "
                "slot failed on filtered novelty grounding despite raw retrieval "
                "evidence."
            ).strip()
            runtime_profile["requirements"] = list(
                runtime_profile.get("requirements", [])
            ) + [
                "Treat this as one guarded native-track pass: stay benchmark-grounded, keep the comparator explicit, and do not broaden scope to compensate for the earlier filtered grounding miss.",
            ]
        orthogonal_unknown_failures = grounding_unknown_rejections.get(
            normalized_slot_index,
            0,
        )
        if (
            str(runtime_profile.get("track_id", "") or "").strip().lower()
            == "orthogonal"
            and overflow_mode
            and orthogonal_unknown_failures > 0
        ):
            runtime_profile["construction_mode"] = "conservative_backfill"
            runtime_profile["orthogonality_basis_missing"] = True
            runtime_profile["bounded_orthogonal_recovery"] = True
            runtime_profile["policy_summary"] = (
                "This orthogonal slot already failed on unresolved grounding, so the overflow pass must recover with a conservative, benchmark-grounded backfill."
            )
            runtime_profile["requirements"] = [
                "This overflow retry is a bounded orthogonal recovery pass, not a fresh unconstrained orthogonal leap.",
                "Keep the comparator and benchmark family explicit while normalizing terminology and concretizing the benchmark anchors.",
                "Do not assume archive-driven orthogonal pressure or a new scientific lens on this recovery pass.",
            ]
            runtime_profile["archive_orthogonal_pressure"] = "ignore_if_needed"
            runtime_profile["scientific_lens_mode"] = "none"
            runtime_profile["rescue_eligible"] = True
        if (
            str(runtime_profile.get("track_id", "") or "").strip().lower()
            == "wildcard"
            and overflow_mode
            and bool(
                slot_failure_state.get(normalized_slot_index, {}).get(
                    "wildcard_nearer_protocol_on_overflow",
                    False,
                )
            )
        ):
            runtime_profile["construction_mode"] = "conservative_backfill"
            runtime_profile["wildcard_nearer_protocol_on_overflow"] = True
            runtime_profile["policy_summary"] = (
                "This wildcard slot already failed on a distant task family with zero-hit Tier-D grounding, "
                "so the overflow pass must downgrade to the nearer benchmark-adjacent protocol."
            )
            runtime_profile["requirements"] = [
                "This overflow wildcard retry must stay in the nearer structure-prediction family instead of repeating the previous distant-task failure path.",
                "Keep the comparator explicit, preserve benchmark realism, and use mechanism variety rather than another task-family jump to create diversity.",
                "Do not retry the same zero-hit distant task family on this overflow pass.",
            ]
            runtime_profile["archive_orthogonal_pressure"] = "ignore_if_needed"
            runtime_profile["scientific_lens_mode"] = "none"
        target_state = self._resolve_ideation_target_mutation_family_state(
            accepted_drafts if isinstance(accepted_drafts, list) else [],
            strategy=runtime_profile.get("strategy", {}),
            track_profile=runtime_profile,
        )
        runtime_profile.update(target_state)
        return runtime_profile

    def _prepare_ideation_runtime_slot_state(
        self,
        accepted_drafts_by_slot: list[Dict[str, Any] | None],
        finalized_hypotheses_by_slot: list[str | None],
        slot_attempt_counts: list[int],
        side_effect_state: Dict[str, Any],
        rejected_draft_records: list[Dict[str, Any]],
        track_state_snapshots: list[Dict[str, Any]],
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        slot_index: int,
        overflow_mode: bool,
        literature_review: str,
        strategies: list[Dict[str, Any]] | None,
        stage_brief: Dict[str, Any] | None,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        archive_enabled: bool,
    ) -> Dict[str, Any]:
        slot_attempt_counts[slot_index] += 1
        self._apply_ideation_loop_side_effect_bookkeeping(
            side_effect_state,
            slot_index=slot_index,
            guarded_primary_pass_allowed=False,
        )
        slot_failure_policy_state_by_slot = (
            side_effect_state.get("slot_failure_policy_state_by_slot", {})
            if isinstance(side_effect_state.get("slot_failure_policy_state_by_slot", {}), dict)
            else {}
        )
        grounding_unknown_rejections_by_slot = (
            side_effect_state.get("grounding_unknown_rejections_by_slot", {})
            if isinstance(side_effect_state.get("grounding_unknown_rejections_by_slot", {}), dict)
            else {}
        )
        accepted_drafts = [
            draft for draft in accepted_drafts_by_slot if isinstance(draft, dict)
        ]
        track_profile = self._build_ideation_runtime_track_profile(
            slot_index=slot_index,
            strategies=strategies,
            finalized_hypotheses_by_slot=finalized_hypotheses_by_slot,
            slot_attempt_counts=slot_attempt_counts,
            slot_failure_policy_state_by_slot=slot_failure_policy_state_by_slot,
            grounding_unknown_rejections_by_slot=grounding_unknown_rejections_by_slot,
            accepted_drafts=accepted_drafts,
            overflow_mode=overflow_mode,
        )
        track_profile = self._apply_stage_brief_guardrails_to_track_profile(
            track_profile,
            stage_brief,
        )
        strategy = track_profile.get("strategy", {})
        scientific_lens = self._select_ideation_scientific_lens(
            accepted_drafts,
            track_profile=track_profile,
            literature_review=literature_review,
        )
        stable_frame = self._build_ideation_candidate_stable_frame(
            slot_index=slot_index,
            track_profile=track_profile,
            benchmark_contract_snapshot=benchmark_contract_snapshot,
            hypothesis_stage_brief=stage_brief,
            scientific_lens=scientific_lens,
            slot_policy_state=slot_failure_policy_state_by_slot.get(slot_index, {}),
        )
        track_profile["stable_frame"] = deepcopy(stable_frame)
        benchmark_contract = self._build_ideation_runtime_benchmark_contract(
            stage_brief,
            stable_frame,
        )
        archive_context = (
            self._build_ideation_archive_context(
                accepted_drafts,
                strategy=strategy,
                track_profile=track_profile,
                literature_review=literature_review,
                scientific_lens=scientific_lens,
            )
            if archive_enabled
            else ""
        )
        rejected_archive_context = (
            self._build_ideation_rejected_archive_context(
                rejected_draft_records,
                track_profile=track_profile,
            )
            if archive_enabled
            else ""
        )
        track_state_snapshot = {
            "slot_index": max(0, int(slot_index)),
            "slot_number": max(0, int(slot_index)) + 1,
            "slot_attempt": slot_attempt_counts[max(0, int(slot_index))],
            "phase": "overflow" if overflow_mode else "primary",
            "track_id": str(track_profile.get("track_id", "") or "").strip(),
            "construction_mode": str(
                track_profile.get("construction_mode", "") or ""
            ).strip(),
            "strategy_angle": str((strategy or {}).get("angle", "") or "").strip(),
            "scientific_lens": str(scientific_lens or "").strip(),
            "target_mutation_family": str(
                track_profile.get("target_mutation_family", "") or ""
            ).strip(),
            "target_mutation_family_enforcement_mode": str(
                track_profile.get("target_mutation_family_enforcement_mode", "") or ""
            ).strip(),
            "accepted_dominant_mutation_families": self._get_ideation_dominant_mutation_families(
                accepted_drafts
            ),
        }
        track_state_snapshots.append(track_state_snapshot)
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_track_state_snapshot",
            track_state_snapshot,
        )
        return {
            "accepted_drafts": accepted_drafts,
            "track_profile": track_profile,
            "strategy": strategy,
            "scientific_lens": scientific_lens,
            "stable_frame": stable_frame,
            "benchmark_contract": benchmark_contract,
            "archive_context": archive_context,
            "rejected_archive_context": rejected_archive_context,
            "track_state_snapshot": track_state_snapshot,
            "grounding_unknown_rejections_by_slot": grounding_unknown_rejections_by_slot,
            "slot_failure_policy_state_by_slot": slot_failure_policy_state_by_slot,
        }

    def _run_ideation_pre_grounding_orthogonal_sector_handoff(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft: Dict[str, Any] | None,
        track_profile: Dict[str, Any] | None,
        archive_context: str,
        benchmark_contract: str,
        benchmark_contract_snapshot: Dict[str, Any] | None,
        stable_frame: Dict[str, Any] | None,
        side_effect_state: Dict[str, Any],
        orthogonal_sector_repair_count: int,
        last_orthogonal_sector_alignment: Dict[str, Any] | None,
        rejected_draft_records: list[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        orthogonal_sector_plan = self._build_orthogonal_target_sector_repair_plan(
            draft=draft,
            track_profile=track_profile,
        )
        alignment_snapshot = (
            orthogonal_sector_plan.get("alignment_snapshot", {})
            if isinstance(orthogonal_sector_plan.get("alignment_snapshot", {}), dict)
            else {}
        )
        updated_alignment = (
            deepcopy(last_orthogonal_sector_alignment)
            if isinstance(last_orthogonal_sector_alignment, dict)
            else {}
        )
        if alignment_snapshot:
            updated_alignment = deepcopy(alignment_snapshot)
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_last_orthogonal_sector_alignment",
                alignment_snapshot,
            )
        if not bool(orthogonal_sector_plan.get("repair_allowed", False)):
            return {
                "continue_outer_loop": False,
                "draft": draft if isinstance(draft, dict) else {},
                "orthogonal_sector_repair_count": int(orthogonal_sector_repair_count or 0),
                "last_orthogonal_sector_alignment": updated_alignment,
            }

        print(
            colored(
                "[Ideation] Orthogonal draft missed the required target sector before grounding; scheduling one bounded sector realignment rewrite.",
                "cyan",
            )
        )
        repair_start = time.time()
        repaired_draft = self.generator.reflect_structured_draft(
            draft,
            domain=self.current_domain,
            novelty_grounding=(
                "ORTHOGONAL TARGET-SECTOR DIRECTIVE:\n"
                + str(orthogonal_sector_plan.get("guidance", "") or "").strip()
            ),
            archive_context=archive_context,
            benchmark_contract=benchmark_contract,
            round_idx=0,
        )
        self._accumulate_stage_duration(
            hypothesis_stage_metrics,
            "ideation_orthogonal_sector_realign",
            time.time() - repair_start,
        )
        updated_repair_count = int(orthogonal_sector_repair_count or 0) + 1

        if not isinstance(repaired_draft, dict) or not repaired_draft:
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                orthogonal_sector_rejection_delta=1,
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                draft,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason="target_sector_realign_invalid_draft",
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Orthogonal candidate rejected before grounding: sector realignment produced an empty or unparsable revision.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": draft if isinstance(draft, dict) else {},
                "orthogonal_sector_repair_count": updated_repair_count,
                "last_orthogonal_sector_alignment": updated_alignment,
            }

        if not self._structured_draft_has_critical_mvp_fields(repaired_draft):
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                orthogonal_sector_rejection_delta=1,
                missing_mvp_discard_delta=1,
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                repaired_draft,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason="target_sector_realign_missing_critical_mvp_fields",
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Orthogonal candidate rejected before grounding: sector realignment lost critical MVP fields.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": repaired_draft,
                "orthogonal_sector_repair_count": updated_repair_count,
                "last_orthogonal_sector_alignment": updated_alignment,
            }

        within_contract, contract_violation_reason = (
            self._structured_draft_matches_benchmark_contract(
                repaired_draft,
                benchmark_contract_snapshot,
                stable_frame,
            )
        )
        if not within_contract:
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                orthogonal_sector_rejection_delta=1,
                benchmark_contract_rejection_delta=1,
                benchmark_contract_violation_reason=contract_violation_reason,
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                repaired_draft,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason=(
                    "target_sector_realign_benchmark_contract_violation_"
                    f"{contract_violation_reason or 'unknown_reason'}"
                ),
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Orthogonal candidate rejected before grounding: sector realignment drifted off the benchmark contract.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": repaired_draft,
                "orthogonal_sector_repair_count": updated_repair_count,
                "last_orthogonal_sector_alignment": updated_alignment,
            }

        repaired_alignment_snapshot = self._evaluate_orthogonal_target_sector_alignment(
            repaired_draft,
            track_profile,
        )
        if repaired_alignment_snapshot:
            updated_alignment = deepcopy(repaired_alignment_snapshot)
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_last_orthogonal_sector_alignment",
                repaired_alignment_snapshot,
            )
        if (
            repaired_alignment_snapshot.get("enforcement_active", False)
            and not repaired_alignment_snapshot.get("aligned", True)
        ):
            self._apply_ideation_loop_side_effect_bookkeeping(
                side_effect_state,
                candidate_discard_delta=1,
                orthogonal_sector_rejection_delta=1,
            )
            rejected_record = self._build_ideation_rejected_draft_record(
                repaired_draft,
                rejection_stage="orthogonal_sector_enforcement",
                rejection_reason=(
                    "target_sector_mismatch_after_bounded_realign_"
                    f"{str(repaired_alignment_snapshot.get('violation_reason', '') or 'unknown_reason').strip()}"
                ),
            )
            if rejected_record and isinstance(rejected_draft_records, list):
                rejected_draft_records.append(rejected_record)
            print(
                colored(
                    "[Ideation] Orthogonal candidate rejected before grounding: bounded sector realignment still missed the required target sector.",
                    "yellow",
                )
            )
            return {
                "continue_outer_loop": True,
                "draft": repaired_draft,
                "orthogonal_sector_repair_count": updated_repair_count,
                "last_orthogonal_sector_alignment": updated_alignment,
            }

        return {
            "continue_outer_loop": False,
            "draft": repaired_draft,
            "orthogonal_sector_repair_count": updated_repair_count,
            "last_orthogonal_sector_alignment": updated_alignment,
        }

    def _reject_ideation_candidate_by_final_pool_diversity(
        self,
        draft: Dict[str, Any] | None,
        rejected_draft_records: list[Dict[str, Any]] | None,
        *,
        candidate_discard_count: int,
        final_pool_duplicate_rejection_count: int,
    ) -> tuple[int, int]:
        rejected_record = self._build_ideation_rejected_draft_record(
            draft,
            rejection_stage="final_pool_diversity",
            rejection_reason="semantic_duplicate_of_accepted_pool",
        )
        if rejected_record and isinstance(rejected_draft_records, list):
            rejected_draft_records.append(rejected_record)
        print(
            colored(
                "[Ideation] Candidate rejected by final pool diversity gate: near-duplicate of an already accepted candidate.",
                "yellow",
            )
        )
        return candidate_discard_count + 1, final_pool_duplicate_rejection_count + 1

    def _reject_ideation_candidate_by_preaccept_quality_floor(
        self,
        draft: Dict[str, Any] | None,
        rejected_draft_records: list[Dict[str, Any]] | None,
        *,
        preaccept_quality_rejection_count: int,
        failed_dimensions: list[str] | None = None,
    ) -> int:
        normalized_failed_dimensions = [
            str(item).strip()
            for item in (failed_dimensions or [])
            if str(item).strip()
        ]
        rejection_reason = "quality_floor_failed"
        if normalized_failed_dimensions:
            rejection_reason = (
                "quality_floor_failed_" + "_".join(normalized_failed_dimensions)
            )
        rejected_record = self._build_ideation_rejected_draft_record(
            draft,
            rejection_stage="preaccept_quality_gate",
            rejection_reason=rejection_reason,
        )
        if rejected_record and isinstance(rejected_draft_records, list):
            rejected_draft_records.append(rejected_record)
        print(
            colored(
                "[Ideation] Candidate rejected by pre-accept quality gate | "
                f"failed_dimensions={', '.join(normalized_failed_dimensions) or 'none'}",
                "yellow",
            )
        )
        return preaccept_quality_rejection_count + 1

    def _record_ideation_final_pool_shape_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        finalized_hypotheses: list[str] | None,
        accepted_drafts: list[Dict[str, Any]] | None,
        target_count: int,
    ) -> tuple[bool, int]:
        finalized_count = len(
            [
                item
                for item in (finalized_hypotheses or [])
                if str(item or "").strip()
            ]
        )
        archive_entries_used = len(
            [item for item in (accepted_drafts or []) if isinstance(item, dict)]
        )
        full_candidate_pool_achieved = finalized_count == max(1, int(target_count))
        unfilled_slot_count = max(0, int(target_count) - finalized_count)
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_finalized_count",
            finalized_count,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_archive_entries_used",
            archive_entries_used,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_full_candidate_pool_achieved",
            full_candidate_pool_achieved,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_unfilled_slot_count",
            unfilled_slot_count,
        )
        return full_candidate_pool_achieved, unfilled_slot_count

    def _record_ideation_attempt_budget_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        attempts_used: int,
        slot_attempt_budgets: list[int] | None,
        slot_attempt_counts: list[int] | None,
        overflow_attempt_budget: int,
        overflow_attempts_used: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_attempts_used",
            max(0, int(attempts_used)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_slot_attempt_budgets",
            list(slot_attempt_budgets or []),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_slot_attempt_counts",
            list(slot_attempt_counts or []),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_overflow_attempt_budget",
            max(0, int(overflow_attempt_budget)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_overflow_attempts_used",
            max(0, int(overflow_attempts_used)),
        )

    def _record_ideation_rollback_summary_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        best_state_rollback_count: int,
        last_best_state_rollback_reason: str,
        last_best_state_rollback_summary: str,
        last_best_state_rollback_snapshot: Dict[str, Any] | None,
        last_candidate_history_state_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_best_state_rollback_count",
            max(0, int(best_state_rollback_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_best_state_rollback_reason",
            str(last_best_state_rollback_reason or ""),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_best_state_rollback_summary",
            str(last_best_state_rollback_summary or ""),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_best_state_rollback_snapshot",
            (
                deepcopy(last_best_state_rollback_snapshot)
                if isinstance(last_best_state_rollback_snapshot, dict)
                else {}
            ),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_candidate_history_state_count",
            max(0, int(last_candidate_history_state_count)),
        )

    def _record_ideation_benchmark_contract_rejection_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        benchmark_contract_rejection_count: int,
        last_benchmark_contract_violation_reason: str,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_benchmark_contract_rejection_count",
            max(0, int(benchmark_contract_rejection_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_benchmark_contract_violation_reason",
            str(last_benchmark_contract_violation_reason or ""),
        )

    def _record_ideation_preaccept_summary_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        preaccept_candidate_count_checked: int,
        preaccept_validation_count: int,
        preaccept_pass_count: int,
        preaccept_quality_repair_count: int,
        preaccept_quality_repair_success_count: int,
        preaccept_quality_rejection_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_candidate_count_checked",
            max(0, int(preaccept_candidate_count_checked)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_validation_count",
            max(0, int(preaccept_validation_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_pass_count",
            max(0, int(preaccept_pass_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_quality_repair_count",
            max(0, int(preaccept_quality_repair_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_quality_repair_success_count",
            max(0, int(preaccept_quality_repair_success_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_preaccept_quality_rejection_count",
            max(0, int(preaccept_quality_rejection_count)),
        )

    def _record_ideation_grounding_rejection_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        grounding_unknown_count: int,
        grounding_rejection_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_grounding_unknown_count",
            max(0, int(grounding_unknown_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_grounding_rejection_count",
            max(0, int(grounding_rejection_count)),
        )

    def _record_ideation_rejected_guidance_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        rejected_archive_entry_count: int,
        rejected_guidance_injected_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_rejected_archive_entry_count",
            max(0, int(rejected_archive_entry_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_rejected_guidance_injected_count",
            max(0, int(rejected_guidance_injected_count)),
        )

    def _record_ideation_loop_summary_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        draft_parse_failures: int,
        track_state_snapshots: list[Dict[str, Any]] | None,
        orthogonal_sector_repair_count: int,
        orthogonal_sector_rejection_count: int,
        last_orthogonal_sector_alignment: str,
        reflection_rounds_used: int,
        track_rescue_count: int,
        anchor_track_repair_count: int,
        final_pool_duplicate_rejection_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_draft_parse_failures",
            max(0, int(draft_parse_failures)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_track_state_snapshots",
            list(track_state_snapshots or []),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_orthogonal_sector_repair_count",
            max(0, int(orthogonal_sector_repair_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_orthogonal_sector_rejection_count",
            max(0, int(orthogonal_sector_rejection_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_last_orthogonal_sector_alignment",
            str(last_orthogonal_sector_alignment or ""),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_reflection_rounds_used",
            max(0, int(reflection_rounds_used)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_track_rescue_count",
            max(0, int(track_rescue_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_anchor_track_repair_count",
            max(0, int(anchor_track_repair_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_final_pool_duplicate_rejection_count",
            max(0, int(final_pool_duplicate_rejection_count)),
        )

    def _record_ideation_high_overlap_discard_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        candidate_discard_count: int,
        high_overlap_discard_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_candidate_discard_count",
            max(0, int(candidate_discard_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_high_overlap_discard_count",
            max(0, int(high_overlap_discard_count)),
        )

    def _record_ideation_finalize_drift_discard_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        finalize_drift_discard_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_finalize_drift_discard_count",
            max(0, int(finalize_drift_discard_count)),
        )

    def _record_ideation_missing_mvp_discard_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        missing_mvp_discard_count: int,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_missing_mvp_discard_count",
            max(0, int(missing_mvp_discard_count)),
        )

    def _record_ideation_pool_outcome_metrics(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        structured_count: int,
        supplement_count: int,
        deficit_after_structured: int,
        supplement_invoked: bool,
        final_count: int,
        outcome_type: str,
        supplement_duplicate_rejection_count: int = 0,
    ) -> None:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_structured_hypothesis_count",
            max(0, int(structured_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_legacy_supplement_hypothesis_count",
            max(0, int(supplement_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_remaining_deficit_after_structured",
            max(0, int(deficit_after_structured)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_legacy_supplement_invoked",
            bool(supplement_invoked),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_legacy_supplement_duplicate_rejection_count",
            max(0, int(supplement_duplicate_rejection_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_final_hypothesis_count",
            max(0, int(final_count)),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_final_pool_outcome",
            str(outcome_type or "").strip() or "unknown",
        )

    def _finalize_ideation_loop_pool_bookkeeping(
        self,
        accepted_drafts_by_slot: list[Dict[str, Any] | None],
        finalized_hypotheses_by_slot: list[str | None],
        hypothesis_stage_metrics: Dict[str, Any],
        pool_state: Dict[str, Any],
        *,
        target_count: int,
        max_attempts: int,
        overflow_attempt_budget: int,
    ) -> tuple[str | None, str]:
        accepted_drafts = [
            draft for draft in accepted_drafts_by_slot if isinstance(draft, dict)
        ]
        finalized_hypotheses = [
            finalized_text
            for finalized_text in finalized_hypotheses_by_slot
            if str(finalized_text or "").strip()
        ]
        full_candidate_pool_achieved, _ = self._record_ideation_final_pool_shape_metrics(
            hypothesis_stage_metrics,
            finalized_hypotheses=finalized_hypotheses,
            accepted_drafts=accepted_drafts,
            target_count=target_count,
        )

        self._record_ideation_attempt_budget_metrics(
            hypothesis_stage_metrics,
            attempts_used=int(pool_state.get("attempts_used", 0) or 0),
            slot_attempt_budgets=list(pool_state.get("slot_attempt_budgets", []) or []),
            slot_attempt_counts=list(pool_state.get("slot_attempt_counts", []) or []),
            overflow_attempt_budget=max(0, int(overflow_attempt_budget)),
            overflow_attempts_used=int(pool_state.get("overflow_attempts_used", 0) or 0),
        )
        self._record_ideation_grounding_rejection_metrics(
            hypothesis_stage_metrics,
            grounding_unknown_count=int(
                pool_state.get("grounding_unknown_count", 0) or 0
            ),
            grounding_rejection_count=int(
                pool_state.get("grounding_rejection_count", 0) or 0
            ),
        )
        self._record_ideation_rejected_guidance_metrics(
            hypothesis_stage_metrics,
            rejected_archive_entry_count=len(
                list(pool_state.get("rejected_draft_records", []) or [])
            ),
            rejected_guidance_injected_count=int(
                pool_state.get("rejected_guidance_injected_count", 0) or 0
            ),
        )
        self._record_ideation_preaccept_summary_metrics(
            hypothesis_stage_metrics,
            preaccept_candidate_count_checked=int(
                pool_state.get("preaccept_candidate_count_checked", 0) or 0
            ),
            preaccept_validation_count=int(
                pool_state.get("preaccept_validation_count", 0) or 0
            ),
            preaccept_pass_count=int(pool_state.get("preaccept_pass_count", 0) or 0),
            preaccept_quality_repair_count=int(
                pool_state.get("preaccept_quality_repair_count", 0) or 0
            ),
            preaccept_quality_repair_success_count=int(
                pool_state.get("preaccept_quality_repair_success_count", 0) or 0
            ),
            preaccept_quality_rejection_count=int(
                pool_state.get("preaccept_quality_rejection_count", 0) or 0
            ),
        )
        self._record_ideation_rollback_summary_metrics(
            hypothesis_stage_metrics,
            best_state_rollback_count=int(
                pool_state.get("best_state_rollback_count", 0) or 0
            ),
            last_best_state_rollback_reason=str(
                pool_state.get("last_best_state_rollback_reason", "") or ""
            ),
            last_best_state_rollback_summary=str(
                pool_state.get("last_best_state_rollback_summary", "") or ""
            ),
            last_best_state_rollback_snapshot=pool_state.get(
                "last_best_state_rollback_snapshot", {}
            ),
            last_candidate_history_state_count=int(
                pool_state.get("last_candidate_history_state_count", 0) or 0
            ),
        )
        self._record_ideation_loop_summary_metrics(
            hypothesis_stage_metrics,
            draft_parse_failures=int(pool_state.get("draft_parse_failures", 0) or 0),
            track_state_snapshots=list(
                pool_state.get("track_state_snapshots", []) or []
            ),
            orthogonal_sector_repair_count=int(
                pool_state.get("orthogonal_sector_repair_count", 0) or 0
            ),
            orthogonal_sector_rejection_count=int(
                pool_state.get("orthogonal_sector_rejection_count", 0) or 0
            ),
            last_orthogonal_sector_alignment=pool_state.get(
                "last_orthogonal_sector_alignment", {}
            ),
            reflection_rounds_used=int(
                pool_state.get("reflection_rounds_used", 0) or 0
            ),
            track_rescue_count=int(pool_state.get("track_rescue_count", 0) or 0),
            anchor_track_repair_count=int(
                pool_state.get("anchor_track_repair_count", 0) or 0
            ),
            final_pool_duplicate_rejection_count=int(
                pool_state.get("final_pool_duplicate_rejection_count", 0) or 0
            ),
        )
        self._record_ideation_high_overlap_discard_metrics(
            hypothesis_stage_metrics,
            candidate_discard_count=int(
                pool_state.get("candidate_discard_count", 0) or 0
            ),
            high_overlap_discard_count=int(
                pool_state.get("high_overlap_discard_count", 0) or 0
            ),
        )
        self._record_ideation_benchmark_contract_rejection_metrics(
            hypothesis_stage_metrics,
            benchmark_contract_rejection_count=int(
                pool_state.get("benchmark_contract_rejection_count", 0) or 0
            ),
            last_benchmark_contract_violation_reason=str(
                pool_state.get("last_benchmark_contract_violation_reason", "") or ""
            ),
        )
        self._record_ideation_finalize_drift_discard_metrics(
            hypothesis_stage_metrics,
            finalize_drift_discard_count=int(
                pool_state.get("finalize_drift_discard_count", 0) or 0
            ),
        )
        self._record_ideation_missing_mvp_discard_metrics(
            hypothesis_stage_metrics,
            missing_mvp_discard_count=int(
                pool_state.get("missing_mvp_discard_count", 0) or 0
            ),
        )
        self._populate_ideation_preaccept_quality_metrics(hypothesis_stage_metrics)
        print(
            colored(
                "[Ideation] Loop summary | "
                f"attempts={int(pool_state.get('attempts_used', 0) or 0)}/{max_attempts} | "
                f"accepted={len(finalized_hypotheses)}/{target_count} | "
                f"overflow={int(pool_state.get('overflow_attempts_used', 0) or 0)}/{overflow_attempt_budget} | "
                f"reflections={int(pool_state.get('reflection_rounds_used', 0) or 0)} | "
                f"orthogonal_sector_repairs={int(pool_state.get('orthogonal_sector_repair_count', 0) or 0)} | "
                f"rescues={int(pool_state.get('track_rescue_count', 0) or 0)} | "
                f"anchor_repairs={int(pool_state.get('anchor_track_repair_count', 0) or 0)} | "
                f"discards={int(pool_state.get('candidate_discard_count', 0) or 0)}",
                "cyan",
            )
        )

        if not finalized_hypotheses:
            print(
                colored(
                    "[Ideation] Candidate pool incomplete after slot budgets and overflow attempts; no accepted candidates are available to return.",
                    "yellow",
                )
            )
            return None, "ideation_failed"
        rendered_output = self._render_generation_output_from_hypotheses(
            finalized_hypotheses
        )
        if not rendered_output:
            return None, "ideation_failed"
        if not full_candidate_pool_achieved:
            print(
                colored(
                    "[Ideation] Candidate pool incomplete after slot budgets and overflow attempts; returning the accepted partial pool.",
                    "yellow",
                )
            )
        return rendered_output, "success"

    def _finalize_ideation_generation_pool_outcome(
        self,
        hypothesis_stage_metrics: Dict[str, Any],
        *,
        hypotheses: list[str],
        domain_focused_prompt: str,
        generation_strategy: str,
        scaffold_fallback_used: bool,
        structured_count: int,
        supplement_count: int,
        deficit_after_structured: int,
        supplement_invoked: bool,
        supplement_duplicate_rejection_count: int = 0,
        outcome_type: str,
        final_gen_error: str = "success",
    ) -> tuple[str | None, str, str]:
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "generation_strategy",
            generation_strategy,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_scaffold_fallback_used",
            bool(scaffold_fallback_used),
        )
        self._record_ideation_pool_outcome_metrics(
            hypothesis_stage_metrics,
            structured_count=structured_count,
            supplement_count=supplement_count,
            deficit_after_structured=deficit_after_structured,
            supplement_invoked=supplement_invoked,
            final_count=len(hypotheses),
            outcome_type=outcome_type,
            supplement_duplicate_rejection_count=supplement_duplicate_rejection_count,
        )
        rendered_output = self._render_generation_output_from_hypotheses(hypotheses)
        if rendered_output:
            return rendered_output, "success", domain_focused_prompt
        return None, str(final_gen_error or "").strip() or "unknown", domain_focused_prompt

    def _summarize_ideation_draft_log_line(
        self,
        draft_payload: Dict[str, Any] | None,
    ) -> str:
        draft_data = draft_payload if isinstance(draft_payload, dict) else {}
        title = str(draft_data.get("title", "") or "").strip() or "untitled"
        baseline = (
            str(draft_data.get("primary_baseline", "") or "").strip() or "n/a"
        )
        mechanism_tags = [
            str(item).strip()
            for item in draft_data.get("mechanism_tags", [])
            if str(item).strip()
        ]
        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        task_name = str(benchmark_plan.get("task", "") or "").strip() or "n/a"
        dataset_name = (
            str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip() or "n/a"
        )
        metric_name = str(benchmark_plan.get("metric", "") or "").strip() or "n/a"
        scientific_story_present = bool(
            str(draft_data.get("scientific_story", "") or "").strip()
        )
        mechanism_text = ", ".join(mechanism_tags[:3]) if mechanism_tags else "n/a"
        return (
            f"title={title} | baseline={baseline} | mechanisms={mechanism_text} | "
            f"benchmark={task_name}/{dataset_name}/{metric_name} | "
            f"scientific_story={'yes' if scientific_story_present else 'no'}"
        )

    def _structured_draft_has_critical_mvp_fields(
        self,
        draft: Dict[str, Any] | None,
    ) -> bool:
        if not isinstance(draft, dict):
            return False

        required_scalars = (
            "title",
            "short_hypothesis",
            "primary_baseline",
            "related_work_boundary",
            "falsifiability_test",
            "compute_budget_risk",
            "mvp_scope",
        )
        if not all(str(draft.get(field_name, "") or "").strip() for field_name in required_scalars):
            return False

        implementation_diff = draft.get("implementation_diff", [])
        mechanism_tags = draft.get("mechanism_tags", [])
        if not isinstance(implementation_diff, list) or not any(str(item).strip() for item in implementation_diff):
            return False
        if not isinstance(mechanism_tags, list) or not any(str(item).strip() for item in mechanism_tags):
            return False

        benchmark_plan = draft.get("benchmark_plan", {})
        if not isinstance(benchmark_plan, dict):
            return False
        dataset_name = str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip()
        metric_name = str(benchmark_plan.get("metric", "") or "").strip()
        return bool(dataset_name and metric_name)

    def _is_high_overlap_grounding_report(
        self,
        grounding_report: Dict[str, Any] | None,
    ) -> bool:
        report = grounding_report if isinstance(grounding_report, dict) else {}
        novelty_risk = str(report.get("novelty_risk", "") or "").strip().lower()
        return novelty_risk == "high"

    def _should_discard_after_finalize_drift(
        self,
        finalize_metadata: Dict[str, Any] | None,
    ) -> bool:
        metadata = finalize_metadata if isinstance(finalize_metadata, dict) else {}
        return bool(
            metadata.get("semantic_drift_detected", False)
            and metadata.get("fallback_used", False)
        )

    def _build_final_pool_diversity_signature(
        self,
        draft: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        draft_data = draft if isinstance(draft, dict) else {}
        benchmark_plan = (
            draft_data.get("benchmark_plan", {})
            if isinstance(draft_data.get("benchmark_plan", {}), dict)
            else {}
        )
        mechanism_families = {
            str(item).strip().lower()
            for item in self._infer_ideation_mutation_families(draft_data)
            if str(item).strip()
        }
        return {
            "baseline_family": self._normalize_ideation_contract_token(
                draft_data.get("primary_baseline", "")
            ),
            "task_family": self._normalize_ideation_contract_token(
                benchmark_plan.get("task", "")
            ),
            "dataset_family": self._normalize_ideation_contract_token(
                benchmark_plan.get("dataset_or_benchmark", "")
            ),
            "metric_family": self._normalize_ideation_metric_family(
                benchmark_plan.get("metric", "")
            ),
            "dominant_mutation_family": str(
                self._infer_ideation_dominant_mutation_family(draft_data) or ""
            ).strip().lower(),
            "mechanism_families": mechanism_families,
            "mechanism_tags": {
                self._normalize_ideation_contract_token(item)
                for item in draft_data.get("mechanism_tags", [])
                if str(item).strip()
            }
            if isinstance(draft_data.get("mechanism_tags", []), list)
            else set(),
        }

    def _is_structurally_duplicate_in_final_pool(
        self,
        candidate_draft: Dict[str, Any] | None,
        accepted_drafts: list[Dict[str, Any] | None],
    ) -> bool:
        candidate_signature = self._build_final_pool_diversity_signature(
            candidate_draft
        )
        if not all(
            candidate_signature.get(key, "")
            for key in ("task_family", "dataset_family", "metric_family")
        ):
            return False

        candidate_baseline = str(
            candidate_signature.get("baseline_family", "") or ""
        ).strip()
        candidate_dominant_family = str(
            candidate_signature.get("dominant_mutation_family", "") or ""
        ).strip()
        candidate_family_set = set(
            candidate_signature.get("mechanism_families", set()) or set()
        )
        candidate_tag_set = {
            str(item).strip()
            for item in candidate_signature.get("mechanism_tags", set()) or set()
            if str(item).strip()
        }
        generic_mechanism_tags = {"adapter", "module", "component", "baseline"}
        candidate_specific_tag_set = candidate_tag_set - generic_mechanism_tags

        for accepted_draft in accepted_drafts or []:
            accepted_signature = self._build_final_pool_diversity_signature(
                accepted_draft
            )
            same_benchmark_neighborhood = all(
                candidate_signature.get(key, "") == accepted_signature.get(key, "")
                and str(candidate_signature.get(key, "") or "").strip()
                for key in ("task_family", "dataset_family", "metric_family")
            )
            if not same_benchmark_neighborhood:
                continue

            accepted_baseline = str(
                accepted_signature.get("baseline_family", "") or ""
            ).strip()
            if (
                candidate_baseline
                and accepted_baseline
                and candidate_baseline != accepted_baseline
            ):
                continue

            accepted_dominant_family = str(
                accepted_signature.get("dominant_mutation_family", "") or ""
            ).strip()
            accepted_family_set = set(
                accepted_signature.get("mechanism_families", set()) or set()
            )
            accepted_tag_set = {
                str(item).strip()
                for item in accepted_signature.get("mechanism_tags", set()) or set()
                if str(item).strip()
            }
            accepted_specific_tag_set = accepted_tag_set - generic_mechanism_tags

            same_dominant_family = bool(candidate_dominant_family) and (
                candidate_dominant_family == accepted_dominant_family
            )
            same_mechanism_family_set = bool(candidate_family_set) and (
                candidate_family_set == accepted_family_set
            )
            same_specific_tag_neighborhood = bool(candidate_specific_tag_set) and bool(
                candidate_specific_tag_set & accepted_specific_tag_set
            )
            if (
                same_specific_tag_neighborhood
                and (same_dominant_family or same_mechanism_family_set)
            ):
                return True

        return False

    def _is_semantically_duplicate_in_final_pool(
        self,
        candidate_hypothesis: str,
        accepted_hypotheses: list[str],
    ) -> bool:
        candidate_text = str(candidate_hypothesis or "").strip()
        accepted_texts = [
            str(item or "").strip()
            for item in accepted_hypotheses
            if str(item or "").strip()
        ]
        if not candidate_text or not accepted_texts:
            return False

        similarity_checker = getattr(self.generator, "_is_semantically_similar", None)
        if not callable(similarity_checker):
            return False

        try:
            return bool(similarity_checker(candidate_text, accepted_texts))
        except TypeError:
            return False

    def _supports_structured_ideation_loop(self) -> bool:
        for method_name in (
            "generate_structured_draft",
            "reflect_structured_draft",
            "finalize_structured_draft",
        ):
            if not callable(getattr(self.generator, method_name, None)):
                return False
        return callable(getattr(self.librarian, "ground_structured_draft_novelty", None))

    def _generate_initial_hypotheses_with_ideation_loop(
        self,
        *,
        original_goal: str,
        goal: str = "",
        literature_review: str,
        hypothesis_memory_context: str,
        benchmark_evidence_bundle: Dict[str, Any] | None,
        hypothesis_stage_metrics: dict,
        include_benchmark_contract: bool,
    ) -> tuple[str | None, str, str]:
        generation_literature_context, hypothesis_stage_brief = self._build_generation_literature_context(
            original_goal=original_goal,
            goal=goal,
            literature_review=literature_review,
            hypothesis_memory_context=hypothesis_memory_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
            include_benchmark_contract=include_benchmark_contract,
        )
        domain_focused_prompt = self.domain_adapter.generate_domain_focused_prompt(
            goal or original_goal,
            generation_literature_context,
            self.current_domain,
        )
        benchmark_contract = ""
        if include_benchmark_contract:
            benchmark_contract = (
                hypothesis_stage_brief.get("benchmark_frame", {})
                if isinstance(hypothesis_stage_brief.get("benchmark_frame", {}), dict)
                else {}
            ).get("benchmark_contract_text", "")
        benchmark_contract_snapshot = (
            self._build_ideation_benchmark_contract_snapshot(benchmark_evidence_bundle)
            if include_benchmark_contract
            else {}
        )

        strategy_loader = getattr(self.generator, "_get_diversity_strategies", None)
        strategies = strategy_loader() if callable(strategy_loader) else []
        if not isinstance(strategies, list) or not strategies:
            strategies = [
                {
                    "angle": "general",
                    "description": "Use a materially distinct mechanism.",
                    "focus": "Avoid repeating prior accepted ideas.",
                }
            ]

        target_count = max(1, int(HypothesisConfig.CANDIDATE_COUNT))
        raw_slot_attempt_budgets = HypothesisConfig.IDEATION_SLOT_ATTEMPT_BUDGETS
        slot_attempt_budgets: list[int] = []
        if isinstance(raw_slot_attempt_budgets, (list, tuple)):
            raw_budget_values = list(raw_slot_attempt_budgets)
        else:
            raw_budget_values = [raw_slot_attempt_budgets]
        for item in raw_budget_values:
            try:
                slot_attempt_budgets.append(max(1, int(item)))
            except (TypeError, ValueError):
                continue
        if not slot_attempt_budgets:
            slot_attempt_budgets = [1]
        if len(slot_attempt_budgets) < target_count:
            slot_attempt_budgets.extend(
                [slot_attempt_budgets[-1]] * (target_count - len(slot_attempt_budgets))
            )
        slot_attempt_budgets = slot_attempt_budgets[:target_count]
        overflow_attempt_budget = max(
            0,
            int(HypothesisConfig.IDEATION_OVERFLOW_ATTEMPTS),
        )
        max_attempts = sum(slot_attempt_budgets) + overflow_attempt_budget
        reflection_rounds = max(0, int(HypothesisConfig.IDEATION_REFLECTION_ROUNDS))
        archive_enabled = bool(HypothesisConfig.IDEATION_ARCHIVE_ENABLED)
        require_grounding = bool(HypothesisConfig.IDEATION_FINALIZE_REQUIRE_GROUNDING)
        preaccept_quality_gate_enabled = bool(
            HypothesisConfig.IDEATION_PREACCEPT_QUALITY_GATE_ENABLED
        )
        preaccept_repair_rounds = max(
            0,
            int(HypothesisConfig.IDEATION_PREACCEPT_REPAIR_ROUNDS),
        )

        accepted_drafts_by_slot: list[Dict[str, Any] | None] = [None] * target_count
        finalized_hypotheses_by_slot: list[str | None] = [None] * target_count
        rejected_draft_records: list[Dict[str, Any]] = []
        slot_attempt_counts = [0] * target_count
        attempts_used = 0
        overflow_attempts_used = 0
        draft_parse_failures = 0
        grounding_unknown_count = 0
        rejected_guidance_injected_count = 0
        preaccept_candidate_count_checked = 0
        preaccept_validation_count = 0
        preaccept_pass_count = 0
        preaccept_quality_repair_count = 0
        preaccept_quality_repair_success_count = 0
        preaccept_quality_rejection_count = 0
        best_state_rollback_count = 0
        last_best_state_rollback_reason = ""
        last_best_state_rollback_summary = ""
        last_best_state_rollback_snapshot: Dict[str, Any] = {}
        last_candidate_history_state_count = 0
        track_state_snapshots: list[Dict[str, Any]] = []
        orthogonal_sector_repair_count = 0
        last_orthogonal_sector_alignment: Dict[str, Any] = {}
        reflection_rounds_used = 0
        track_rescue_count = 0
        anchor_track_repair_count = 0
        final_pool_duplicate_rejection_count = 0
        side_effect_state = self._initialize_ideation_loop_side_effect_state()
        grounding_unknown_rejections_by_slot = side_effect_state[
            "grounding_unknown_rejections_by_slot"
        ]
        slot_failure_policy_state_by_slot = side_effect_state[
            "slot_failure_policy_state_by_slot"
        ]

        def _summarize_draft_log_line(draft_payload: Dict[str, Any] | None) -> str:
            draft_data = draft_payload if isinstance(draft_payload, dict) else {}
            title = str(draft_data.get("title", "") or "").strip() or "untitled"
            baseline = str(draft_data.get("primary_baseline", "") or "").strip() or "n/a"
            mechanism_tags = [
                str(item).strip()
                for item in draft_data.get("mechanism_tags", [])
                if str(item).strip()
            ]
            benchmark_plan = (
                draft_data.get("benchmark_plan", {})
                if isinstance(draft_data.get("benchmark_plan", {}), dict)
                else {}
            )
            task_name = str(benchmark_plan.get("task", "") or "").strip() or "n/a"
            dataset_name = (
                str(benchmark_plan.get("dataset_or_benchmark", "") or "").strip() or "n/a"
            )
            metric_name = str(benchmark_plan.get("metric", "") or "").strip() or "n/a"
            scientific_story_present = bool(
                str(draft_data.get("scientific_story", "") or "").strip()
            )
            mechanism_text = ", ".join(mechanism_tags[:3]) if mechanism_tags else "n/a"
            return (
                f"title={title} | baseline={baseline} | mechanisms={mechanism_text} | "
                f"benchmark={task_name}/{dataset_name}/{metric_name} | "
                f"scientific_story={'yes' if scientific_story_present else 'no'}"
            )

        def _append_rejected_draft_record(
            draft_payload: Dict[str, Any] | None,
            *,
            rejection_stage: str,
            rejection_reason: str,
        ) -> None:
            rejected_record = self._build_ideation_rejected_draft_record(
                draft_payload,
                rejection_stage=rejection_stage,
                rejection_reason=rejection_reason,
            )
            if rejected_record:
                rejected_draft_records.append(rejected_record)

        current_slot_index = 0
        while attempts_used < max_attempts:
            finalized_count = sum(
                1
                for item in finalized_hypotheses_by_slot
                if str(item or "").strip()
            )
            if finalized_count >= target_count:
                break

            slot_selection = self._select_ideation_runtime_slot(
                finalized_hypotheses_by_slot,
                slot_attempt_counts,
                slot_attempt_budgets,
                current_slot_index=current_slot_index,
                overflow_attempts_used=overflow_attempts_used,
                overflow_attempt_budget=overflow_attempt_budget,
                target_count=target_count,
            )
            current_slot_index = slot_selection["current_slot_index"]
            overflow_attempts_used = slot_selection["overflow_attempts_used"]
            if not slot_selection["selected"]:
                break
            slot_index = slot_selection["slot_index"]
            overflow_mode = slot_selection["overflow_mode"]

            runtime_state = self._prepare_ideation_runtime_slot_state(
                accepted_drafts_by_slot,
                finalized_hypotheses_by_slot,
                slot_attempt_counts,
                side_effect_state,
                rejected_draft_records,
                track_state_snapshots,
                hypothesis_stage_metrics,
                slot_index=slot_index,
                overflow_mode=overflow_mode,
                literature_review=generation_literature_context,
                strategies=strategies,
                stage_brief=hypothesis_stage_brief,
                benchmark_contract_snapshot=benchmark_contract_snapshot,
                archive_enabled=archive_enabled,
            )
            accepted_drafts = runtime_state["accepted_drafts"]
            track_profile = runtime_state["track_profile"]
            strategy = runtime_state["strategy"]
            scientific_lens = runtime_state["scientific_lens"]
            stable_frame = runtime_state["stable_frame"]
            runtime_benchmark_contract = runtime_state["benchmark_contract"]
            archive_context = runtime_state["archive_context"]
            rejected_archive_context = runtime_state["rejected_archive_context"]
            if rejected_archive_context:
                rejected_guidance_injected_count += 1
            print(
                colored(
                    "[Ideation] "
                    f"slot {slot_index + 1}/{target_count} "
                    f"(slot_attempt {slot_attempt_counts[slot_index]}/{slot_attempt_budgets[slot_index]}) | "
                    f"phase={'overflow' if overflow_mode else 'primary'} | "
                    f"global_attempt {attempts_used + 1}/{max_attempts} | "
                    f"track={track_profile.get('track_id', 'unknown')} | "
                    f"mode={track_profile.get('construction_mode', 'primary')} | "
                    f"strategy={strategy.get('angle', 'general')} | "
                    f"scientific_lens={scientific_lens or 'none'} | "
                    f"rescue_eligible={'yes' if self._is_track_aware_rescue_eligible(track_profile) else 'no'}",
                    "cyan",
                )
            )

            draft_start = time.time()
            draft = self.generator.generate_structured_draft(
                original_goal,
                domain_focused_prompt,
                strategy=strategy,
                archive_context=archive_context,
                negative_guidance_context=rejected_archive_context,
                benchmark_contract=runtime_benchmark_contract,
                track_profile=track_profile,
            )
            self._accumulate_stage_duration(
                hypothesis_stage_metrics,
                "ideation_draft_generation",
                time.time() - draft_start,
            )
            attempts_used += 1
            if not isinstance(draft, dict) or not draft:
                draft_parse_failures += 1
                print(
                    colored(
                        "[Ideation] Draft discarded before grounding: empty or unparsable structured draft.",
                        "yellow",
                    )
                )
                continue
            if not self._structured_draft_has_critical_mvp_fields(draft):
                self._apply_ideation_loop_side_effect_bookkeeping(
                    side_effect_state,
                    candidate_discard_delta=1,
                    missing_mvp_discard_delta=1,
                )
                _append_rejected_draft_record(
                    draft,
                    rejection_stage="draft_validation",
                    rejection_reason="missing_critical_mvp_fields",
                )
                print(
                    colored(
                        "[Ideation] Draft discarded before grounding: missing critical MVP fields.",
                        "yellow",
                    )
                )
                continue
            within_contract, contract_violation_reason = (
                self._structured_draft_matches_benchmark_contract(
                    draft,
                    benchmark_contract_snapshot,
                    stable_frame,
                )
            )
            if not within_contract:
                contract_rescue = self._attempt_anchor_first_pass_contract_rescue(
                    hypothesis_stage_metrics,
                    draft=draft,
                    violation_reason=contract_violation_reason,
                    track_profile=track_profile,
                    benchmark_contract=runtime_benchmark_contract,
                    benchmark_contract_snapshot=benchmark_contract_snapshot,
                    stable_frame=stable_frame,
                    archive_context=archive_context,
                    slot_attempt_count=slot_attempt_counts[slot_index],
                    overflow_mode=overflow_mode,
                )
                if contract_rescue["attempted"]:
                    print(
                        colored(
                            "[Ideation] Anchor contract rescue attempted | "
                            f"violation={contract_violation_reason or 'unknown_reason'} | "
                            f"mode={str(contract_rescue.get('attempt_mode', '') or 'unknown')}",
                            "cyan",
                        )
                    )
                    self._record_anchor_contract_rescue_outcome(
                        hypothesis_stage_metrics,
                        attempted=True,
                        rescued=bool(contract_rescue.get("rescued", False)),
                        violation_reason=contract_violation_reason,
                        failure_reason=str(
                            contract_rescue.get("failure_reason", "")
                            or contract_rescue.get("violation_reason", "")
                            or contract_violation_reason
                        ).strip(),
                        fallback_used=bool(
                            contract_rescue.get("fallback_used", False)
                        ),
                    )
                    track_rescue_count += 1
                    draft = (
                        contract_rescue["draft"]
                        if isinstance(contract_rescue.get("draft"), dict)
                        else draft
                    )
                    if contract_rescue["rescued"]:
                        print(
                            colored(
                                "[Ideation] Anchor first-pass contract rescue repaired pre-grounding text drift without changing the bounded family contract. "
                                f"(fallback_used={'yes' if contract_rescue.get('fallback_used', False) else 'no'})",
                                "cyan",
                            )
                        )
                        within_contract = True
                    else:
                        contract_violation_reason = str(
                            contract_rescue.get("violation_reason", "")
                            or contract_violation_reason
                        ).strip()
                        print(
                            colored(
                                "[Ideation] Anchor contract rescue failed | "
                                f"reason={contract_violation_reason or 'unknown_reason'} | "
                                f"fallback_used={'yes' if contract_rescue.get('fallback_used', False) else 'no'}",
                                "yellow",
                            )
                        )
            if not within_contract:
                self._apply_ideation_loop_side_effect_bookkeeping(
                    side_effect_state,
                    candidate_discard_delta=1,
                    benchmark_contract_rejection_delta=1,
                    benchmark_contract_violation_reason=contract_violation_reason,
                )
                _append_rejected_draft_record(
                    draft,
                    rejection_stage="draft_contract_validation",
                    rejection_reason=(
                        "benchmark_contract_violation_"
                        f"{contract_violation_reason or 'unknown_reason'}"
                    ),
                )
                print(
                    colored(
                        "[Ideation] Draft discarded before grounding: "
                        f"benchmark contract violation ({contract_violation_reason or 'unknown_reason'}).",
                        "yellow",
                    )
                )
                continue
            orthogonal_sector_handoff = (
                self._run_ideation_pre_grounding_orthogonal_sector_handoff(
                    hypothesis_stage_metrics,
                    draft=draft,
                    track_profile=track_profile,
                    archive_context=archive_context,
                    benchmark_contract=runtime_benchmark_contract,
                    benchmark_contract_snapshot=benchmark_contract_snapshot,
                    stable_frame=stable_frame,
                    side_effect_state=side_effect_state,
                    orthogonal_sector_repair_count=orthogonal_sector_repair_count,
                    last_orthogonal_sector_alignment=last_orthogonal_sector_alignment,
                    rejected_draft_records=rejected_draft_records,
                )
            )
            draft = orthogonal_sector_handoff["draft"]
            orthogonal_sector_repair_count = orthogonal_sector_handoff[
                "orthogonal_sector_repair_count"
            ]
            last_orthogonal_sector_alignment = orthogonal_sector_handoff[
                "last_orthogonal_sector_alignment"
            ]
            if orthogonal_sector_handoff["continue_outer_loop"]:
                continue
            print(colored(f"[Ideation] Draft ready | {_summarize_draft_log_line(draft)}", "blue"))

            grounding_start = time.time()
            grounding_report = self.librarian.ground_structured_draft_novelty(
                draft,
                top_k=HypothesisConfig.IDEATION_GROUNDING_TOP_K,
                domain=self.current_domain,
            )
            grounding_report = self._annotate_ideation_evidence_tier(grounding_report)
            self._accumulate_stage_duration(
                hypothesis_stage_metrics,
                "ideation_grounding",
                time.time() - grounding_start,
            )
            rescue_entry_handoff = (
                self._run_ideation_initial_grounding_rescue_entry_handoff(
                    hypothesis_stage_metrics,
                    draft=draft,
                    grounding_report=grounding_report,
                    track_profile=track_profile,
                    reflection_rounds=reflection_rounds,
                )
            )
            rescue_plan = rescue_entry_handoff["rescue_plan"]
            rescue_round_budget = rescue_entry_handoff["rescue_round_budget"]
            rescue_builder = getattr(
                self.librarian,
                "build_structured_draft_track_rescue_plan",
                None,
            )
            post_entry_bootstrap = (
                self._run_ideation_initial_grounding_post_entry_bootstrap(
                    side_effect_state,
                    slot_index=slot_index,
                    draft=draft,
                    grounding_report=grounding_report,
                    track_profile=track_profile,
                    grounding_unknown_count=grounding_unknown_count,
                    require_grounding=require_grounding,
                    rescue_round_budget=rescue_round_budget,
                    rejected_draft_records=rejected_draft_records,
                )
            )
            grounding_unknown_count = post_entry_bootstrap["grounding_unknown_count"]
            if post_entry_bootstrap["continue_outer_loop"]:
                continue
            grounding_text = post_entry_bootstrap["grounding_text"]
            high_overlap_rounds = post_entry_bootstrap["high_overlap_rounds"]
            reflection_aborted = post_entry_bootstrap["reflection_aborted"]
            rescue_rounds_used = post_entry_bootstrap["rescue_rounds_used"]
            anchor_repair_rounds_used = post_entry_bootstrap[
                "anchor_repair_rounds_used"
            ]
            candidate_trajectory_history = post_entry_bootstrap[
                "candidate_trajectory_history"
            ]
            best_rollback_state = post_entry_bootstrap["best_rollback_state"]
            round_plans = rescue_entry_handoff["round_plans"]
            loop_round_idx = 0
            while loop_round_idx < len(round_plans):
                round_plan = round_plans[loop_round_idx]
                loop_round_idx += 1
                round_preamble = self._run_ideation_reflection_round_preamble(
                    round_plan,
                    grounding_text=grounding_text,
                    rescue_plan=rescue_plan,
                    loop_round_idx=loop_round_idx,
                    total_rounds=len(round_plans),
                    rescue_rounds_used=rescue_rounds_used,
                    anchor_repair_rounds_used=anchor_repair_rounds_used,
                    track_rescue_count=track_rescue_count,
                    anchor_track_repair_count=anchor_track_repair_count,
                )
                round_kind = round_preamble["round_kind"]
                round_grounding_text = round_preamble["round_grounding_text"]
                rescue_rounds_used = round_preamble["rescue_rounds_used"]
                anchor_repair_rounds_used = round_preamble[
                    "anchor_repair_rounds_used"
                ]
                track_rescue_count = round_preamble["track_rescue_count"]
                anchor_track_repair_count = round_preamble[
                    "anchor_track_repair_count"
                ]
                reflection_execution = (
                    self._run_ideation_reflection_round_execution_bridge(
                        hypothesis_stage_metrics,
                        draft=draft,
                        round_grounding_text=round_grounding_text,
                        archive_context=archive_context,
                        benchmark_contract=runtime_benchmark_contract,
                        loop_round_idx=loop_round_idx,
                        reflection_rounds_used=reflection_rounds_used,
                    )
                )
                draft_before_reflection = reflection_execution[
                    "draft_before_reflection"
                ]
                draft = reflection_execution["draft"]
                reflection_rounds_used = reflection_execution[
                    "reflection_rounds_used"
                ]
                reflection_validation = (
                    self._run_ideation_reflection_result_validation_gate(
                        hypothesis_stage_metrics,
                        side_effect_state,
                        draft=draft,
                        grounding_report=grounding_report,
                        grounding_text=grounding_text,
                        best_rollback_state=best_rollback_state,
                        best_state_rollback_count=best_state_rollback_count,
                        last_best_state_rollback_reason=last_best_state_rollback_reason,
                        last_best_state_rollback_summary=last_best_state_rollback_summary,
                        last_best_state_rollback_snapshot=last_best_state_rollback_snapshot,
                        benchmark_contract_snapshot=benchmark_contract_snapshot,
                        stable_frame=stable_frame,
                        track_profile=track_profile,
                        round_kind=round_kind,
                        round_plan=round_plan,
                        rescue_plan=rescue_plan,
                        slot_index=slot_index,
                        high_overlap_rounds=0,
                        last_orthogonal_sector_alignment=last_orthogonal_sector_alignment,
                        rejected_draft_records=rejected_draft_records,
                    )
                )
                draft = reflection_validation["draft"]
                grounding_report = reflection_validation["grounding_report"]
                grounding_text = reflection_validation["grounding_text"]
                high_overlap_rounds = reflection_validation["high_overlap_rounds"]
                best_state_rollback_count = reflection_validation[
                    "best_state_rollback_count"
                ]
                last_best_state_rollback_reason = reflection_validation[
                    "last_best_state_rollback_reason"
                ]
                last_best_state_rollback_summary = reflection_validation[
                    "last_best_state_rollback_summary"
                ]
                last_best_state_rollback_snapshot = reflection_validation[
                    "last_best_state_rollback_snapshot"
                ]
                last_orthogonal_sector_alignment = reflection_validation[
                    "last_orthogonal_sector_alignment"
                ]
                if not reflection_validation["proceed_to_grounding"]:
                    reflection_aborted = reflection_validation["reflection_aborted"]
                    break
                print(
                    colored(
                        f"[Ideation] Revised draft ready | {_summarize_draft_log_line(draft)}",
                        "blue",
                    )
                )

                grounding_start = time.time()
                updated_grounding_report = self.librarian.ground_structured_draft_novelty(
                    draft,
                    top_k=HypothesisConfig.IDEATION_GROUNDING_TOP_K,
                    domain=self.current_domain,
                )
                updated_grounding_report = self._annotate_ideation_evidence_tier(
                    updated_grounding_report
                )
                self._accumulate_stage_duration(
                    hypothesis_stage_metrics,
                    "ideation_grounding",
                    time.time() - grounding_start,
                )
                updated_grounding_summary = self._summarize_ideation_grounding_log_line(
                    updated_grounding_report
                )
                self._record_stage_decision(
                    hypothesis_stage_metrics,
                    "branch_decisions",
                    "ideation_last_reflection_grounding_summary",
                    updated_grounding_summary,
                )
                self._record_stage_decision(
                    hypothesis_stage_metrics,
                    "branch_decisions",
                    "ideation_last_reflection_grounding_snapshot",
                    self._build_ideation_grounding_debug_snapshot(updated_grounding_report),
                )
                print(
                    colored(
                        "[Ideation] Updated grounding | "
                        f"{updated_grounding_summary} | "
                        f"evidence_tier={updated_grounding_report.get('evidence_tier', 'Tier D')}",
                        "magenta",
                    )
                )
                anchor_track_repair_plan = self._build_anchor_track_repair_plan(
                    track_profile=track_profile,
                    prior_grounding_report=grounding_report,
                    updated_grounding_report=updated_grounding_report,
                    draft=draft,
                    reference_draft=draft_before_reflection,
                    rescue_builder=rescue_builder,
                )
                grounding_report = updated_grounding_report
                if self._is_high_overlap_grounding_report(grounding_report):
                    high_overlap_rounds += 1
                else:
                    high_overlap_rounds = 0
                grounding_text = self._render_ideation_grounding_report(grounding_report)
                (
                    candidate_trajectory_history,
                    best_rollback_state,
                    _,
                    _,
                ) = self._append_ideation_candidate_history_state(
                    candidate_trajectory_history,
                    best_rollback_state,
                    draft_payload=draft,
                    grounding_payload=grounding_report,
                    source_stage="reflection_grounding",
                    round_kind=round_kind,
                    round_index=loop_round_idx,
                )
                round_plans, should_attempt_anchor_repair = (
                    self._apply_reflection_round_plan_bridge(
                        round_plans,
                        loop_round_idx=loop_round_idx,
                        round_kind=round_kind,
                        anchor_repair_rounds_used=anchor_repair_rounds_used,
                        anchor_track_repair_plan=anchor_track_repair_plan,
                    )
                )
                if should_attempt_anchor_repair:
                    repair_actions = ", ".join(anchor_track_repair_plan.get("repair_actions", []))
                    print(
                        colored(
                            "[Ideation] Anchor-track repair scheduled | "
                            f"actions={repair_actions or 'none'} | "
                            f"reason={anchor_track_repair_plan.get('reason', '') or 'repairable_grounding_degradation'}",
                            "cyan",
                        )
                    )
                    continue
                if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip() == "unknown":
                    grounding_unknown_count += 1
                if (
                    require_grounding
                    and str(updated_grounding_report.get("evidence_tier", "Tier D") or "Tier D").strip() == "Tier D"
                ):
                    (
                        rollback_applied,
                        best_state_rollback_count,
                        last_best_state_rollback_reason,
                        last_best_state_rollback_summary,
                        last_best_state_rollback_snapshot,
                        draft,
                        grounding_report,
                        grounding_text,
                        high_overlap_rounds,
                    ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                        best_rollback_state,
                        rollback_reason=(
                            "reflection_grounding_unknown"
                            if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip() == "unknown"
                            else "reflection_grounding_tier_d"
                        ),
                        rollback_log_message=(
                            "[Ideation] Rolled back to best grounded state after reflection grounding became unknown."
                            if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip() == "unknown"
                            else "[Ideation] Rolled back to best grounded state after reflection evidence tier fell to Tier D."
                        ),
                        rollback_count=best_state_rollback_count,
                        last_reason=last_best_state_rollback_reason,
                        last_summary=last_best_state_rollback_summary,
                        last_snapshot=last_best_state_rollback_snapshot,
                        current_draft=draft,
                        current_grounding_report=grounding_report,
                        current_grounding_text=grounding_text,
                        high_overlap_rounds=0,
                    )
                    if rollback_applied:
                        break
                    self._apply_ideation_loop_side_effect_bookkeeping(
                        side_effect_state,
                        slot_index=slot_index,
                        guarded_primary_pass_allowed=self._is_filtered_unknown_raw_hit_grounding_report(
                            updated_grounding_report,
                            require_no_warnings=True,
                        ),
                        grounding_rejection_delta=1,
                        grounding_unknown_rejection_delta=(
                            1
                            if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip()
                            == "unknown"
                            else 0
                        ),
                    )
                    reflection_aborted = self._abort_ideation_reflection_candidate(
                        draft,
                        rejected_draft_records=rejected_draft_records,
                        rejection_stage="reflection_grounding",
                        rejection_reason=(
                            "grounding_unknown_after_reflection"
                            if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip() == "unknown"
                            else "grounding_tier_d_after_reflection"
                        ),
                        log_message=(
                            "[Ideation] Candidate rejected after reflection: novelty grounding still unknown."
                            if str(updated_grounding_report.get("novelty_risk", "") or "unknown").strip() == "unknown"
                            else "[Ideation] Candidate rejected after reflection: evidence tier remained Tier D."
                        ),
                    )
                    break
                if high_overlap_rounds >= 2:
                    (
                        rollback_applied,
                        best_state_rollback_count,
                        last_best_state_rollback_reason,
                        last_best_state_rollback_summary,
                        last_best_state_rollback_snapshot,
                        draft,
                        grounding_report,
                        grounding_text,
                        high_overlap_rounds,
                    ) = self._apply_ideation_reflection_rollback_outcome_handoff(
                        best_rollback_state,
                        rollback_reason="reflection_repeated_high_overlap_grounding",
                        rollback_log_message=(
                            "[Ideation] Rolled back to best grounded state after repeated high-overlap grounding during reflection."
                        ),
                        rollback_count=best_state_rollback_count,
                        last_reason=last_best_state_rollback_reason,
                        last_summary=last_best_state_rollback_summary,
                        last_snapshot=last_best_state_rollback_snapshot,
                        current_draft=draft,
                        current_grounding_report=grounding_report,
                        current_grounding_text=grounding_text,
                        high_overlap_rounds=0,
                    )
                    if rollback_applied:
                        break
                    self._apply_ideation_loop_side_effect_bookkeeping(
                        side_effect_state,
                        candidate_discard_delta=1,
                        high_overlap_discard_delta=1,
                    )
                    reflection_aborted = self._abort_ideation_reflection_candidate(
                        draft,
                        rejected_draft_records=rejected_draft_records,
                        rejection_stage="reflection_grounding",
                        rejection_reason="repeated_high_overlap_grounding",
                        log_message=(
                            "[Ideation] Candidate discarded: repeated high-overlap novelty grounding after revision."
                        ),
                    )
                    break

            last_candidate_history_state_count = len(candidate_trajectory_history)

            if reflection_aborted:
                continue

            finalize_handoff = self._run_ideation_finalize_stage_handoff(
                hypothesis_stage_metrics,
                draft=draft,
                grounding_report=grounding_report,
                grounding_text=grounding_text,
                best_rollback_state=best_rollback_state,
                best_state_rollback_count=best_state_rollback_count,
                last_best_state_rollback_reason=last_best_state_rollback_reason,
                last_best_state_rollback_summary=last_best_state_rollback_summary,
                last_best_state_rollback_snapshot=last_best_state_rollback_snapshot,
                side_effect_state=side_effect_state,
                benchmark_contract=runtime_benchmark_contract,
                rejected_draft_records=rejected_draft_records,
            )
            draft = finalize_handoff["draft"]
            grounding_report = finalize_handoff["grounding_report"]
            grounding_text = finalize_handoff["grounding_text"]
            finalized_text = finalize_handoff["finalized_text"]
            finalize_metadata = finalize_handoff["finalize_metadata"]
            best_state_rollback_count = finalize_handoff[
                "best_state_rollback_count"
            ]
            last_best_state_rollback_reason = finalize_handoff[
                "last_best_state_rollback_reason"
            ]
            last_best_state_rollback_summary = finalize_handoff[
                "last_best_state_rollback_summary"
            ]
            last_best_state_rollback_snapshot = finalize_handoff[
                "last_best_state_rollback_snapshot"
            ]
            if finalize_handoff["continue_outer_loop"]:
                continue

            preaccept_quality_report = None
            preaccept_handoff = self._run_ideation_post_finalize_preaccept_handoff(
                hypothesis_stage_metrics,
                preaccept_quality_gate_enabled=preaccept_quality_gate_enabled,
                draft=draft,
                grounding_report=grounding_report,
                grounding_text=grounding_text,
                finalized_text=finalized_text,
                finalize_metadata=finalize_metadata,
                preaccept_quality_report=preaccept_quality_report,
                preaccept_validation_count=preaccept_validation_count,
                preaccept_quality_rejection_count=preaccept_quality_rejection_count,
                preaccept_candidate_count_checked=preaccept_candidate_count_checked,
                preaccept_quality_repair_count=preaccept_quality_repair_count,
                preaccept_quality_repair_success_count=preaccept_quality_repair_success_count,
                preaccept_pass_count=preaccept_pass_count,
                side_effect_state=side_effect_state,
                last_orthogonal_sector_alignment=last_orthogonal_sector_alignment,
                best_rollback_state=best_rollback_state,
                best_state_rollback_count=best_state_rollback_count,
                last_best_state_rollback_reason=last_best_state_rollback_reason,
                last_best_state_rollback_summary=last_best_state_rollback_summary,
                last_best_state_rollback_snapshot=last_best_state_rollback_snapshot,
                candidate_trajectory_history=candidate_trajectory_history,
                last_candidate_history_state_count=last_candidate_history_state_count,
                track_profile=track_profile,
                archive_context=archive_context,
                benchmark_contract=runtime_benchmark_contract,
                benchmark_contract_snapshot=benchmark_contract_snapshot,
                stable_frame=stable_frame,
                slot_index=slot_index,
                scientific_lens=scientific_lens,
                rejected_draft_records=rejected_draft_records,
                require_grounding=require_grounding,
                preaccept_repair_rounds=preaccept_repair_rounds,
                reflection_rounds_used=reflection_rounds_used,
            )
            acceptance_handoff = self._apply_ideation_preaccept_to_acceptance_handoff(
                preaccept_handoff,
                current_slot_index=current_slot_index,
                final_pool_duplicate_rejection_count=final_pool_duplicate_rejection_count,
            )
            draft = acceptance_handoff["draft"]
            grounding_report = acceptance_handoff["grounding_report"]
            grounding_text = acceptance_handoff["grounding_text"]
            finalized_text = acceptance_handoff["finalized_text"]
            finalize_metadata = acceptance_handoff["finalize_metadata"]
            preaccept_quality_report = acceptance_handoff["preaccept_quality_report"]
            preaccept_evaluation = acceptance_handoff["preaccept_evaluation"]
            preaccept_quality_summary = acceptance_handoff["preaccept_quality_summary"]
            preaccept_validation_count = acceptance_handoff["preaccept_validation_count"]
            preaccept_quality_rejection_count = acceptance_handoff[
                "preaccept_quality_rejection_count"
            ]
            preaccept_candidate_count_checked = acceptance_handoff[
                "preaccept_candidate_count_checked"
            ]
            preaccept_quality_repair_count = acceptance_handoff[
                "preaccept_quality_repair_count"
            ]
            preaccept_quality_repair_success_count = acceptance_handoff[
                "preaccept_quality_repair_success_count"
            ]
            preaccept_pass_count = acceptance_handoff["preaccept_pass_count"]
            side_effect_state.update(acceptance_handoff["side_effect_state"])
            last_orthogonal_sector_alignment = acceptance_handoff[
                "last_orthogonal_sector_alignment"
            ]
            best_rollback_state = acceptance_handoff["best_rollback_state"]
            best_state_rollback_count = acceptance_handoff[
                "best_state_rollback_count"
            ]
            last_best_state_rollback_reason = acceptance_handoff[
                "last_best_state_rollback_reason"
            ]
            last_best_state_rollback_summary = acceptance_handoff[
                "last_best_state_rollback_summary"
            ]
            last_best_state_rollback_snapshot = acceptance_handoff[
                "last_best_state_rollback_snapshot"
            ]
            candidate_trajectory_history = acceptance_handoff[
                "candidate_trajectory_history"
            ]
            last_candidate_history_state_count = acceptance_handoff[
                "last_candidate_history_state_count"
            ]
            if acceptance_handoff["continue_outer_loop"]:
                continue

            acceptance_state = acceptance_handoff["acceptance_state"]
            acceptance_outcome = self._run_ideation_acceptance_outcome_handoff(
                accepted_drafts_by_slot,
                finalized_hypotheses_by_slot,
                rejected_draft_records,
                acceptance_state,
                slot_index=slot_index,
                scientific_lens=scientific_lens,
                track_id=track_profile.get("track_id", "unknown"),
                target_count=target_count,
            )
            side_effect_state["candidate_discard_count"] = acceptance_outcome[
                "candidate_discard_count"
            ]
            final_pool_duplicate_rejection_count = acceptance_outcome[
                "final_pool_duplicate_rejection_count"
            ]
            current_slot_index = acceptance_outcome["current_slot_index"]
            if acceptance_outcome["continue_outer_loop"]:
                continue

        pool_state = self._build_ideation_loop_pool_state(
            attempts_used=attempts_used,
            slot_attempt_budgets=slot_attempt_budgets,
            slot_attempt_counts=slot_attempt_counts,
            overflow_attempts_used=overflow_attempts_used,
            grounding_unknown_count=grounding_unknown_count,
            rejected_draft_records=rejected_draft_records,
            rejected_guidance_injected_count=rejected_guidance_injected_count,
            preaccept_candidate_count_checked=preaccept_candidate_count_checked,
            preaccept_validation_count=preaccept_validation_count,
            preaccept_pass_count=preaccept_pass_count,
            preaccept_quality_repair_count=preaccept_quality_repair_count,
            preaccept_quality_repair_success_count=preaccept_quality_repair_success_count,
            preaccept_quality_rejection_count=preaccept_quality_rejection_count,
            best_state_rollback_count=best_state_rollback_count,
            last_best_state_rollback_reason=last_best_state_rollback_reason,
            last_best_state_rollback_summary=last_best_state_rollback_summary,
            last_best_state_rollback_snapshot=last_best_state_rollback_snapshot,
            last_candidate_history_state_count=last_candidate_history_state_count,
            draft_parse_failures=draft_parse_failures,
            track_state_snapshots=track_state_snapshots,
            orthogonal_sector_repair_count=orthogonal_sector_repair_count,
            last_orthogonal_sector_alignment=last_orthogonal_sector_alignment,
            reflection_rounds_used=reflection_rounds_used,
            track_rescue_count=track_rescue_count,
            anchor_track_repair_count=anchor_track_repair_count,
            side_effect_state=side_effect_state,
            final_pool_duplicate_rejection_count=final_pool_duplicate_rejection_count,
        )
        rendered_output, loop_error = self._finalize_ideation_loop_pool_bookkeeping(
            accepted_drafts_by_slot,
            finalized_hypotheses_by_slot,
            hypothesis_stage_metrics,
            pool_state,
            target_count=target_count,
            max_attempts=max_attempts,
            overflow_attempt_budget=overflow_attempt_budget,
        )
        return rendered_output, loop_error, domain_focused_prompt

    def _generate_initial_hypotheses_legacy(
        self,
        *,
        original_goal: str,
        goal: str = "",
        literature_review: str,
        hypothesis_memory_context: str,
        benchmark_evidence_bundle: Dict[str, Any] | None,
        hypothesis_stage_metrics: dict,
        include_benchmark_contract: bool,
        requested_candidate_count: int | None = None,
    ) -> tuple[str | None, str, str]:
        candidate_count = HypothesisConfig.CANDIDATE_COUNT
        if requested_candidate_count is not None:
            try:
                candidate_count = max(1, int(requested_candidate_count))
            except (TypeError, ValueError):
                candidate_count = HypothesisConfig.CANDIDATE_COUNT
        generation_literature_context, hypothesis_stage_brief = self._build_generation_literature_context(
            original_goal=original_goal,
            goal=goal,
            literature_review=literature_review,
            hypothesis_memory_context=hypothesis_memory_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
            include_benchmark_contract=include_benchmark_contract,
        )
        domain_focused_prompt = self.domain_adapter.generate_domain_focused_prompt(
            goal or original_goal,
            generation_literature_context,
            self.current_domain,
        )

        print(colored("馃挕 Generating hypotheses with diversity constraints...", "blue"))
        generation_start = time.time()
        result = self.generator.batch_propose_with_diversity_constraints(
            original_goal,
            domain_focused_prompt,
            n=candidate_count,
        )
        self._record_stage_duration(hypothesis_stage_metrics, "generation", generation_start)
        generation_metadata = getattr(self.generator, "last_generation_metadata", {}) or {}
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "generation_request_count",
            generation_metadata.get("request_count", 0),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "generation_resample_count",
            generation_metadata.get("resample_count", 0),
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "generation_collision_rejection_count",
            generation_metadata.get("collision_rejection_count", 0),
        )

        if isinstance(result, tuple):
            hypotheses_raw, gen_error = result
        else:
            hypotheses_raw, gen_error = result, "unknown"

        if gen_error != "success" or not hypotheses_raw:
            print(colored("鈿狅笍 Diversity-constrained generation failed, falling back to standard generation...", "yellow"))
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "generation_fallback_used",
                True,
            )
            generation_fallback_start = time.time()
            result = self.generator.batch_propose_with_context(
                original_goal,
                domain_focused_prompt,
                n=candidate_count,
            )
            self._record_stage_duration(
                hypothesis_stage_metrics,
                "generation_fallback",
                generation_fallback_start,
            )
            if isinstance(result, tuple):
                hypotheses_raw, gen_error = result
            else:
                hypotheses_raw, gen_error = result, "unknown"
        else:
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "generation_fallback_used",
                False,
            )

        return hypotheses_raw, gen_error, domain_focused_prompt

    def _generate_initial_hypotheses(
        self,
        *,
        original_goal: str,
        goal: str = "",
        literature_review: str,
        hypothesis_memory_context: str,
        benchmark_evidence_bundle: Dict[str, Any] | None,
        hypothesis_stage_metrics: dict,
    ) -> tuple[str | None, str, str]:
        target_count = max(1, int(HypothesisConfig.CANDIDATE_COUNT))

        ideation_enabled = bool(HypothesisConfig.IDEATION_LOOP_ENABLED)
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_loop_enabled",
            ideation_enabled,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_reflection_rounds",
            HypothesisConfig.IDEATION_REFLECTION_ROUNDS,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_grounding_top_k",
            HypothesisConfig.IDEATION_GROUNDING_TOP_K,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_archive_enabled",
            HypothesisConfig.IDEATION_ARCHIVE_ENABLED,
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_finalize_require_grounding",
            HypothesisConfig.IDEATION_FINALIZE_REQUIRE_GROUNDING,
        )

        include_benchmark_contract = (
            ideation_enabled and HypothesisConfig.IDEATION_USE_BENCHMARK_CONTRACT
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_benchmark_contract_injected",
            include_benchmark_contract,
        )

        if ideation_enabled and self._supports_structured_ideation_loop():
            print(colored("Generating hypotheses with the structured ideation loop...", "cyan"))
            structured_hypotheses_raw, structured_gen_error, domain_focused_prompt = (
                self._generate_initial_hypotheses_with_ideation_loop(
                    original_goal=original_goal,
                    goal=goal,
                    literature_review=literature_review,
                    hypothesis_memory_context=hypothesis_memory_context,
                    benchmark_evidence_bundle=benchmark_evidence_bundle,
                    hypothesis_stage_metrics=hypothesis_stage_metrics,
                    include_benchmark_contract=include_benchmark_contract,
                )
            )
            structured_hypotheses = self._parse_hypotheses_from_generation_output(
                structured_hypotheses_raw
            )
            if len(structured_hypotheses) >= target_count:
                return self._finalize_ideation_generation_pool_outcome(
                    hypothesis_stage_metrics,
                    hypotheses=structured_hypotheses[:target_count],
                    domain_focused_prompt=domain_focused_prompt,
                    generation_strategy="ideation_loop",
                    scaffold_fallback_used=False,
                    structured_count=len(structured_hypotheses[:target_count]),
                    supplement_count=0,
                    deficit_after_structured=0,
                    supplement_invoked=False,
                    outcome_type="full",
                )

            deficit = max(0, target_count - len(structured_hypotheses))
            print(
                colored(
                    "Structured ideation loop "
                    f"produced {len(structured_hypotheses)}/{target_count} usable hypotheses; "
                    f"calling legacy generation to supplement the remaining {deficit}.",
                    "yellow",
                )
            )
            supplement_hypotheses_raw, supplement_gen_error, supplement_prompt = (
                self._generate_initial_hypotheses_legacy(
                    original_goal=original_goal,
                    goal=goal,
                    literature_review=literature_review,
                    hypothesis_memory_context=hypothesis_memory_context,
                    benchmark_evidence_bundle=benchmark_evidence_bundle,
                    hypothesis_stage_metrics=hypothesis_stage_metrics,
                    include_benchmark_contract=include_benchmark_contract,
                    requested_candidate_count=deficit,
                )
            )
            supplement_hypotheses = self._parse_hypotheses_from_generation_output(
                supplement_hypotheses_raw
            )
            final_hypotheses = list(structured_hypotheses)
            accepted_supplement_hypotheses: list[str] = []
            supplement_duplicate_rejection_count = 0
            for supplement_hypothesis in supplement_hypotheses:
                supplement_text = str(supplement_hypothesis or "").strip()
                if not supplement_text:
                    continue
                if len(accepted_supplement_hypotheses) >= deficit:
                    break
                if self._is_semantically_duplicate_in_final_pool(
                    supplement_text,
                    final_hypotheses,
                ):
                    supplement_duplicate_rejection_count += 1
                    print(
                        colored(
                            "[Ideation] Supplement candidate rejected by final pool diversity gate: near-duplicate of an already accepted candidate.",
                            "yellow",
                        )
                    )
                    continue
                accepted_supplement_hypotheses.append(supplement_text)
                final_hypotheses.append(supplement_text)
            if final_hypotheses:
                strategy = "ideation_loop_plus_legacy_supplement_partial"
                if not structured_hypotheses:
                    strategy = "legacy_supplement_only_partial"
                if len(final_hypotheses) >= target_count:
                    strategy = (
                        "ideation_loop_plus_legacy_supplement_full"
                        if structured_hypotheses
                        else "legacy_supplement_only_full"
                    )
                outcome_type = "full" if len(final_hypotheses) >= target_count else "partial"
                return self._finalize_ideation_generation_pool_outcome(
                    hypothesis_stage_metrics,
                    hypotheses=final_hypotheses[:target_count],
                    domain_focused_prompt=domain_focused_prompt or supplement_prompt,
                    generation_strategy=strategy,
                    scaffold_fallback_used=True,
                    structured_count=len(structured_hypotheses),
                    supplement_count=len(accepted_supplement_hypotheses),
                    deficit_after_structured=deficit,
                    supplement_invoked=True,
                    supplement_duplicate_rejection_count=supplement_duplicate_rejection_count,
                    outcome_type=outcome_type,
                )

            print(
                colored(
                    "Structured ideation and legacy supplement produced no usable hypotheses.",
                    "yellow",
                )
            )
            final_gen_error = supplement_gen_error
            if not str(final_gen_error or "").strip() or final_gen_error == "success":
                final_gen_error = structured_gen_error
            if not str(final_gen_error or "").strip() or final_gen_error == "success":
                final_gen_error = "generation_failed_empty_pool"
            return self._finalize_ideation_generation_pool_outcome(
                hypothesis_stage_metrics,
                hypotheses=[],
                domain_focused_prompt=domain_focused_prompt or supplement_prompt,
                generation_strategy="generation_failed_empty_pool",
                scaffold_fallback_used=True,
                structured_count=len(structured_hypotheses),
                supplement_count=0,
                deficit_after_structured=deficit,
                supplement_invoked=True,
                supplement_duplicate_rejection_count=supplement_duplicate_rejection_count,
                outcome_type="empty",
                final_gen_error=final_gen_error,
            )

        if ideation_enabled:
            print(
                colored(
                    "馃Л Ideation loop is enabled, but the structured loop is unavailable; using the legacy generation path directly.",
                    "cyan",
                )
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "generation_strategy",
                "ideation_scaffold_legacy_fallback",
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_scaffold_fallback_used",
                True,
            )
        else:
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "generation_strategy",
                "legacy_direct",
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "ideation_scaffold_fallback_used",
                False,
            )

        include_benchmark_contract = (
            ideation_enabled and HypothesisConfig.IDEATION_USE_BENCHMARK_CONTRACT
        )
        self._record_stage_decision(
            hypothesis_stage_metrics,
            "branch_decisions",
            "ideation_benchmark_contract_injected",
            include_benchmark_contract,
        )

        return self._generate_initial_hypotheses_legacy(
            original_goal=original_goal,
            goal=goal,
            literature_review=literature_review,
            hypothesis_memory_context=hypothesis_memory_context,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
            hypothesis_stage_metrics=hypothesis_stage_metrics,
            include_benchmark_contract=include_benchmark_contract,
        )

    def run(self, goal, resume_exp_id: str = None, start_stage: str = None):
        self.current_domain = "unknown"
        self.current_domain_info = {}
        self.current_domain_migration_shadow = {}
        # A0 active mode is unavailable. Reject it before checkpoint IO,
        # routing/LLM calls, or any other run-visible side effect.
        assert_domain_context_contract_compatibility(
            AI4SFrameworkConfig.CONTRACT_MODE
        )
        original_goal = (goal or "").strip()
        goal = original_goal
        requested_start_stage = self._resolve_requested_start_stage(start_stage)
        checkpoint_data_for_start_stage = None
        if resume_exp_id:
            from core.checkpoint import ExperimentCheckpoint

            checkpoint_data_for_start_stage = ExperimentCheckpoint().load_checkpoint(
                resume_exp_id
            )
        resume_policy = self.experiment_agent.resolve_follow_up_resume_policy(
            checkpoint_data=checkpoint_data_for_start_stage,
            explicit_start_stage=requested_start_stage,
        )
        resume_checkpoint_data = (
            resume_policy.get("resume_checkpoint_data", {})
            if isinstance(resume_policy.get("resume_checkpoint_data", {}), dict)
            else {}
        )
        if resume_checkpoint_data:
            checkpoint_data_for_start_stage = resume_checkpoint_data
        normalized_start_stage = resume_policy.get("effective_start_stage")
        if not normalized_start_stage and not resume_exp_id and not requested_start_stage:
            normalized_start_stage = "full"
        print(colored(f"馃殌 Starting research task: {original_goal}", "cyan", attrs=["bold"]))
        
        from core.checkpoint import ExperimentCheckpoint
        checkpoint = ExperimentCheckpoint()
        
        if resume_exp_id or requested_start_stage:
            cp_data = checkpoint_data_for_start_stage or checkpoint.load_checkpoint(
                resume_exp_id
            )
            if cp_data:
                print(colored(f"\n馃搷 Resuming from checkpoint: {resume_exp_id[:12]}", "cyan"))
                print(colored(f"馃搷 Starting stage: {normalized_start_stage}", "cyan"))
                _emit_stage_entry(str(normalized_start_stage or "full"), "resume_target")
                cp_payload = cp_data.get("data", {}) if isinstance(cp_data.get("data", {}), dict) else {}
                cp_user_goal = checkpoint.extract_user_goal(cp_payload)
                cp_goal = checkpoint.extract_goal(cp_payload)
                if cp_user_goal:
                    original_goal = cp_user_goal
                if cp_goal:
                    goal = cp_goal
        
        is_new_task = not bool(resume_exp_id)
        if resume_exp_id:
            print(colored(f"馃搷 Task ID: {resume_exp_id[:12]}", "magenta"))
        
        literature_review = None
        extraction_db = {}
        literature_stage_payload: Dict[str, Any] = {}
        benchmark_evidence_bundle: Dict[str, Any] = {}
        search_keywords = ""
        domain_context = self.domain_adapter.get_domain_context(self.current_domain)
        fallback_domain = str(self.current_domain or "unknown").strip() or "unknown"
        
        if normalized_start_stage is None or normalized_start_stage == "full" or normalized_start_stage == "literature_search":
            cp_data = checkpoint.load_checkpoint(resume_exp_id) if resume_exp_id else None
            cp_payload = cp_data.get("data", {}) if cp_data else {}
            cp_lit = cp_payload.get("stages", {}).get("literature", {})

            if cp_lit.get("review"):
                literature_stage_payload = self._build_literature_stage_payload(
                    user_goal=original_goal,
                    goal=goal,
                    literature_review=cp_lit.get("review", ""),
                    extraction_db=cp_lit.get("extraction_db", {}),
                    domain=cp_lit.get("domain", cp_payload.get("domain", fallback_domain)),
                    existing_payload=cp_lit,
                )
                literature_review = literature_stage_payload.get("review", "")
                extraction_db = literature_stage_payload.get("extraction_db", {})
                self.current_domain = literature_stage_payload.get(
                    "domain",
                    cp_payload.get("domain", fallback_domain),
                )
                self.current_domain_info = (
                    self._restore_current_domain_info_from_checkpoint_payload(
                        checkpoint_payload=cp_payload,
                        migration_shadow=cp_data.get("migration_shadow", {}),
                        fallback_user_goal=original_goal,
                        fallback_goal=goal or original_goal,
                        domain=self.current_domain,
                    )
                )
                benchmark_evidence_bundle = (
                    literature_stage_payload.get("benchmark_evidence_bundle", {})
                    if isinstance(
                        literature_stage_payload.get("benchmark_evidence_bundle", {}),
                        dict,
                    )
                    else {}
                )
                print(colored("\n鈴笍 Reusing literature results from the checkpoint and skipping domain identification and literature retrieval", "yellow"))
                print(colored(f"   Loaded literature: {len(literature_review)} characters", "green"))
            else:
                has_domain_cp = bool(cp_payload.get("goal") and cp_payload.get("search_keywords"))
                if has_domain_cp:
                    goal = checkpoint.extract_goal(cp_payload) or original_goal
                    search_keywords = cp_payload.get("search_keywords", "")
                    self.current_domain = cp_payload.get("domain", fallback_domain)
                    self.current_domain_info = (
                        self._restore_current_domain_info_from_checkpoint_payload(
                            checkpoint_payload=cp_payload,
                            migration_shadow=cp_data.get("migration_shadow", {}),
                            fallback_user_goal=original_goal,
                            fallback_goal=goal,
                            domain=self.current_domain,
                        )
                    )
                    domain_context = self.current_domain_info["domain_context"]
                    print(colored("\n鈴笍 Reusing domain identification results from the checkpoint", "yellow"))
                    restored_domain_name = str(
                        domain_context.get("name", "")
                        or self.current_domain
                        or "unknown"
                    )
                    print(colored(f"   Identified domain: {restored_domain_name}", "green"))
                    print(colored(f"   Goal: {goal[:80]}...", "white"))
                else:
                    print(colored("\n馃幆 Identifying the research domain and translating the goal...", "blue"))
                    domain_info = self.domain_adapter.identify_and_translate(original_goal)

                    self.current_domain = domain_info['domain_key']
                    domain_context = domain_info['domain_context']
                    self.current_domain_info = dict(domain_info)
                    goal = str(domain_info.get("goal", original_goal) or original_goal).strip()
                    search_keywords = domain_info['search_keywords']
                    self.current_domain_migration_shadow = (
                        self._build_current_domain_migration_shadow(
                            legacy_domain_key=self.current_domain,
                            task_descriptor=goal,
                        )
                    )

                    if is_new_task:
                        timestamp = time.strftime("%Y%m%d_%H%M%S")
                        resume_exp_id = f"{self.current_domain}_{timestamp}"
                        print(colored(f"馃搷 Generated new task ID: {resume_exp_id}", "magenta"))

                    print(colored(f"鉁?Detected domain: {domain_context['name']}", "green"))
                    print(colored(f"   Detected language: {domain_info['detected_language']}", "white"))
                    print(colored(f"   Goal: {goal[:80]}...", "white"))
                    print(colored(f"   Search keywords: {search_keywords[:60]}...", "white"))
                    print(colored(f"   Focus area: {domain_context['focus']}", "white"))
                    print(colored(f"   Key challenges: {', '.join(domain_context['key_gaps'][:3])}", "white"))

                    checkpoint.save_checkpoint(
                        resume_exp_id,
                        "domain_identification",
                        self._current_domain_payload(
                            user_goal=original_goal,
                            goal=goal,
                        ),
                        migration_shadow=self._current_domain_migration_shadow(),
                    )
                    print(colored(f"馃捑 [CHECKPOINT] Domain identification completed and saved (ID: {resume_exp_id})", "magenta"))

                print(colored("\n馃 Retrieving historical findings memory...", "blue"))
                history = self.memory.get_related_failures(goal, domain_key=self.current_domain)
                if history and history != "No historical failure records.":
                    print(colored(f"Historical lessons found:\n{history}", "yellow"))

                # Use the normalized goal for literature search
                print(colored("\n馃摎 Calling Librarian to retrieve external literature (extended mode)...", "cyan"))
                self.librarian.current_domain = self.current_domain
                explicit_queries = self._build_literature_search_queries(
                    search_keywords=search_keywords,
                    goal=goal,
                )
                literature_review, extraction_db = self.librarian.search_and_verify_extended(
                    goal,
                    min_papers=LiteratureSearchConfig.MIN_PAPERS,
                    max_papers=LiteratureSearchConfig.MAX_PAPERS,
                    batch_size=LiteratureSearchConfig.BATCH_SIZE,
                    search_queries=explicit_queries,
                    domain_key=self.current_domain,
                ) or ("", {})

                if self._is_usable_literature_review(literature_review):
                    literature_review = self.domain_adapter.summarize_literature_review(
                        goal,
                        literature_review,
                        self.current_domain,
                    )
                    print(colored("鉁?Literature review generated and injected into the Generator context.", "green"))
                    print(colored("馃摐 Frontier literature feasibility brief:", "white", attrs=["bold"]))
                    print(literature_review[:1000] + "..." if len(literature_review) > 1000 else literature_review)
                    print(colored(f"\n馃搳 Complete knowledge base: {extraction_db.get('total_papers', 0)} papers stored as structured entries", "cyan"))
                    literature_stage_payload = self._build_literature_stage_payload(
                        user_goal=original_goal,
                        goal=goal,
                        literature_review=literature_review,
                        extraction_db=extraction_db,
                        domain=self.current_domain,
                    )
                    benchmark_evidence_bundle = (
                        literature_stage_payload.get("benchmark_evidence_bundle", {})
                        if isinstance(
                            literature_stage_payload.get("benchmark_evidence_bundle", {}),
                            dict,
                        )
                        else {}
                    )

                    checkpoint.save_checkpoint(
                        resume_exp_id,
                        "literature_search",
                        {
                            **self._current_domain_payload(
                                user_goal=original_goal,
                                goal=goal,
                            ),
                            "stages": {
                                "literature": literature_stage_payload
                            },
                        },
                        migration_shadow=self._current_domain_migration_shadow(),
                    )
                    print(colored(f"馃捑 [CHECKPOINT] Literature retrieval completed and saved (ID: {resume_exp_id[:12]})", "magenta"))
                else:
                    print(colored(f"鈿狅笍 {literature_review or 'Literature retrieval failed'}", "yellow"))
        else:
            print(colored("\n鈴笍 Skipping the literature retrieval stage", "yellow"))
            if self._should_reuse_checkpoint_literature(normalized_start_stage):
                cp_data = checkpoint.load_checkpoint(resume_exp_id)
                if cp_data:
                    goal = checkpoint.extract_goal(cp_data.get("data", {})) or goal
                    lit_data = cp_data.get("data", {}).get("stages", {}).get("literature", {})
                    literature_stage_payload = self._build_literature_stage_payload(
                        user_goal=original_goal,
                        goal=goal,
                        literature_review=lit_data.get("review", ""),
                        extraction_db=lit_data.get("extraction_db", {}),
                        domain=lit_data.get("domain", fallback_domain),
                        existing_payload=lit_data,
                    )
                    literature_review = literature_stage_payload.get("review", "")
                    extraction_db = literature_stage_payload.get("extraction_db", {})
                    self.current_domain = literature_stage_payload.get("domain", fallback_domain)
                    checkpoint_payload = (
                        cp_data.get("data", {})
                        if isinstance(cp_data.get("data", {}), dict)
                        else {}
                    )
                    self.current_domain_info = (
                        self._restore_current_domain_info_from_checkpoint_payload(
                            checkpoint_payload=checkpoint_payload,
                            migration_shadow=cp_data.get("migration_shadow", {}),
                            fallback_user_goal=original_goal,
                            fallback_goal=goal or original_goal,
                            domain=self.current_domain,
                        )
                    )
                    search_keywords = self.current_domain_info.get(
                        "search_keywords",
                        "",
                    )
                    domain_context = self.current_domain_info.get(
                        "domain_context",
                        {},
                    )
                    benchmark_evidence_bundle = (
                        literature_stage_payload.get("benchmark_evidence_bundle", {})
                        if isinstance(
                            literature_stage_payload.get("benchmark_evidence_bundle", {}),
                            dict,
                        )
                        else {}
                    )
                    print(colored(f"   Loaded literature: {len(literature_review) if literature_review else 0} characters", "green"))
            else:
                print(colored("\n鈴笍 Using the legacy method to retrieve literature...", "yellow"))
                literature_review = self.librarian.search_and_verify(
                    goal,
                    n_papers=LiteratureSearchConfig.FALLBACK_PAPERS,
                ) or ""
        
        # Check whether the hypothesis generation stage should be skipped
        final_hypothesis = None
        math_verification_report = ""
        debates_context = ""
        hypothesis_memory_context = ""
        candidate_summaries = []
        cross_debate_result = {}
        grafting_result = {}
        grafting_evaluation = {}
        grafting_decision = {}
        evolution_validation_summary = {}
        evolution_outcome = {}
        winner_idx = None
        best_hypothesis = ""
        hypothesis_stage_metrics = self._initialize_hypothesis_stage_metrics()
        aux_context_metadata = {
            "structured_aux_context_enabled": HypothesisConfig.GENERATOR_AUX_USE_STRUCTURED_CONTEXT,
            "raw_context_fallback_enabled": HypothesisConfig.GENERATOR_AUX_ENABLE_RAW_FALLBACK,
        }
        if self._should_reuse_checkpoint_hypothesis(normalized_start_stage):
            cp_data = checkpoint.load_checkpoint(resume_exp_id)
            if cp_data:
                final_hypothesis = cp_data.get("data", {}).get("hypothesis", "")
                math_verification_report = cp_data.get("data", {}).get("math_verification_report", "")
                evolution_outcome = (
                    cp_data.get("data", {}).get("evolution_outcome", {})
                    if isinstance(cp_data.get("data", {}).get("evolution_outcome", {}), dict)
                    else {}
                )
                if final_hypothesis:
                    print(colored("\n鈴笍 Skipping hypothesis generation and loading the hypothesis from the checkpoint", "yellow"))
                    print(colored(f"   Hypothesis: {final_hypothesis[:100]}...", "white"))
        
        # Step 1: Batch hypothesis generation (Co-scientist Generation) with domain focus
        generated_hypothesis_this_run = False
        if not final_hypothesis:
            findings_memory_context = self._build_hypothesis_memory_context(
                goal,
                self.current_domain,
            )
            hypothesis_memory_context = findings_memory_context.get("brief", "")
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "findings_memory_context_used",
                bool(hypothesis_memory_context),
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "findings_memory_context_entries",
                findings_memory_context.get("matched_entries", 0),
            )

        if not final_hypothesis:
            print(colored("\n馃挕 Generating hypotheses...", "green"))

            hypotheses_raw, gen_error, _ = self._generate_initial_hypotheses(
                original_goal=original_goal,
                goal=goal,
                literature_review=literature_review or "",
                hypothesis_memory_context=hypothesis_memory_context,
                benchmark_evidence_bundle=benchmark_evidence_bundle,
                hypothesis_stage_metrics=hypothesis_stage_metrics,
            )

            if gen_error != "success" or not hypotheses_raw:
                error_messages = {
                    "empty_response": "The API returned an empty response, possibly due to rate limiting or network issues",
                    "output_format_mismatch": "The API returned an invalid format and did not produce the requested hypothesis output",
                    "exception": "API call exception",
                    "ideation_failed": "Structured ideation did not produce any usable hypotheses",
                    "generation_failed_empty_pool": "Structured ideation and legacy supplement produced no usable hypotheses",
                }
                error_hint = error_messages.get(gen_error, f"Unknown error: {gen_error}")
                print(colored(f"FAIL: Hypothesis generation - {error_hint}", "red"))
                print(colored(f"Hint: Check network or retry later", "white"))
                return
            
            # Ensure hypotheses_raw is a valid string
            if not hypotheses_raw or not isinstance(hypotheses_raw, str):
                print(colored(f"FAIL: hypotheses_raw is invalid: {type(hypotheses_raw)}", "red"))
                return

            hypotheses = self._parse_hypotheses_from_generation_output(hypotheses_raw)
            if not hypotheses:
                print(colored("WARN: Parse failed, trying alternative format...", "yellow"))
                if not hypotheses:
                    print(colored("FAIL: Cannot parse hypotheses content", "red"))
                    return
                print(colored(f"OK: Parsed {len(hypotheses)} hypotheses via alt format", "green"))

            # ========== Hypothesis quality prescreening (parallel) ==========
            print(colored("\n馃攳 Evaluating hypothesis quality...", "blue"))
            validation_start = time.time()
            quality_reports = self._parallel_validate_hypotheses(
                hypotheses,
                self.current_domain,
                metrics=hypothesis_stage_metrics,
                metrics_prefix="validation",
            )
            self._record_stage_duration(hypothesis_stage_metrics, "validation", validation_start)
            
            for i, report in enumerate(quality_reports):
                if report:
                    grade_color = "green" if report.overall_grade in ["A", "B"] else "yellow" if report.overall_grade == "C" else "red"
                    print(colored(f"   Hypothesis {i+1}: {report.overall_grade} grade "
                                 f"(specificity:{report.specificity_score:.1f} "
                                 f"feasibility:{report.feasibility_score:.1f} "
                                 f"novelty:{report.novelty_score:.1f} "
                                 f"measurability:{report.measurability_score:.1f} "
                                 f"claim clarity:{report.claim_clarity_score:.1f})", grade_color))
            self._populate_initial_hypothesis_quality_metrics(
                hypothesis_stage_metrics,
                quality_reports,
            )
            
            # Iterative hypothesis-improvement loop (parallel)
            GRADE_THRESHOLD = HypothesisConfig.TARGET_GRADE
            
            accepted_grades = self._get_accepted_grades_for_target()

            for iteration in range(HypothesisConfig.REFINE_ITERATIONS):
                if all(report and report.overall_grade in accepted_grades for report in quality_reports):
                    print(colored(f"鉁?All hypotheses reached the threshold {GRADE_THRESHOLD}; stopping iteration", "green"))
                    break
                
                print(colored(f"\n馃攧 Iteration {iteration+1}/{HypothesisConfig.REFINE_ITERATIONS}: improving low-quality hypotheses...", "cyan"))
                refine_start = time.time()
                hypotheses, quality_reports = self._parallel_refine_hypotheses(
                    hypotheses, quality_reports, self.current_domain
                )
                self._record_stage_duration(hypothesis_stage_metrics, f"refine_iter_{iteration + 1}", refine_start)
                
                for i, report in enumerate(quality_reports):
                    if report:
                        grade_color = "green" if report.overall_grade in ["A", "B"] else "yellow" if report.overall_grade == "C" else "red"
                        print(colored(f"   Hypothesis {i+1}: {report.overall_grade} grade", grade_color))
            
            # ========== Hypothesis review panel (critic debates) - parallel ==========
            debate_start = time.time()
            debates_context = self._parallel_debate_hypotheses(
                hypotheses,
                quality_reports,
                self.current_domain,
                metrics=hypothesis_stage_metrics,
            )
            self._record_stage_duration(hypothesis_stage_metrics, "debate", debate_start)
            
            # Save the full debate log to a file
            try:
                with open("latest_debate_log.md", "w", encoding="utf-8") as f:
                    log_content = f"# Research Debate Full Record\n**Goal**: {goal}\n\n"
                    if literature_review:
                        log_content += f"## Literature Review\n{literature_review[:2000]}...\n\n"
                    log_content += f"## Hypothesis Debate Process\n{debates_context}\n"
                    f.write(log_content)
                print(colored("馃摑 The full debate and review details were written to 'latest_debate_log.md'", "cyan"))
            except Exception as e:
                print(colored(f"鈿狅笍 Failed to save the debate log: {e}", "yellow"))
            
            # ========== Third-round debate: cross-hypothesis comparison (NEW) ==========
            print(colored("\n馃攧 Running cross-hypothesis comparison debate...", "cyan"))
            cross_debate_start = time.time()
            cross_debate_result = self.cross_debate.debate_all_hypotheses(
                hypotheses,
                quality_reports,
                previous_debates=debates_context,
                domain_key=self.current_domain
            )
            self._record_stage_duration(hypothesis_stage_metrics, "cross_debate", cross_debate_start)
            cross_debate_metadata = getattr(self.cross_debate, "last_analysis_metadata", {}) or {}
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "cross_debate_compact_context",
                HypothesisConfig.CROSS_DEBATE_COMPACT_CONTEXT,
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "cross_debate_context_mode",
                cross_debate_metadata.get("context_mode", ""),
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "cross_debate_fallback_used",
                bool(cross_debate_metadata.get("fallback_used", False)),
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "cross_debate_response_mode",
                cross_debate_metadata.get("response_mode", ""),
            )
            self._record_stage_decision(
                hypothesis_stage_metrics,
                "branch_decisions",
                "cross_debate_model_used",
                cross_debate_metadata.get("model_used", ""),
            )
            
            if cross_debate_result:
                print(colored("\n馃搳 Cross-hypothesis comparison analysis:", "white"))
                if cross_debate_result.get("comparison"):
                    print(colored(f"   {cross_debate_result['comparison'][:300]}...", "white"))
                
                if cross_debate_result.get("key_insights"):
                    print(colored("\n   Key insights:", "yellow"))
                    for insight in cross_debate_result.get("key_insights", [])[:3]:
                        print(colored(f"   - {insight}", "white"))
                
                cross_debate_summary = self.cross_debate.generate_cross_debate_summary(
                    cross_debate_result, hypotheses
                )
                debates_context += f"\n\n{cross_debate_summary}"
            
            # ========== Hypothesis combination / grafting optimization (NEW) ==========
            if cross_debate_result and cross_debate_result.get("complementary_pairs"):
                print(colored("\n馃尡 Running hypothesis combination / grafting optimization...", "cyan"))
                grafting_start = time.time()
                grafting_result = self.hypothesis_grafting.graft_hypotheses(
                    hypotheses,
                    cross_debate_result,
                    domain_key=self.current_domain
                )
                
                if grafting_result and grafting_result.get("grafted_hypotheses"):
                    print(colored(f"   Generated {len(grafting_result['grafted_hypotheses'])} grafted hypotheses", "white"))
                    
                    for i, grafted in enumerate(grafting_result["grafted_hypotheses"]):
                        print(colored(f"\n   Grafted hypothesis {i+1}:", "yellow"))
                        print(colored(f"   {grafted[:200]}...", "white"))
                    
                    print(colored("\n   Evaluating grafted hypothesis quality...", "white"))
                    grafting_evaluation = self.hypothesis_grafting.evaluate_grafted(
                        hypotheses,
                        grafting_result["grafted_hypotheses"],
                        domain_key=self.current_domain
                    )
                    self._record_stage_duration(hypothesis_stage_metrics, "grafting", grafting_start)
                    
                    print(colored(f"   Evaluation verdict: {grafting_evaluation.get('verdict', 'unknown')}", "cyan"))
                    
                    grafting_decision = self._resolve_grafting_candidate_action(
                        grafting_result=grafting_result,
                        grafting_evaluation=grafting_evaluation,
                    )
                    self._record_stage_decision(
                        hypothesis_stage_metrics,
                        "branch_decisions",
                        "grafting_action",
                        grafting_decision.get("action", "keep_original_pool"),
                    )
                    best_hypothesis = grafting_decision.get("best_hypothesis", "")

                    if grafting_decision.get("should_add_to_pool"):
                        matching_idx = self._find_matching_hypothesis_index(hypotheses, best_hypothesis)
                        if matching_idx is None:
                            hypotheses.append(best_hypothesis)
                            quality_reports.append(
                                self.hypothesis_validator.validate(best_hypothesis, self.current_domain)
                            )
                            winner_idx = len(hypotheses) - 1
                            print(
                                colored(
                                    "   鉁?The grafted candidate was added to the final decision pool; the final winner will still be chosen by the judge",
                                    "green",
                                )
                            )
                        else:
                            winner_idx = matching_idx
                            print(
                                colored(
                                    f"   鈩癸笍 The grafted candidate already exists in the pool (Hypothesis {matching_idx + 1}) and will continue to the judge for unified final selection",
                                    "cyan",
                                )
                            )
                        debates_context += f"\n\n### Grafted candidate entered the final decision pool\n{grafting_evaluation.get('reason', '')}"
                    elif grafting_decision.get("should_direct_adopt"):
                        matching_idx = self._find_matching_hypothesis_index(hypotheses, best_hypothesis)
                        if matching_idx is None:
                            hypotheses.append(best_hypothesis)
                            quality_reports.append(
                                self.hypothesis_validator.validate(best_hypothesis, self.current_domain)
                            )
                            winner_idx = len(hypotheses) - 1
                        else:
                            winner_idx = matching_idx
                        print(colored("   鉁?The clear-win grafted candidate was adopted directly, skipping the final judge", "green"))
                        debates_context += f"\n\n### Grafted candidate adopted directly\n{grafting_evaluation.get('reason', '')}"
                    else:
                        print(colored("   鈩癸笍 The grafted hypothesis did not outperform the original ones; keeping the original selection", "white"))
                else:
                    print(colored("   鈩癸笍 No combinable hypothesis pairs were found", "white"))
            else:
                print(colored("   鈩癸笍 Cross-hypothesis debate found no combinable pairs; skipping grafting", "white"))
                self._record_stage_decision(hypothesis_stage_metrics, "branch_decisions", "grafting_action", "skipped")
            
            # ========== Hypothesis tournament selection ==========
            candidate_summaries = self._build_judge_candidate_summaries(
                hypotheses,
                quality_reports,
                debates_context,
                cross_debate_result=cross_debate_result,
                grafting_result=grafting_result,
                grafting_evaluation=grafting_evaluation,
            )
            if grafting_decision.get("should_direct_adopt") and winner_idx is not None:
                print(colored("\n馃弳 Skipping hypothesis tournament: clear-win direct-adopt grafting is enabled", "cyan"))
                self._record_stage_decision(hypothesis_stage_metrics, "branch_decisions", "judge_skipped", True)
            else:
                print(colored("\n馃弳 Running hypothesis tournament selection...", "cyan"))
                self._record_stage_decision(hypothesis_stage_metrics, "branch_decisions", "judge_skipped", False)
                judge_start = time.time()
                winner_idx = self.judge.select_best_hypothesis(
                    hypotheses=hypotheses,
                    candidate_summaries=candidate_summaries,
                    goal=goal,
                    domain_key=self.current_domain,
                )
                self._record_stage_duration(hypothesis_stage_metrics, "judge", judge_start)
                
                if winner_idx is None:
                    print(colored("鈿狅笍 The review panel did not select a best hypothesis; defaulting to the first one", "yellow"))
                    winner_idx = 0
            
            best_hypothesis = hypotheses[winner_idx]
            print(colored(f"\n馃弳 Winning hypothesis (Hypothesis {winner_idx + 1}):", "green", attrs=["bold"]))
            print(colored(f"{best_hypothesis[:500]}...", "white"))
            
            # ========== Step 4: Math verification (verify issues first) ==========
            print(colored("\n馃敘 Running math verification...", "cyan"))
            math_verify_start = time.time()
            verification_report = self.verifier.verify(best_hypothesis) or "Verification failed (empty response)"
            self._record_stage_duration(hypothesis_stage_metrics, "math_verification", math_verify_start)
            math_verification_report = verification_report
            
            print(colored(f"   Verification report length: {len(verification_report)} characters", "white"))
            
            math_feedback = ""
            has_math_issues = any(marker in verification_report.lower() for marker in [
                "mathematical error", 
                "鏁板閿欒",
                "mathematical error",
                "incorrect", 
                "flawed",
                "issue:",
                "problem:",
                "issue -",
                "problem -"
            ])
            
            if has_math_issues:
                print(colored("   鈿狅笍 Mathematical issues were detected and will be passed to the evolution stage for resolution", "yellow"))
                math_feedback = f"\n\n=== MATHEMATICAL ISSUES TO FIX ===\n{verification_report}\n"
            else:
                print(colored("   鉁?Math verification passed with no obvious issues", "green"))
            
            # ========== Step 5: Hypothesis evolution (including math issue repair) ==========
            print(colored("\n馃К Evolving the winning hypothesis...", "cyan"))

            structured_evolution_context = self._build_winner_aux_context(
                goal=goal,
                winner_idx=winner_idx,
                quality_reports=quality_reports,
                candidate_summaries=candidate_summaries,
                math_verification_report=math_verification_report if has_math_issues else "",
            )
            raw_evolution_context = self._build_raw_generator_context(debates_context, math_feedback)
            evolution_outcome = self._initialize_evolution_outcome(best_hypothesis)
            evolve_start = time.time()
            initial_evolution = self._call_with_structured_context_fallback(
                runner=lambda context: self.generator.evolve(best_hypothesis, context),
                structured_context=structured_evolution_context,
                raw_context=raw_evolution_context,
                metadata=aux_context_metadata,
                key_prefix="evolve",
            )
            self._record_stage_duration(hypothesis_stage_metrics, "evolve", evolve_start)

            if not initial_evolution:
                evolution_outcome = self._finalize_evolution_outcome(
                    evolution_outcome,
                    verdict="USE_ORIGINAL",
                    accepted_source="original",
                    accepted_hypothesis=best_hypothesis,
                    reasoning="Initial evolution failed or returned empty output.",
                )
                final_hypothesis = best_hypothesis
                print(colored("鈿狅笍 Hypothesis evolution failed, possibly due to a safety block. Falling back to the original winning hypothesis.", "yellow"))
                print(colored(f"   {self._format_evolution_final_decision(evolution_outcome)}", "yellow"))
            else:
                evolution_outcome["initial_evolved_hypothesis"] = initial_evolution
                print(colored("\n馃攳 Validating the evolution result...", "cyan"))
                structured_validation_context = self._build_winner_aux_context(
                    goal=goal,
                    winner_idx=winner_idx,
                    quality_reports=quality_reports,
                    candidate_summaries=candidate_summaries,
                    math_verification_report=math_verification_report if has_math_issues else "",
                )
                raw_validation_context = self._build_raw_generator_context(debates_context, math_feedback)
                evolution_validation_start = time.time()
                validation_result = self._call_with_structured_context_fallback(
                    runner=lambda context: self.generator.validate_evolution(
                        best_hypothesis,
                        initial_evolution,
                        context,
                    ),
                    structured_context=structured_validation_context,
                    raw_context=raw_validation_context,
                    metadata=aux_context_metadata,
                    key_prefix="evolution_validation",
                )
                self._record_stage_duration(
                    hypothesis_stage_metrics,
                    "evolution_validation",
                    evolution_validation_start,
                )
                
                evolution_validation_summary = self._parse_evolution_validation_result(validation_result)
                evolution_outcome["initial_validation"] = evolution_validation_summary
                verdict = evolution_validation_summary.get("verdict", "USE_ORIGINAL")
                issues_resolved = evolution_validation_summary.get("issues_resolved", [])
                issues_remaining = evolution_validation_summary.get("issues_remaining", [])
                reasoning = evolution_validation_summary.get("reasoning", "")
                self._record_stage_decision(
                    hypothesis_stage_metrics,
                    "branch_decisions",
                    "evolution_validation_verdict",
                    verdict,
                )

                print(colored(f"   Evolution validation result: {verdict}", "cyan"))
                print(colored(f"   Resolved issues: {len(issues_resolved)}", "green" if issues_resolved else "yellow"))
                print(colored(f"   Remaining issues: {len(issues_remaining)}", "yellow" if issues_remaining else "green"))

                needs_second_evolution = verdict == "NEEDS_RE-EVOLUTION" or (
                    verdict == "USE_ORIGINAL" and HypothesisConfig.EVOLUTION_RETRY_ON_USE_ORIGINAL
                )

                if needs_second_evolution:
                    structured_second_evolution_context = self._build_winner_aux_context(
                        goal=goal,
                        winner_idx=winner_idx,
                        quality_reports=quality_reports,
                        candidate_summaries=candidate_summaries,
                        math_verification_report=math_verification_report if has_math_issues else "",
                        validation_reason=reasoning,
                    )
                    raw_second_evolution_context = self._build_raw_generator_context(
                        debates_context,
                        math_feedback,
                        f"[VALIDATION FEEDBACK]: {reasoning}" if reasoning else "",
                    )
                    second_evolution = self._call_with_structured_context_fallback(
                        runner=lambda context: self.generator.evolve(best_hypothesis, context),
                        structured_context=structured_second_evolution_context,
                        raw_context=raw_second_evolution_context,
                        metadata=aux_context_metadata,
                        key_prefix="second_evolve",
                    )
                    evolution_outcome["second_evolution_attempted"] = True
                    self._record_stage_decision(
                        hypothesis_stage_metrics,
                        "branch_decisions",
                        "second_evolution_attempted",
                        True,
                    )
                    if second_evolution:
                        evolution_outcome["second_evolved_hypothesis"] = second_evolution
                        print(colored("   鉁?Second evolution generated; validating final result...", "green"))
                        second_validation_context = self._build_winner_aux_context(
                            goal=goal,
                            winner_idx=winner_idx,
                            quality_reports=quality_reports,
                            candidate_summaries=candidate_summaries,
                            math_verification_report=math_verification_report if has_math_issues else "",
                            validation_reason=reasoning,
                        )
                        raw_second_validation_context = self._build_raw_generator_context(
                            debates_context,
                            math_feedback,
                            f"[VALIDATION FEEDBACK]: {reasoning}" if reasoning else "",
                        )
                        second_validation_start = time.time()
                        second_validation_result = self._call_with_structured_context_fallback(
                            runner=lambda context: self.generator.validate_evolution(
                                best_hypothesis,
                                second_evolution,
                                context,
                            ),
                            structured_context=second_validation_context,
                            raw_context=raw_second_validation_context,
                            metadata=aux_context_metadata,
                            key_prefix="second_evolution_validation",
                        )
                        self._record_stage_duration(
                            hypothesis_stage_metrics,
                            "second_evolution_validation",
                            second_validation_start,
                        )
                        second_validation_summary = self._parse_evolution_validation_result(
                            second_validation_result
                        )
                        evolution_outcome["final_validation"] = second_validation_summary
                        second_verdict = second_validation_summary.get("verdict", "USE_ORIGINAL")
                        second_reasoning = second_validation_summary.get("reasoning", "")
                        self._record_stage_decision(
                            hypothesis_stage_metrics,
                            "branch_decisions",
                            "second_evolution_validation_verdict",
                            second_verdict,
                        )
                        if second_verdict == "USE_EVOLVED":
                            final_hypothesis = second_evolution
                            evolution_validation_summary = second_validation_summary
                            evolution_outcome = self._finalize_evolution_outcome(
                                evolution_outcome,
                                verdict="USE_EVOLVED",
                                accepted_source="second_evolved",
                                accepted_hypothesis=second_evolution,
                                validation_summary=second_validation_summary,
                            )
                        else:
                            final_hypothesis = best_hypothesis
                            evolution_validation_summary = second_validation_summary
                            fallback_reason = second_reasoning or (
                                "Second evolution did not receive a final accepted evolved verdict."
                            )
                            evolution_outcome = self._finalize_evolution_outcome(
                                evolution_outcome,
                                verdict="USE_ORIGINAL",
                                accepted_source="original",
                                accepted_hypothesis=best_hypothesis,
                                validation_summary=second_validation_summary,
                                reasoning=fallback_reason,
                            )
                    else:
                        final_hypothesis = best_hypothesis
                        evolution_outcome = self._finalize_evolution_outcome(
                            evolution_outcome,
                            verdict="USE_ORIGINAL",
                            accepted_source="original",
                            accepted_hypothesis=best_hypothesis,
                            validation_summary=evolution_validation_summary,
                            reasoning=reasoning or "Second evolution failed or returned empty output.",
                        )
                        print(colored("   鈿狅笍 Second evolution failed; keeping the original hypothesis", "yellow"))
                else:
                    self._record_stage_decision(
                        hypothesis_stage_metrics,
                        "branch_decisions",
                        "second_evolution_attempted",
                        False,
                    )
                    if verdict == "USE_EVOLVED":
                        final_hypothesis = initial_evolution
                        evolution_outcome = self._finalize_evolution_outcome(
                            evolution_outcome,
                            verdict="USE_EVOLVED",
                            accepted_source="initial_evolved",
                            accepted_hypothesis=initial_evolution,
                            validation_summary=evolution_validation_summary,
                        )
                    else:
                        final_hypothesis = best_hypothesis
                        evolution_outcome = self._finalize_evolution_outcome(
                            evolution_outcome,
                            verdict="USE_ORIGINAL",
                            accepted_source="original",
                            accepted_hypothesis=best_hypothesis,
                            validation_summary=evolution_validation_summary,
                            reasoning=reasoning,
                        )

                self._record_stage_decision(
                    hypothesis_stage_metrics,
                    "branch_decisions",
                    "evolution_final_verdict",
                    evolution_outcome.get("final_verdict", "USE_ORIGINAL"),
                )
                self._record_stage_decision(
                    hypothesis_stage_metrics,
                    "branch_decisions",
                    "evolution_finalized",
                    bool(evolution_outcome.get("finalized")),
                )
                print(
                    colored(
                        f"   {self._format_evolution_final_decision(evolution_outcome)}",
                        "green" if evolution_outcome.get("final_verdict") == "USE_EVOLVED" else "yellow",
                    )
                )
            
            generated_hypothesis_this_run = True
        
        if generated_hypothesis_this_run:
            if (str(literature_review or "").strip() or extraction_db) and str(
                final_hypothesis or ""
            ).strip():
                literature_stage_payload = self._build_literature_stage_payload(
                    user_goal=original_goal,
                    goal=goal,
                    literature_review=literature_review,
                    extraction_db=extraction_db,
                    domain=self.current_domain,
                    existing_payload=literature_stage_payload,
                    hypothesis=final_hypothesis,
                )
                benchmark_evidence_bundle = (
                    literature_stage_payload.get("benchmark_evidence_bundle", {})
                    if isinstance(
                        literature_stage_payload.get("benchmark_evidence_bundle", {}),
                        dict,
                    )
                    else {}
                )
            hypothesis_stage_artifacts = self._build_hypothesis_stage_artifacts(
                hypotheses=hypotheses,
                quality_reports=quality_reports,
                stage_metrics=hypothesis_stage_metrics,
                evolution_outcome=evolution_outcome,
                hypothesis_stage_brief=self._last_hypothesis_stage_brief,
            )
            if not literature_stage_payload and literature_review:
                literature_stage_payload = self._build_literature_stage_payload(
                    user_goal=original_goal,
                    goal=goal,
                    literature_review=literature_review,
                    extraction_db=extraction_db,
                    domain=self.current_domain,
                )
                benchmark_evidence_bundle = (
                    literature_stage_payload.get("benchmark_evidence_bundle", {})
                    if isinstance(
                        literature_stage_payload.get("benchmark_evidence_bundle", {}),
                        dict,
                    )
                        else {}
                    )
            checkpoint.save_checkpoint(
                resume_exp_id,
                "hypothesis_gen",
                {
                    **self._current_domain_payload(
                        user_goal=original_goal,
                        goal=goal,
                    ),
                    "hypothesis": final_hypothesis,
                    "math_verification_report": math_verification_report,
                    "evolution_outcome": evolution_outcome,
                    "hypothesis_stage_artifacts": hypothesis_stage_artifacts,
                    "stages": {
                        "literature": literature_stage_payload
                    },
                },
                migration_shadow=self._current_domain_migration_shadow(),
            )
            print(colored("馃捑 [CHECKPOINT] Hypothesis generation completed and saved (ID: " + resume_exp_id[:12] + ")", "magenta"))
            self._persist_hypothesis_outcome_to_memory(
                goal=goal,
                experiment_id=resume_exp_id,
                domain_key=self.current_domain,
                hypotheses=hypotheses,
                quality_reports=quality_reports,
                candidate_summaries=candidate_summaries,
                winner_idx=winner_idx,
                best_hypothesis=best_hypothesis,
                final_hypothesis=final_hypothesis,
            )

        if (
            not generated_hypothesis_this_run
            and (str(literature_review or "").strip() or extraction_db)
            and str(final_hypothesis or "").strip()
        ):
            literature_stage_payload = self._build_literature_stage_payload(
                user_goal=original_goal,
                goal=goal,
                literature_review=literature_review,
                extraction_db=extraction_db,
                domain=self.current_domain,
                existing_payload=literature_stage_payload,
                hypothesis=final_hypothesis,
            )
            benchmark_evidence_bundle = (
                literature_stage_payload.get("benchmark_evidence_bundle", {})
                if isinstance(
                    literature_stage_payload.get("benchmark_evidence_bundle", {}),
                    dict,
                )
                else {}
            )

        # ========== NEW: Experiment validation stage ==========
        print(colored("\n馃敩 Entering the experiment validation stage...", "cyan", attrs=["bold"]))
        
        def ask_user_approval(message: str) -> bool:
            print(colored(f"\n鈿狅笍  Confirmation required: {message}", "yellow"))
            response = input("   Enter 'y' to approve, 'n' to reject: ").strip().lower()
            return response == 'y'
        
        if resume_exp_id or requested_start_stage:
            cp_data = checkpoint.load_checkpoint(resume_exp_id)
            if cp_data:
                saved_hypothesis = cp_data.get("data", {}).get("hypothesis", "")
                current_hypothesis = (final_hypothesis or "").strip()
                saved_hypothesis = (saved_hypothesis or "").strip()
                if saved_hypothesis and current_hypothesis and saved_hypothesis != current_hypothesis:
                    print(
                        colored(
                            "Warning: the checkpoint hypothesis does not match the current hypothesis.",
                            "yellow",
                        )
                    )
                    print(f"  Checkpoint: {saved_hypothesis[:100]}...")
                    print(f"  Current: {current_hypothesis[:100]}...")
                
                print(colored(f"\n[INFO] Resuming from checkpoint: {resume_exp_id}", "cyan"))
                if normalized_start_stage:
                    print(colored(f"[INFO] Starting stage: {normalized_start_stage}", "cyan"))
                    _emit_stage_entry(str(normalized_start_stage), "experiment_validation")
        
        resume_policy = self.experiment_agent.resolve_follow_up_resume_policy(
            checkpoint_data=(
                cp_data if isinstance(locals().get("cp_data"), dict) else {}
            ),
            explicit_start_stage=normalized_start_stage,
        )
        follow_up_experiment_plan = (
            resume_policy.get("follow_up_experiment_plan", {})
            if isinstance(resume_policy.get("follow_up_experiment_plan", {}), dict)
            else {}
        )
        resume_policy_benchmark_bundle = (
            resume_policy.get("benchmark_evidence_bundle", {})
            if isinstance(resume_policy.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        current_resolution_status = str(
            benchmark_evidence_bundle.get("resolution_status", "") or ""
        ).strip()
        resume_resolution_status = str(
            resume_policy_benchmark_bundle.get("resolution_status", "") or ""
        ).strip()
        if isinstance(resume_policy_benchmark_bundle, dict) and resume_policy_benchmark_bundle:
            if not benchmark_evidence_bundle:
                benchmark_evidence_bundle = resume_policy_benchmark_bundle
            elif not str(literature_review or "").strip() and not extraction_db:
                benchmark_evidence_bundle = resume_policy_benchmark_bundle
            elif (
                current_resolution_status == "unresolved"
                and resume_resolution_status
                and resume_resolution_status != "unresolved"
            ):
                benchmark_evidence_bundle = resume_policy_benchmark_bundle
        sandbox_plan = self.experiment_agent.resolve_sandbox_launch_plan(
            hypothesis=final_hypothesis,
            domain=self.current_domain,
            resume_from=resume_exp_id if resume_exp_id else "auto",
            preferred_mode=resume_policy.get("preferred_mode"),
            approval_callback=ask_user_approval,
        )
        sandbox_mode = str(sandbox_plan.get("sandbox_mode", "new") or "new")
        sandbox_strategy = (
            sandbox_plan.get("sandbox_strategy", {})
            if isinstance(sandbox_plan.get("sandbox_strategy", {}), dict)
            else {}
        )
        active_session = (
            sandbox_plan.get("active_session", {})
            if isinstance(sandbox_plan.get("active_session", {}), dict)
            else {}
        )
        strategy_status = str(
            sandbox_plan.get("strategy_status", "no_active_session") or "no_active_session"
        ).strip()
        runtime_label = self._resolve_experiment_runtime_label(self.experiment_agent)
        sandbox_label = (
            f"{runtime_label} sandbox"
            if runtime_label == "Codex"
            else "Experiment sandbox"
        )
        launch_label = (
            runtime_label if runtime_label == "Codex" else "experiment"
        )
        status_label = (
            f"Host-side {runtime_label} status file"
            if runtime_label == "Codex"
            else "Host-side experiment status file"
        )
        if strategy_status == "force_new_required":
            sandbox_mode = "new"
            print(
                colored(
                    f"\n{sandbox_label} strategy: hypothesis changed, so a fresh sandbox will be created.",
                    "yellow",
                )
            )
        elif strategy_status in {"reuse_confirmed", "reuse_declined"}:
            run_id = str(active_session.get("run_id", "") or "").strip()
            sandbox_id = str(active_session.get("sandbox_id", "") or "").strip()
            print(
                colored(
                    f"\n{sandbox_label} available for reuse: run_id={run_id or 'unknown'}, "
                    f"sandbox_id={sandbox_id or 'unknown'}",
                    "cyan",
                )
            )
        elif strategy_status == "active_session_not_reusable":
            sandbox_mode = "new"
            print(
                colored(
                    f"\n{sandbox_label} strategy: found an active session record, but it is not reusable. "
                    "A fresh sandbox will be created.",
                    "yellow",
                )
            )
        else:
            sandbox_mode = "new"
            print(
                colored(
                    f"\n{sandbox_label} strategy: no active sandbox found. A fresh sandbox will be created.",
                    "cyan",
                )
            )
        print(
            colored(
                f"\n{status_label}: {sandbox_plan.get('host_status_index_path', 'N/A')}",
                "cyan",
            )
        )

        codex_stage_loop_policy = self._build_codex_stage_loop_policy(
            self.experiment_agent
        )
        preflight_results = self._build_lightweight_preflight_experiment_results(
            experiment_id=resume_exp_id,
            hypothesis=final_hypothesis,
            domain=self.current_domain,
            user_goal=original_goal,
            requested_stage=normalized_start_stage,
            benchmark_evidence_bundle=benchmark_evidence_bundle,
            literature_stage_payload=literature_stage_payload,
            follow_up_experiment_plan=follow_up_experiment_plan,
            sandbox_mode=sandbox_mode,
            sandbox_strategy=sandbox_strategy,
        )
        if not isinstance(preflight_results, dict):
            preflight_results = {}
        preflight_stages = (
            preflight_results.get("stages", {})
            if isinstance(preflight_results.get("stages", {}), dict)
            else {}
        )
        if literature_stage_payload and not isinstance(
            preflight_stages.get("literature", {}), dict
        ):
            preflight_stages["literature"] = literature_stage_payload
        elif literature_stage_payload and not preflight_stages.get("literature"):
            preflight_stages["literature"] = literature_stage_payload
        preflight_stages["execution"] = {
            "status": "preflight_pending",
            "runtime_status": "not_started",
            "artifact_status": "pending",
            "metric_status": "pending",
            "latest_message": f"Pre-execution snapshot captured before {launch_label} launch.",
            "benchmark_evidence_bundle": (
                benchmark_evidence_bundle
                if isinstance(benchmark_evidence_bundle, dict)
                and benchmark_evidence_bundle
                else {}
            ),
        }
        preflight_stages.pop("analysis", None)
        preflight_stages.pop("performance_report", None)
        preflight_results["stages"] = preflight_stages
        if (
            isinstance(benchmark_evidence_bundle, dict)
            and benchmark_evidence_bundle
            and not isinstance(
                preflight_results.get("benchmark_evidence_bundle", {}), dict
            )
        ):
            preflight_results["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        elif (
            isinstance(benchmark_evidence_bundle, dict)
            and benchmark_evidence_bundle
            and not preflight_results.get("benchmark_evidence_bundle")
        ):
            preflight_results["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        preflight_results["key_findings"] = [
            f"Pre-execution snapshot captured before {launch_label} launch."
        ]
        preflight_checkpoint_payload = (
            self.experiment_agent.build_experiment_checkpoint_payload(
                user_goal=original_goal,
                goal=goal,
                hypothesis=final_hypothesis,
                experiment_id=resume_exp_id,
                domain=self.current_domain,
                experiment_results=preflight_results,
                final_objective_summary={},
            )
        )
        preflight_checkpoint_payload.update(
            self._current_domain_payload(
                user_goal=original_goal,
                goal=goal,
            )
        )
        preflight_checkpoint_payload["experiment_checkpoint_status"] = (
            "pre_execution_snapshot"
        )
        checkpoint.save_stage_snapshot(
            resume_exp_id,
            "experiment",
            preflight_checkpoint_payload,
            snapshot_label="pre_execution_snapshot",
        )

        codex_stage_loop_policy = self._build_codex_stage_loop_policy(
            self.experiment_agent
        )
        experiment_results = self.experiment_agent.run_discovery_experiment(
            hypothesis=final_hypothesis,
            domain=self.current_domain,
            user_goal=original_goal,
            skip_execution=False,
            approval_callback=ask_user_approval,
            resume_from=resume_exp_id if resume_exp_id else "auto",
            start_stage=normalized_start_stage,
            sandbox_mode=sandbox_mode,
            stage_policy=codex_stage_loop_policy,
            follow_up_context=follow_up_experiment_plan,
            benchmark_evidence_bundle=(
                benchmark_evidence_bundle
                if isinstance(benchmark_evidence_bundle, dict)
                and benchmark_evidence_bundle
                else None
            ),
        )

        if not isinstance(experiment_results, dict):
            experiment_results = {}
        experiment_stages = (
            experiment_results.get("stages", {})
            if isinstance(experiment_results.get("stages", {}), dict)
            else {}
        )
        if literature_stage_payload and not isinstance(
            experiment_stages.get("literature", {}), dict
        ):
            experiment_stages["literature"] = literature_stage_payload
        elif literature_stage_payload and not experiment_stages.get("literature"):
            experiment_stages["literature"] = literature_stage_payload
        experiment_results["stages"] = experiment_stages
        if (
            isinstance(benchmark_evidence_bundle, dict)
            and benchmark_evidence_bundle
            and not isinstance(
                experiment_results.get("benchmark_evidence_bundle", {}), dict
            )
        ):
            experiment_results["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        elif (
            isinstance(benchmark_evidence_bundle, dict)
            and benchmark_evidence_bundle
            and not experiment_results.get("benchmark_evidence_bundle")
        ):
            experiment_results["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        
        discovery_result_view = self.experiment_agent.build_discovery_result_view(
            experiment_results
        )
        key_findings = discovery_result_view.get("key_findings", [])
        terminal_key_findings = self._build_terminal_key_findings(
            discovery_result_view
        )
        merged_key_findings: list[str] = []
        for source_values in (
            (
                experiment_results.get("key_findings", [])
                if isinstance(experiment_results.get("key_findings", []), list)
                else []
            ),
            key_findings if isinstance(key_findings, list) else [],
            terminal_key_findings if isinstance(terminal_key_findings, list) else [],
        ):
            for item in source_values:
                text = str(item or "").strip()
                if text and text not in merged_key_findings:
                    merged_key_findings.append(text)
        if merged_key_findings:
            experiment_results["key_findings"] = merged_key_findings

        if terminal_key_findings:
            print(colored("\n馃搳 Key Findings:", "green"))
            for finding in terminal_key_findings:
                print(colored(f"   - {finding}", "white"))

        final_objective_summary = self._summarize_final_objective_status(experiment_results)
        experiment_results["final_objective_summary"] = final_objective_summary
        publication_view = self.experiment_agent.build_discovery_publication_view(
            experiment_results,
            final_objective_summary,
        )
        follow_up_experiment_plan = self.experiment_agent.build_follow_up_experiment_plan(
            publication_view=publication_view,
            experiment_id=resume_exp_id,
        )
        if follow_up_experiment_plan:
            final_objective_summary["follow_up_experiment_plan"] = (
                follow_up_experiment_plan
            )
            publication_view["follow_up_experiment_plan"] = follow_up_experiment_plan
        print(
            colored(
                f"\n馃幆 Final Objective Status: {publication_view.get('final_objective_status', 'unknown')} "
                f"(gate={publication_view.get('gate_decision', 'unknown')})",
                "cyan",
            )
        )

        paper_gate_mode_color = (
            "yellow"
            if publication_view.get("paper_gate_mode", "strict") == "loose"
            else "cyan"
        )
        print(
            colored(
                f"   {self._build_paper_gate_mode_line(final_objective_summary)}",
                paper_gate_mode_color,
            )
        )

        execution_stage = discovery_result_view.get("execution_stage", {})
        artifact_info = discovery_result_view.get("artifact_info", {})
        artifact_metrics = discovery_result_view.get("artifact_metrics", {})
        artifact_validation = discovery_result_view.get("artifact_validation", {})
        host_status = discovery_result_view.get("host_status", {})

        if host_status:
            print(colored("\n馃Л Host Run Status:", "cyan"))
            for line in self._build_host_run_status_lines(host_status):
                print(colored(f"   - {line}", "white"))

        experiment_validation_context = f"""
[EXPERIMENT VALIDATION RESULTS]
Hypothesis: {final_hypothesis[:500]}...

Execution Status: {execution_stage.get('status', 'not run')}

Structured Artifacts:
- metrics_json: {artifact_info.get('metrics_json', 'N/A')}
- structured_metrics_json: {artifact_info.get('structured_metrics_json', 'N/A')}
- dataset_manifest_json: {artifact_info.get('dataset_manifest_json', 'N/A')}
- dataset_fingerprint_json: {artifact_info.get('dataset_fingerprint_json', 'N/A')}
- run_manifest_json: {artifact_info.get('run_manifest_json', 'N/A')}
- artifact_root: {artifact_info.get('artifact_root', 'N/A')}
- artifact_validation_ok: {artifact_validation.get('ok', False)}

Structured Metrics Snapshot:
{artifact_metrics}

Key Findings:
{chr(10).join(['- ' + f for f in terminal_key_findings])}

Performance Report:
{discovery_result_view.get('performance_report', 'N/A')[:1000]}
"""

        if not publication_view.get("allow_paper", False):
            summary_filename = "final_objective_summary.md"
            summary_markdown = self._build_objective_summary_markdown(
                final_hypothesis,
                experiment_results,
                final_objective_summary,
            )
            with open(summary_filename, "w", encoding="utf-8") as f:
                f.write(summary_markdown)
            non_paper_branch = self._resolve_non_paper_publication_branch(
                publication_view
            )

            branch_message = str(
                non_paper_branch.get("console_message", "") or ""
            ).strip()
            if branch_message:
                print(colored(f"\n{branch_message}", "yellow", attrs=["bold"]))
            elif publication_view.get("requires_failure_summary", False):
                print(
                    colored(
                        "\nObjective not satisfied; switched to the failure-summary branch and skipped normal paper generation.",
                        "yellow",
                        attrs=["bold"],
                    )
                )
            else:
                print(
                    colored(
                        "\nObjective gate blocked paper generation; structured failure summary written instead.",
                        "red",
                        attrs=["bold"],
                    )
                )

            self.memory.add_finding(
                goal=goal,
                hypothesis=(final_hypothesis or "")[:100] + "...",
                code=str(
                    non_paper_branch.get(
                        "memory_code", "Objective Summary Generated"
                    )
                    or "Objective Summary Generated"
                ),
                result=(
                    f"Summary stored in {summary_filename}"
                    f"{str(non_paper_branch.get('result_suffix', '') or '')}"
                    + (
                        f" Follow-up plan: {json.dumps(publication_view.get('follow_up_experiment_plan', {}), ensure_ascii=False)}"
                        if isinstance(
                            publication_view.get("follow_up_experiment_plan", {}),
                            dict,
                        )
                        and publication_view.get("follow_up_experiment_plan", {})
                        else ""
                    )
                ),
                status_code=str(publication_view.get("status_code", "OBJECTIVE_UNMET") or "OBJECTIVE_UNMET"),
                analysis=summary_markdown[:4000],
                domain_key=self.current_domain,
                experiment_id=resume_exp_id,
            )
            experiment_checkpoint_payload = (
                self.experiment_agent.build_experiment_checkpoint_payload(
                    user_goal=original_goal,
                    goal=goal,
                    hypothesis=final_hypothesis,
                    experiment_id=resume_exp_id,
                    domain=self.current_domain,
                    experiment_results=experiment_results,
                    final_objective_summary=final_objective_summary,
                )
            )
            experiment_checkpoint_payload.update(
                self._current_domain_payload(
                    user_goal=original_goal,
                    goal=goal,
                )
            )
            checkpoint.save_checkpoint(
                resume_exp_id,
                "experiment",
                experiment_checkpoint_payload,
                migration_shadow=self._current_domain_migration_shadow(),
            )
            return

        # 閲嶈锛氫繚鎸?hypothesis 瀛楁绾噣锛屼笉娣峰叆瀹為獙涓婁笅鏂?
        # 瀹為獙缁撴灉涓婁笅鏂囧崟鐙瓨鍌紝骞跺湪璁烘枃鐢熸垚闃舵鎸夐渶娉ㄥ叆
        self._run_paper_stage(
            checkpoint=checkpoint,
            original_goal=original_goal,
            goal=goal,
            final_hypothesis=final_hypothesis,
            resume_exp_id=resume_exp_id,
            final_objective_summary=final_objective_summary,
            experiment_results=experiment_results,
            debates_context=debates_context,
            math_verification_report=math_verification_report,
            experiment_validation_context=experiment_validation_context,
            resume_checkpoint_payload=(
                cp_payload if isinstance(locals().get("cp_payload"), dict) else {}
            ),
            publication_view=publication_view,
        )
        return

    def _multimodal_pdf_checkpoint_fields(
        self,
        multimodal_result: dict | None,
    ) -> dict:
        payload = multimodal_result if isinstance(multimodal_result, dict) else {}
        return {
            "multimodal_project_dir": str(payload.get("project_dir", "") or ""),
            "pdf_path": str(payload.get("pdf_path", "") or ""),
            "multimodal_pdf_path": str(payload.get("pdf_path", "") or ""),
            "multimodal_status_path": str(payload.get("status_path", "") or ""),
        }

    def _multimodal_package_checkpoint_fields(
        self,
        multimodal_result: dict | None,
    ) -> dict:
        payload = multimodal_result if isinstance(multimodal_result, dict) else {}
        a_block_canonical_paths = payload.get("paper_stage_v2_a_block_canonical_paths")
        a_block_compatibility_paths = payload.get(
            "paper_stage_v2_a_block_compatibility_paths"
        )
        a_block_compatibility_policy = payload.get(
            "paper_stage_v2_a_block_compatibility_policy"
        )
        a_block_dependency_audit = payload.get(
            "paper_stage_v2_a_block_dependency_audit"
        )
        a_block_canonical_paths_payload = (
            dict(a_block_canonical_paths)
            if isinstance(a_block_canonical_paths, dict)
            else {}
        )
        a_block_compatibility_paths_payload = (
            dict(a_block_compatibility_paths)
            if isinstance(a_block_compatibility_paths, dict)
            else {}
        )
        artifact_plan_path = str(
            a_block_canonical_paths_payload.get("artifact_plan_path", "")
            or payload.get("paper_stage_v2_artifact_plan_path", "")
            or ""
        )
        artifact_preparation_bundle_path = str(
            a_block_canonical_paths_payload.get("artifact_preparation_bundle_path", "")
            or payload.get("paper_stage_v2_artifact_preparation_bundle_path", "")
            or ""
        )
        legacy_artifact_plan_path = str(
            a_block_compatibility_paths_payload.get(
                "paper_package_artifact_plan_path", ""
            )
            or payload.get("paper_stage_v2_paper_package_artifact_plan_path", "")
            or ""
        )
        return {
            "multimodal_project_dir": str(payload.get("project_dir", "") or ""),
            "pdf_path": str(payload.get("pdf_path", "") or ""),
            "multimodal_pdf_path": str(payload.get("pdf_path", "") or ""),
            "multimodal_status_path": str(payload.get("status_path", "") or ""),
            "multimodal_manifest_path": str(
                payload.get("manifest_path", "") or ""
            ),
            "multimodal_final_closure_json": str(
                payload.get("final_closure_json", "") or ""
            ),
            "multimodal_experiment_materials_handoff_json": str(
                payload.get("experiment_materials_handoff_json", "") or ""
            ),
            "multimodal_writeup_inputs_manifest_json": str(
                payload.get("writeup_inputs_manifest_json", "") or ""
            ),
            "paper_source_mode": str(payload.get("paper_source_mode", "") or ""),
            "paper_stage_impl": str(
                payload.get("paper_stage_impl", "") or ""
            ),
            "paper_stage_v2_status_path": str(
                payload.get("paper_stage_v2_status_path", "") or ""
            ),
            "paper_stage_v2_audit_path": str(
                payload.get("paper_stage_v2_audit_path", "") or ""
            ),
            "paper_stage_v2_io_contract_path": str(
                payload.get("paper_stage_v2_io_contract_path", "") or ""
            ),
            "paper_stage_v2_subflow_status_path": str(
                payload.get("paper_stage_v2_subflow_status_path", "") or ""
            ),
            "paper_stage_v2_paper_package_manifest_path": str(
                payload.get("paper_stage_v2_paper_package_manifest_path", "")
                or ""
            ),
            "paper_stage_v2_paper_package_registry_path": str(
                payload.get("paper_stage_v2_paper_package_registry_path", "") or ""
            ),
            "paper_stage_v2_paper_package_claim_graph_path": str(
                payload.get("paper_stage_v2_paper_package_claim_graph_path", "") or ""
            ),
            "paper_stage_v2_a_block_canonical_paths": (
                a_block_canonical_paths_payload
            ),
            "paper_stage_v2_a_block_compatibility_paths": (
                a_block_compatibility_paths_payload
            ),
            "paper_stage_v2_a_block_compatibility_policy": (
                dict(a_block_compatibility_policy)
                if isinstance(a_block_compatibility_policy, dict)
                else {}
            ),
            "paper_stage_v2_a_block_dependency_audit": (
                dict(a_block_dependency_audit)
                if isinstance(a_block_dependency_audit, dict)
                else {}
            ),
            "paper_stage_v2_artifact_plan_path": artifact_plan_path,
            "paper_stage_v2_artifact_preparation_bundle_path": (
                artifact_preparation_bundle_path
            ),
            "paper_stage_v2_paper_package_artifact_plan_path": legacy_artifact_plan_path,
            "paper_stage_v2_paper_figure_data_path": str(
                payload.get("paper_stage_v2_paper_figure_data_path", "") or ""
            ),
            "paper_stage_v2_figure_manifest_path": str(
                payload.get("paper_stage_v2_figure_manifest_path", "") or ""
            ),
            "paper_stage_v2_figure_review_path": str(
                payload.get("paper_stage_v2_figure_review_path", "") or ""
            ),
            "paper_stage_v2_figure_cards_manifest_path": str(
                payload.get("paper_stage_v2_figure_cards_manifest_path", "") or ""
            ),
            "paper_stage_v2_paper_plan_path": str(
                payload.get("paper_stage_v2_paper_plan_path", "") or ""
            ),
            "paper_stage_v2_codex_draft_path": str(
                payload.get("paper_stage_v2_codex_draft_path", "") or ""
            ),
            "paper_stage_v2_draft_grounding_path": str(
                payload.get("paper_stage_v2_draft_grounding_path", "") or ""
            ),
            "paper_stage_v2_promote_record_path": str(
                payload.get("paper_stage_v2_promote_record_path", "") or ""
            ),
            "paper_stage_v2_compile_record_path": str(
                payload.get("paper_stage_v2_compile_record_path", "") or ""
            ),
            "paper_stage_v2_render_manifest_path": str(
                payload.get("paper_stage_v2_render_manifest_path", "") or ""
            ),
            "paper_stage_v2_page_index_path": str(
                payload.get("paper_stage_v2_page_index_path", "") or ""
            ),
            "paper_stage_v2_render_page_images_dir": str(
                payload.get("paper_stage_v2_render_page_images_dir", "") or ""
            ),
            "paper_stage_v2_pdf_review_verdict": str(
                payload.get("paper_stage_v2_pdf_review_verdict", "") or ""
            ),
            "paper_stage_v2_pdf_review_verdict_path": str(
                payload.get("paper_stage_v2_pdf_review_verdict_path", "") or ""
            ),
            "paper_stage_v2_pdf_review_issue_packet_path": str(
                payload.get("paper_stage_v2_pdf_review_issue_packet_path", "") or ""
            ),
            "paper_stage_v2_pdf_review_issue_count": int(
                payload.get("paper_stage_v2_pdf_review_issue_count", 0) or 0
            ),
            "paper_stage_v2_pdf_review_blocking_issue_count": int(
                payload.get("paper_stage_v2_pdf_review_blocking_issue_count", 0) or 0
            ),
            "paper_stage_v2_content_review_verdict_path": str(
                payload.get("paper_stage_v2_content_review_verdict_path", "") or ""
            ),
            "paper_stage_v2_content_review_issue_packet_path": str(
                payload.get("paper_stage_v2_content_review_issue_packet_path", "")
                or ""
            ),
            "paper_stage_v2_content_review_patch_contract_path": str(
                payload.get("paper_stage_v2_content_review_patch_contract_path", "")
                or ""
            ),
            "paper_stage_v2_review_blocked_patch_record_path": str(
                payload.get("paper_stage_v2_review_blocked_patch_record_path", "")
                or ""
            ),
            "paper_stage_v2_review_blocked_patch_contract_path": str(
                payload.get("paper_stage_v2_review_blocked_patch_contract_path", "")
                or ""
            ),
            "paper_stage_v2_publish_gate_path": str(
                payload.get("paper_stage_v2_publish_gate_path", "") or ""
            ),
            "paper_stage_v2_gate_decision": str(
                payload.get("paper_stage_v2_gate_decision", "") or ""
            ),
            "paper_stage_v2_publish_blocked_reason": str(
                payload.get("paper_stage_v2_publish_blocked_reason", "") or ""
            ),
            "paper_stage_v2_publish_blocking_issue_count": int(
                payload.get("paper_stage_v2_publish_blocking_issue_count", 0) or 0
            ),
            "paper_stage_success": bool(payload.get("success", False)),
            "paper_stage_reason": str(payload.get("reason", "") or ""),
            "paper_stage_published": bool(payload.get("published", False)),
        }

    def _build_multimodal_paper_input_results(
        self,
        *,
        experiment_results: dict,
        resume_checkpoint_payload: dict | None = None,
        publication_view: dict | None = None,
    ) -> dict:
        live_results = (
            dict(experiment_results) if isinstance(experiment_results, dict) else {}
        )
        checkpoint_payload = (
            dict(resume_checkpoint_payload)
            if isinstance(resume_checkpoint_payload, dict)
            else {}
        )
        publication_payload = (
            dict(publication_view) if isinstance(publication_view, dict) else {}
        )

        def _merge_nested_dicts(*payloads: Any) -> dict:
            merged: dict = {}
            for payload in payloads:
                if not isinstance(payload, dict):
                    continue
                for key, value in payload.items():
                    if isinstance(value, dict) and isinstance(merged.get(key), dict):
                        merged[key] = _merge_nested_dicts(merged.get(key, {}), value)
                    else:
                        merged[key] = deepcopy(value)
            return merged

        def _merged_unique_list(*payloads: Any) -> list:
            merged: list = []
            seen: set[str] = set()
            for payload in payloads:
                if not isinstance(payload, list):
                    continue
                for item in payload:
                    if isinstance(item, str):
                        normalized_text = str(item or "").strip()
                        if not normalized_text:
                            continue
                        marker = "text:" + normalized_text
                    else:
                        try:
                            marker = "json:" + json.dumps(
                                item,
                                ensure_ascii=False,
                                sort_keys=True,
                                default=str,
                            )
                        except TypeError:
                            marker = "repr:" + repr(item)
                    if marker in seen:
                        continue
                    seen.add(marker)
                    merged.append(deepcopy(item))
            return merged

        publication_stages = (
            publication_payload.get("stages", {})
            if isinstance(publication_payload.get("stages", {}), dict)
            else {}
        )
        checkpoint_stages = (
            checkpoint_payload.get("stages", {})
            if isinstance(checkpoint_payload.get("stages", {}), dict)
            else {}
        )
        live_stages = (
            live_results.get("stages", {})
            if isinstance(live_results.get("stages", {}), dict)
            else {}
        )
        if publication_stages or checkpoint_stages or live_stages:
            live_results["stages"] = _merge_nested_dicts(
                publication_stages,
                checkpoint_stages,
                live_stages,
            )

        for key in (
            "final_closure",
            "experiment_materials_handoff",
            "stage_loop",
            "benchmark_evidence_bundle",
        ):
            merged_value = _merge_nested_dicts(
                publication_payload.get(key, {}),
                checkpoint_payload.get(key, {}),
                live_results.get(key, {}),
            )
            if merged_value:
                live_results[key] = merged_value

        for key in (
            "citation_candidates",
            "related_work_candidates",
            "reference_candidates",
        ):
            merged_list = _merged_unique_list(
                live_results.get(key, []),
                checkpoint_payload.get(key, []),
                publication_payload.get(key, []),
            )
            if merged_list:
                live_results[key] = merged_list

        merged_findings = _merged_unique_list(
            live_results.get("key_findings", []),
            checkpoint_payload.get("key_findings", []),
            publication_payload.get("key_findings", []),
        )
        if merged_findings:
            live_results["key_findings"] = merged_findings

        return live_results

    def _run_multimodal_only_paper_stage(
        self,
        *,
        checkpoint,
        original_goal: str,
        goal: str,
        final_hypothesis: str,
        resume_exp_id: str,
        final_objective_summary: dict,
        experiment_results: dict,
        resume_checkpoint_payload: dict | None = None,
        publication_view: dict | None = None,
    ) -> None:
        if not PaperConfig.MULTIMODAL_ENABLED:
            raise RuntimeError(
                "paper.multimodal_enabled is false while paper.pipeline_mode=multimodal_only"
            )

        print(
            colored(
                (
                    "\n[PAPER] Entering paper packaging stage "
                    f"[pipeline_mode=multimodal_only, stage_impl={PaperConfig.STAGE_IMPL}]..."
                ),
                "cyan",
                attrs=["bold"],
            )
        )

        multimodal_input_results = self._build_multimodal_paper_input_results(
            experiment_results=(
                experiment_results if isinstance(experiment_results, dict) else {}
            ),
            resume_checkpoint_payload=resume_checkpoint_payload,
            publication_view=publication_view,
        )
        multimodal_result = prepare_and_run_paper_stage_v2(
            goal=goal,
            hypothesis=final_hypothesis,
            domain=self.current_domain,
            domain_metadata=self._current_domain_payload(
                user_goal=original_goal,
                goal=goal,
            ),
            experiment_id=resume_exp_id,
            experiment_results=multimodal_input_results,
            final_objective_summary=(
                final_objective_summary
                if isinstance(final_objective_summary, dict)
                else {}
            ),
            paper_markdown_path="",
        )
        multimodal_result["paper_stage_impl"] = (
            str(multimodal_result.get("paper_stage_impl", "") or "")
            or PaperConfig.STAGE_IMPL
        )
        multimodal_result["reason"] = (
            str(multimodal_result.get("reason", "") or "").strip()
            or "paper_stage_v2_scaffold_only"
        )

        if multimodal_result.get("success", False):
            print(
                colored(
                    f"   [PAPER] Multimodal PDF generated: {multimodal_result.get('pdf_path', '')}",
                    "green",
                )
            )
        else:
            failure_reason = str(multimodal_result.get("reason", "") or "").strip()
            print(
                colored(
                    "   The multimodal paper stage did not finish successfully, but the package and status files were preserved.",
                    "yellow",
                )
            )
            if failure_reason:
                print(colored(f"   [PAPER] Failure reason: {failure_reason}", "yellow"))

        project_dir = str(multimodal_result.get("project_dir", "") or "")
        paper_path = str(multimodal_result.get("paper_path", "") or "")
        stage_reason = str(multimodal_result.get("reason", "") or "").strip()
        stage_success = bool(multimodal_result.get("success", False))
        stage_published = bool(multimodal_result.get("published", False))
        gate_decision = str(
            multimodal_result.get("paper_stage_v2_gate_decision", "") or ""
        ).strip()
        if stage_success and stage_published:
            stage_status_code = "PAPER_READY"
            stage_memory_code = "Paper Package Generated"
            stage_result_text = (
                f"Paper package stored in {project_dir}; primary markdown at {paper_path}"
                if project_dir and paper_path
                else "Paper package generated."
            )
        elif gate_decision == "publish_blocked":
            stage_status_code = "PAPER_PUBLISH_BLOCKED"
            stage_memory_code = "Paper Publish Blocked"
            stage_result_text = (
                f"Paper publish gate blocked release in {project_dir}; inspect the V2 publish gate artifact for the remaining blocking issues."
                if project_dir
                else "Paper publish gate blocked release; inspect the V2 publish gate artifact for the remaining blocking issues."
            )
        elif gate_decision == "upstream_rework_required":
            stage_status_code = "PAPER_UPSTREAM_REWORK_REQUIRED"
            stage_memory_code = "Paper Upstream Rework Required"
            stage_result_text = (
                f"Paper publish gate requested upstream rework in {project_dir}; inspect the V2 route audit and stage input summary before retrying publication."
                if project_dir
                else "Paper publish gate requested upstream rework; inspect the V2 route audit and stage input summary before retrying publication."
            )
        else:
            stage_status_code = "PAPER_SCAFFOLD_ONLY"
            stage_memory_code = "Paper Stage Scaffolded"
            stage_result_text = (
                f"Paper stage scaffold stored in {project_dir}; no publishable paper artifact exists yet."
                if project_dir
                else "Paper stage V2 scaffold attempt did not complete a publishable paper artifact."
            )
        self.memory.add_finding(
            goal=goal,
            hypothesis=(final_hypothesis or "")[:100] + "...",
            code=stage_memory_code,
            result=stage_result_text,
            status_code=stage_status_code,
            analysis=stage_reason,
            domain_key=self.current_domain,
            experiment_id=resume_exp_id,
        )

        paper_checkpoint_payload = self.experiment_agent.build_experiment_checkpoint_payload(
            user_goal=original_goal,
            goal=goal,
            hypothesis=final_hypothesis,
            experiment_id=resume_exp_id,
            domain=self.current_domain,
            experiment_results=experiment_results,
            final_objective_summary=final_objective_summary,
        )
        paper_checkpoint_payload.update(
            {
                **self._current_domain_payload(
                    user_goal=original_goal,
                    goal=goal,
                ),
                "paper_pipeline_mode": "multimodal_only",
                "paper_stage_impl": str(
                    multimodal_result.get("paper_stage_impl", "") or PaperConfig.STAGE_IMPL
                ),
                "paper_stage_success": stage_success,
                "paper_stage_reason": stage_reason,
                "paper_stage_published": stage_published,
                "paper_path": paper_path,
                **self._multimodal_package_checkpoint_fields(multimodal_result),
            }
        )
        checkpoint.save_checkpoint(
            resume_exp_id,
            "paper",
            paper_checkpoint_payload,
            migration_shadow=self._current_domain_migration_shadow(),
        )

    def _run_paper_stage(
        self,
        *,
        checkpoint,
        original_goal: str,
        goal: str,
        final_hypothesis: str,
        resume_exp_id: str,
        final_objective_summary: dict,
        experiment_results: dict,
        debates_context: str,
        math_verification_report: str,
        experiment_validation_context: str,
        resume_checkpoint_payload: dict | None = None,
        publication_view: dict | None = None,
    ) -> None:
        self._run_multimodal_only_paper_stage(
            checkpoint=checkpoint,
            original_goal=original_goal,
            goal=goal,
            final_hypothesis=final_hypothesis,
            resume_exp_id=resume_exp_id,
            final_objective_summary=final_objective_summary,
            experiment_results=experiment_results,
            resume_checkpoint_payload=resume_checkpoint_payload,
            publication_view=publication_view,
        )

    def _extract_debate_summary_for_judge(self, debates_context: str, hypothesis_idx: int) -> str:
        if not debates_context:
            return "No debate summary available."

        pattern = rf"=== Hypothesis {hypothesis_idx + 1} ===\n(.*?)(?=\n=== Hypothesis \d+ ===|\Z)"
        match = re.search(pattern, debates_context, re.DOTALL)
        if not match:
            return "No debate summary available."

        debate_text = match.group(1).strip()
        if not debate_text:
            return "No debate summary available."

        structured_summary = self._build_structured_debate_summary_for_judge(debate_text)
        if structured_summary:
            return structured_summary

        return debate_text[:HypothesisConfig.JUDGE_DEBATE_EXCERPT_CHARS]

    def _build_structured_debate_summary_for_judge(self, debate_text: str) -> str:
        if not HypothesisConfig.JUDGE_USE_STRUCTURED_DEBATE_SUMMARY:
            return ""

        def _compress_segment(text: str, max_chars: int) -> str:
            lines = [line.strip(" -") for line in str(text or "").splitlines() if line.strip()]
            prioritized = []
            for line in lines:
                lowered = line.lower()
                if lowered.startswith("[severity:") or lowered.startswith("why it matters") or lowered.startswith("evidence") or lowered.startswith("what would strengthen it"):
                    prioritized.append(line)
            if not prioritized:
                prioritized = lines[:3]
            return self._truncate_judge_signal(" ".join(prioritized), max_chars=max_chars)

        parts = []
        per_segment_chars = max(80, HypothesisConfig.JUDGE_STRUCTURED_DEBATE_SUMMARY_CHARS // 4)
        for round_idx in (1, 2):
            critique_match = re.search(
                rf"\[Round {round_idx} Critic\]: (.*?)(?=\n\[Round {round_idx} Generator Defense\]:|\n\[Round {round_idx + 1} |\Z)",
                debate_text,
                re.DOTALL,
            )
            defense_match = re.search(
                rf"\[Round {round_idx} Generator Defense\]: (.*?)(?=\n\[Round {round_idx + 1} |\Z)",
                debate_text,
                re.DOTALL,
            )
            critique_summary = _compress_segment(critique_match.group(1), per_segment_chars) if critique_match else ""
            defense_summary = _compress_segment(defense_match.group(1), per_segment_chars) if defense_match else ""
            if critique_summary or defense_summary:
                round_parts = [f"R{round_idx}"]
                if critique_summary:
                    round_parts.append(f"risk={critique_summary}")
                if defense_summary:
                    round_parts.append(f"defense={defense_summary}")
                parts.append(" | ".join(round_parts))

        skip_note = ""
        if "[Round 2 Skipped]:" in debate_text:
            skip_note = "R2 skipped adaptively after round-1 evidence."

        if not parts and not skip_note:
            return ""

        summary = "Structured debate evidence: " + " ; ".join(parts)
        if skip_note:
            summary += f" ; {skip_note}"
        return self._truncate_judge_signal(
            summary,
            max_chars=HypothesisConfig.JUDGE_STRUCTURED_DEBATE_SUMMARY_CHARS,
        )

    def _truncate_judge_signal(self, text: str, max_chars: int = None) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return ""
        limit = max_chars or HypothesisConfig.JUDGE_SIGNAL_MAX_CHARS
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[: max(limit - 3, 1)].rstrip() + "..."

    def _normalize_hypothesis_index_for_summary(self, value, total_hypotheses: int, default: int = 0) -> int:
        if total_hypotheses <= 0:
            return 0

        idx = default
        if isinstance(value, int):
            idx = value
        elif isinstance(value, str):
            match = re.search(r"(\d+)", value)
            if match:
                number = int(match.group(1))
                idx = number - 1 if number >= 1 else 0
        elif isinstance(value, dict):
            candidate = (
                value.get("idx")
                or value.get("index")
                or value.get("hypothesis")
                or value.get("id")
                or default
            )
            return self._normalize_hypothesis_index_for_summary(candidate, total_hypotheses, default)

        return max(0, min(idx, total_hypotheses - 1))

    def _extract_cross_debate_signals_for_candidate(
        self,
        cross_debate_result,
        hypothesis_idx: int,
        total_hypotheses: int,
    ) -> list:
        if not isinstance(cross_debate_result, dict):
            return []

        signals = []
        max_items = max(1, HypothesisConfig.JUDGE_SIGNAL_MAX_ITEMS)

        ranking = cross_debate_result.get("ranking", [])
        if isinstance(ranking, list) and ranking:
            normalized_ranking = [
                self._normalize_hypothesis_index_for_summary(item, total_hypotheses)
                for item in ranking
            ]
            if hypothesis_idx in normalized_ranking:
                rank_position = normalized_ranking.index(hypothesis_idx) + 1
                signals.append(f"Cross-debate overall ranking: #{rank_position} of {total_hypotheses}.")

        scenario_hits = []
        best_for_scenarios = cross_debate_result.get("best_for_scenarios", {})
        if isinstance(best_for_scenarios, dict):
            for scenario, winner in best_for_scenarios.items():
                normalized_winner = self._normalize_hypothesis_index_for_summary(winner, total_hypotheses)
                if normalized_winner == hypothesis_idx:
                    scenario_hits.append(self._truncate_judge_signal(f"Best fit scenario: {scenario}."))
        signals.extend(scenario_hits[:1])

        pairwise_signals = []
        pairwise_analysis = cross_debate_result.get("pairwise_analysis", [])
        if isinstance(pairwise_analysis, list):
            for item in pairwise_analysis:
                if not isinstance(item, dict):
                    continue
                h1_idx = self._normalize_hypothesis_index_for_summary(item.get("h1_idx", 0), total_hypotheses)
                h2_idx = self._normalize_hypothesis_index_for_summary(item.get("h2_idx", 0), total_hypotheses)
                if hypothesis_idx not in {h1_idx, h2_idx}:
                    continue

                opponent_idx = h2_idx if h1_idx == hypothesis_idx else h1_idx
                winner = str(item.get("winner", "") or "").strip().lower()
                if winner == "tie":
                    outcome = "tie"
                elif (winner == "h1" and h1_idx == hypothesis_idx) or (winner == "h2" and h2_idx == hypothesis_idx):
                    outcome = "preferred"
                elif winner in {"h1", "h2"}:
                    outcome = "not preferred"
                else:
                    outcome = "compared"

                reason = self._truncate_judge_signal(item.get("reason", ""))
                detail = f"Pairwise vs Hypothesis {opponent_idx + 1}: {outcome}."
                if reason:
                    detail += f" {reason}"
                pairwise_signals.append(detail)
        signals.extend(pairwise_signals[: max(0, max_items - len(signals))])

        complementary_pairs = cross_debate_result.get("complementary_pairs", [])
        if len(signals) < max_items and isinstance(complementary_pairs, list):
            for pair in complementary_pairs:
                if not isinstance(pair, dict):
                    continue
                h1_idx = self._normalize_hypothesis_index_for_summary(pair.get("h1_idx", 0), total_hypotheses)
                h2_idx = self._normalize_hypothesis_index_for_summary(pair.get("h2_idx", 0), total_hypotheses)
                if hypothesis_idx not in {h1_idx, h2_idx}:
                    continue
                partner_idx = h2_idx if h1_idx == hypothesis_idx else h1_idx
                synergy = self._truncate_judge_signal(pair.get("synergy", ""))
                detail = f"Complementary with Hypothesis {partner_idx + 1}."
                if synergy:
                    detail += f" {synergy}"
                signals.append(detail)
                if len(signals) >= max_items:
                    break

        return signals[:max_items]

    def _build_grafting_signal_for_candidate(
        self,
        hypothesis: str,
        grafting_result,
        grafting_evaluation,
    ) -> str:
        if not isinstance(grafting_evaluation, dict):
            return ""

        verdict = str(grafting_evaluation.get("verdict", "") or "").strip()
        best_hypothesis = str(grafting_evaluation.get("best_hypothesis", "") or "").strip()
        if verdict not in {"use_grafted", "use_best_of_both"} or not best_hypothesis:
            return ""

        normalized_candidate = re.sub(r"\s+", " ", str(hypothesis or "")).strip()
        normalized_best = re.sub(r"\s+", " ", best_hypothesis).strip()
        if not normalized_candidate or normalized_candidate != normalized_best:
            grafted_hypotheses = grafting_result.get("grafted_hypotheses", []) if isinstance(grafting_result, dict) else []
            normalized_grafted = {
                re.sub(r"\s+", " ", str(item or "")).strip()
                for item in grafted_hypotheses
                if str(item or "").strip()
            }
            if normalized_candidate not in normalized_grafted:
                return ""

        reason = self._truncate_judge_signal(grafting_evaluation.get("reason", ""))
        signal = "This candidate is the grafted synthesis endorsed by graft evaluation and added to the final judge pool."
        if reason:
            signal += f" {reason}"
        return signal

    def _normalize_hypothesis_text(self, hypothesis: str) -> str:
        return re.sub(r"\s+", " ", str(hypothesis or "")).strip()

    def _find_matching_hypothesis_index(self, hypotheses: list, candidate: str):
        normalized_candidate = self._normalize_hypothesis_text(candidate)
        if not normalized_candidate:
            return None

        for idx, hypothesis in enumerate(hypotheses or []):
            if self._normalize_hypothesis_text(hypothesis) == normalized_candidate:
                return idx
        return None

    def _resolve_grafting_candidate_action(
        self,
        *,
        grafting_result,
        grafting_evaluation,
    ) -> dict:
        decision = {
            "verdict": "",
            "action": "keep_original_pool",
            "best_hypothesis": "",
            "reason": "",
            "should_add_to_pool": False,
            "should_direct_adopt": False,
        }

        if not isinstance(grafting_evaluation, dict):
            return decision

        verdict = str(grafting_evaluation.get("verdict", "") or "").strip().lower()
        best_hypothesis = str(grafting_evaluation.get("best_hypothesis", "") or "").strip()
        reason = str(grafting_evaluation.get("reason", "") or "").strip()

        decision.update(
            {
                "verdict": verdict,
                "best_hypothesis": best_hypothesis,
                "reason": reason,
            }
        )

        if verdict not in {"use_grafted", "use_best_of_both"}:
            return decision

        if not best_hypothesis:
            decision["action"] = "missing_best_hypothesis"
            return decision

        normalized_grafted = {
            self._normalize_hypothesis_text(item)
            for item in (grafting_result or {}).get("grafted_hypotheses", [])
            if self._normalize_hypothesis_text(item)
        }
        if normalized_grafted and self._normalize_hypothesis_text(best_hypothesis) not in normalized_grafted:
            decision["action"] = "best_hypothesis_not_in_grafted_pool"
            return decision

        if verdict == "use_grafted" and HypothesisConfig.GRAFTING_CLEAR_WIN_DIRECT_ADOPT:
            decision["action"] = "direct_adopt"
            decision["should_direct_adopt"] = True
            return decision

        decision["action"] = "add_to_final_pool"
        decision["should_add_to_pool"] = True
        return decision

    def _parse_json_object_from_text(self, text: str):
        if not text or not isinstance(text, str):
            return None

        candidate_json_texts = []
        fenced_matches = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        candidate_json_texts.extend(fenced_matches)

        json_match = re.search(r"\{.*\}", text, re.DOTALL)
        if json_match:
            candidate_json_texts.append(json_match.group(0))
        candidate_json_texts.append(text.strip())

        for json_text in candidate_json_texts:
            try:
                result = json.loads(json_text)
            except Exception:
                continue
            if isinstance(result, dict):
                return result

        return None

    def _normalize_text_list(self, value) -> list:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    def _normalize_evolution_verdict(self, verdict: str) -> str:
        normalized = re.sub(r"[\s_]+", "-", str(verdict or "").strip().upper())
        if not normalized:
            return ""

        alias_map = {
            "USE-EVOLVED": "USE_EVOLVED",
            "USE-ORIGINAL": "USE_ORIGINAL",
            "KEEP-ORIGINAL": "USE_ORIGINAL",
            "NEEDS-RE-EVOLUTION": "NEEDS_RE-EVOLUTION",
            "NEEDS-REEVOLUTION": "NEEDS_RE-EVOLUTION",
            "RE-EVOLVE": "NEEDS_RE-EVOLUTION",
        }
        if normalized in alias_map:
            return alias_map[normalized]

        if "NEEDS" in normalized and "EVOLUTION" in normalized:
            return "NEEDS_RE-EVOLUTION"
        if "USE" in normalized and "EVOLVED" in normalized:
            return "USE_EVOLVED"
        if ("USE" in normalized or "KEEP" in normalized) and "ORIGINAL" in normalized:
            return "USE_ORIGINAL"
        return ""

    def _default_evolution_parse_failure_verdict(self) -> str:
        strategy = HypothesisConfig.EVOLUTION_VALIDATION_PARSE_FAILURE_STRATEGY
        if strategy == "use_evolved":
            return "USE_EVOLVED"
        if strategy in {"needs_re_evolution", "needs-re-evolution", "retry"}:
            return "NEEDS_RE-EVOLUTION"
        return "USE_ORIGINAL"

    def _initialize_evolution_outcome(self, original_hypothesis: str) -> dict:
        return {
            "initial_evolved_hypothesis": "",
            "initial_validation": {},
            "second_evolution_attempted": False,
            "second_evolved_hypothesis": "",
            "final_validation": {},
            "final_verdict": "",
            "accepted_hypothesis_source": "",
            "accepted_hypothesis_text": str(original_hypothesis or ""),
            "finalized": False,
            "reasoning": "",
            "issues_resolved": [],
            "issues_remaining": [],
            "regression_risks": [],
        }

    def _finalize_evolution_outcome(
        self,
        outcome: dict | None,
        *,
        verdict: str,
        accepted_source: str,
        accepted_hypothesis: str,
        validation_summary: dict | None = None,
        reasoning: str = "",
    ) -> dict:
        finalized = dict(outcome or {})
        summary = validation_summary if isinstance(validation_summary, dict) else {}
        finalized["final_verdict"] = str(verdict or "").strip() or "USE_ORIGINAL"
        finalized["accepted_hypothesis_source"] = str(accepted_source or "").strip() or "original"
        finalized["accepted_hypothesis_text"] = str(accepted_hypothesis or "")
        finalized["final_validation"] = summary
        finalized["finalized"] = True
        finalized["reasoning"] = str(
            reasoning or summary.get("reasoning", "") or ""
        ).strip()
        finalized["issues_resolved"] = self._normalize_text_list(
            summary.get("issues_resolved", [])
        )
        finalized["issues_remaining"] = self._normalize_text_list(
            summary.get("issues_remaining", [])
        )
        finalized["regression_risks"] = self._normalize_text_list(
            summary.get("regression_risks", [])
        )
        return finalized

    def _format_evolution_final_decision(self, outcome: dict | None) -> str:
        payload = outcome if isinstance(outcome, dict) else {}
        verdict = str(payload.get("final_verdict", "") or "").strip() or "USE_ORIGINAL"
        source = str(payload.get("accepted_hypothesis_source", "") or "").strip() or "original"
        reasoning = str(payload.get("reasoning", "") or "").strip()
        source_hint = {
            "original": "accepted original hypothesis",
            "initial_evolved": "accepted first evolved hypothesis",
            "second_evolved": "accepted second evolved hypothesis",
        }.get(source, f"accepted {source}")
        if reasoning:
            return f"Final evolution decision: {verdict} ({source_hint}; {reasoning})"
        return f"Final evolution decision: {verdict} ({source_hint})"

    def _initialize_hypothesis_stage_metrics(self) -> dict:
        return {
            "step_durations": {},
            "branch_decisions": {},
            "cache_hits": {},
            "quality_metrics": {},
        }

    def _get_accepted_grades_for_target(self) -> list:
        grade_threshold = str(HypothesisConfig.TARGET_GRADE or "B").strip().upper()
        if grade_threshold == "A":
            return ["A"]
        if grade_threshold == "B":
            return ["A", "B"]
        return ["A", "B", "C"]

    def _report_meets_target_grade(self, report) -> bool:
        if not report:
            return False
        return report.overall_grade in self._get_accepted_grades_for_target()

    def _record_stage_duration(self, metrics: dict, step_name: str, start_time: float):
        if not HypothesisConfig.TRACK_STAGE_METRICS:
            return
        metrics.setdefault("step_durations", {})[step_name] = round(max(time.time() - start_time, 0.0), 3)

    def _accumulate_stage_duration(self, metrics: dict, step_name: str, elapsed_seconds: float):
        if not HypothesisConfig.TRACK_STAGE_METRICS or metrics is None:
            return
        step_durations = metrics.setdefault("step_durations", {})
        current_value = float(step_durations.get(step_name, 0.0) or 0.0)
        step_durations[step_name] = round(max(current_value + max(elapsed_seconds, 0.0), 0.0), 3)

    def _record_stage_decision(self, metrics: dict, category: str, key: str, value):
        if not HypothesisConfig.TRACK_STAGE_METRICS:
            return
        metrics.setdefault(category, {})[key] = value

    def _record_stage_metric(self, metrics: dict, key: str, value):
        if not HypothesisConfig.TRACK_STAGE_METRICS or metrics is None:
            return
        metrics.setdefault("quality_metrics", {})[key] = value

    def _increment_stage_counter(self, metrics: dict, category: str, key: str, amount: int = 1):
        if not HypothesisConfig.TRACK_STAGE_METRICS or metrics is None:
            return
        bucket = metrics.setdefault(category, {})
        bucket[key] = int(bucket.get(key, 0) or 0) + int(amount)

    def _populate_initial_hypothesis_quality_metrics(
        self,
        metrics: dict,
        quality_reports: list,
    ) -> None:
        valid_reports = [report for report in quality_reports if report is not None]
        if not valid_reports:
            return

        total_reports = len(valid_reports)
        mean_feasibility = round(
            sum(float(getattr(report, "feasibility_score", 0.0) or 0.0) for report in valid_reports)
            / total_reports,
            3,
        )
        mean_claim_clarity = round(
            sum(float(getattr(report, "claim_clarity_score", 0.0) or 0.0) for report in valid_reports)
            / total_reports,
            3,
        )
        b_or_better_rate = round(
            sum(
                1
                for report in valid_reports
                if str(getattr(report, "overall_grade", "") or "").strip().upper() in {"A", "B"}
            )
            / total_reports,
            3,
        )
        needs_refine_rate = round(
            sum(1 for report in valid_reports if not self._report_meets_target_grade(report))
            / total_reports,
            3,
        )
        branch_decisions = metrics.get("branch_decisions", {}) if isinstance(metrics, dict) else {}
        grounding_rejection_count = int(
            branch_decisions.get("ideation_grounding_rejection_count", 0) or 0
        )
        reflection_rounds_used = int(
            branch_decisions.get("ideation_reflection_rounds_used", 0) or 0
        )

        self._record_stage_metric(metrics, "initial_candidate_mean_feasibility_score", mean_feasibility)
        self._record_stage_metric(metrics, "initial_candidate_mean_claim_clarity_score", mean_claim_clarity)
        self._record_stage_metric(metrics, "initial_candidate_b_or_better_rate", b_or_better_rate)
        self._record_stage_metric(metrics, "ideation_grounding_rejection_count", grounding_rejection_count)
        self._record_stage_metric(metrics, "ideation_reflection_rounds_used", reflection_rounds_used)
        self._record_stage_metric(metrics, "initial_candidate_needs_refine_rate", needs_refine_rate)

    def _summarize_aux_model_usage(self, metadata_items: list) -> dict:
        summary = {
            "items": 0,
            "main_model_items": 0,
            "empty_items": 0,
        }
        if not isinstance(metadata_items, list):
            return summary

        for item in metadata_items:
            if not isinstance(item, dict):
                continue
            summary["items"] += 1
            model_used = str(item.get("model_used", "") or "").strip()
            if model_used == Config.MODEL_NAME:
                summary["main_model_items"] += 1
            if not item.get("response_received"):
                summary["empty_items"] += 1
        return summary

    def _record_debate_round_model_metrics(
        self,
        metrics: dict,
        round_idx: int,
        role_key: str,
        metadata_items: list,
    ):
        if metrics is None:
            return
        summary = self._summarize_aux_model_usage(metadata_items)
        round_prefix = f"debate_round{round_idx + 1}_{role_key}"
        for suffix, value in summary.items():
            self._increment_stage_counter(
                metrics,
                "branch_decisions",
                f"{round_prefix}_{suffix}",
                value,
            )

    def _parse_evolution_validation_result(self, validation_result: str) -> dict:
        fallback_verdict = self._default_evolution_parse_failure_verdict()
        summary = {
            "verdict": fallback_verdict,
            "issues_resolved": [],
            "issues_remaining": [],
            "regression_risks": [],
            "reasoning": "",
            "raw_response": str(validation_result or ""),
            "parse_mode": "fallback",
        }

        if not validation_result:
            summary["reasoning"] = "Evolution validation returned an empty response."
            return summary

        parsed = self._parse_json_object_from_text(validation_result)
        if isinstance(parsed, dict):
            normalized_verdict = self._normalize_evolution_verdict(parsed.get("verdict", ""))
            summary.update(
                {
                    "verdict": normalized_verdict or fallback_verdict,
                    "issues_resolved": self._normalize_text_list(parsed.get("issues_resolved")),
                    "issues_remaining": self._normalize_text_list(parsed.get("issues_remaining")),
                    "regression_risks": self._normalize_text_list(parsed.get("regression_risks")),
                    "reasoning": str(parsed.get("reasoning", "") or parsed.get("reason", "")).strip(),
                    "parse_mode": "json",
                }
            )
            return summary

        heuristic_verdict = self._normalize_evolution_verdict(validation_result)
        if heuristic_verdict:
            summary.update(
                {
                    "verdict": heuristic_verdict,
                    "reasoning": str(validation_result).strip(),
                    "parse_mode": "heuristic_text",
                }
            )
            return summary

        summary["reasoning"] = (
            "Evolution validation output could not be parsed; applying the configured conservative fallback."
        )
        return summary

    def _build_structured_judge_signals(
        self,
        hypothesis: str,
        hypothesis_idx: int,
        hypotheses: list,
        cross_debate_result,
        grafting_result,
        grafting_evaluation,
    ) -> tuple:
        if not HypothesisConfig.JUDGE_USE_STRUCTURED_SUMMARIES:
            return [], "", ""

        cross_signals = self._extract_cross_debate_signals_for_candidate(
            cross_debate_result,
            hypothesis_idx,
            len(hypotheses),
        )
        grafting_signal = self._build_grafting_signal_for_candidate(
            hypothesis,
            grafting_result,
            grafting_evaluation,
        )

        decision_signals = list(cross_signals)
        if grafting_signal:
            decision_signals.append(grafting_signal)

        decision_signals = [
            self._truncate_judge_signal(signal)
            for signal in decision_signals
            if self._truncate_judge_signal(signal)
        ][: HypothesisConfig.JUDGE_SIGNAL_MAX_ITEMS]

        cross_candidate_summary = " | ".join(cross_signals[: HypothesisConfig.JUDGE_SIGNAL_MAX_ITEMS]) if cross_signals else ""
        grafting_summary = self._truncate_judge_signal(grafting_signal) if grafting_signal else ""
        return decision_signals, cross_candidate_summary, grafting_summary

    def _build_judge_candidate_summaries(
        self,
        hypotheses: list,
        quality_reports: list,
        debates_context: str,
        *,
        cross_debate_result=None,
        grafting_result=None,
        grafting_evaluation=None,
    ) -> list:
        summaries = []
        for idx, hypothesis in enumerate(hypotheses):
            report = quality_reports[idx] if idx < len(quality_reports) else None
            quality_summary = report.to_summary_dict() if report else {
                "overall_grade": "unknown",
                "scores": {},
                "strengths": [],
                "weaknesses": [],
                "improvement_suggestions": [],
            }
            decision_signals, cross_candidate_summary, grafting_summary = self._build_structured_judge_signals(
                hypothesis,
                idx,
                hypotheses,
                cross_debate_result,
                grafting_result,
                grafting_evaluation,
            )
            summaries.append(
                {
                    "hypothesis_excerpt": (hypothesis or "")[:HypothesisConfig.JUDGE_HYPOTHESIS_EXCERPT_CHARS],
                    "quality_summary": quality_summary,
                    "debate_summary": self._extract_debate_summary_for_judge(debates_context, idx),
                    "cross_candidate_summary": cross_candidate_summary,
                    "grafting_summary": grafting_summary,
                    "decision_signals": decision_signals,
                }
            )
        return summaries

    def _build_hypothesis_stage_candidates(
        self,
        hypotheses: list,
        quality_reports: list,
    ) -> list:
        judge_result = self.judge.last_selection_result or {}
        avg_scores = judge_result.get("avg_scores", {}) if isinstance(judge_result, dict) else {}
        candidates = []

        for idx, hypothesis in enumerate(hypotheses or []):
            report = quality_reports[idx] if idx < len(quality_reports) else None
            quality_summary = report.to_summary_dict() if report else {
                "overall_grade": "unknown",
                "scores": {},
                "strengths": [],
                "weaknesses": [],
                "improvement_suggestions": [],
            }
            candidates.append(
                {
                    "index": idx + 1,
                    "hypothesis": str(hypothesis or ""),
                    "overall_grade": quality_summary.get("overall_grade", "unknown"),
                    "scores": quality_summary.get("scores", {}),
                    "tournament_score": avg_scores.get(idx + 1),
                    "strengths": list(quality_summary.get("strengths", []) or []),
                    "weaknesses": list(quality_summary.get("weaknesses", []) or []),
                    "improvement_suggestions": list(quality_summary.get("improvement_suggestions", []) or []),
                }
            )

        return candidates

    def _build_hypothesis_stage_artifacts(
        self,
        *,
        hypotheses: list,
        quality_reports: list,
        stage_metrics: dict | None = None,
        evolution_outcome: dict | None = None,
        hypothesis_stage_brief: dict | None = None,
    ) -> dict:
        return {
            "candidates": self._build_hypothesis_stage_candidates(
                hypotheses=hypotheses,
                quality_reports=quality_reports,
            ),
            "stage_metrics": stage_metrics if isinstance(stage_metrics, dict) else {},
            "evolution_outcome": evolution_outcome if isinstance(evolution_outcome, dict) else {},
            "hypothesis_stage_brief": (
                deepcopy(hypothesis_stage_brief)
                if isinstance(hypothesis_stage_brief, dict)
                else {}
            ),
        }

    def _truncate_generator_aux_text(self, text: str, raw: bool = False) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return ""
        limit = (
            HypothesisConfig.GENERATOR_AUX_RAW_CONTEXT_MAX_CHARS
            if raw
            else HypothesisConfig.GENERATOR_AUX_CONTEXT_MAX_CHARS
        )
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[: max(limit - 3, 1)].rstrip() + "..."

    def _truncate_debate_aux_text(self, text: str, limit: int) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return ""
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[: max(limit - 3, 1)].rstrip() + "..."

    def _build_debate_quality_context(self, report) -> str:
        if not report:
            return ""

        if not HypothesisConfig.DEBATE_COMPACT_QUALITY_CONTEXT:
            return self._truncate_debate_aux_text(str(report), HypothesisConfig.DEBATE_QUALITY_CONTEXT_MAX_CHARS)

        quality = report.to_summary_dict() if hasattr(report, "to_summary_dict") else {}
        scores = quality.get("scores", {}) if isinstance(quality, dict) else {}
        sorted_scores = sorted(
            [
                (name, value)
                for name, value in scores.items()
                if isinstance(value, (int, float))
            ],
            key=lambda item: item[1],
        )
        risk_focus = ", ".join([f"{name}={value:.1f}" for name, value in sorted_scores[:3]])
        weaknesses = "; ".join([str(item) for item in quality.get("weaknesses", [])[:3]]) if isinstance(quality, dict) else ""
        suggestions = "; ".join([str(item) for item in quality.get("improvement_suggestions", [])[:3]]) if isinstance(quality, dict) else ""
        strengths = "; ".join([str(item) for item in quality.get("strengths", [])[:2]]) if isinstance(quality, dict) else ""
        critical_risks = "; ".join([str(item) for item in quality.get("critical_risks", [])[:2]]) if isinstance(quality, dict) else ""
        lines = [
            "Debate quality gate:",
            f"- Grade: {quality.get('overall_grade', 'unknown') if isinstance(quality, dict) else 'unknown'}",
        ]
        if risk_focus:
            lines.append(f"- Highest-risk scores: {risk_focus}")
        if critical_risks:
            lines.append(f"- Critical risks: {critical_risks}")
        if weaknesses:
            lines.append(f"- Weaknesses to probe: {weaknesses}")
        if suggestions:
            lines.append(f"- Required fixes: {suggestions}")
        if strengths:
            lines.append(f"- Preserve if defensible: {strengths}")
        return self._truncate_debate_aux_text(
            "\n".join(lines),
            HypothesisConfig.DEBATE_QUALITY_CONTEXT_MAX_CHARS,
        )

    def _build_debate_rebuttal_critique(self, critique: str) -> str:
        if not critique:
            return ""
        if not HypothesisConfig.DEBATE_COMPACT_REBUTTAL_CONTEXT:
            return self._truncate_debate_aux_text(critique, HypothesisConfig.DEBATE_CRITIQUE_MAX_CHARS)

        lines = [
            line.strip(" -")
            for line in str(critique or "").splitlines()
            if line.strip()
        ]
        prioritized = []
        for line in lines:
            lowered = line.lower()
            if lowered.startswith("why it matters") or lowered.startswith("evidence") or lowered.startswith("what would strengthen it"):
                prioritized.append(line)
            elif lowered.startswith("[severity:") or lowered.startswith("1.") or lowered.startswith("2.") or lowered.startswith("3."):
                prioritized.append(line)

        if not prioritized:
            prioritized = lines[:6]

        return self._truncate_debate_aux_text(
            "\n".join(prioritized),
            HypothesisConfig.DEBATE_CRITIQUE_MAX_CHARS,
        )

    def _quality_report_total_score(self, report) -> float:
        if not report:
            return float("-inf")
        return float(
            report.specificity_score
            + report.feasibility_score
            + report.novelty_score
            + report.measurability_score
            + report.claim_clarity_score
        )

    def _plan_debate_round_indices(self, hypotheses: list, quality_reports: list) -> dict:
        total = len(hypotheses or [])
        all_indices = list(range(total))
        plan = {
            "round_1_indices": all_indices,
            "round_2_indices": all_indices,
            "pruned_indices": [],
            "mode": "full_two_rounds",
        }

        if (
            not HypothesisConfig.DEBATE_ADAPTIVE_SECOND_ROUND
            or total <= 2
            or len(quality_reports or []) < total
        ):
            return plan

        scored_candidates = []
        for idx, report in enumerate((quality_reports or [])[:total]):
            if report is None:
                return plan
            scored_candidates.append(
                (
                    idx,
                    self._quality_report_total_score(report),
                    str(report.overall_grade or "D"),
                )
            )

        if len(scored_candidates) != total:
            return plan

        scored_candidates.sort(key=lambda item: (-item[1], item[0]))
        top_score = scored_candidates[0][1]
        top_grade = scored_candidates[0][2]
        margin = max(0.0, float(HypothesisConfig.DEBATE_ADAPTIVE_SCORE_MARGIN))
        max_finalists = max(2, int(HypothesisConfig.DEBATE_ADAPTIVE_MAX_FINALISTS))

        finalists = [scored_candidates[0][0]]
        for idx, score, grade in scored_candidates[1:]:
            score_gap = top_score - score
            if grade == top_grade or score_gap <= margin:
                finalists.append(idx)

        if len(finalists) < 2:
            finalists.append(scored_candidates[1][0])

        finalists = sorted(set(finalists))
        if len(finalists) > max_finalists:
            return plan

        if len(finalists) >= total:
            return plan

        plan["round_2_indices"] = finalists
        plan["pruned_indices"] = [idx for idx in all_indices if idx not in finalists]
        plan["mode"] = "adaptive_second_round"
        return plan

    def _build_refine_feedback_context(self, report) -> str:
        if not report:
            return ""
        quality = report.to_summary_dict()
        scores = quality.get("scores", {})
        lines = [
            "Structured quality gate for targeted rewrite:",
            f"- Overall grade: {quality.get('overall_grade', 'unknown')}",
            (
                "- Scores: "
                f"specificity={scores.get('specificity', 'n/a')}, "
                f"feasibility={scores.get('feasibility', 'n/a')}, "
                f"novelty={scores.get('novelty', 'n/a')}, "
                f"measurability={scores.get('measurability', 'n/a')}, "
                f"claim_clarity={scores.get('claim_clarity', 'n/a')}"
            ),
        ]
        strengths = quality.get("strengths", [])
        weaknesses = quality.get("weaknesses", [])
        suggestions = quality.get("improvement_suggestions", [])
        if strengths:
            lines.append(f"- Keep strengths: {'; '.join([str(item) for item in strengths[:3]])}")
        if weaknesses:
            lines.append(f"- Weaknesses to fix: {'; '.join([str(item) for item in weaknesses[:3]])}")
        if suggestions:
            lines.append(f"- Required improvements: {'; '.join([str(item) for item in suggestions[:4]])}")
        return self._truncate_generator_aux_text("\n".join(lines))

    def _build_generator_debate_history_context(self, history: str) -> str:
        if not history:
            return ""
        lines = [
            "Resolved and unresolved debate state:",
            self._truncate_debate_history_text(history),
        ]
        return "\n".join([line for line in lines if line])

    def _truncate_debate_history_text(self, text: str) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return ""
        limit = HypothesisConfig.DEBATE_HISTORY_SUMMARY_MAX_CHARS
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[: max(limit - 3, 1)].rstrip() + "..."

    def _append_debate_history_summary(
        self,
        history: str,
        *,
        round_idx: int,
        round_name: str,
        critique: str,
        defense: str,
    ) -> str:
        summary_line = (
            f"Round {round_idx + 1} {round_name}: "
            f"critic={self._truncate_debate_history_text(critique)} | "
            f"defense={self._truncate_debate_history_text(defense)}"
        )
        combined = "\n".join([item for item in [history, summary_line] if item])
        return self._truncate_debate_history_text(combined)

    def _merge_debate_metrics(self, metrics: dict, local_metrics: dict):
        if metrics is None or not isinstance(local_metrics, dict):
            return

        for step_name, elapsed_seconds in (local_metrics.get("step_durations", {}) or {}).items():
            if isinstance(elapsed_seconds, (int, float)):
                self._accumulate_stage_duration(metrics, step_name, elapsed_seconds)

        for key, value in (local_metrics.get("branch_decisions", {}) or {}).items():
            if isinstance(value, (int, float)):
                self._increment_stage_counter(metrics, "branch_decisions", key, value)
            elif key not in metrics.setdefault("branch_decisions", {}):
                self._record_stage_decision(metrics, "branch_decisions", key, value)

    def _run_debate_step_with_retry(
        self,
        *,
        runner,
        metadata_getter,
        round_idx: int,
        role_key: str,
        hyp_idx: int,
        local_metrics: dict,
    ) -> tuple:
        max_attempts = 1 + max(0, int(HypothesisConfig.DEBATE_STEP_RETRY_ATTEMPTS))
        attempts_used = 0
        last_response = ""
        last_metadata = {}

        while attempts_used < max_attempts:
            step_start = time.time()
            try:
                response = runner()
            except Exception as exc:
                print(
                    colored(
                        f"   [Debate Retry] Hypothesis {hyp_idx + 1} round {round_idx + 1} {role_key} raised "
                        f"{str(exc)[:80]}",
                        "yellow",
                    )
                )
                response = ""
            self._accumulate_stage_duration(
                local_metrics,
                f"debate_round{round_idx + 1}_{role_key}",
                time.time() - step_start,
            )

            last_response = response or ""
            last_metadata = metadata_getter() or {}
            if isinstance(last_response, str) and last_response.strip():
                break

            attempts_used += 1
            if attempts_used >= max_attempts:
                break

            self._increment_stage_counter(
                local_metrics,
                "branch_decisions",
                f"debate_round{round_idx + 1}_{role_key}_retry_attempts",
                1,
            )
            print(
                colored(
                    f"   [Debate Retry] Hypothesis {hyp_idx + 1} round {round_idx + 1} {role_key} "
                    f"returned empty output, retrying once...",
                    "yellow",
                )
            )

        self._record_debate_round_model_metrics(
            local_metrics,
            round_idx,
            role_key,
            [last_metadata],
        )
        if not (isinstance(last_response, str) and last_response.strip()):
            self._increment_stage_counter(
                local_metrics,
                "branch_decisions",
                f"debate_round{round_idx + 1}_{role_key}_retry_exhausted_items",
                1,
            )
        return last_response, last_metadata

    def _revalidate_refined_hypotheses(
        self,
        *,
        hypotheses: list,
        quality_reports: list,
        changed_indices: list,
        domain: str,
    ) -> list:
        updated_reports = list(quality_reports)
        unique_indices = sorted({idx for idx in changed_indices if 0 <= idx < len(hypotheses)})
        if not unique_indices:
            return updated_reports

        subset_hypotheses = [hypotheses[idx] for idx in unique_indices]
        use_batch = HypothesisConfig.REFINE_REVALIDATE_IN_BATCH and len(subset_hypotheses) > 1
        subset_reports = (
            self._parallel_validate_hypotheses(subset_hypotheses, domain)
            if use_batch
            else [self.hypothesis_validator.validate(hypothesis, domain) for hypothesis in subset_hypotheses]
        )

        for idx, report in zip(unique_indices, subset_reports):
            updated_reports[idx] = report
        return updated_reports

    def _build_winner_aux_context(
        self,
        *,
        goal: str,
        winner_idx,
        quality_reports: list,
        candidate_summaries: list,
        math_verification_report: str = "",
        validation_reason: str = "",
    ) -> str:
        if winner_idx is None or winner_idx < 0:
            return ""

        summary = candidate_summaries[winner_idx] if winner_idx < len(candidate_summaries) else {}
        report = quality_reports[winner_idx] if winner_idx < len(quality_reports) else None
        quality_summary = report.to_summary_dict() if report else summary.get("quality_summary", {})
        scores = quality_summary.get("scores", {}) if isinstance(quality_summary, dict) else {}
        decision_signals = summary.get("decision_signals", []) if isinstance(summary, dict) else []
        if not isinstance(decision_signals, list):
            decision_signals = []

        lines = [
            "Evolution brief for the selected hypothesis:",
            f"- Goal: {self._truncate_generator_aux_text(goal)}",
            f"- Winner index: Hypothesis {winner_idx + 1}",
            f"- Quality grade: {quality_summary.get('overall_grade', 'unknown') if isinstance(quality_summary, dict) else 'unknown'}",
            (
                "- Quality scores: "
                f"specificity={scores.get('specificity', 'n/a')}, "
                f"feasibility={scores.get('feasibility', 'n/a')}, "
                f"novelty={scores.get('novelty', 'n/a')}, "
                f"measurability={scores.get('measurability', 'n/a')}, "
                f"claim_clarity={scores.get('claim_clarity', 'n/a')}"
            ),
        ]

        strengths = quality_summary.get("strengths", []) if isinstance(quality_summary, dict) else []
        weaknesses = quality_summary.get("weaknesses", []) if isinstance(quality_summary, dict) else []
        suggestions = quality_summary.get("improvement_suggestions", []) if isinstance(quality_summary, dict) else []
        if strengths:
            lines.append(f"- Preserve: {'; '.join([str(item) for item in strengths[:3]])}")
        if weaknesses:
            lines.append(f"- Known weaknesses: {'; '.join([str(item) for item in weaknesses[:3]])}")
        if suggestions:
            lines.append(f"- Must address: {'; '.join([str(item) for item in suggestions[:4]])}")

        if isinstance(summary, dict):
            debate_summary = self._truncate_generator_aux_text(summary.get("debate_summary", ""))
            cross_candidate_summary = self._truncate_generator_aux_text(summary.get("cross_candidate_summary", ""))
            grafting_summary = self._truncate_generator_aux_text(summary.get("grafting_summary", ""))
            if debate_summary:
                lines.append(f"- Debate evidence: {debate_summary}")
            if cross_candidate_summary:
                lines.append(f"- Cross-candidate evidence: {cross_candidate_summary}")
            if grafting_summary:
                lines.append(f"- Grafting evidence: {grafting_summary}")

        if decision_signals:
            limited_signals = [self._truncate_generator_aux_text(item) for item in decision_signals[:HypothesisConfig.GENERATOR_AUX_MAX_SIGNALS]]
            limited_signals = [item for item in limited_signals if item]
            if limited_signals:
                lines.append(f"- Decision signals: {'; '.join(limited_signals)}")

        if math_verification_report:
            lines.append(
                "- Math verification: "
                + self._truncate_generator_aux_text(math_verification_report)
            )
        if validation_reason:
            lines.append(
                "- Validation rework guidance: "
                + self._truncate_generator_aux_text(validation_reason)
            )

        return self._truncate_generator_aux_text("\n".join(lines))

    def _build_raw_generator_context(self, *parts: str) -> str:
        chunks = [str(part or "").strip() for part in parts if str(part or "").strip()]
        return self._truncate_generator_aux_text("\n\n".join(chunks), raw=True)

    def _build_hypothesis_memory_context(self, goal: str, domain_key: str) -> dict:
        if not HypothesisConfig.FINDINGS_MEMORY_ENABLED:
            return {"brief": "", "matched_entries": 0}
        if not HypothesisConfig.FINDINGS_MEMORY_USE_HYPOTHESIS_CONTEXT:
            return {"brief": "", "matched_entries": 0}

        try:
            context = self.memory.build_hypothesis_generation_context(
                goal,
                domain_key=domain_key,
                max_items=HypothesisConfig.FINDINGS_MEMORY_HYPOTHESIS_MAX_ITEMS,
                max_chars=HypothesisConfig.FINDINGS_MEMORY_HYPOTHESIS_MAX_CHARS,
            )
        except Exception as exc:
            print(colored(f"鈿狅笍 Findings memory retrieval failed: {str(exc)[:80]}", "yellow"))
            return {"brief": "", "matched_entries": 0}

        if not isinstance(context, dict):
            return {"brief": "", "matched_entries": 0}
        brief = self._truncate_generator_aux_text(
            context.get("brief", ""),
        )
        return {
            "brief": brief,
            "matched_entries": int(context.get("matched_entries", 0) or 0),
        }

    def _extract_hypothesis_memory_reason(self, quality_summary: dict, candidate_summary: dict) -> str:
        quality_summary = quality_summary if isinstance(quality_summary, dict) else {}
        candidate_summary = candidate_summary if isinstance(candidate_summary, dict) else {}
        candidates = []
        for item in quality_summary.get("weaknesses", []) or []:
            text = str(item).strip()
            if text:
                candidates.append(text)
        for item in quality_summary.get("improvement_suggestions", []) or []:
            text = str(item).strip()
            if text:
                candidates.append(text)
        for item in candidate_summary.get("decision_signals", []) or []:
            text = str(item).strip()
            if text:
                candidates.append(text)
        if not candidates:
            return "Not selected by the final judge."
        return self._truncate_generator_aux_text(candidates[0])

    def _build_memory_lose_hypotheses(
        self,
        hypotheses: list,
        quality_reports: list,
        candidate_summaries: list,
        winner_idx,
    ) -> list:
        loser_entries = []
        for idx, hypothesis in enumerate(hypotheses or []):
            if idx == winner_idx:
                continue
            report = quality_reports[idx] if idx < len(quality_reports) else None
            candidate_summary = candidate_summaries[idx] if idx < len(candidate_summaries) else {}
            quality_summary = report.to_summary_dict() if report else {}
            loser_entries.append(
                {
                    "hypothesis": str(hypothesis or ""),
                    "overall_grade": quality_summary.get("overall_grade", "unknown"),
                    "scores": quality_summary.get("scores", {}) if isinstance(quality_summary.get("scores", {}), dict) else {},
                    "why_lose": self._extract_hypothesis_memory_reason(quality_summary, candidate_summary),
                }
            )
        return loser_entries

    def _persist_hypothesis_outcome_to_memory(
        self,
        *,
        goal: str,
        experiment_id: str,
        domain_key: str,
        hypotheses: list,
        quality_reports: list,
        candidate_summaries: list,
        winner_idx,
        best_hypothesis: str,
        final_hypothesis: str,
    ):
        if not HypothesisConfig.FINDINGS_MEMORY_ENABLED:
            return
        if not HypothesisConfig.FINDINGS_MEMORY_STORE_HYPOTHESIS_OUTCOMES:
            return
        if winner_idx is None or winner_idx < 0 or winner_idx >= len(hypotheses or []):
            return

        judge_result = getattr(self.judge, "last_selection_result", {}) or {}
        winner_reason = ""
        if isinstance(judge_result, dict):
            winner_reason = str(judge_result.get("reason", "") or "").strip()

        failure_modes = []
        for report in quality_reports or []:
            if report is None or not hasattr(report, "to_summary_dict"):
                continue
            summary = report.to_summary_dict()
            for item in (summary.get("weaknesses", []) or [])[:2]:
                text = str(item).strip()
                if text:
                    failure_modes.append(text)
            for item in (summary.get("improvement_suggestions", []) or [])[:2]:
                text = str(item).strip()
                if text:
                    failure_modes.append(text)

        deduped_failure_modes = []
        seen_failure_modes = set()
        for item in failure_modes:
            normalized = re.sub(r"\s+", " ", item).strip().lower()
            if not normalized or normalized in seen_failure_modes:
                continue
            seen_failure_modes.add(normalized)
            deduped_failure_modes.append(item)

        try:
            self.memory.add_hypothesis_outcome(
                goal=goal,
                domain_key=domain_key,
                experiment_id=experiment_id,
                win_hypothesis=best_hypothesis,
                final_hypothesis=final_hypothesis,
                winner_reason=winner_reason,
                lose_hypotheses=self._build_memory_lose_hypotheses(
                    hypotheses,
                    quality_reports,
                    candidate_summaries,
                    winner_idx,
                ),
                failure_modes=deduped_failure_modes[:6],
            )
        except Exception as exc:
            print(colored(f"鈿狅笍 Findings memory persistence failed: {str(exc)[:80]}", "yellow"))

    def _call_with_structured_context_fallback(
        self,
        *,
        runner,
        structured_context: str,
        raw_context: str,
        metadata: dict,
        key_prefix: str,
    ) -> str:
        use_structured = (
            HypothesisConfig.GENERATOR_AUX_USE_STRUCTURED_CONTEXT
            and bool(structured_context.strip())
        )
        primary_context = structured_context if use_structured else raw_context
        primary_context = self._truncate_generator_aux_text(primary_context, raw=not use_structured)
        metadata[f"{key_prefix}_context_strategy"] = "structured" if use_structured else "raw"
        metadata[f"{key_prefix}_raw_fallback_used"] = False

        response = runner(primary_context)
        if response or not use_structured or not HypothesisConfig.GENERATOR_AUX_ENABLE_RAW_FALLBACK:
            return response

        fallback_context = self._truncate_generator_aux_text(raw_context, raw=True)
        metadata[f"{key_prefix}_context_strategy"] = "structured_then_raw_fallback"
        metadata[f"{key_prefix}_raw_fallback_used"] = True
        return runner(fallback_context)

    def _parallel_validate_hypotheses(
        self,
        hypotheses: list,
        domain: str,
        metrics: dict = None,
        metrics_prefix: str = "validation",
    ) -> list:
        """
        骞惰楠岃瘉澶氫釜鍋囪鐨勮川閲?
        """
        reports = [None] * len(hypotheses)
        if metrics is not None:
            self._record_stage_decision(metrics, "cache_hits", f"{metrics_prefix}_report_exact_reuse_hits", 0)
            self._record_stage_decision(metrics, "cache_hits", f"{metrics_prefix}_report_exact_reuse_misses", len(hypotheses))

        subset_hypotheses = list(hypotheses or [])
        missing_indices = list(range(len(subset_hypotheses)))

        if HypothesisConfig.USE_BATCH_VALIDATION:
            print(colored(f"   [Batch] Validating {len(subset_hypotheses)} hypotheses...", "cyan"))
            start_time = time.time()
            subset_reports = self.hypothesis_validator.batch_validate(subset_hypotheses, domain)
            elapsed = time.time() - start_time
            print(colored(f"   [Batch] Validation completed in {elapsed:.1f}s", "cyan"))
            for idx, report in zip(missing_indices, subset_reports):
                reports[idx] = report
            return reports

        if not HypothesisConfig.USE_PARALLEL_EVAL:
            for idx in missing_indices:
                hyp = hypotheses[idx]
                report = self.hypothesis_validator.validate(hyp, domain)
                reports[idx] = report
            return reports
        
        print(colored(f"   [Parallel] Validating {len(subset_hypotheses)} hypotheses...", "cyan"))
        start_time = time.time()
        
        with ThreadPoolExecutor(max_workers=HypothesisConfig.MAX_PARALLEL_WORKERS) as executor:
            future_to_idx = {
                executor.submit(self.hypothesis_validator.validate, hyp, domain): i
                for i, hyp in zip(missing_indices, subset_hypotheses)
            }
            
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    reports[idx] = future.result(timeout=HypothesisConfig.VALIDATION_TIMEOUT)
                except Exception as e:
                    print(colored(f"   [Validation Error] Hypothesis {idx+1}: {str(e)[:40]}", "red"))
                    reports[idx] = None

        elapsed = time.time() - start_time
        print(colored(f"   [Parallel] Validation completed in {elapsed:.1f}s", "cyan"))

        return reports
    
    def _parallel_refine_hypotheses(self, hypotheses: list, quality_reports: list, domain: str) -> tuple:
        """
        骞惰鏀硅繘澶氫釜鍋囪
        """
        if not HypothesisConfig.USE_PARALLEL_EVAL:
            improved = list(hypotheses)
            improved_reports = list(quality_reports)
            changed_indices = []
            for i, report in enumerate(quality_reports):
                if report and not self._report_meets_target_grade(report):
                    structured_feedback = self._build_refine_feedback_context(report)
                    raw_feedback = self._build_raw_generator_context(str(report))
                    improved_hyp = self._call_with_structured_context_fallback(
                        runner=lambda context, current_hyp=hypotheses[i]: self.generator.refine_hypothesis(
                            current_hyp,
                            quality_feedback=context,
                            domain=domain,
                        ),
                        structured_context=structured_feedback,
                        raw_context=raw_feedback,
                        metadata={},
                        key_prefix=f"refine_{i}",
                    )
                    if improved_hyp and improved_hyp != hypotheses[i]:
                        improved[i] = improved_hyp
                        changed_indices.append(i)
            improved_reports = self._revalidate_refined_hypotheses(
                hypotheses=improved,
                quality_reports=improved_reports,
                changed_indices=changed_indices,
                domain=domain,
            )
            return improved, improved_reports
        
        print(colored(f"   [Parallel] Refining {len(hypotheses)} hypotheses...", "cyan"))
        start_time = time.time()
        
        def refine_single(idx):
            hyp = hypotheses[idx]
            report = quality_reports[idx]
            if not report or self._report_meets_target_grade(report):
                return idx, hyp, False
            
            structured_feedback = self._build_refine_feedback_context(report)
            raw_feedback = self._build_raw_generator_context(str(report))
            improved_hyp = self._call_with_structured_context_fallback(
                runner=lambda context: self.generator.refine_hypothesis(
                    hyp,
                    quality_feedback=context,
                    domain=domain,
                ),
                structured_context=structured_feedback,
                raw_context=raw_feedback,
                metadata={},
                key_prefix=f"refine_{idx}",
            )
            if improved_hyp and improved_hyp != hyp:
                return idx, improved_hyp, True
            return idx, hyp, False
        
        with ThreadPoolExecutor(max_workers=HypothesisConfig.MAX_PARALLEL_WORKERS) as executor:
            future_to_idx = {
                executor.submit(refine_single, i): i
                for i in range(len(hypotheses))
            }
            
            improved = [None] * len(hypotheses)
            improved_reports = [None] * len(hypotheses)
            changed_indices = []
            
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    result_idx, hyp, changed = future.result(timeout=HypothesisConfig.REFINE_TIMEOUT)
                    improved[result_idx] = hyp
                    improved_reports[result_idx] = quality_reports[result_idx]
                    if changed:
                        changed_indices.append(result_idx)
                except Exception as e:
                    print(colored(f"   [Refine Error] {str(e)[:40]}", "red"))
                    improved[idx] = hypotheses[idx]
                    improved_reports[idx] = quality_reports[idx]

        improved_reports = self._revalidate_refined_hypotheses(
            hypotheses=improved,
            quality_reports=improved_reports,
            changed_indices=changed_indices,
            domain=domain,
        )
        
        elapsed = time.time() - start_time
        print(colored(f"   [Parallel] Refinement completed in {elapsed:.1f}s", "cyan"))
        
        return improved, improved_reports
    
    def _parallel_debate_hypotheses(self, hypotheses: list, quality_reports: list, domain: str, metrics: dict = None) -> str:
        """
        骞惰瀵瑰涓亣璁捐繘琛岃京璁?
        """
        debate_plan = self._plan_debate_round_indices(hypotheses, quality_reports)
        if metrics is not None:
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_compact_quality_context",
                HypothesisConfig.DEBATE_COMPACT_QUALITY_CONTEXT,
            )
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_compact_rebuttal_context",
                HypothesisConfig.DEBATE_COMPACT_REBUTTAL_CONTEXT,
            )
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_round2_mode",
                debate_plan.get("mode", "full_two_rounds"),
            )
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_round2_candidate_indices",
                debate_plan.get("round_2_indices", []),
            )
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_round2_pruned_indices",
                debate_plan.get("pruned_indices", []),
            )
            self._record_stage_decision(
                metrics,
                "branch_decisions",
                "debate_step_retry_attempts",
                HypothesisConfig.DEBATE_STEP_RETRY_ATTEMPTS,
            )
        if not HypothesisConfig.USE_PARALLEL_EVAL:
            debates_context = ""
            for i, hyp in enumerate(hypotheses):
                history, local_metrics = self._run_single_debate(
                    hyp,
                    quality_reports[i],
                    domain,
                    i,
                    debate_plan=debate_plan,
                )
                debates_context += history
                self._merge_debate_metrics(metrics, local_metrics)
            return debates_context
        
        print(colored(f"   [Parallel] Debating {len(hypotheses)} hypotheses...", "cyan"))
        start_time = time.time()
        
        def debate_single(idx):
            hyp = hypotheses[idx]
            report = quality_reports[idx] if idx < len(quality_reports) else None
            return self._run_single_debate(hyp, report, domain, idx, debate_plan=debate_plan)
        
        with ThreadPoolExecutor(max_workers=HypothesisConfig.MAX_PARALLEL_WORKERS) as executor:
            future_to_idx = {
                executor.submit(debate_single, i): i
                for i in range(len(hypotheses))
            }
            
            results = [None] * len(hypotheses)
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    history, local_metrics = future.result(timeout=HypothesisConfig.DEBATE_TIMEOUT)
                    results[idx] = history
                    self._merge_debate_metrics(metrics, local_metrics)
                except Exception as e:
                    print(colored(f"   [Debate Error] Hypothesis {idx+1}: {str(e)[:40]}", "red"))
        
        debates_context = "".join([r for r in results if r])
        
        elapsed = time.time() - start_time
        print(colored(f"   [Parallel] Debate completed in {elapsed:.1f}s", "cyan"))
        
        return debates_context

    def _run_single_debate(self, hypothesis: str, quality_report, domain: str, hyp_idx: int, debate_plan: dict = None) -> tuple:
        """
        杩愯鍗曚釜鍋囪鐨勮京璁烘祦绋?
        """
        local_metrics = {"step_durations": {}, "branch_decisions": {}}
        current_trace = ""
        history = f"=== Hypothesis {hyp_idx + 1} ===\n[Initial Hypothesis]: {hypothesis}\n"
        round_2_indices = set((debate_plan or {}).get("round_2_indices", []))
        
        for round_idx in range(2):
            if round_idx == 1 and round_2_indices and hyp_idx not in round_2_indices:
                history += "\n[Round 2 Skipped]: Adaptive debate pruning kept round-1 evidence only.\n"
                continue
            round_name = "theoretical critique" if round_idx == 0 else "implementation critique"
            quality_context = self._build_debate_quality_context(quality_report) if quality_report else ""
            critique, _ = self._run_debate_step_with_retry(
                runner=lambda: self.critic.debate_hypothesis(
                    hypothesis,
                    quality_report=quality_context,
                    previous_debate_history=current_trace,
                    round_num=round_idx + 1,
                    domain_key=domain,
                ),
                metadata_getter=lambda: getattr(self.critic, "last_debate_metadata", {}),
                round_idx=round_idx,
                role_key="critic",
                hyp_idx=hyp_idx,
                local_metrics=local_metrics,
            )
            if not critique:
                critique = "Debate step failed after retry; no reliable critique was produced."

            defense, _ = self._run_debate_step_with_retry(
                runner=lambda: self.generator.debate(
                    hypothesis,
                    self._build_debate_rebuttal_critique(critique),
                    previous_debate_history=self._build_generator_debate_history_context(current_trace),
                ),
                metadata_getter=lambda: getattr(self.generator, "last_debate_metadata", {}),
                round_idx=round_idx,
                role_key="generator_rebuttal",
                hyp_idx=hyp_idx,
                local_metrics=local_metrics,
            )
            if not defense:
                defense = "Debate step failed after retry; no reliable defense was produced."
            if HypothesisConfig.DEBATE_USE_STRUCTURED_HISTORY:
                current_trace = self._append_debate_history_summary(
                    current_trace,
                    round_idx=round_idx,
                    round_name=round_name,
                    critique=critique,
                    defense=defense,
                )
            else:
                current_trace += f"\n[Round {round_idx+1} {round_name}]: {critique}\n"
                current_trace += f"[Round {round_idx+1} Generator Defense]: {defense}\n"
            history += f"\n[Round {round_idx+1} Critic]: {critique}\n[Round {round_idx+1} Generator Defense]: {defense}\n"
        
        return history, local_metrics

