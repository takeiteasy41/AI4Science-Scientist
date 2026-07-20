import json

from agents.implementation_fit_reviewer import (
    REVIEW_BLOCKING_ACTION,
    ImplementationFitReviewer,
    record_review_feedback_dispatch,
)


def _base_stage_state(next_action: str = REVIEW_BLOCKING_ACTION) -> dict:
    return {
        "current_stage": "stage3_systematic_tuning",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "next_action": next_action,
        "completed": False,
        "supervisor_allow_paper_entry": False,
        "completed_stages": [
            "stage1_basic_validation",
            "stage2_real_dataset_validation",
        ],
        "stage_status": {
            "stage3_systematic_tuning": {
                "status": "in_progress",
                "evidence": [
                    "review_gate_status=blocked",
                    "technical_ready=True",
                ],
                "exit_criteria": [],
            },
            "completed": {
                "status": "pending",
                "evidence": [],
                "exit_criteria": [],
            },
        },
    }


class _FakeAdapter:
    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    def read_conversation_file(self, run_id: str, path: str) -> str:
        return self._files.get(path, "")


def _build_stage1_review_fixture() -> tuple[_FakeAdapter, dict]:
    entrypoint_path = "/workspace/project/results/stage1/generated/review_target.py"
    run_manifest_path = "/workspace/project/results/stage1/run_manifest.json"
    dataset_manifest_path = "/workspace/project/results/stage1/dataset_manifest.json"
    report_path = "/workspace/project/results/stage1/report.md"
    files = {
        run_manifest_path: json.dumps(
            {
                "stage_name": "stage1_basic_validation",
                "code_entrypoints": [entrypoint_path],
                "stage_evidence": {},
            },
            ensure_ascii=False,
        ),
        dataset_manifest_path: json.dumps(
            {
                "is_real_data": True,
                "data_source": {
                    "source": "ai4s_datasets",
                    "dataset_name": "protein_structures",
                    "dataset_id": "protein_structures_v1",
                },
            },
            ensure_ascii=False,
        ),
        report_path: "Stage 1 validation finished.",
        entrypoint_path: (
            "def run_stage1_validation():\n"
            "    metrics = {'rmsd_mean': 1.0}\n"
            "    return metrics\n"
        ),
    }
    artifact_probe = {
        "details": {
            "run_manifest_json": {"path": run_manifest_path},
            "dataset_manifest_json": {"path": dataset_manifest_path},
            "report_md": {"path": report_path},
        }
    }
    return _FakeAdapter(files), artifact_probe


