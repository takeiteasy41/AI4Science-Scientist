from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.benchmark_protocol import (
    BENCHMARK_SOURCE_TYPES,
    BenchmarkProtocol,
    normalize_benchmark_protocol_payload,
)


BENCHMARK_PROFILE_SCHEMA_VERSION = "benchmark_profile_v1"
DEFAULT_BENCHMARK_PROFILE_FALLBACK = "unknown"
BENCHMARK_PROFILE_FALLBACK_POLICIES = (
    "internal_baseline_first",
    "literature_reference_before_internal",
)
DEFAULT_PREFERRED_SOURCES = [
    "official_benchmark",
    "primary_paper",
    "rerun_baseline",
]
DOMAIN_PROFILE_OVERRIDES: dict[str, dict[str, Any]] = {
    "protein_structure": {
        "task_aliases": [
            "single_state_structure_prediction",
            "multi_state_structure_prediction",
            "protein_docking",
        ],
        "common_benchmarks": ["cameo", "apo_holo_paired_set"],
        "benchmark_aliases": {
            "cameo": ["CAMEO"],
            "apo_holo_paired_set": [
                "apo holo paired set",
                "apo-holo paired set",
            ],
        },
        "illegal_comparisons": [
            "do_not_compare_different_splits_as_same_sota",
            "do_not_compare_sequence_only_results_with_template_augmented_results_as_exact",
            "do_not_compare_rmsd_and_tm_score_as_same_leaderboard_rank",
        ],
        "fallback_policy": "literature_reference_before_internal",
    },
    "climate_modeling": {
        "task_aliases": [
            "weather_forecasting",
            "subseasonal_to_seasonal_prediction",
            "extreme_event_prediction",
        ],
        "common_benchmarks": ["era5", "weatherbench", "weatherbench2"],
        "benchmark_aliases": {
            "era5": ["ERA-5", "ECMWF ERA5"],
            "weatherbench": ["WeatherBench"],
            "weatherbench2": ["WeatherBench 2", "WeatherBench-2"],
        },
        "preferred_sources": [
            "official_benchmark",
            "structured_leaderboard",
            "primary_paper",
        ],
        "illegal_comparisons": [
            "do_not_compare_different_forecast_horizons_as_same_benchmark",
            "do_not_compare_different_spatial_resolutions_as_exact",
            "do_not_compare_reanalysis_and_operational_test_sets_as_same_split",
        ],
        "fallback_policy": "literature_reference_before_internal",
    },
    "neuroscience": {
        "task_aliases": [
            "brain_computer_interface",
            "neural_signal_decoding",
            "brain_network_analysis",
        ],
        "common_benchmarks": ["moabb", "openneuro", "bci_competition_iv"],
        "benchmark_aliases": {
            "moabb": ["MOABB", "Mother of All BCI Benchmarks"],
            "openneuro": ["OpenNeuro"],
            "bci_competition_iv": ["BCI Competition IV", "BCI Competition 4"],
        },
        "illegal_comparisons": [
            "do_not_compare_cross_subject_and_within_subject_results_as_exact",
            "do_not_compare_different_recording_modalities_as_same_benchmark",
            "do_not_compare_information_transfer_rate_and_decoding_accuracy_as_same_leaderboard_rank",
        ],
        "fallback_policy": "literature_reference_before_internal",
    },
    "drug_design": {
        "task_aliases": [
            "molecule_generation",
            "admet_prediction",
            "virtual_screening",
        ],
        "common_benchmarks": ["moses", "guacamol", "moleculenet"],
        "benchmark_aliases": {
            "moses": ["Molecular Sets Benchmark"],
            "guacamol": ["Guaca Mol"],
            "moleculenet": ["Molecule Net"],
        },
        "illegal_comparisons": [
            "do_not_compare_generation_and_property_prediction_tasks_as_exact",
            "do_not_compare_different_target_panels_as_same_benchmark",
            "do_not_compare_docking_scores_and_experimental_binding_affinity_as_same_metric",
        ],
        "fallback_policy": "literature_reference_before_internal",
    },
}
METRIC_TOKEN_ALIASES = {
    "rmsd": "rmsd_mean",
    "tm-score": "tm_score",
    "tm score": "tm_score",
    "plddt": "plddt",
    "dockq": "dockq",
    "capri": "capri",
    "proof length": "proof_length",
    "automation degree": "automation_degree",
    "novelty": "novelty",
    "complexity": "complexity",
    "transfection efficiency": "transfection_efficiency",
    "safety": "safety",
    "yield": "yield",
    "stability": "stability",
    "tissue specificity": "tissue_specificity",
    "rmsf": "rmsf",
    "deviation": "deviation",
    "free energy barrier": "free_energy_barrier",
    "correlation time": "correlation_time",
    "energy conservation": "energy_conservation",
    "bandgap": "bandgap",
    "formation energy": "formation_energy",
    "mobility": "mobility",
    "thermoelectric figure of merit": "thermoelectric_figure_of_merit",
    "curie temperature": "curie_temperature",
    "energy error": "energy_error",
    "reaction barrier": "reaction_barrier",
    "vibrational frequency": "vibrational_frequency",
    "ionization potential": "ionization_potential",
    "electron affinity": "electron_affinity",
    "accuracy": "accuracy",
    "quantum advantage": "quantum_advantage",
    "circuit depth": "circuit_depth",
    "fidelity": "fidelity",
    "training time": "training_time",
    "rmse": "rmse",
    "acc": "acc",
    "forecast skill": "forecast_skill",
    "extreme event recall": "extreme_event_recall",
    "climate sensitivity": "climate_sensitivity",
    "decoding accuracy": "decoding_accuracy",
    "roc-auc": "roc_auc",
    "information transfer rate": "information_transfer_rate",
    "correlation coefficient": "correlation_coefficient",
    "binding affinity": "binding_affinity",
    "admet prediction error": "admet_prediction_error",
    "validity": "validity",
    "synthesizability": "synthesizability",
    "conversion": "conversion",
    "selectivity": "selectivity",
    "tof": "tof",
    "activation energy": "activation_energy",
    "classification accuracy": "classification_accuracy",
    "anomaly detection f1": "anomaly_detection_f1",
    "parameter estimation error": "parameter_estimation_error",
    "signal-to-noise ratio": "signal_to_noise_ratio",
    "cfd accuracy": "cfd_accuracy",
    "turbulence statistics": "turbulence_statistics",
    "pressure difference error": "pressure_difference_error",
    "computational efficiency": "computational_efficiency",
    "lift-drag ratio": "lift_drag_ratio",
    "location error": "location_error",
    "magnitude error": "magnitude_error",
    "prediction accuracy": "prediction_accuracy",
    "warning time": "warning_time",
    "threshold voltage": "threshold_voltage",
    "power consumption": "power_consumption",
    "cutoff frequency": "cutoff_frequency",
    "task-specific custom metrics": "custom_metric",
}


