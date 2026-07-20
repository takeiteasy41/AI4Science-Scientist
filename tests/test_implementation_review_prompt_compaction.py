import json
from copy import deepcopy

from agents.implementation_fit_reviewer import (
    ImplementationFitReviewer,
    _build_review_prompt_sections,
    build_review_prompt_size_summary,
)


class _FakeAdapter:
    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    def read_conversation_file(self, run_id: str, path: str) -> str:
        return self._files.get(path, "")


def _build_artifact_probe(
    *,
    run_manifest_path: str,
    dataset_manifest_path: str,
    report_path: str,
) -> dict:
    return {
        "details": {
            "run_manifest_json": {"path": run_manifest_path},
            "dataset_manifest_json": {"path": dataset_manifest_path},
            "report_md": {"path": report_path},
        }
    }


def _build_stage2_review_fixture(*, report_suffix: str = "") -> tuple[_FakeAdapter, dict]:
    entrypoint_path = "/workspace/project/results/stage2/generated/review_target.py"
    run_manifest_path = "/workspace/project/results/stage2/run_manifest.json"
    dataset_manifest_path = "/workspace/project/results/stage2/dataset_manifest.json"
    report_path = "/workspace/project/results/stage2/report.md"
    entrypoint_code = "\n".join(
        [
            "class StructuralTokenizer:",
            "    def __init__(self):",
            "        self.token_indices = []",
            "        self.codebooks = []",
            "",
            "def encode_coordinates(coords):",
            "    return coords",
            "",
            "def verify_se3_invariance(batch):",
            "    return batch",
            "",
            "def build_decoder(hidden_state):",
            "    return hidden_state",
            "",
        ]
        + [f"token_trace_{idx} = token_trace_{idx}\n" for idx in range(500)]
    )
    run_manifest_payload = {
        "stage_name": "stage2_real_dataset_validation",
        "code_entrypoints": [entrypoint_path],
        "package_changes": [f"package_change_{idx}" for idx in range(1, 9)],
        "stage_evidence": {
            "hypothesis_faithful_validation": {
                "status": "measured_real_experiment",
                "core_hypothesis_components": [
                    f"core_component_{idx}" for idx in range(1, 8)
                ],
                "executed_components": [f"executed_component_{idx}" for idx in range(1, 8)],
                "missing_critical_components": [
                    f"missing_component_{idx}" for idx in range(1, 7)
                ],
                "proxy_or_placeholder_components": [
                    f"proxy_component_{idx}" for idx in range(1, 7)
                ],
                "summary": " ".join(["faithful execution evidence"] * 80),
                "evidence": {"entrypoints": [entrypoint_path]},
                "extra_signal_1": "alpha",
                "extra_signal_2": "beta",
                "extra_signal_3": "gamma",
                "extra_signal_4": "delta",
                "extra_signal_5": "epsilon",
                "extra_signal_6": "zeta",
            }
        },
    }
    dataset_manifest_payload = {
        "is_real_data": True,
        "data_source": {
            "source": "ai4s_datasets",
            "dataset_name": "protein_structures",
            "dataset_id": "protein_structures_v1",
            "citation": "Local curated protein benchmark",
            "url": "https://example.invalid/protein_structures",
        },
    }
    files = {
        run_manifest_path: json.dumps(run_manifest_payload, ensure_ascii=False),
        dataset_manifest_path: json.dumps(dataset_manifest_payload, ensure_ascii=False),
        report_path: f"{report_suffix} Validation completed on local real PDB files. " * 80,
        entrypoint_path: entrypoint_code,
    }
    return _FakeAdapter(files), _build_artifact_probe(
        run_manifest_path=run_manifest_path,
        dataset_manifest_path=dataset_manifest_path,
        report_path=report_path,
    )