def _build_stage1_proxy_only_review_fixture() -> tuple[_FakeAdapter, dict, str]:
    entrypoint_path = "/workspace/project/results/stage1/generated/run_stage1_protein_structure.py"
    run_manifest_path = "/workspace/project/results/stage1/run_manifest.json"
    dataset_manifest_path = "/workspace/project/results/stage1/dataset_manifest.json"
    report_path = "/workspace/project/results/stage1/report.md"
    files = {
        run_manifest_path: json.dumps(
            {
                "stage_name": "stage1_basic_validation",
                "code_entrypoints": [entrypoint_path],
                "stage_evidence": {},
                "package_changes": [],
            },
            ensure_ascii=False,
        ),
        dataset_manifest_path: json.dumps(
            {
                "is_real_data": True,
                "data_source": {
                    "source": "ai4s_datasets",
                    "dataset_name": "apo_holo_paired_set_proxy_from_local_pdbs",
                    "dataset_id": "1AKE-4AKE-local-pair",
                },
            },
            ensure_ascii=False,
        ),
        report_path: (
            "This is a lightweight Stage 1 proxy for functional validation, "
            "not a full BioEmu reproduction."
        ),
        entrypoint_path: (
            "import torch\n"
            "import torch.nn as nn\n"
            "\n"
            "class FrozenBackboneEncoder(nn.Module):\n"
            "    def __init__(self, input_dim, hidden_dim):\n"
            "        super().__init__()\n"
            "        self.net = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.GELU(), nn.Linear(hidden_dim, hidden_dim))\n"
            "\n"
            "class DeterministicStructureHead(nn.Module):\n"
            "    def __init__(self, hidden_dim):\n"
            "        super().__init__()\n"
            "        self.proj = nn.Linear(hidden_dim, 3)\n"
            "\n"
            "class ConditionalLatentEnsembleHead(nn.Module):\n"
            "    def __init__(self, hidden_dim, state_dim, components):\n"
            "        super().__init__()\n"
            "        self.mixture_logits = nn.Linear(hidden_dim, components)\n"
            "        self.component_means = nn.Linear(hidden_dim, components * 3)\n"
            "        self.component_offsets = nn.Linear(hidden_dim + state_dim, components * 3)\n"
            "\n"
            "    def forward(self, encoded, state_one_hot):\n"
            "        logits = self.mixture_logits(encoded)\n"
            "        weights = torch.softmax(logits, dim=-1)\n"
            "        means = self.component_means(encoded).view(-1, 2, 3)\n"
            "        offsets = self.component_offsets(torch.cat([encoded, state_one_hot], dim=-1)).view(-1, 2, 3)\n"
            "        return (weights.unsqueeze(-1) * (means + offsets)).sum(dim=1)\n"
            "\n"
            "class BioEmuLikeModel(nn.Module):\n"
            "    def __init__(self, input_dim, hidden_dim):\n"
            "        super().__init__()\n"
            "        self.encoder = FrozenBackboneEncoder(input_dim, hidden_dim)\n"
            "        self.head = ConditionalLatentEnsembleHead(hidden_dim, 2, 2)\n"
            "\n"
            "# 3. Write Artifacts\n"
            "report = 'This is a lightweight Stage 1 proxy for functional validation, not a full BioEmu reproduction.'\n"
        ),
    }
    artifact_probe = {
        "details": {
            "run_manifest_json": {"path": run_manifest_path},
            "dataset_manifest_json": {"path": dataset_manifest_path},
            "report_md": {"path": report_path},
        }
    }
    hypothesis = (
        "Replace only the BioEmu deterministic structure head with a conditional latent ensemble "
        "using explicit apo/holo state conditioning, best-of-K decoding, and a KL term."
    )
    return _FakeAdapter(files), artifact_probe, hypothesis


def test_apply_review_result_keeps_findings_and_releases_blocking_action_after_round_limit():
    stage_state = _base_stage_state()
    review_result = {
        "verdict": "revise",
        "gate_status": "exhausted",
        "round_limit_reached": True,
        "review_source": "heuristic",
        "origin_review_source": "heuristic",
        "used_cached_result": True,
        "review_attempt": 2,
        "summary": "Stage 3 still tunes the retrieval-conditioned Stage 2 baseline.",
        "blocking_issues": [
            "systematic_tuning_stage3.py still imports retrieval_conditioned_two_state_stage2.py"
        ],
        "required_changes": [
            "Tune the hypothesis-faithful Stage 2 path instead of the retrieval-conditioned proxy."
        ],
    }

    updated = ImplementationFitReviewer._apply_review_result(stage_state, review_result)
    evidence = "\n".join(updated["stage_status"]["stage3_systematic_tuning"]["evidence"])

    assert updated["next_action"] == "continue_stage3_systematic_tuning"
    assert "implementation_fit_review_findings_verdict=revise" in evidence
    assert "implementation_fit_review_verdict=revise" in evidence
    assert "implementation_fit_review_gate_status=exhausted" in evidence
    assert "implementation_fit_review_policy=force_artifact_phase_after_round_limit" in evidence
    assert "implementation_fit_review_blocking_issue=" in evidence
    assert "implementation_fit_review_required_change=" in evidence