def _normalize_string(value: Any) -> str:
    return str(value or "").strip()


def _normalize_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _normalize_string(item)
        if not text or text in seen:
            continue
        normalized.append(text)
        seen.add(text)
    return normalized


def normalize_benchmark_task_name(value: Any) -> str:
    text = _normalize_string(value).lower()
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def normalize_benchmark_name(value: Any) -> str:
    return normalize_benchmark_task_name(value)


def _normalize_task_alias_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        alias = normalize_benchmark_task_name(item)
        if not alias or alias in seen:
            continue
        normalized.append(alias)
        seen.add(alias)
    return normalized


def _normalize_benchmark_name_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        benchmark_name = normalize_benchmark_name(item)
        if not benchmark_name or benchmark_name in seen:
            continue
        normalized.append(benchmark_name)
        seen.add(benchmark_name)
    return normalized


def _normalize_rule_tag(value: Any) -> str:
    return normalize_benchmark_task_name(value)


def _normalize_rule_tag_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        tag = _normalize_rule_tag(item)
        if not tag or tag in seen:
            continue
        normalized.append(tag)
        seen.add(tag)
    return normalized


def _normalize_metric_token(token: str) -> str:
    text = _normalize_string(token)
    if not text:
        return ""
    lowered = text.lower()
    if lowered in METRIC_TOKEN_ALIASES:
        return METRIC_TOKEN_ALIASES[lowered]
    normalized = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")
    return normalized