def test_review_prompt_size_helper_reports_stable_sections_without_llm_or_mutation():
    review_payload = {
        "current_stage": "stage2_real_dataset_validation",
        "project_reviewer_contract_for_llm": "Review executable implementation fidelity strictly.",
        "stage_contract_for_llm": "Stage 2 requires real-data validation artifacts.",
        "hypothesis": "Use a real-data protein structure validation path.",
        "latest_message_excerpt": "Run finished and wrote stage artifacts.",
        "review_context": {
            "code_entrypoints": ["/workspace/project/results/stage2/generated/run.py"],
            "package_changes": ["torch==2.0"],
            "dataset_context": {"source": "ai4s_datasets", "is_real_data": True},
            "stage_specific_evidence": {"hypothesis_faithful_validation": {"present": True}},
        },
        "entrypoint_snippets": [
            {
                "path": "/workspace/project/results/stage2/generated/run.py",
                "content_excerpt": "def run():\n    pass\n",
                "executable_excerpt": "def run():\n    pass\n",
            }
        ],
        "stage_specific_review_focus": "Check that the real-data execution path is actually wired.",
    }
    heuristic_result = {
        "verdict": "pass",
        "summary": "Looks runnable.",
        "blocking_issues": [],
        "required_changes": [],
    }
    review_history = [
        "attempt=1; verdict=revise; gate_status=blocked; source=heuristic; summary=Need real-data wiring"
    ]
    original_payload = deepcopy(review_payload)
    original_heuristic = deepcopy(heuristic_result)
    original_history = deepcopy(review_history)

    summary = build_review_prompt_size_summary(
        review_payload=review_payload,
        heuristic_result=heuristic_result,
        review_history=review_history,
        review_attempt=2,
        max_rounds=3,
    )

    assert review_payload == original_payload
    assert heuristic_result == original_heuristic
    assert review_history == original_history
    assert summary["payload_section_chars"].keys() == {
        "project_reviewer_contract_for_llm",
        "stage_contract_for_llm",
        "review_context_json",
        "review_context_for_llm_json",
        "entrypoint_snippets_json",
        "prompt_entrypoint_snippets_json",
    }
    assert summary["prompt_section_chars"].keys() == {
        "project_reviewer_contract_for_llm",
        "stage_contract_for_llm",
        "hypothesis",
        "latest_message_excerpt",
        "history_block",
        "heuristic_precheck_json",
        "review_context_for_llm_json",
        "prompt_entrypoint_snippets_json",
        "stage_specific_focus",
    }
    assert (
        summary["prompt_chars"]
        >= summary["prompt_section_chars"]["review_context_for_llm_json"]
    )
    assert (
        summary["prompt_section_chars"]["project_reviewer_contract_for_llm"]
        == summary["payload_section_chars"]["project_reviewer_contract_for_llm"]
    )
    assert summary["entrypoint_count"] == 1
    assert summary["history_items"] == 1