def test_stage1_proxy_only_live_like_fixture_no_longer_passes_heuristic_review():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    adapter, artifact_probe, hypothesis = _build_stage1_proxy_only_review_fixture()
    stage_state = {
        "current_stage": "stage1_basic_validation",
        "current_stage_exit_ready": True,
        "stage_transition_candidate": False,
        "next_action": "continue_stage1_basic_validation",
        "completed": False,
        "supervisor_allow_paper_entry": False,
        "completed_stages": [],
        "stage_status": {
            "stage1_basic_validation": {
                "status": "in_progress",
                "evidence": [],
                "exit_criteria": [],
            }
        },
    }

    _, result = reviewer.review_stage_exit_candidate(
        adapter=adapter,
        run_id="run-1",
        hypothesis=hypothesis,
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_message="Stage 1 run completed.",
        supervision_state={},
        max_rounds=2,
    )

    combined_issues = " ".join(result["blocking_issues"]).lower()
    combined_changes = " ".join(result["required_changes"]).lower()

    assert result["verdict"] == "revise"
    assert result["gate_status"] == "blocked"
    assert result["round_limit_reached"] is False
    assert "proxy" in combined_issues
    assert ("hypothesis" in combined_issues or "distinctive" in combined_issues)
    assert ("latent" in combined_issues or "best-of-k" in combined_issues or "kl" in combined_issues)
    assert ("hypothesis" in combined_changes or "mechanism" in combined_changes or "latent" in combined_changes)


def test_record_review_feedback_dispatch_exhausts_repeated_same_feedback_at_round_limit():
    supervision_state = {
        "implementation_fit_review": {
            "max_rounds": 2,
            "stages": {
                "stage1_basic_validation": {
                    "latest_result": {
                        "implementation_digest": "digest-a",
                        "review_attempt": 1,
                        "verdict": "revise",
                        "gate_status": "blocked",
                        "round_limit_reached": False,
                        "review_source": "heuristic",
                        "summary": "The executable path still uses a lightweight proxy.",
                    },
                    "history": [],
                    "reviewed_digests": ["digest-a"],
                    "last_digest": "digest-a",
                    "dispatched_review_rounds": 1,
                    "feedback_dispatch_count": 1,
                    "pending_result": {},
                }
            },
        },
        "implementation_fit_review_dispatch": {
            "stage1_basic_validation": {
                "implementation_digest": "digest-a",
                "review_attempt": 1,
                "gate_status": "blocked",
                "review_source": "heuristic",
                "round": 2,
            }
        },
    }

    record_review_feedback_dispatch(
        supervision_state,
        current_stage="stage1_basic_validation",
        round_idx=12,
    )

    stage_review = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]
    dispatch = supervision_state["implementation_fit_review_dispatch"][
        "stage1_basic_validation"
    ]

    assert stage_review["latest_result"]["gate_status"] == "exhausted"
    assert stage_review["latest_result"]["round_limit_reached"] is True
    assert stage_review["latest_result"]["review_attempt"] == 2
    assert stage_review["feedback_dispatch_count"] == 2
    assert dispatch["gate_status"] == "exhausted"
    assert dispatch["review_attempt"] == 2


def test_store_review_result_history_records_gate_status_and_raw_verdict():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    supervision_state = {}

    reviewer._store_review_result(
        supervision_state=supervision_state,
        current_stage="stage3_systematic_tuning",
        max_rounds=2,
        result={
            "verdict": "revise",
            "gate_status": "exhausted",
            "round_limit_reached": True,
            "review_attempt": 2,
            "review_source": "heuristic",
            "summary": "Stage 3 still tunes the wrong Stage 2 baseline.",
            "blocking_issues": [
                "Stage 3 still imports the retrieval-conditioned Stage 2 baseline."
            ],
            "required_changes": [
                "Switch Stage 3 tuning to the hypothesis-faithful Stage 2 path."
            ],
        },
    )

    latest_result = supervision_state["implementation_fit_review"]["stages"][
        "stage3_systematic_tuning"
    ]["latest_result"]
    history_entry = supervision_state["implementation_fit_review"]["stages"][
        "stage3_systematic_tuning"
    ]["history"][0]

    assert latest_result["gate_status"] == "exhausted"
    assert latest_result["findings_verdict"] == "revise"
    assert latest_result["policy"] == "force_artifact_phase_after_round_limit"
    assert history_entry["findings_verdict"] == "revise"
    assert history_entry["verdict"] == "revise"
    assert history_entry["gate_status"] == "exhausted"
    assert history_entry["round_limit_reached"] is True


