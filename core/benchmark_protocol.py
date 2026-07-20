from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


BENCHMARK_PROTOCOL_SCHEMA_VERSION = "benchmark_protocol_v1"
BENCHMARK_CANDIDATE_SCHEMA_VERSION = "benchmark_candidate_v1"
BENCHMARK_EVIDENCE_BUNDLE_SCHEMA_VERSION = "benchmark_evidence_bundle_v1"

BENCHMARK_DIRECTIONS = ("lower_is_better", "higher_is_better")
BENCHMARK_SOURCE_TYPES = (
    "official_benchmark",
    "structured_leaderboard",
    "primary_paper",
    "rerun_baseline",
)
BENCHMARK_COMPARABILITY_LEVELS = ("exact", "partial", "adjacent", "invalid")
BENCHMARK_CONFIDENCE_LEVELS = ("high", "medium", "low", "unknown")
BENCHMARK_RESOLUTION_STATUSES = ("resolved", "fallback", "unresolved")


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


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BenchmarkProtocol(_StrictModel):
    schema_version: str = BENCHMARK_PROTOCOL_SCHEMA_VERSION
    domain: str
    task: str
    input_regime: str
    output_type: str
    dataset_or_benchmark: str
    split_or_cutoff: str = ""
    metric: str
    direction: Literal["lower_is_better", "higher_is_better"]
    comparison_mode: str
    provenance_policy: list[str] = Field(default_factory=list)

    @field_validator(
        "schema_version",
        "domain",
        "task",
        "input_regime",
        "output_type",
        "dataset_or_benchmark",
        "split_or_cutoff",
        "metric",
        "direction",
        "comparison_mode",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return _normalize_string(value)

    @field_validator("provenance_policy", mode="before")
    @classmethod
    def _normalize_provenance_policy(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @model_validator(mode="after")
    def _validate_required_fields(self) -> "BenchmarkProtocol":
        required_fields = (
            "domain",
            "task",
            "input_regime",
            "output_type",
            "dataset_or_benchmark",
            "metric",
            "comparison_mode",
        )
        for field_name in required_fields:
            if not getattr(self, field_name):
                raise ValueError(f"{field_name} must be non-empty")
        if not self.provenance_policy:
            raise ValueError("provenance_policy must contain at least one source type")
        return self


class BenchmarkCandidate(_StrictModel):
    schema_version: str = BENCHMARK_CANDIDATE_SCHEMA_VERSION
    model_name: str
    score: float
    metric: str
    dataset: str
    split: str = ""
    source_type: Literal[
        "official_benchmark",
        "structured_leaderboard",
        "primary_paper",
        "rerun_baseline",
    ]
    source_url: str = ""
    paper_doi: str = ""
    table_locator: str = ""
    raw_evidence_excerpt: str = ""
    comparability: Literal["exact", "partial", "adjacent", "invalid"]
    confidence: Literal["high", "medium", "low", "unknown"]

    @field_validator(
        "schema_version",
        "model_name",
        "metric",
        "dataset",
        "split",
        "source_type",
        "source_url",
        "paper_doi",
        "table_locator",
        "raw_evidence_excerpt",
        "comparability",
        "confidence",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return _normalize_string(value)

    @model_validator(mode="after")
    def _validate_required_fields(self) -> "BenchmarkCandidate":
        for field_name in ("model_name", "metric", "dataset"):
            if not getattr(self, field_name):
                raise ValueError(f"{field_name} must be non-empty")
        if not self.source_url and not self.paper_doi:
            raise ValueError("candidate must include source_url or paper_doi")
        return self


class BenchmarkEvidenceBundle(_StrictModel):
    schema_version: str = BENCHMARK_EVIDENCE_BUNDLE_SCHEMA_VERSION
    protocol: BenchmarkProtocol
    candidates: list[BenchmarkCandidate] = Field(default_factory=list)
    selected_target: BenchmarkCandidate | None = None
    resolution_status: Literal["resolved", "fallback", "unresolved"] = "unresolved"
    resolution_reason: str = ""
    claim_ceiling: str = ""

    @field_validator(
        "schema_version",
        "resolution_status",
        "resolution_reason",
        "claim_ceiling",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return _normalize_string(value)

    @model_validator(mode="after")
    def _validate_resolution_consistency(self) -> "BenchmarkEvidenceBundle":
        if self.resolution_status in {"resolved", "fallback"} and self.selected_target is None:
            raise ValueError("selected_target is required when bundle is resolved or fallback")
        if self.resolution_status == "unresolved" and self.selected_target is not None:
            raise ValueError("selected_target must be empty when resolution_status is unresolved")
        return self


def build_benchmark_protocol_model(payload: Any) -> BenchmarkProtocol:
    if isinstance(payload, BenchmarkProtocol):
        return payload
    return BenchmarkProtocol.model_validate(payload if isinstance(payload, dict) else {})


def normalize_benchmark_protocol_payload(payload: Any) -> dict[str, Any]:
    return build_benchmark_protocol_model(payload).model_dump(mode="python")


def build_benchmark_candidate_model(payload: Any) -> BenchmarkCandidate:
    if isinstance(payload, BenchmarkCandidate):
        return payload
    return BenchmarkCandidate.model_validate(payload if isinstance(payload, dict) else {})


def normalize_benchmark_candidate_payload(payload: Any) -> dict[str, Any]:
    return build_benchmark_candidate_model(payload).model_dump(mode="python")


def build_benchmark_evidence_bundle_model(payload: Any) -> BenchmarkEvidenceBundle:
    if isinstance(payload, BenchmarkEvidenceBundle):
        return payload
    return BenchmarkEvidenceBundle.model_validate(payload if isinstance(payload, dict) else {})


def normalize_benchmark_evidence_bundle_payload(payload: Any) -> dict[str, Any]:
    return build_benchmark_evidence_bundle_model(payload).model_dump(mode="python")


def build_empty_benchmark_evidence_bundle(protocol: Any) -> dict[str, Any]:
    return normalize_benchmark_evidence_bundle_payload(
        {
            "protocol": normalize_benchmark_protocol_payload(protocol),
            "candidates": [],
            "selected_target": None,
            "resolution_status": "unresolved",
            "resolution_reason": "",
            "claim_ceiling": "",
        }
    )


__all__ = [
    "BENCHMARK_CANDIDATE_SCHEMA_VERSION",
    "BENCHMARK_COMPARABILITY_LEVELS",
    "BENCHMARK_CONFIDENCE_LEVELS",
    "BENCHMARK_DIRECTIONS",
    "BENCHMARK_EVIDENCE_BUNDLE_SCHEMA_VERSION",
    "BENCHMARK_PROTOCOL_SCHEMA_VERSION",
    "BENCHMARK_RESOLUTION_STATUSES",
    "BENCHMARK_SOURCE_TYPES",
    "BenchmarkCandidate",
    "BenchmarkEvidenceBundle",
    "BenchmarkProtocol",
    "build_benchmark_candidate_model",
    "build_benchmark_evidence_bundle_model",
    "build_benchmark_protocol_model",
    "build_empty_benchmark_evidence_bundle",
    "normalize_benchmark_candidate_payload",
    "normalize_benchmark_evidence_bundle_payload",
    "normalize_benchmark_protocol_payload",
]