def _extract_metrics_from_context(metrics_text: Any) -> list[str]:
    tokens = [_normalize_string(part) for part in str(metrics_text or "").split(",")]
    normalized: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        metric = _normalize_metric_token(token)
        if not metric or metric in seen:
            continue
        normalized.append(metric)
        seen.add(metric)
    return normalized


def _extract_parenthetical_terms(section_text: str) -> list[str]:
    extracted: list[str] = []
    for match in re.findall(r"\(([^)]*)\)", str(section_text or "")):
        for part in match.split(","):
            text = _normalize_string(part).lower()
            if not text:
                continue
            extracted.append(text)
    return extracted


def _extract_benchmarks_from_required_sections(sections: Any) -> list[str]:
    if not isinstance(sections, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for section in sections:
        section_text = _normalize_string(section)
        lowered = section_text.lower()
        if not any(keyword in lowered for keyword in ("dataset", "benchmark", "split")):
            continue
        for term in _extract_parenthetical_terms(section_text):
            if term in seen:
                continue
            normalized.append(term)
            seen.add(term)
    return normalized


def _normalize_benchmark_alias_mapping(value: Any) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        return {}
    normalized: dict[str, list[str]] = {}
    for canonical_name, aliases in value.items():
        canonical = normalize_benchmark_name(canonical_name)
        if not canonical:
            continue
        existing_aliases = list(normalized.get(canonical, []))
        seen = {canonical, *existing_aliases}
        normalized_aliases = list(existing_aliases)
        raw_aliases = aliases if isinstance(aliases, list) else [aliases]
        for alias in raw_aliases:
            normalized_alias = normalize_benchmark_name(alias)
            if not normalized_alias or normalized_alias in seen:
                continue
            normalized_aliases.append(normalized_alias)
            seen.add(normalized_alias)
        normalized[canonical] = normalized_aliases
    return normalized


def _merge_unique_lists(*values: Any) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        for item in _normalize_string_list(value):
            if item in seen:
                continue
            normalized.append(item)
            seen.add(item)
    return normalized


def _merge_unique_benchmark_names(*values: Any) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, (list, tuple, set)):
            continue
        for item in value:
            benchmark_name = normalize_benchmark_name(item)
            if not benchmark_name or benchmark_name in seen:
                continue
            normalized.append(benchmark_name)
            seen.add(benchmark_name)
    return normalized


def _load_domain_adapter_config() -> dict[str, dict[str, Any]]:
    from agents.domain_adapter import DomainAdapter

    config = getattr(DomainAdapter, "DOMAIN_CONFIG", {})
    return deepcopy(config if isinstance(config, dict) else {})