def test_store_review_result_normalizes_inconsistent_passed_gate_status_for_revise_verdict():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    supervision_state = {}

    reviewer._store_review_result(
        supervision_state=supervision_state,
        current_stage="stage1_basic_validation",
        max_rounds=2,
        result={
            "verdict": "revise",
            "gate_status": "passed",
            "round_limit_reached": False,
            "review_attempt": 1,
            "review_source": "llm",
            "summary": "The executable path still uses a proxy implementation.",
            "blocking_issues": [
                "The main entrypoint still avoids the hypothesis-faithful path."
            ],
            "required_changes": [
                "Route execution through the hypothesis-faithful implementation."
            ],
        },
    )

    latest_result = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]["latest_result"]
    history_entry = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]["history"][0]

    assert latest_result["gate_status"] == "blocked"
    assert latest_result["policy"] == ""
    assert history_entry["gate_status"] == "blocked"


def test_store_review_result_tracks_explicit_dispatched_review_rounds_per_stage_instance():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    supervision_state = {}

    reviewer._store_review_result(
        supervision_state=supervision_state,
        current_stage="stage1_basic_validation",
        max_rounds=2,
        result={
            "implementation_digest": "digest-a",
            "review_attempt": 1,
            "verdict": "revise",
            "gate_status": "blocked",
            "round_limit_reached": False,
            "review_source": "heuristic",
        },
    )
    reviewer._store_review_result(
        supervision_state=supervision_state,
        current_stage="stage1_basic_validation",
        max_rounds=2,
        result={
            "implementation_digest": "digest-b",
            "review_attempt": 2,
            "verdict": "revise",
            "gate_status": "exhausted",
            "round_limit_reached": True,
            "review_source": "heuristic",
        },
    )

    stage_review = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]
    assert stage_review["dispatched_review_rounds"] == 2
    assert stage_review["reviewed_digests"] == ["digest-a", "digest-b"]


def test_record_review_feedback_dispatch_normalizes_gate_status_from_latest_result():
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "implementation_digest": "digest-1",
                        "review_attempt": 1,
                        "verdict": "revise",
                        "gate_status": "passed",
                        "round_limit_reached": False,
                        "review_source": "heuristic",
                    }
                }
            }
        }
    }

    record_review_feedback_dispatch(
        supervision_state,
        current_stage="stage2_real_dataset_validation",
        round_idx=1,
    )

    dispatch = supervision_state["implementation_fit_review_dispatch"][
        "stage2_real_dataset_validation"
    ]
    assert dispatch["implementation_digest"] == "digest-1"
    assert dispatch["review_attempt"] == 1
    assert dispatch["gate_status"] == "blocked"
    assert dispatch["review_source"] == "heuristic"
    assert dispatch["round"] == 1