def test_build_review_payload_compacts_llm_context_and_prompt_snippets():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    adapter, artifact_probe = _build_stage2_review_fixture()

    review_payload = reviewer._build_review_payload(
        adapter=adapter,
        run_id="run-1",
        hypothesis=(
            "Use SE(3)-aware structural tokens with residual quantization and a "
            "reconstruction decoder on real protein data."
        ),
        current_stage="stage2_real_dataset_validation",
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe=artifact_probe,
        latest_message="Stage 2 run finished and refreshed stage-owned artifacts.",
    )
    summary = build_review_prompt_size_summary(
        review_payload=review_payload,
        heuristic_result={"verdict": "pass", "summary": "Looks runnable."},
        review_history=[],
        review_attempt=1,
        max_rounds=2,
    )
    sections = _build_review_prompt_sections(
        review_payload=review_payload,
        heuristic_result={"verdict": "pass", "summary": "Looks runnable."},
        review_history=[],
        review_attempt=1,
        max_rounds=2,
    )

    assert "review_context_for_llm" in review_payload
    assert "project_reviewer_contract_for_llm" in review_payload
    assert "stage_contract_for_llm" in review_payload
    assert "project_reviewer_contract_text" not in review_payload
    assert "stage_contract_text" not in review_payload
    assert "run_manifest_payload" not in review_payload
    assert "dataset_manifest_payload" not in review_payload
    assert "report_excerpt" not in review_payload
    assert review_payload["review_context_for_llm"]["package_changes"] == [
        "package_change_1",
        "package_change_2",
        "package_change_3",
        "package_change_4",
    ]
    assert review_payload["review_context_for_llm"]["package_change_count"] == 8
    assert (
        review_payload["review_context_for_llm"]["hypothesis_faithful_validation"][
            "core_hypothesis_components_count"
        ]
        == 7
    )
    assert "package_change_8" in json.dumps(review_payload["review_context"])
    assert "package_change_8" not in sections["review_context_json"]
    assert "core_component_7" not in sections["review_context_json"]
    assert (
        summary["payload_section_chars"]["review_context_for_llm_json"]
        < summary["payload_section_chars"]["review_context_json"]
    )
    assert (
        summary["payload_section_chars"]["prompt_entrypoint_snippets_json"]
        < summary["payload_section_chars"]["entrypoint_snippets_json"]
    )
    assert "Contract version:" not in sections["prompt"]
    assert "Required reviewer output format:" not in sections["prompt"]
    assert "Current stage goal:" not in sections["prompt"]
    prompt_snippets = json.loads(sections["snippets_json"])
    assert len(prompt_snippets) == 1
    assert len(prompt_snippets[0]["executable_excerpt"]) <= 2400


def test_heuristic_review_uses_structured_review_context_without_raw_manifest_payload():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    review_payload = {
        "current_stage": "stage1_basic_validation",
        "run_manifest_stage_name": "stage2_real_dataset_validation",
        "entrypoints": ["/workspace/project/results/stage1/generated/run.py"],
        "entrypoint_snippets": [
            {
                "path": "/workspace/project/results/stage1/generated/run.py",
                "content_excerpt": "def run():\n    return 1\n",
                "executable_excerpt": "def run():\n    return 1\n",
            }
        ],
        "hypothesis": "Use a runnable stage-local implementation path.",
        "review_context": {
            "dataset_context": {"source": "real_data"},
            "hypothesis_faithful_validation": {
                "core_hypothesis_components": ["stage1_encoder"],
            },
            "stage_specific_evidence": {},
        },
        "review_context_for_llm": {"dataset_context": {"source": "real_data"}},
    }

    result = reviewer._run_heuristic_review(
        review_payload,
        review_attempt=1,
        max_rounds=2,
    )

    assert result["verdict"] == "revise"
    assert any(
        "stage_name does not match the current review stage" in issue
        for issue in result["blocking_issues"]
    )


def test_implementation_digest_stays_stable_when_only_report_text_changes():
    reviewer = ImplementationFitReviewer(enable_llm=False)
    adapter_a, artifact_probe_a = _build_stage2_review_fixture(report_suffix="report-a")
    adapter_b, artifact_probe_b = _build_stage2_review_fixture(report_suffix="report-b")

    payload_a = reviewer._build_review_payload(
        adapter=adapter_a,
        run_id="run-1",
        hypothesis="Use a real-data protein validation path.",
        current_stage="stage2_real_dataset_validation",
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe=artifact_probe_a,
        latest_message="Run A finished.",
    )
    payload_b = reviewer._build_review_payload(
        adapter=adapter_b,
        run_id="run-1",
        hypothesis="Use a real-data protein validation path.",
        current_stage="stage2_real_dataset_validation",
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe=artifact_probe_b,
        latest_message="Run B finished.",
    )

    assert payload_a["review_context_for_llm"] == payload_b["review_context_for_llm"]
    assert payload_a["implementation_digest"] == payload_b["implementation_digest"]
    assert "report_excerpt" not in payload_a
    assert "report_excerpt" not in payload_b