def _normalize_protocol_like(payload: Any) -> dict[str, Any]:
    if isinstance(payload, BenchmarkProtocol):
        return payload.model_dump(mode="python")
    if isinstance(payload, dict):
        try:
            return normalize_benchmark_protocol_payload(payload)
        except Exception:
            return {
                "domain": _normalize_string(payload.get("domain", "")),
                "task": _normalize_string(payload.get("task", "")),
                "dataset_or_benchmark": _normalize_string(
                    payload.get("dataset_or_benchmark", "")
                ),
                "metric": _normalize_string(payload.get("metric", "")),
            }
    return {}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BenchmarkProfile(_StrictModel):
    schema_version: str = BENCHMARK_PROFILE_SCHEMA_VERSION
    domain: str
    profile_name: str = ""
    task_aliases: list[str] = Field(default_factory=list)
    default_metrics: list[str] = Field(default_factory=list)
    common_benchmarks: list[str] = Field(default_factory=list)
    benchmark_aliases: dict[str, list[str]] = Field(default_factory=dict)
    preferred_sources: list[str] = Field(default_factory=list)
    illegal_comparisons: list[str] = Field(default_factory=list)
    fallback_policy: str = "internal_baseline_first"

    @field_validator(
        "schema_version",
        "domain",
        "profile_name",
        "fallback_policy",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return _normalize_string(value)

    @field_validator(
        "default_metrics",
        "preferred_sources",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("common_benchmarks", mode="before")
    @classmethod
    def _normalize_common_benchmarks(cls, value: Any) -> list[str]:
        return _normalize_benchmark_name_list(value)

    @field_validator("benchmark_aliases", mode="before")
    @classmethod
    def _normalize_benchmark_aliases(cls, value: Any) -> dict[str, list[str]]:
        return _normalize_benchmark_alias_mapping(value)

    @field_validator("task_aliases", mode="before")
    @classmethod
    def _normalize_task_aliases(cls, value: Any) -> list[str]:
        return _normalize_task_alias_list(value)

    @field_validator("illegal_comparisons", mode="before")
    @classmethod
    def _normalize_illegal_comparisons(cls, value: Any) -> list[str]:
        return _normalize_rule_tag_list(value)

    @field_validator("preferred_sources")
    @classmethod
    def _validate_preferred_sources(cls, value: list[str]) -> list[str]:
        invalid = [item for item in value if item not in BENCHMARK_SOURCE_TYPES]
        if invalid:
            raise ValueError(
                "preferred_sources contains unsupported source types: "
                + ", ".join(invalid)
            )
        return value

    @field_validator("fallback_policy")
    @classmethod
    def _validate_fallback_policy(cls, value: str) -> str:
        if value not in BENCHMARK_PROFILE_FALLBACK_POLICIES:
            raise ValueError(
                "fallback_policy must be one of: "
                + ", ".join(BENCHMARK_PROFILE_FALLBACK_POLICIES)
            )
        return value

    def resolve_task_alias(self, requested_task: Any = "") -> str:
        normalized_task = normalize_benchmark_task_name(requested_task)
        if normalized_task:
            return normalized_task
        if self.task_aliases:
            return self.task_aliases[0]
        return normalize_benchmark_task_name(self.domain)

    def select_default_metric(self, requested_metric: Any = "") -> str:
        normalized_metric = _normalize_metric_token(str(requested_metric or ""))
        if normalized_metric and normalized_metric in self.default_metrics:
            return normalized_metric
        if not self.default_metrics:
            return normalized_metric
        return self.default_metrics[0]

    def resolve_benchmark_name(self, requested_benchmark: Any = "") -> str:
        normalized_benchmark = normalize_benchmark_name(requested_benchmark)
        if normalized_benchmark:
            if normalized_benchmark in self.common_benchmarks:
                return normalized_benchmark
            for canonical_name, aliases in self.benchmark_aliases.items():
                if normalized_benchmark == canonical_name or normalized_benchmark in aliases:
                    return canonical_name
            return normalized_benchmark
        if self.common_benchmarks:
            return self.common_benchmarks[0]
        if self.benchmark_aliases:
            return next(iter(self.benchmark_aliases.keys()))
        return ""

    def get_source_priority(self) -> list[str]:
        return list(self.preferred_sources)

    def get_fallback_policy(self) -> str:
        return self.fallback_policy

    def is_illegal_comparison(self, comparison_rule: Any) -> bool:
        normalized_rule = _normalize_rule_tag(comparison_rule)
        return normalized_rule in self.illegal_comparisons


class BenchmarkProfileRegistry:
    def __init__(
        self,
        profiles: list[BenchmarkProfile | dict[str, Any]] | None = None,
        *,
        fallback_domain: str = DEFAULT_BENCHMARK_PROFILE_FALLBACK,
    ) -> None:
        self._profiles: dict[str, BenchmarkProfile] = {}
        self.fallback_domain = _normalize_string(fallback_domain) or DEFAULT_BENCHMARK_PROFILE_FALLBACK
        for profile in profiles or []:
            self.register(profile)

    def register(self, profile: BenchmarkProfile | dict[str, Any]) -> BenchmarkProfile:
        model = build_benchmark_profile_model(profile)
        self._profiles[model.domain] = model
        return model

    def _try_register_domain_adapter_profile(
        self,
        domain: Any,
    ) -> BenchmarkProfile | None:
        normalized_domain = _normalize_string(domain)
        if not normalized_domain or normalized_domain in self._profiles:
            return self._profiles.get(normalized_domain)

        domain_config = _load_domain_adapter_config()
        config_payload = domain_config.get(normalized_domain, {})
        if not isinstance(config_payload, dict) or not config_payload:
            return None

        return self.register(
            build_benchmark_profile_from_domain_adapter(normalized_domain)
        )

    def get(self, domain: Any, *, fallback_to_default: bool = True) -> BenchmarkProfile:
        normalized_domain = _normalize_string(domain)
        if normalized_domain in self._profiles:
            return self._profiles[normalized_domain]
        lazily_registered = self._try_register_domain_adapter_profile(normalized_domain)
        if lazily_registered is not None:
            return lazily_registered
        if fallback_to_default and self.fallback_domain in self._profiles:
            return self._profiles[self.fallback_domain]
        raise KeyError(f"benchmark profile not found for domain: {normalized_domain}")

    def has(self, domain: Any) -> bool:
        normalized_domain = _normalize_string(domain)
        if normalized_domain in self._profiles:
            return True
        domain_config = _load_domain_adapter_config()
        return isinstance(domain_config.get(normalized_domain, {}), dict) and bool(
            domain_config.get(normalized_domain, {})
        )

    def list_domains(self) -> list[str]:
        return list(self._profiles.keys())

    def materialize_domain_adapter_profiles(self) -> list[str]:
        for domain in sorted(_load_domain_adapter_config().keys()):
            self._try_register_domain_adapter_profile(domain)
        return self.list_domains()

    def dump(self) -> dict[str, dict[str, Any]]:
        return {
            domain: profile.model_dump(mode="python")
            for domain, profile in self._profiles.items()
        }

    def resolve_task_alias(
        self,
        domain: Any,
        requested_task: Any = "",
        *,
        fallback_to_default: bool = True,
    ) -> str:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.resolve_task_alias(requested_task)

    def select_default_metric(
        self,
        domain: Any,
        requested_metric: Any = "",
        *,
        fallback_to_default: bool = True,
    ) -> str:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.select_default_metric(requested_metric)

    def resolve_benchmark_name(
        self,
        domain: Any,
        requested_benchmark: Any = "",
        *,
        fallback_to_default: bool = True,
    ) -> str:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.resolve_benchmark_name(requested_benchmark)

    def get_source_priority(
        self,
        domain: Any,
        *,
        fallback_to_default: bool = True,
    ) -> list[str]:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.get_source_priority()

    def get_fallback_policy(
        self,
        domain: Any,
        *,
        fallback_to_default: bool = True,
    ) -> str:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.get_fallback_policy()

    def is_illegal_comparison(
        self,
        domain: Any,
        comparison_rule: Any,
        *,
        fallback_to_default: bool = True,
    ) -> bool:
        profile = self.get(domain, fallback_to_default=fallback_to_default)
        return profile.is_illegal_comparison(comparison_rule)

    def resolve_selection_from_protocol(
        self,
        protocol: Any,
        *,
        fallback_to_default: bool = True,
    ) -> dict[str, Any]:
        normalized_protocol = _normalize_protocol_like(protocol)
        requested_domain = normalized_protocol.get("domain", "")
        profile = self.get(
            requested_domain,
            fallback_to_default=fallback_to_default,
        )
        return {
            "domain": profile.domain,
            "profile_name": profile.profile_name,
            "resolved_task": profile.resolve_task_alias(
                normalized_protocol.get("task", "")
            ),
            "selected_metric": profile.select_default_metric(
                normalized_protocol.get("metric", "")
            ),
            "resolved_benchmark": profile.resolve_benchmark_name(
                normalized_protocol.get("dataset_or_benchmark", "")
            ),
            "common_benchmarks": list(profile.common_benchmarks),
            "source_priority": profile.get_source_priority(),
            "illegal_comparisons": list(profile.illegal_comparisons),
            "fallback_policy": profile.fallback_policy,
            "profile": deepcopy(profile.model_dump(mode="python")),
            "protocol": deepcopy(normalized_protocol),
        }


def build_benchmark_profile_model(payload: Any) -> BenchmarkProfile:
    if isinstance(payload, BenchmarkProfile):
        return payload
    return BenchmarkProfile.model_validate(payload if isinstance(payload, dict) else {})


def normalize_benchmark_profile_payload(payload: Any) -> dict[str, Any]:
    return build_benchmark_profile_model(payload).model_dump(mode="python")


def build_benchmark_profile_registry(
    profiles: list[BenchmarkProfile | dict[str, Any]] | None = None,
    *,
    fallback_domain: str = DEFAULT_BENCHMARK_PROFILE_FALLBACK,
) -> BenchmarkProfileRegistry:
    return BenchmarkProfileRegistry(profiles, fallback_domain=fallback_domain)


def build_benchmark_profile_from_domain_adapter(
    domain: Any,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_domain = _normalize_string(domain)
    domain_config = _load_domain_adapter_config()
    context = (
        domain_config.get(normalized_domain, {})
        if isinstance(domain_config.get(normalized_domain, {}), dict)
        else {}
    )
    merged_overrides = dict(DOMAIN_PROFILE_OVERRIDES.get(normalized_domain, {}))
    if isinstance(overrides, dict):
        merged_overrides.update(overrides)

    task_aliases = _normalize_task_alias_list(merged_overrides.get("task_aliases", []))
    if not task_aliases and normalized_domain:
        task_aliases = [normalize_benchmark_task_name(normalized_domain)]
    benchmark_aliases = _normalize_benchmark_alias_mapping(
        merged_overrides.get("benchmark_aliases", {})
    )
    default_metrics = _merge_unique_lists(
        _extract_metrics_from_context(context.get("metrics", "")),
        merged_overrides.get("default_metrics"),
    )
    common_benchmarks = _merge_unique_benchmark_names(
        _extract_benchmarks_from_required_sections(context.get("required_sections")),
        merged_overrides.get("common_benchmarks"),
        list(benchmark_aliases.keys()),
    )

    profile_payload = {
        "domain": normalized_domain,
        "profile_name": _normalize_string(
            merged_overrides.get("profile_name", context.get("name", normalized_domain))
        ),
        "task_aliases": task_aliases,
        "default_metrics": default_metrics,
        "common_benchmarks": common_benchmarks,
        "benchmark_aliases": benchmark_aliases,
        "preferred_sources": (
            _normalize_string_list(merged_overrides.get("preferred_sources"))
            if _normalize_string_list(merged_overrides.get("preferred_sources"))
            else list(DEFAULT_PREFERRED_SOURCES)
        ),
        "illegal_comparisons": _normalize_string_list(
            merged_overrides.get("illegal_comparisons", [])
        ),
        "fallback_policy": _normalize_string(
            merged_overrides.get("fallback_policy", "internal_baseline_first")
        )
        or "internal_baseline_first",
    }
    return normalize_benchmark_profile_payload(profile_payload)


def _build_default_profile_payloads() -> list[dict[str, Any]]:
    return [
        {
            "domain": "unknown",
            "profile_name": "Generic Cross-Domain Benchmark Profile",
            "task_aliases": ["general_scientific_prediction", "benchmark_unknown"],
            "default_metrics": ["accuracy", "rmse"],
            "common_benchmarks": [],
            "benchmark_aliases": {},
            "preferred_sources": DEFAULT_PREFERRED_SOURCES,
            "illegal_comparisons": [
                "do_not_claim_sota_when_dataset_or_split_is_unclear",
                "do_not_mix_incompatible_metrics_in_one_win_claim",
            ],
            "fallback_policy": "internal_baseline_first",
        },
        build_benchmark_profile_from_domain_adapter("protein_structure"),
        build_benchmark_profile_from_domain_adapter("climate_modeling"),
        build_benchmark_profile_from_domain_adapter("neuroscience"),
        build_benchmark_profile_from_domain_adapter("drug_design"),
    ]


DEFAULT_BENCHMARK_PROFILE_REGISTRY = build_benchmark_profile_registry(
    _build_default_profile_payloads(),
    fallback_domain=DEFAULT_BENCHMARK_PROFILE_FALLBACK,
)


def get_benchmark_profile(
    domain: Any,
    *,
    fallback_to_default: bool = True,
) -> dict[str, Any]:
    return deepcopy(
        DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(
            domain,
            fallback_to_default=fallback_to_default,
        ).model_dump(mode="python")
    )


def list_benchmark_profiles() -> dict[str, dict[str, Any]]:
    return list_benchmark_profiles_with_known_domains(include_known_domains=False)


def list_benchmark_profiles_with_known_domains(
    *,
    include_known_domains: bool = False,
) -> dict[str, dict[str, Any]]:
    if include_known_domains:
        DEFAULT_BENCHMARK_PROFILE_REGISTRY.materialize_domain_adapter_profiles()
    return deepcopy(DEFAULT_BENCHMARK_PROFILE_REGISTRY.dump())


def resolve_benchmark_profile_selection(
    domain: Any,
    *,
    task: Any = "",
    metric: Any = "",
    benchmark: Any = "",
    fallback_to_default: bool = True,
) -> dict[str, Any]:
    profile = DEFAULT_BENCHMARK_PROFILE_REGISTRY.get(
        domain,
        fallback_to_default=fallback_to_default,
    )
    return {
        "domain": profile.domain,
        "profile_name": profile.profile_name,
        "resolved_task": profile.resolve_task_alias(task),
        "selected_metric": profile.select_default_metric(metric),
        "resolved_benchmark": profile.resolve_benchmark_name(benchmark),
        "common_benchmarks": list(profile.common_benchmarks),
        "source_priority": profile.get_source_priority(),
        "illegal_comparisons": list(profile.illegal_comparisons),
        "fallback_policy": profile.fallback_policy,
        "profile": deepcopy(profile.model_dump(mode="python")),
    }


def resolve_benchmark_profile_selection_from_protocol(
    protocol: Any,
    *,
    fallback_to_default: bool = True,
) -> dict[str, Any]:
    return DEFAULT_BENCHMARK_PROFILE_REGISTRY.resolve_selection_from_protocol(
        protocol,
        fallback_to_default=fallback_to_default,
    )


__all__ = [
    "BENCHMARK_PROFILE_SCHEMA_VERSION",
    "DEFAULT_BENCHMARK_PROFILE_FALLBACK",
    "BENCHMARK_PROFILE_FALLBACK_POLICIES",
    "DEFAULT_BENCHMARK_PROFILE_REGISTRY",
    "DOMAIN_PROFILE_OVERRIDES",
    "BenchmarkProfile",
    "BenchmarkProfileRegistry",
    "build_benchmark_profile_model",
    "build_benchmark_profile_from_domain_adapter",
    "build_benchmark_profile_registry",
    "get_benchmark_profile",
    "list_benchmark_profiles",
    "list_benchmark_profiles_with_known_domains",
    "normalize_benchmark_name",
    "normalize_benchmark_task_name",
    "normalize_benchmark_profile_payload",
    "resolve_benchmark_profile_selection",
    "resolve_benchmark_profile_selection_from_protocol",
]