def test_review_stage_exit_candidate_reuses_cached_digest_after_prompt_compaction():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    adapter, artifact_probe = _build_stage1_review_fixture()
    supervision_state = {}
    stage_state = {
        "current_stage": "stage1_basic_validation",
        "current_stage_exit_ready": True,
        "stage_transition_candidate": False,
        "next_action": "continue_stage1_basic_validation",
        "completed": False,
        "supervisor_allow_paper_entry": False,
        "completed_stages": [],
        "stage_status": {
            "stage1_basic_validation": {
                "status": "in_progress",
                "evidence": [],
                "exit_criteria": [],
            }
        },
    }

    _, first_result = reviewer.review_stage_exit_candidate(
        adapter=adapter,
        run_id="run-1",
        hypothesis="Run the stage-owned validation script directly.",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_message="First review pass completed.",
        supervision_state=supervision_state,
        max_rounds=2,
    )
    _, second_result = reviewer.review_stage_exit_candidate(
        adapter=adapter,
        run_id="run-1",
        hypothesis="Run the stage-owned validation script directly.",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_message="Second review pass completed.",
        supervision_state=supervision_state,
        max_rounds=2,
    )

    assert first_result["implementation_digest"]
    assert second_result["implementation_digest"] == first_result["implementation_digest"]
    assert second_result["used_cached_result"] is True
    assert second_result["review_attempt"] == 1
    stage_review = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]
    assert stage_review["latest_result"] == {}
    assert (
        stage_review["pending_result"]["implementation_digest"]
        == first_result["implementation_digest"]
    )
    assert stage_review["dispatched_review_rounds"] == 0


def test_review_stage_exit_candidate_does_not_inherit_exhausted_to_new_digest_without_new_feedback_round():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    adapter, artifact_probe = _build_stage1_review_fixture()
    entrypoint_path = next(
        path for path in adapter._files.keys() if path.endswith("review_target.py")
    )
    adapter._files[entrypoint_path] = (
        "def run_stage1_validation():\n"
        "    metrics = {'rmsd_mean': 2.0}\n"
        "    return metrics\n"
    )
    supervision_state = {
        "implementation_fit_review": {
            "max_rounds": 2,
            "stages": {
                "stage1_basic_validation": {
                    "reviewed_digests": ["digest-a", "digest-b"],
                    "history": [
                        {
                            "attempt": 1,
                            "findings_verdict": "revise",
                            "verdict": "revise",
                            "gate_status": "blocked",
                        },
                        {
                            "attempt": 2,
                            "findings_verdict": "revise",
                            "verdict": "revise",
                            "gate_status": "exhausted",
                            "round_limit_reached": True,
                        },
                    ],
                    "latest_result": {
                        "implementation_digest": "old-exhausted-digest",
                        "review_attempt": 2,
                        "verdict": "revise",
                        "gate_status": "exhausted",
                        "round_limit_reached": True,
                        "review_source": "heuristic",
                        "summary": "Old digest exhausted the explicit implementation-review budget.",
                    },
                    "last_digest": "old-exhausted-digest",
                    "dispatched_review_rounds": 2,
                    "pending_result": {},
                }
            },
        }
    }
    stage_state = {
        "current_stage": "stage1_basic_validation",
        "current_stage_exit_ready": True,
        "stage_transition_candidate": False,
        "next_action": "continue_stage1_basic_validation",
        "completed": False,
        "supervisor_allow_paper_entry": False,
        "completed_stages": [],
        "stage_status": {
            "stage1_basic_validation": {
                "status": "in_progress",
                "evidence": [],
                "exit_criteria": [],
            }
        },
    }

    _, result = reviewer.review_stage_exit_candidate(
        adapter=adapter,
        run_id="run-1",
        hypothesis="Run the stage-owned validation script directly.",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_message="New digest arrived after the explicit review budget was exhausted.",
        supervision_state=supervision_state,
        max_rounds=2,
    )

    stage_review = supervision_state["implementation_fit_review"]["stages"][
        "stage1_basic_validation"
    ]
    assert result["implementation_digest"] == "old-exhausted-digest"
    assert stage_review["latest_result"]["implementation_digest"] == "old-exhausted-digest"
    assert stage_review["pending_result"] == {}
    assert stage_review["dispatched_review_rounds"] == 2
