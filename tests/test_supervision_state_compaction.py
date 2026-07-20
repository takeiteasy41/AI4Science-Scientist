import agents.supervision_engine as supervision_engine_module
from agents.supervision_engine import SupervisionEngine


def test_build_compact_supervision_state_view_keeps_phase_and_review_fields_but_excludes_bulky_branches():
    supervision_state = {
        "requested_stage": "stage2_real_dataset_validation",
        "current_phase": "artifact_validation",
        "current_phase_stage": "stage2_real_dataset_validation",
        "phase_reason": "artifact_contract_ready",
        "current_round": 3,
        "sent_actions": 2,
        "finalize_requested": False,
        "converged": False,
        "resume_context": {
            "resume_requested": True,
            "requested_stage": "stage2_real_dataset_validation",
            "follow_up_intent": "request_artifacts",
            "recommended_next_action": "generate_missing_stage2_artifacts",
            "state_aware_route": "stage_contract_incomplete",
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": ["implementation_review", "artifact_validation"],
                    "recorded_sequence": ["implementation_review"],
                    "current_phase": "artifact_validation",
                    "next_expected_phase": "artifact_validation",
                }
            }
        },
        "instruction_dispatch": {
            "stage2_real_dataset_validation": {
                "artifact_validation": {
                    "signature": "a" * 64,
                    "phase_reason": "artifact_contract_ready",
                    "source_label": "artifact_validation",
                    "round": 3,
                }
            }
        },
        "implementation_fit_review": {
            "max_rounds": 2,
            "stages": {
                "stage2_real_dataset_validation": {
                    "reviewed_digests": ["digest-a"],
                    "last_digest": "digest-a",
                    "latest_result": {
                        "verdict": "pass",
                        "implementation_digest": "digest-a",
                        "review_attempt": 1,
                    },
                    "history": [
                        {
                            "attempt": 1,
                            "verdict": "pass",
                            "gate_status": "passed",
                            "source": "heuristic",
                            "used_cached_result": False,
                            "digest": "digest-a",
                        }
                    ],
                }
            },
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "digest-a",
                "review_attempt": 1,
                "gate_status": "passed",
                "review_source": "heuristic",
                "round": 3,
            }
        },
        "artifact_probe": {"ready": True},
        "state_evidence": {"risk_flags": ["artifact_validation_failed"]},
        "progress_tracker": {"stuck_detected": False},
        "supervision_gate": {"can_dispatch": True},
    }

    compact = SupervisionEngine.build_compact_supervision_state_view(supervision_state)

    assert compact["current_phase"] == "stage_transition"
    assert compact["current_phase_stage"] == "stage2_real_dataset_validation"
    assert compact["implementation_fit_review"]["stages"]["stage2_real_dataset_validation"][
        "latest_result"
    ]["verdict"] == "pass"
    assert compact["instruction_dispatch"]["stage2_real_dataset_validation"][
        "artifact_validation"
    ]["signature"] == "a" * 64
    assert compact["resume_context"]["recommended_next_action"] == "generate_missing_stage2_artifacts"
    assert "artifact_probe" not in compact
    assert "state_evidence" not in compact
    assert "progress_tracker" not in compact
    assert "supervision_gate" not in compact


def test_update_observations_and_finalize_state_use_compact_supervision_view_for_state_evidence(monkeypatch):
    captured_summaries = []

    def _fake_build_state_evidence(**kwargs):
        captured_summaries.append(kwargs["experiment_state_summary"])
        return {"ok": True}

    monkeypatch.setattr(
        supervision_engine_module,
        "build_state_evidence",
        _fake_build_state_evidence,
    )

    supervision_state = {
        "requested_stage": "stage2_real_dataset_validation",
        "current_phase": "implementation_review",
        "current_phase_stage": "stage2_real_dataset_validation",
        "phase_reason": "review_in_progress",
        "instruction_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_review": {
                    "signature": "b" * 64,
                    "phase_reason": "review_in_progress",
                    "source_label": "implementation_review",
                    "round": 1,
                }
            }
        },
        "implementation_fit_review": {
            "max_rounds": 2,
            "stages": {
                "stage2_real_dataset_validation": {
                    "reviewed_digests": ["digest-a"],
                    "last_digest": "digest-a",
                    "latest_result": {"verdict": "revise", "implementation_digest": "digest-a"},
                }
            },
        },
        "progress_tracker": {"stuck_detected": False},
        "artifact_probe": {"ready": False},
    }

    SupervisionEngine.update_observations(
        supervision_state,
        round_idx=2,
        latest_message="still running",
        idle_rounds=0,
        observed_error_signal=False,
        observed_repair_signal=True,
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        supervision_gate={"can_dispatch": True},
        progress_tracker={"stuck_detected": False},
    )
    SupervisionEngine.finalize_state(
        supervision_state,
        current_round=2,
        sent_actions=1,
        finalize_requested=False,
        converged=False,
        latest_message="still running",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        stage_state={"current_stage": "stage2_real_dataset_validation"},
    )

    assert len(captured_summaries) == 2
    for summary in captured_summaries:
        compact = summary["supervision_state"]
        assert compact is not supervision_state
        assert compact["current_phase"] == "implementation_review"
        assert "artifact_probe" not in compact
        assert "progress_tracker" not in compact
        assert "state_evidence" not in compact
