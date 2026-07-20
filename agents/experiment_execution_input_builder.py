from copy import deepcopy
from typing import Any, Dict, List

from agents.base import BaseAgent
from core.experiment_artifact_contracts import (
    build_stage_artifact_dir,
    build_stage_generated_dir,
    list_expected_artifact_filenames,
)
from core.experiment_spec import (
    build_experiment_spec,
    normalize_experiment_spec,
)
from core.experiment_stage_contracts import (
    EXPERIMENT_STAGE_ORDER as CANONICAL_EXPERIMENT_STAGE_ORDER,
    build_stage_contracts,
)
from core.settings import ExperimentConfig
from core.stage_runtime_config import (
    build_stage_runtime_config,
)


class ExperimentExecutionInputBuilder(BaseAgent):
    """Backend-neutral deterministic builder for experiment execution inputs."""

    EXPECTED_ARTIFACTS = list_expected_artifact_filenames(include_optional=True)
    EXPERIMENT_STAGE_ORDER = list(CANONICAL_EXPERIMENT_STAGE_ORDER)

    def __init__(
        self,
        *,
        name: str = "ExperimentExecutionInputBuilder",
        role: str | None = None,
    ):
        super().__init__(
            name=name,
            role=(
                role
                if isinstance(role, str) and role.strip()
                else (
                    "You are an AI4S experiment input compiler. "
                    "You convert a scientific hypothesis and execution objective into "
                    "a structured experiment execution package."
                )
            ),
        )

    def build_input_package(
        self,
        *,
        hypothesis: str,
        domain: str,
        user_goal: str,
        objective_context: Dict[str, Any],
        current_stage: str = "stage1_basic_validation",
        artifact_scope_id: str = "",
        resume_context: Dict[str, Any] | None = None,
        follow_up_context: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._build_fallback_package(
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            objective_context=objective_context,
            current_stage=current_stage,
            artifact_scope_id=artifact_scope_id,
            resume_context=resume_context,
            follow_up_context=follow_up_context,
        )

    def render_requirements_text(self, package: Dict[str, Any]) -> str:
        requirements = package.get("requirements", [])
        if not isinstance(requirements, list):
            requirements = []
        return "\n".join(
            str(item).strip() for item in requirements if str(item).strip()
        )

    def render_constraints_text(self, package: Dict[str, Any]) -> str:
        constraints = package.get("constraints", [])
        if not isinstance(constraints, list):
            constraints = []
        return "\n".join(
            str(item).strip() for item in constraints if str(item).strip()
        )

    def _build_fallback_package(
        self,
        *,
        hypothesis: str,
        domain: str,
        user_goal: str,
        objective_context: Dict[str, Any],
        current_stage: str,
        artifact_scope_id: str = "",
        resume_context: Dict[str, Any] | None = None,
        follow_up_context: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        objective_summary = str(objective_context.get("summary", "") or "").strip()
        primary_metric = str(
            objective_context.get("primary_metric", "") or "unknown"
        ).strip()
        normalized_stage = self._resolve_current_stage(
            current_stage,
            "stage1_basic_validation",
        )
        normalized_follow_up_context = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        resolved_follow_up_context = self._resolve_follow_up_context(
            resume_context=resume_context,
            follow_up_context=normalized_follow_up_context,
        )
        normalized_resume_context = self._normalize_resume_context(
            resume_context,
            normalized_stage,
            fallback=resolved_follow_up_context,
        )
        stage_runtime_config = build_stage_runtime_config(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        )
        artifact_schema = stage_runtime_config["artifact_schema"]
        experiment_results_dir = artifact_schema["experiment_results_dir"]
        stage_artifact_dir = artifact_schema["stage_artifact_dir"]
        stage_generated_dir = artifact_schema["stage_generated_dir"]
        stage_requirements = self._build_stage_runtime_requirements(
            stage_runtime_config
        ) + self._build_stage_package_requirements(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        )
        stage_constraints = self._build_stage_runtime_constraints(
            stage_runtime_config
        ) + self._build_stage_package_constraints(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        )
        resume_requirements = self._build_resume_context_requirements(
            normalized_resume_context
        )
        resume_constraints = self._build_resume_context_constraints(
            normalized_resume_context
        )
        return build_experiment_spec(
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            current_stage=normalized_stage,
            artifact_scope_id=artifact_scope_id,
            resume_context=normalized_resume_context,
            requirements=[
                f"User goal: {user_goal}"
                if user_goal
                else "User goal: validate the hypothesis",
                (
                    f"Objective summary: {objective_summary}"
                    if objective_summary
                    else "Objective summary: validate the hypothesis with a lightweight but credible experiment."
                ),
                f"Primary metric: {primary_metric}",
                "Use a small, credible dataset so the experiment runs quickly.",
                "Write reproducible code and keep the run lightweight.",
                "If code or environment setup fails, diagnose, fix, and rerun automatically.",
                f"Write detailed outputs for the current stage under {stage_artifact_dir}.",
                f"Mirror the current stage's canonical artifacts under {experiment_results_dir}.",
                f"Do not write shared-root canonical artifacts under /workspace/project/results/*.json for this run; keep them scoped under {experiment_results_dir}.",
                f"Keep stage-owned generated code under {stage_generated_dir}.",
                *resume_requirements,
                *self._build_follow_up_context_requirements(
                    normalized_resume_context,
                    resolved_follow_up_context,
                ),
                *stage_requirements,
            ],
            constraints=[
                f"Domain: {domain}",
                f"Dataset policy: {ExperimentConfig.EXPERIMENT_DATASET_POLICY}",
                f"GPU mode: {ExperimentConfig.EXPERIMENT_GPU_MODE}",
                f"Primary metric to expose: {primary_metric}",
                "Prefer industry-recognized but small datasets.",
                "Never claim synthetic, estimated, or placeholder metrics are real experimental measurements.",
                "Keep the experiment self-contained and reproducible.",
                *resume_constraints,
                *self._build_follow_up_context_constraints(
                    normalized_resume_context,
                    resolved_follow_up_context,
                ),
                *stage_constraints,
            ],
            dataset_policy=ExperimentConfig.EXPERIMENT_DATASET_POLICY,
            gpu_mode=ExperimentConfig.EXPERIMENT_GPU_MODE,
            expected_artifacts=list(self.EXPECTED_ARTIFACTS),
            stage_contracts=build_stage_contracts(),
            paper_entry_policy=ExperimentConfig.EXPERIMENT_PAPER_ENTRY_POLICY,
        )

    def _build_stage_runtime_requirements(
        self,
        stage_runtime_config: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(stage_runtime_config, dict):
            return []
        stage_requirement = (
            stage_runtime_config.get("stage_requirement", {})
            if isinstance(stage_runtime_config.get("stage_requirement", {}), dict)
            else {}
        )
        transition_contract = (
            stage_runtime_config.get("transition_contract", {})
            if isinstance(stage_runtime_config.get("transition_contract", {}), dict)
            else {}
        )
        validation_design_contract = (
            stage_runtime_config.get("validation_design_contract", {})
            if isinstance(stage_runtime_config.get("validation_design_contract", {}), dict)
            else {}
        )
        runtime_fingerprint_contract = (
            stage_runtime_config.get("runtime_fingerprint_contract", {})
            if isinstance(stage_runtime_config.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        artifact_schema = (
            stage_runtime_config.get("artifact_schema", {})
            if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
            else {}
        )
        contract = (
            stage_requirement.get("contract", {})
            if isinstance(stage_requirement.get("contract", {}), dict)
            else {}
        )
        required_evidence = [
            str(item).strip()
            for item in contract.get("required_evidence", [])
            if str(item).strip()
        ]
        requirements: List[str] = []
        goal = str(contract.get("goal", "") or "").strip()
        if goal:
            requirements.append(f"Current stage goal: {goal}")
        if required_evidence:
            requirements.append(
                "Current stage required evidence: "
                + "; ".join(required_evidence[:5])
            )
        next_stage = str(transition_contract.get("next_stage", "") or "").strip()
        if next_stage and next_stage != str(stage_runtime_config.get("stage", "") or ""):
            requirements.append(
                f"After supervisor-approved exit, the next stage target is {next_stage}."
            )
        if validation_design_contract:
            requirements.append(
                "Use the host-owned validation design review as the pre-execution source of truth for method contract, risk register, and claimability policy."
            )
        runtime_fingerprint_path = str(
            runtime_fingerprint_contract.get("runtime_fingerprint_path", "") or ""
        ).strip()
        if runtime_fingerprint_path:
            requirements.append(
                f"Write the runtime fingerprint candidate to {runtime_fingerprint_path} so host normalization can verify the scientific execution path."
            )
        evidence_rows_path = str(
            artifact_schema.get("evidence_rows_path", "") or ""
        ).strip()
        evidence_rows_required_row_types = [
            str(item).strip()
            for item in artifact_schema.get("evidence_rows_required_row_types", [])
            if str(item).strip()
        ]
        if evidence_rows_path and evidence_rows_required_row_types:
            requirements.append(
                f"Write the stage-local evidence_rows sidecar to {evidence_rows_path} with row families: "
                + ", ".join(evidence_rows_required_row_types)
                + "."
            )
        return requirements

    def _build_stage_runtime_constraints(
        self,
        stage_runtime_config: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(stage_runtime_config, dict):
            return []
        artifact_schema = (
            stage_runtime_config.get("artifact_schema", {})
            if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
            else {}
        )
        transition_contract = (
            stage_runtime_config.get("transition_contract", {})
            if isinstance(stage_runtime_config.get("transition_contract", {}), dict)
            else {}
        )
        validation_design_contract = (
            stage_runtime_config.get("validation_design_contract", {})
            if isinstance(stage_runtime_config.get("validation_design_contract", {}), dict)
            else {}
        )
        runtime_fingerprint_contract = (
            stage_runtime_config.get("runtime_fingerprint_contract", {})
            if isinstance(stage_runtime_config.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        constraints = [
            "Required exit phase sequence: "
            + " -> ".join(
                str(item).strip()
                for item in transition_contract.get(
                    "required_exit_phase_sequence", []
                )
                if str(item).strip()
            )
            + ".",
        ]
        if bool(artifact_schema.get("requires_real_data", False)):
            constraints.append(
                "Current stage completion evidence must be based on a real non-synthetic dataset."
            )
        if validation_design_contract:
            constraints.append(
                "Do not override host-derived validation design, source-of-truth order, or claimability policy with executor-authored free-form text."
            )
        critical_runtime_fields = [
            str(item).strip()
            for item in runtime_fingerprint_contract.get("critical_runtime_fields", [])
            if str(item).strip()
        ] if runtime_fingerprint_contract else []
        if critical_runtime_fields:
            constraints.append(
                "Critical runtime fields reserved for host verification: "
                + ", ".join(critical_runtime_fields)
                + "."
            )
        return constraints

    def _build_stage_package_requirements(
        self,
        stage: str,
        *,
        artifact_scope_id: str,
    ) -> List[str]:
        if stage == "stage1_basic_validation":
            return [
                "Stage 1 only: prioritize runnable correctness on a real, traceable, small dataset.",
                "Stage 1 completion must not rely on synthetic or proxy-only evidence.",
                "If the claimed Stage 1 method needs a public pretrained backbone and it is missing locally, use the approved restricted bootstrap path instead of ending at checkpoint-readiness probing.",
                "Treat the shared public pretrained backbone cache as reusable host infrastructure for approved public backbones only, not as a place for run-scoped checkpoints or stage-local outputs.",
                "Keep the first runnable implementation compact. Prefer a minimal script or a small set of files over a large initial architecture dump.",
                "Keep the first Stage 1 execution unit bounded: after AGENTS.md, inspect only the target runnable entrypoint, the checked-in validator when needed, and at most one required dataset/helper file before the first run.",
                "Reach a runnable signal quickly before polishing architecture or adding broader abstractions.",
                "If Stage 1 later receives a field-level blocker or runnable-path review finding, edit the stage-owned entrypoint or writer first and refresh artifacts only after that rerun.",
                f"Write newly generated Stage 1 scripts and helper files under {build_stage_generated_dir('stage1_basic_validation', artifact_scope_id=artifact_scope_id)}/ whenever possible.",
            ]
        if stage == "stage2_real_dataset_validation":
            return [
                "Stage 2 only: validate on a real, traceable, domain-relevant small dataset and produce complete artifacts.",
                "Before Stage 2 dataset loading, run /workspace/project/core/dataset_selector.py to materialize the fixed candidate plan and base dataset_manifest.json.",
                f"When Stage 2 starts, move or keep Stage 1-generated experiment code under {build_stage_generated_dir('stage1_basic_validation', artifact_scope_id=artifact_scope_id)}/ and write new Stage 2-owned code under {build_stage_generated_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}/.",
                "Keep the first Stage 2 execution unit bounded: after AGENTS.md, inspect only the fixed dataset_selection_plan.json, the Stage 2 dataset_manifest.json, and at most one reusable Stage 1/Stage 2 entrypoint before the first real-data run.",
                (
                    "Immediate first implementation step: after the Stage 2 dataset helper writes the candidate plan and "
                    "dataset_manifest.json, create a minimal Stage 2-owned runnable entrypoint, run "
                    "`python -m py_compile <script>` on it, execute one real-data Stage 2 pass, and write "
                    "Stage 2-owned run_manifest.json/report.md plus "
                    "`stage_evidence.stage2_artifact_validation` and "
                    "`stage_evidence.hypothesis_faithful_validation` before broader review."
                ),
                "For the Stage 2 entrypoint, one focused baseline read before editing and one verification read after editing are enough before rerun; do not keep reopening the same script in overlapping windows.",
                "If stage2_validation_report.json does not exist yet, rerun the Stage 2 validator before trying to open that report path.",
                "When `stage_evidence.hypothesis_faithful_validation.status='passed'`, copy every `core_hypothesis_components` string verbatim into `executed_components`.",
                "Keep dataset_manifest.json.data_source.source/dataset_name/dataset_id pinned to the helper-selected fixed candidate; record narrower PDB pairs, chains, or subset labels under split/description/helper metadata instead of replacing that identity.",
                "Prefer a small but non-trivial real dataset from skeleton, UCI, or HuggingFace sources; keep runtime manageable and avoid oversized benchmarks.",
            ]
        if stage == "stage3_systematic_tuning":
            return [
                "Stage 3 only: improve performance through systematic hyperparameter tuning while preserving the Stage 2 architecture.",
                "Tune only knobs such as learning rate, epoch count, batch size, optimizer, scheduler, regularization, or similar non-architectural parameters.",
                "If the hypothesis is improvement-oriented, use web or literature search to identify a credible SOTA/reference score and record a machine-readable comparison target.",
            ]
        if stage == "stage4_research_exploration":
            return [
                "Stage 4 only: run research-oriented extensions and broaden validation with additional small real datasets when feasible.",
                "Try creative but hypothesis-relevant modifications that can generate new insight, not just better numbers.",
                "Prefer validating on multiple additional small HuggingFace datasets when that materially improves scientific credibility.",
            ]
        if stage == "stage5_component_ablation":
            return [
                "Stage 5 only: run fair component ablations on datasets already established earlier.",
                "Reuse the same established datasets from earlier stages so ablation comparisons remain controlled and fair.",
            ]
        return []

    def _build_stage_package_constraints(
        self,
        stage: str,
        *,
        artifact_scope_id: str,
    ) -> List[str]:
        if stage == "stage1_basic_validation":
            return [
                "Do not treat Stage 1 artifacts as evidence that later stages are complete.",
                "Do not downgrade Stage 1 completion to synthetic or proxy-only evidence.",
                "Do not stop at checkpoint-readiness probing alone when an approved hypothesis-faithful backbone bootstrap path is available.",
                "Do not substitute a proxy, random-init, or placeholder backbone for the claimed Stage 1 scientific path.",
                "Do not write run-scoped checkpoints, fine-tuned weights, or generated stage artifacts into the shared public pretrained backbone cache.",
                "Do not attempt one oversized create/write action for a very large experiment file; split longer code into smaller edits or incremental file writes.",
                "Do not expand Stage 1 into a generic full-pipeline architecture before obtaining a minimal runnable experiment signal.",
                "Do not spend the first Stage 1 execution unit reopening metrics.json, dataset_manifest.json, run_manifest.json, or report.md unless you are updating one now or a concrete validator failure points to a missing field.",
                "Do not place validator scripts, thin wrappers, or generated execution code at /workspace/project; keep them inside the scoped results tree.",
            ]
        if stage == "stage2_real_dataset_validation":
            return [
                "The dataset must be real, traceable, and relevant to the scientific domain rather than merely convenient generic data.",
                "Do not call datasets.list_datasets or perform open-ended dataset discovery; stay inside the fixed helper-managed fallback order HuggingFace -> OpenML -> UCI.",
                f"Keep Stage 2 validators, generated code, and canonical artifacts under /workspace/project/results/{artifact_scope_id or '<artifact_scope_id>'}/..., not at /workspace/project or the shared results root.",
                "Do not stop after dataset selection alone or leave Stage 1 root mirrors active; Stage 2 startup is incomplete until the canonical root dataset_manifest/run_manifest/report reflect a Stage 2-owned execution path.",
                "Do not reopen AGENTS.md, task trackers, dataset catalogs, dataset directory listings, validator internals, or historical artifacts before the first runnable Stage 2 entrypoint exists and one real-data execution attempt has completed.",
            ]
        if stage == "stage3_systematic_tuning":
            return [
                "Tuning changes must stay at the hyperparameter level and must not change the Stage 2 architecture.",
                "Do not introduce new modules, architectural rewrites, or substitute the Stage 2 method path during Stage 3.",
                "Baseline and candidate numbers must include provenance; do not invent comparison numbers with no real run or literature source.",
            ]
        if stage == "stage4_research_exploration":
            return [
                "Do not collapse Stage 4 into another pure hyperparameter sweep; at least one experiment should test a genuinely new research idea or interpretation.",
                "Prefer additional small HuggingFace datasets when broader validation is needed, but keep them real and traceable.",
            ]
        if stage == "stage5_component_ablation":
            return [
                "Reuse previously established real datasets so ablation comparisons remain fair.",
                "Keep ablations controlled: change one component family at a time and preserve the rest of the pipeline whenever possible.",
            ]
        return []

    def _build_resume_context_requirements(
        self,
        resume_context: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(resume_context, dict) or not resume_context.get(
            "resume_requested",
            False,
        ):
            return []
        notes = [
            str(item).strip()
            for item in resume_context.get("carry_over_notes", [])
            if str(item).strip()
        ]
        if not notes:
            return [
                "Resume from the existing experiment context instead of restarting from a generic clean-slate plan.",
            ]
        compact_note = " | ".join(notes[:3])
        return [f"Resume context: {compact_note}"]

    def _build_resume_context_constraints(
        self,
        resume_context: Dict[str, Any],
    ) -> List[str]:
        if not isinstance(resume_context, dict) or not resume_context.get(
            "resume_requested",
            False,
        ):
            return []
        return [
            "Treat prior stage state, host recommendations, and structured artifact gaps from resume context as carry-over supervision context, not as disposable history.",
        ]

    def _build_follow_up_context_requirements(
        self,
        resume_context: Dict[str, Any],
        follow_up_context: Dict[str, Any],
    ) -> List[str]:
        context = self._resolve_follow_up_context(
            resume_context=resume_context,
            follow_up_context=follow_up_context,
        )
        follow_up_intent = str(
            context.get("follow_up_intent", "") or context.get("plan_type", "") or ""
        ).strip()
        recommended_next_action = str(
            context.get("recommended_next_action", "") or context.get("reason", "") or ""
        ).strip()
        state_aware_route = str(context.get("state_aware_route", "") or "").strip()

        requirements: List[str] = []
        if follow_up_intent:
            requirements.append(
                f"Follow-up intent: {follow_up_intent}. Treat this resumed run as a targeted continuation, not a fresh generic retry."
            )
        if state_aware_route:
            requirements.append(
                f"State-aware route: {state_aware_route}. Keep the next work specialized to this route."
            )
        if recommended_next_action:
            requirements.append(
                f"Recommended next action from host supervision: {recommended_next_action}."
            )
        return requirements[:3]

    def _build_follow_up_context_constraints(
        self,
        resume_context: Dict[str, Any],
        follow_up_context: Dict[str, Any],
    ) -> List[str]:
        context = self._resolve_follow_up_context(
            resume_context=resume_context,
            follow_up_context=follow_up_context,
        )
        recommended_next_action = str(
            context.get("recommended_next_action", "") or context.get("reason", "") or ""
        ).strip()
        state_aware_route = str(context.get("state_aware_route", "") or "").strip()
        if not (recommended_next_action or state_aware_route):
            return []
        return [
            "Do not discard the carried follow-up target and fall back to a generic stage-wide plan when the resumed run already has a state-aware continuation target.",
        ]

    def _resolve_current_stage(
        self,
        requested_stage: Any,
        fallback_stage: Any,
    ) -> str:
        stage = str(
            requested_stage or fallback_stage or "stage1_basic_validation"
        ).strip()
        if stage not in self.EXPERIMENT_STAGE_ORDER:
            return str(fallback_stage or "stage1_basic_validation").strip()
        return stage

    def _resolve_follow_up_context(
        self,
        *,
        resume_context: Dict[str, Any] | Any,
        follow_up_context: Dict[str, Any] | Any,
    ) -> Dict[str, Any]:
        normalized_resume_context = (
            resume_context if isinstance(resume_context, dict) else {}
        )
        explicit_follow_up_context = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        nested_resume_follow_up_context = (
            normalized_resume_context.get("follow_up_context", {})
            if isinstance(
                normalized_resume_context.get("follow_up_context", {}),
                dict,
            )
            else {}
        )
        legacy_resume_context = {
            "requested_stage": normalized_resume_context.get("requested_stage", ""),
            "follow_up_intent": normalized_resume_context.get("follow_up_intent", ""),
            "recommended_next_action": normalized_resume_context.get(
                "recommended_next_action", ""
            ),
            "state_aware_route": normalized_resume_context.get(
                "state_aware_route", ""
            ),
        }
        stage_loop = self._extract_canonical_stage_loop(
            explicit_follow_up_context,
            nested_resume_follow_up_context,
            normalized_resume_context,
        )

        def _first_non_empty(*values: Any) -> str:
            for value in values:
                normalized = str(value or "").strip()
                if normalized:
                    return normalized
            return ""

        resolved = {
            "requested_stage": _first_non_empty(
                explicit_follow_up_context.get("requested_stage", ""),
                explicit_follow_up_context.get("start_stage", ""),
                nested_resume_follow_up_context.get("requested_stage", ""),
                nested_resume_follow_up_context.get("start_stage", ""),
                legacy_resume_context.get("requested_stage", ""),
            ),
            "follow_up_intent": _first_non_empty(
                explicit_follow_up_context.get("follow_up_intent", ""),
                explicit_follow_up_context.get("plan_type", ""),
                nested_resume_follow_up_context.get("follow_up_intent", ""),
                nested_resume_follow_up_context.get("plan_type", ""),
                legacy_resume_context.get("follow_up_intent", ""),
            ),
            "recommended_next_action": _first_non_empty(
                explicit_follow_up_context.get("recommended_next_action", ""),
                explicit_follow_up_context.get("reason", ""),
                nested_resume_follow_up_context.get("recommended_next_action", ""),
                nested_resume_follow_up_context.get("reason", ""),
                legacy_resume_context.get("recommended_next_action", ""),
            ),
            "state_aware_route": _first_non_empty(
                explicit_follow_up_context.get("state_aware_route", ""),
                nested_resume_follow_up_context.get("state_aware_route", ""),
                legacy_resume_context.get("state_aware_route", ""),
            ),
        }
        if stage_loop:
            resolved["stage_loop"] = stage_loop
        return {
            key: value
            for key, value in resolved.items()
            if value not in ("", [], {})
        }

    def _normalize_resume_context(
        self,
        resume_context: Any,
        current_stage: str,
        *,
        fallback: Any = None,
    ) -> Dict[str, Any]:
        raw_context = resume_context if isinstance(resume_context, dict) else {}
        fallback_context = fallback if isinstance(fallback, dict) else {}

        carry_over_notes = raw_context.get("carry_over_notes")
        if not isinstance(carry_over_notes, list):
            carry_over_notes = fallback_context.get("carry_over_notes", [])
        carry_over_notes = [
            str(item).strip() for item in carry_over_notes if str(item).strip()
        ]

        requested_stage = self._resolve_current_stage(
            raw_context.get("requested_stage", current_stage),
            current_stage,
        )
        normalized = {
            "resume_requested": bool(
                raw_context.get(
                    "resume_requested",
                    fallback_context.get("resume_requested", False),
                )
            ),
            "resume_from": str(
                raw_context.get(
                    "resume_from",
                    fallback_context.get("resume_from", ""),
                )
                or ""
            ).strip(),
            "requested_stage": requested_stage,
            "carry_over_notes": carry_over_notes[:8],
            "sandbox_mode": self._resolve_sandbox_mode(
                raw_context.get(
                    "sandbox_mode",
                    fallback_context.get("sandbox_mode", "new"),
                )
            ),
            "sandbox_decision_reason": str(
                raw_context.get(
                    "sandbox_decision_reason",
                    fallback_context.get("sandbox_decision_reason", ""),
                )
                or ""
            ).strip(),
            "follow_up_intent": str(
                fallback_context.get(
                    "follow_up_intent",
                    fallback_context.get(
                        "plan_type",
                        raw_context.get("follow_up_intent", ""),
                    ),
                )
                or ""
            ).strip(),
            "recommended_next_action": str(
                fallback_context.get(
                    "recommended_next_action",
                    fallback_context.get(
                        "reason",
                        raw_context.get("recommended_next_action", ""),
                    ),
                )
                or ""
            ).strip(),
            "state_aware_route": str(
                fallback_context.get(
                    "state_aware_route",
                    raw_context.get("state_aware_route", ""),
                )
                or ""
            ).strip(),
            "stage_loop": self._extract_canonical_stage_loop(
                fallback_context,
                raw_context,
            ),
        }
        if normalized["requested_stage"] != current_stage:
            normalized["requested_stage"] = current_stage
        return normalized

    @staticmethod
    def _extract_canonical_stage_loop(*sources: Any) -> Dict[str, Any]:
        for source in sources:
            if not isinstance(source, dict):
                continue
            direct_stage_loop = source.get("stage_loop", {})
            if isinstance(direct_stage_loop, dict) and direct_stage_loop:
                return deepcopy(direct_stage_loop)
            nested_follow_up_context = source.get("follow_up_context", {})
            if not isinstance(nested_follow_up_context, dict):
                continue
            nested_stage_loop = nested_follow_up_context.get("stage_loop", {})
            if isinstance(nested_stage_loop, dict) and nested_stage_loop:
                return deepcopy(nested_stage_loop)
        return {}

    def _resolve_sandbox_mode(self, raw_mode: Any) -> str:
        mode = str(raw_mode or "auto").strip().lower()
        if mode not in {"auto", "reuse", "new"}:
            return "auto"
        return mode


__all__ = ["ExperimentExecutionInputBuilder"]
