from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.codex_run_layout import build_backend_readiness_root
from core.experiment_stage_contracts import resolve_stage_name
from core.stage_registry import normalize_stage


DEFAULT_READINESS_FILENAME = "codex_cli_stage_readiness.json"
DEFAULT_REQUIRED_PROMOTION_STAGES = (
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
)


def build_backend_readiness_path(*, project_root: Any | None = None) -> Path:
    return build_backend_readiness_root(project_root=project_root) / DEFAULT_READINESS_FILENAME


def _normalize_backend_readiness_stage(stage: Any) -> str:
    aliased = normalize_stage(stage)
    fallback = str(aliased or stage or "").strip()
    return resolve_stage_name(aliased, fallback)


class BackendReadinessRegistry:
    def __init__(
        self,
        *,
        project_root: Any | None = None,
        registry_path: Any | None = None,
    ) -> None:
        if registry_path is not None:
            self.registry_path = Path(registry_path).resolve()
        else:
            self.registry_path = build_backend_readiness_path(project_root=project_root)
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)

    def read(self) -> dict[str, Any]:
        if not self.registry_path.exists():
            return self._empty_payload()
        try:
            payload = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._empty_payload()
        return self._normalize_payload(payload)

    def write(self, payload: Any) -> dict[str, Any]:
        normalized = self._normalize_payload(payload)
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps(normalized, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return normalized

    def get_stage_entry(self, stage: Any) -> dict[str, Any]:
        normalized_stage = _normalize_backend_readiness_stage(stage)
        payload = self.read()
        stages = (
            payload.get("stages", {})
            if isinstance(payload.get("stages", {}), dict)
            else {}
        )
        return (
            stages.get(normalized_stage, {})
            if isinstance(stages.get(normalized_stage, {}), dict)
            else {}
        )

    def record_stage_readiness(
        self,
        stage: Any,
        *,
        verified: bool,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized_stage = _normalize_backend_readiness_stage(stage)
        payload = self.read()
        stages = (
            payload.get("stages", {})
            if isinstance(payload.get("stages", {}), dict)
            else {}
        )
        stages[normalized_stage] = {
            "verified": bool(verified),
            "details": details if isinstance(details, dict) else {},
        }
        payload["stages"] = stages
        payload["promotion_ready"] = self.can_promote_codex_to_default(
            payload=payload
        )
        return self.write(payload)

    def can_promote_codex_to_default(
        self,
        *,
        payload: Any | None = None,
        required_stages: tuple[str, ...] = DEFAULT_REQUIRED_PROMOTION_STAGES,
    ) -> bool:
        normalized_payload = self._normalize_payload(
            payload if isinstance(payload, dict) else self.read()
        )
        return self._payload_can_promote_codex_to_default(
            normalized_payload,
            required_stages=required_stages,
        )

    @staticmethod
    def _payload_can_promote_codex_to_default(
        normalized_payload: dict[str, Any],
        *,
        required_stages: tuple[str, ...] = DEFAULT_REQUIRED_PROMOTION_STAGES,
    ) -> bool:
        stages = (
            normalized_payload.get("stages", {})
            if isinstance(normalized_payload.get("stages", {}), dict)
            else {}
        )
        for stage_name in required_stages:
            entry = (
                stages.get(stage_name, {})
                if isinstance(stages.get(stage_name, {}), dict)
                else {}
            )
            if not bool(entry.get("verified", False)):
                return False
        return True

    @staticmethod
    def _empty_payload() -> dict[str, Any]:
        return {
            "backend": "codex_cli",
            "stages": {},
            "promotion_ready": False,
        }

    def _normalize_payload(self, payload: Any) -> dict[str, Any]:
        normalized = self._empty_payload()
        raw = payload if isinstance(payload, dict) else {}
        normalized["backend"] = str(raw.get("backend", "codex_cli") or "codex_cli").strip()

        normalized_stages: dict[str, Any] = {}
        stages = raw.get("stages", {})
        if isinstance(stages, dict):
            for stage_name, stage_entry in stages.items():
                normalized_stage_name = _normalize_backend_readiness_stage(stage_name)
                if not normalized_stage_name:
                    continue
                normalized_stages[normalized_stage_name] = {
                    "verified": bool(
                        stage_entry.get("verified", False)
                        if isinstance(stage_entry, dict)
                        else False
                    ),
                    "details": (
                        stage_entry.get("details", {})
                        if isinstance(stage_entry, dict)
                        and isinstance(stage_entry.get("details", {}), dict)
                        else {}
                    ),
                }
        normalized["stages"] = normalized_stages
        normalized["promotion_ready"] = self._payload_can_promote_codex_to_default(
            normalized,
        )
        return normalized
