from __future__ import annotations

import re
from typing import Any


def _normalize_search_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _contains_phrase(normalized_text: str, phrases: tuple[str, ...]) -> bool:
    return any(
        normalized_phrase and normalized_phrase in normalized_text
        for normalized_phrase in (
            _normalize_search_text(phrase) for phrase in phrases
        )
    )


def _score_phrase_matches(normalized_text: str, phrases: tuple[str, ...]) -> int:
    score = 0
    for phrase in phrases:
        normalized_phrase = _normalize_search_text(phrase)
        if normalized_phrase and normalized_phrase in normalized_text:
            score += len(normalized_phrase.split()) or 1
    return score


def _dedupe_non_empty_strings(values: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        deduped.append(normalized)
        seen.add(normalized)
    return deduped


def _normalize_anchor_text(value: Any) -> str:
    text = re.sub(r"[_/]+", " ", str(value or "").strip().lower())
    text = re.sub(r"[^a-z0-9\s-]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _matches_grounding_alias(value: Any, aliases: tuple[str, ...]) -> bool:
    normalized_value = _normalize_anchor_text(value)
    if not normalized_value:
        return False
    return any(
        normalized_alias and normalized_alias in normalized_value
        for normalized_alias in (
            _normalize_anchor_text(alias) for alias in aliases
        )
    )


def _match_grounding_anchor_bucket(
    query_entities: dict[str, Any] | None,
    bucket_name: str,
    searchable_text: str,
) -> list[str]:
    entities = query_entities if isinstance(query_entities, dict) else {}
    normalized_searchable_text = _normalize_anchor_text(searchable_text)
    if not normalized_searchable_text:
        return []

    matched: list[str] = []
    for raw_value in entities.get(bucket_name, []) or []:
        normalized_value = _normalize_anchor_text(raw_value)
        if not normalized_value or normalized_value in matched:
            continue
        if normalized_value in normalized_searchable_text:
            matched.append(normalized_value)
    return matched


def _count_phrase_hits(searchable_text: str, phrases: tuple[str, ...]) -> int:
    normalized_searchable_text = _normalize_anchor_text(searchable_text)
    if not normalized_searchable_text:
        return 0

    hit_count = 0
    seen: set[str] = set()
    for phrase in phrases:
        normalized_phrase = _normalize_anchor_text(phrase)
        if (
            not normalized_phrase
            or normalized_phrase in seen
            or normalized_phrase not in normalized_searchable_text
        ):
            continue
        seen.add(normalized_phrase)
        hit_count += 1
    return hit_count


class GenericHypothesisDomainPack:
    domain_key = "generic"
    grounding_profile_id = ""

    def infer_candidate_task(
        self,
        *,
        user_goal: str,
        literature_text: str,
        hypothesis_text: str = "",
    ) -> str:
        return ""

    def select_candidate_metric(
        self,
        *,
        task: str,
        best_metric: str,
        profile: Any,
    ) -> str:
        if best_metric:
            return best_metric
        return profile.select_default_metric("")

    def select_candidate_benchmark(
        self,
        *,
        task: str,
        best_benchmark: str,
        profile: Any,
    ) -> str:
        if best_benchmark:
            return best_benchmark
        return profile.resolve_benchmark_name("")

    def default_metric_for_task(self, task: str) -> str:
        return ""

    def default_benchmark_for_task(self, task: str) -> str:
        return ""

    def build_task_shortlist(
        self,
        *,
        inferred_task: str,
        profile: Any,
    ) -> list[str]:
        ordered_tasks = [inferred_task, *list(profile.task_aliases)]
        normalized_tasks = [
            profile.resolve_task_alias(task_name) for task_name in ordered_tasks
        ]
        return _dedupe_non_empty_strings(normalized_tasks)

    def should_lock_hypothesis_primary_protocol(
        self,
        *,
        task: str,
        hypothesis_text: str,
    ) -> bool:
        return False

    def infer_output_type(
        self,
        *,
        task: str,
        default_output_type: str,
    ) -> str:
        return default_output_type

    def normalize_metric_family(self, value: Any) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower())
        normalized = re.sub(r"_+", "_", normalized).strip("_")
        if not normalized:
            return ""
        metric_aliases = {
            "rmse": "rmse",
            "accuracy": "accuracy",
            "loss": "loss",
            "clash_score_mean": "clash_score_mean",
            "clash_score": "clash_score_mean",
        }
        return metric_aliases.get(normalized, normalized)

    def family_conflict_cues(
        self,
        *,
        expected_family: str,
        family_kind: str,
    ) -> tuple[str, ...]:
        return ()

    def benchmark_candidate_task_aliases(
        self,
        *,
        task: str,
        provider: str,
    ) -> tuple[str, ...]:
        return ()

    def benchmark_candidate_benchmark_aliases(
        self,
        *,
        benchmark: str,
        provider: str,
    ) -> tuple[str, ...]:
        return ()

    def benchmark_candidate_primary_alias_limit(
        self,
        *,
        task: str,
        provider: str,
    ) -> int | None:
        return None

    def benchmark_candidate_adjacent_slug_hints(
        self,
        *,
        task: str,
        provider: str,
    ) -> tuple[str, ...]:
        return ()

    def build_grounding_profile(
        self,
        *,
        title_text: str,
        short_hypothesis_text: str,
        baseline_text: str,
        task_text: str,
        benchmark_text: str,
    ) -> dict[str, Any]:
        return {
            "grounding_profile_active": False,
            "grounding_profile_id": "",
            "canonical_baseline_phrases": [],
            "canonical_task_phrases": [],
            "canonical_benchmark_phrases": [],
            "canonical_queries": [],
        }

    def grounding_profile_matches(
        self,
        query_entities: dict[str, Any] | None = None,
    ) -> bool:
        return False

    def passes_grounding_domain_gate(
        self,
        *,
        searchable_text: str,
        query_entities: dict[str, Any] | None = None,
    ) -> bool:
        return True

    def evaluate_grounding_paper(
        self,
        *,
        searchable_text: str,
        query_entities: dict[str, Any] | None = None,
        anchor_coverage: dict[str, Any] | None = None,
        overlap_score: float = 0.0,
        semantic_similarity: float = 0.0,
    ) -> dict[str, Any]:
        coverage = anchor_coverage if isinstance(anchor_coverage, dict) else {}
        domain_count = int(coverage.get("domain", 0) or 0)
        task_count = int(coverage.get("task", 0) or 0)
        baseline_count = int(coverage.get("baseline", 0) or 0)
        benchmark_count = int(coverage.get("benchmark", 0) or 0)
        mechanism_count = int(coverage.get("mechanism", 0) or 0)
        title_phrase_count = int(coverage.get("title_phrase", 0) or 0)

        anchor_gate_passed = (
            (domain_count > 0 or baseline_count > 0 or title_phrase_count > 0)
            and (
                mechanism_count > 0
                or task_count > 0
                or benchmark_count > 0
                or semantic_similarity >= 0.12
            )
        )
        match_score = (
            domain_count * 1.0
            + task_count * 1.3
            + baseline_count * 1.4
            + benchmark_count * 1.4
            + mechanism_count * 1.5
            + title_phrase_count * 0.8
            + overlap_score * 2.0
            + semantic_similarity * 2.0
        )
        return {
            "anchor_gate_passed": anchor_gate_passed,
            "match_score": round(match_score, 3),
        }


class ProteinStructureHypothesisDomainPack(GenericHypothesisDomainPack):
    domain_key = "protein_structure"
    grounding_profile_id = "protein_multi_state"

    TASK_CUES = {
        "protein_docking": (
            "docking",
            "dockq",
            "protein complex",
            "complex structure",
            "protein protein interaction",
            "binding interface",
        ),
        "multi_state_structure_prediction": (
            "multi state",
            "ensemble",
            "multi conformation",
            "alternative conformation",
            "alternative monomer conformation",
            "conformer ensemble",
            "conformer set",
            "functional state",
            "state transition",
            "conformational",
            "allosteric",
            "apo holo",
            "state sensitive",
            "state aware",
        ),
    }
    SET_VALUED_CUES = (
        "best of k",
        "coverage",
        "set matching",
        "set valued",
        "permutation invariant",
        "k mode",
        "mode ensemble",
        "conformer set",
        "alternative monomer conformation",
        "multi conformer",
    )
    TASK_DEFAULT_METRICS = {
        "single_state_structure_prediction": "tm_score",
        "multi_state_structure_prediction": "rmsd_mean",
        "protein_docking": "tm_score",
    }
    TASK_DEFAULT_BENCHMARKS = {
        "single_state_structure_prediction": "cameo",
        "multi_state_structure_prediction": "apo_holo_paired_set",
        "protein_docking": "cameo",
    }
    TASK_FALLBACKS = {
        "multi_state_structure_prediction": [
            "single_state_structure_prediction",
            "protein_docking",
        ],
        "protein_docking": [
            "single_state_structure_prediction",
            "multi_state_structure_prediction",
        ],
        "single_state_structure_prediction": [
            "multi_state_structure_prediction",
            "protein_docking",
        ],
    }
    GROUNDING_TASK_CUES = (
        "multi state structure prediction",
        "protein conformation prediction",
        "alternative conformation",
        "conformer ensemble",
        "conformational state",
        "conformational states",
        "conformational distribution",
        "conformational distributions",
        "apo holo",
        "multi conformation",
        "state transition",
    )
    GROUNDING_TASK_PHRASES = (
        "protein conformation prediction",
        "alternative conformation",
        "conformer ensemble",
    )
    GROUNDING_BENCHMARK_PHRASES = {
        "apo holo": (
            "apo holo",
            "apo holo paired set",
        ),
        "apo holo paired set": (
            "apo holo",
            "apo holo paired set",
        ),
    }
    GROUNDING_BASELINE_CANONICAL_ALIASES = {
        "esmfold": (
            "esmfold",
            "esm fold",
            "esmfold v1",
            "facebook esmfold",
            "facebook esmfold v1",
            "facebook/esmfold_v1",
            "facebook esmfold_v1",
        ),
        "openfold": (
            "openfold",
            "open fold",
        ),
        "alphafold": (
            "alphafold",
            "alphafold2",
            "alphafold 2",
            "alphafold3",
            "alphafold 3",
            "alpha fold",
        ),
        "bioemu": (
            "bioemu",
            "bio emu",
            "bio-emu",
        ),
    }
    BENCHMARK_CANDIDATE_TASK_ALIASES = {
        "paperswithcode": {
            "single_state_structure_prediction": (
                "protein structure prediction",
                "structured prediction",
            ),
            "multi_state_structure_prediction": (
                "protein structure prediction",
                "structured prediction",
                "protein conformation prediction",
            ),
            "protein_docking": (
                "protein docking",
                "protein complex prediction",
            ),
        },
        "wizwand_task_slug": {
            "single_state_structure_prediction": (
                "protein-structure-prediction",
            ),
            "multi_state_structure_prediction": (
                "protein-conformational-sampling",
                "protein-conformation-generation",
                "protein-structure-prediction",
            ),
            "protein_docking": (
                "protein-docking",
            ),
        },
    }
    BENCHMARK_CANDIDATE_ADJACENT_SLUG_HINTS = {
        "wizwand_adjacent_slug": {
            "multi_state_structure_prediction": (
                "protein-reconstruction",
            ),
        },
    }
    BENCHMARK_CANDIDATE_BENCHMARK_ALIASES = {
        "wizwand_benchmark_slug": {
            "cameo": (
                "cameo-18-low-confidence-targets-test",
            ),
        },
    }
    BENCHMARK_CANDIDATE_PRIMARY_ALIAS_LIMITS = {
        "wizwand_task_slug": {
            "multi_state_structure_prediction": 2,
        },
    }

    def _infer_task_from_text(self, normalized_text: str) -> str:
        docking_score = _score_phrase_matches(
            normalized_text,
            self.TASK_CUES["protein_docking"],
        )
        multi_state_score = _score_phrase_matches(
            normalized_text,
            self.TASK_CUES["multi_state_structure_prediction"],
        )
        if docking_score > 0 and docking_score >= multi_state_score:
            return "protein_docking"
        if multi_state_score > 0:
            return "multi_state_structure_prediction"
        return ""

    def infer_candidate_task(
        self,
        *,
        user_goal: str,
        literature_text: str,
        hypothesis_text: str = "",
    ) -> str:
        normalized_hypothesis = _normalize_search_text(f"{user_goal}\n{hypothesis_text}")
        if normalized_hypothesis:
            hypothesis_task = self._infer_task_from_text(normalized_hypothesis)
            if hypothesis_task:
                return hypothesis_task
        normalized_text = _normalize_search_text(f"{user_goal}\n{literature_text}")
        return self._infer_task_from_text(normalized_text)

    def select_candidate_metric(
        self,
        *,
        task: str,
        best_metric: str,
        profile: Any,
    ) -> str:
        if best_metric and best_metric != "capri":
            return best_metric
        return self.default_metric_for_task(task) or profile.select_default_metric("")

    def select_candidate_benchmark(
        self,
        *,
        task: str,
        best_benchmark: str,
        profile: Any,
    ) -> str:
        if best_benchmark:
            return best_benchmark
        return self.default_benchmark_for_task(task) or profile.resolve_benchmark_name("")

    def default_metric_for_task(self, task: str) -> str:
        return self.TASK_DEFAULT_METRICS.get(str(task or "").strip(), "")

    def default_benchmark_for_task(self, task: str) -> str:
        return self.TASK_DEFAULT_BENCHMARKS.get(str(task or "").strip(), "")

    def build_task_shortlist(
        self,
        *,
        inferred_task: str,
        profile: Any,
    ) -> list[str]:
        fallback_tasks = self.TASK_FALLBACKS.get(
            str(inferred_task or "").strip(),
            self.TASK_FALLBACKS["single_state_structure_prediction"],
        )
        ordered_tasks = [inferred_task, *fallback_tasks, *list(profile.task_aliases)]
        normalized_tasks = [
            profile.resolve_task_alias(task_name) for task_name in ordered_tasks
        ]
        return _dedupe_non_empty_strings(normalized_tasks)

    def should_lock_hypothesis_primary_protocol(
        self,
        *,
        task: str,
        hypothesis_text: str,
    ) -> bool:
        return (
            str(task or "").strip() == "multi_state_structure_prediction"
            and _contains_phrase(
                _normalize_search_text(hypothesis_text),
                self.SET_VALUED_CUES,
            )
        )

    def infer_output_type(
        self,
        *,
        task: str,
        default_output_type: str,
    ) -> str:
        normalized_task = str(task or "").strip().lower()
        if normalized_task == "multi_state_structure_prediction":
            return "ensemble_best_of_k"
        if normalized_task == "protein_docking":
            return "complex_structure"
        return default_output_type

    def normalize_metric_family(self, value: Any) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower())
        normalized = re.sub(r"_+", "_", normalized).strip("_")
        if not normalized:
            return ""
        metric_aliases = {
            "tm_score": "tm_score",
            "tmscore": "tm_score",
            "tm": "tm_score",
            "rmsd": "rmsd_mean",
            "rmsd_mean": "rmsd_mean",
            "reconstruction_rmsd_angstrom": "rmsd_mean",
            "global_reconstruction_rmsd_angstrom": "rmsd_mean",
            "local_reconstruction_rmsd_angstrom": "rmsd_mean",
            "recon_rmsd_mean": "rmsd_mean",
            "recon_rmsd_angstrom": "rmsd_mean",
            "rmse": "rmse",
            "accuracy": "accuracy",
            "loss": "loss",
            "clash_score_mean": "clash_score_mean",
            "clash_score": "clash_score_mean",
        }
        if normalized in metric_aliases:
            return metric_aliases[normalized]
        if "rmsd" in normalized:
            return "rmsd_mean"
        if "tm" in normalized and "score" in normalized:
            return "tm_score"
        if "clash" in normalized:
            return "clash_score_mean"
        return normalized

    def family_conflict_cues(
        self,
        *,
        expected_family: str,
        family_kind: str,
    ) -> tuple[str, ...]:
        normalized_expected = str(expected_family or "").strip()
        conflict_cues = {
            "task_family": {
                "multi_state_structure_prediction": (
                    "single_state_structure_prediction",
                    "single_state",
                    "single",
                ),
                "single_state_structure_prediction": (
                    "multi_state_structure_prediction",
                    "multi_state",
                    "apo_holo",
                    "conformational_ensemble",
                ),
            },
            "dataset_family": {
                "apo_holo_paired_set": ("cameo", "casp"),
                "cameo": ("apo_holo", "apo_holo_paired_set"),
                "casp": ("apo_holo", "apo_holo_paired_set"),
            },
            "metric_family": {
                "rmsd_mean": ("tm_score", "tmscore", "plddt"),
                "tm_score": ("rmsd", "rmsd_mean", "clash_score"),
                "clash_score_mean": ("tm_score", "rmsd_mean"),
            },
        }
        return tuple(conflict_cues.get(family_kind, {}).get(normalized_expected, ()))

    def benchmark_candidate_task_aliases(
        self,
        *,
        task: str,
        provider: str,
    ) -> tuple[str, ...]:
        return tuple(
            self.BENCHMARK_CANDIDATE_TASK_ALIASES.get(provider, {}).get(
                str(task or "").strip(),
                (),
            )
        )

    def benchmark_candidate_benchmark_aliases(
        self,
        *,
        benchmark: str,
        provider: str,
    ) -> tuple[str, ...]:
        return tuple(
            self.BENCHMARK_CANDIDATE_BENCHMARK_ALIASES.get(provider, {}).get(
                str(benchmark or "").strip(),
                (),
            )
        )

    def benchmark_candidate_primary_alias_limit(
        self,
        *,
        task: str,
        provider: str,
    ) -> int | None:
        value = self.BENCHMARK_CANDIDATE_PRIMARY_ALIAS_LIMITS.get(provider, {}).get(
            str(task or "").strip()
        )
        return int(value) if value is not None else None

    def benchmark_candidate_adjacent_slug_hints(
        self,
        *,
        task: str,
        provider: str,
    ) -> tuple[str, ...]:
        return tuple(
            self.BENCHMARK_CANDIDATE_ADJACENT_SLUG_HINTS.get(provider, {}).get(
                str(task or "").strip(),
                (),
            )
        )

    def _is_protein_multi_state_grounding_context(self, *values: Any) -> bool:
        normalized_context = " ".join(
            _normalize_anchor_text(value)
            for value in values
            if _normalize_anchor_text(value)
        ).strip()
        if not normalized_context:
            return False
        return any(
            cue in normalized_context
            for cue in self.GROUNDING_TASK_CUES
        )

    def _canonicalize_grounding_baseline_phrases(self, value: Any) -> list[str]:
        matched: list[str] = []
        for canonical_name, aliases in self.GROUNDING_BASELINE_CANONICAL_ALIASES.items():
            if _matches_grounding_alias(value, aliases):
                matched.append(canonical_name)
        return matched

    def _canonicalize_multi_state_grounding_benchmark_phrases(
        self,
        value: Any,
    ) -> list[str]:
        normalized_value = _normalize_anchor_text(value)
        if not normalized_value:
            return []

        matched: list[str] = []
        for benchmark_hint, canonical_phrases in (
            self.GROUNDING_BENCHMARK_PHRASES.items()
        ):
            if benchmark_hint in normalized_value:
                for phrase in canonical_phrases:
                    normalized_phrase = _normalize_anchor_text(phrase)
                    if normalized_phrase and normalized_phrase not in matched:
                        matched.append(normalized_phrase)
        return matched[:3]

    def build_grounding_profile(
        self,
        *,
        title_text: str,
        short_hypothesis_text: str,
        baseline_text: str,
        task_text: str,
        benchmark_text: str,
    ) -> dict[str, Any]:
        profile_active = self._is_protein_multi_state_grounding_context(
            task_text,
            benchmark_text,
            title_text,
            short_hypothesis_text,
        )
        if not profile_active:
            return super().build_grounding_profile(
                title_text=title_text,
                short_hypothesis_text=short_hypothesis_text,
                baseline_text=baseline_text,
                task_text=task_text,
                benchmark_text=benchmark_text,
            )

        canonical_baseline_phrases = self._canonicalize_grounding_baseline_phrases(
            baseline_text
        )
        canonical_task_phrases = list(self.GROUNDING_TASK_PHRASES)
        canonical_benchmark_phrases = (
            self._canonicalize_multi_state_grounding_benchmark_phrases(benchmark_text)
        )
        canonical_queries: list[str] = []
        seen_queries: set[str] = set()

        def _append_canonical_query(*parts: str) -> None:
            canonical_query = " ".join(
                str(part or "").strip() for part in parts if str(part or "").strip()
            ).strip()
            if not canonical_query or canonical_query in seen_queries:
                return
            canonical_queries.append(canonical_query)
            seen_queries.add(canonical_query)

        if canonical_baseline_phrases and canonical_task_phrases and canonical_benchmark_phrases:
            for baseline_anchor in canonical_baseline_phrases[:2]:
                _append_canonical_query(
                    baseline_anchor,
                    canonical_task_phrases[0],
                    canonical_benchmark_phrases[0],
                )

        if canonical_task_phrases and canonical_benchmark_phrases:
            for task_phrase in canonical_task_phrases[:2]:
                _append_canonical_query(
                    task_phrase,
                    canonical_benchmark_phrases[0],
                )

        return {
            "grounding_profile_active": True,
            "grounding_profile_id": self.grounding_profile_id,
            "canonical_baseline_phrases": canonical_baseline_phrases,
            "canonical_task_phrases": canonical_task_phrases,
            "canonical_benchmark_phrases": canonical_benchmark_phrases,
            "canonical_queries": canonical_queries,
        }

    def grounding_profile_matches(
        self,
        query_entities: dict[str, Any] | None = None,
    ) -> bool:
        entities = query_entities if isinstance(query_entities, dict) else {}
        profile_id = str(entities.get("grounding_profile_id", "") or "").strip()
        if profile_id == self.grounding_profile_id:
            return True
        candidate_values = []
        for bucket_name in (
            "task_terms",
            "task_phrases",
            "benchmark_terms",
            "benchmark_phrases",
        ):
            candidate_values.extend(entities.get(bucket_name, []) or [])
        return self._is_protein_multi_state_grounding_context(*candidate_values)

    def passes_grounding_domain_gate(
        self,
        *,
        searchable_text: str,
        query_entities: dict[str, Any] | None = None,
    ) -> bool:
        if not self.grounding_profile_matches(query_entities):
            return True
        task_phrase_matches = _match_grounding_anchor_bucket(
            query_entities,
            "task_phrases",
            searchable_text,
        )
        benchmark_phrase_matches = _match_grounding_anchor_bucket(
            query_entities,
            "benchmark_phrases",
            searchable_text,
        )
        task_matches = _match_grounding_anchor_bucket(
            query_entities,
            "task_terms",
            searchable_text,
        )
        benchmark_matches = _match_grounding_anchor_bucket(
            query_entities,
            "benchmark_terms",
            searchable_text,
        )
        multi_state_cue_hits = _count_phrase_hits(
            searchable_text,
            self.GROUNDING_TASK_CUES,
        )
        return bool(
            task_phrase_matches
            or benchmark_phrase_matches
            or (
                multi_state_cue_hits > 0
                and (task_matches or benchmark_matches)
            )
        )

    def evaluate_grounding_paper(
        self,
        *,
        searchable_text: str,
        query_entities: dict[str, Any] | None = None,
        anchor_coverage: dict[str, Any] | None = None,
        overlap_score: float = 0.0,
        semantic_similarity: float = 0.0,
    ) -> dict[str, Any]:
        if not self.grounding_profile_matches(query_entities):
            return super().evaluate_grounding_paper(
                searchable_text=searchable_text,
                query_entities=query_entities,
                anchor_coverage=anchor_coverage,
                overlap_score=overlap_score,
                semantic_similarity=semantic_similarity,
            )

        coverage = anchor_coverage if isinstance(anchor_coverage, dict) else {}
        domain_count = int(coverage.get("domain", 0) or 0)
        task_count = int(coverage.get("task", 0) or 0)
        baseline_count = int(coverage.get("baseline", 0) or 0)
        benchmark_count = int(coverage.get("benchmark", 0) or 0)
        mechanism_count = int(coverage.get("mechanism", 0) or 0)
        title_phrase_count = int(coverage.get("title_phrase", 0) or 0)

        task_phrase_matches = _match_grounding_anchor_bucket(
            query_entities,
            "task_phrases",
            searchable_text,
        )
        benchmark_phrase_matches = _match_grounding_anchor_bucket(
            query_entities,
            "benchmark_phrases",
            searchable_text,
        )
        multi_state_cue_hits = _count_phrase_hits(
            searchable_text,
            self.GROUNDING_TASK_CUES,
        )
        anchor_gate_passed = (
            (
                len(task_phrase_matches) > 0
                or len(benchmark_phrase_matches) > 0
                or multi_state_cue_hits > 0
            )
            and (
                baseline_count > 0
                or mechanism_count > 0
                or domain_count > 0
                or semantic_similarity >= 0.08
            )
        )

        task_alignment_count = task_count + benchmark_count
        match_score = (
            domain_count * 0.7
            + task_count * 2.2
            + baseline_count * 1.4
            + benchmark_count * 2.1
            + mechanism_count * 1.1
            + title_phrase_count * 0.4
            + overlap_score * 1.6
            + semantic_similarity * 1.5
        )
        if task_alignment_count <= 0:
            match_score -= 2.6
        elif task_count > 0 and benchmark_count > 0:
            match_score += 0.8
        return {
            "anchor_gate_passed": anchor_gate_passed,
            "match_score": round(match_score, 3),
        }


_GENERIC_HYPOTHESIS_DOMAIN_PACK = GenericHypothesisDomainPack()
_PROTEIN_STRUCTURE_HYPOTHESIS_DOMAIN_PACK = ProteinStructureHypothesisDomainPack()
_DOMAIN_PACKS = {
    "protein_structure": _PROTEIN_STRUCTURE_HYPOTHESIS_DOMAIN_PACK,
}


def resolve_hypothesis_domain_pack(domain_key: Any) -> GenericHypothesisDomainPack:
    normalized_domain = str(domain_key or "").strip()
    if normalized_domain in _DOMAIN_PACKS:
        return _DOMAIN_PACKS[normalized_domain]
    return _GENERIC_HYPOTHESIS_DOMAIN_PACK


__all__ = [
    "GenericHypothesisDomainPack",
    "ProteinStructureHypothesisDomainPack",
    "resolve_hypothesis_domain_pack",
]
