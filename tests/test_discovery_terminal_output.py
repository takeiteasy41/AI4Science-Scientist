import sys
from types import SimpleNamespace

from workflows import discovery_loop
from workflows.discovery_loop import DiscoveryWorkflow


def _build_workflow_stub():
    return object.__new__(DiscoveryWorkflow)


def test_build_host_run_status_lines_includes_status_runtime_artifact_and_metric():
    workflow = _build_workflow_stub()

    lines = workflow._build_host_run_status_lines(
        {
            "run_id": "run-1",
            "conversation_id": "conv-1",
            "sandbox_id": "sandbox-1",
            "current_stage": "stage5_component_ablation",
            "status": "failed_validation",
            "runtime_status": "incomplete",
            "artifact_status": "invalid",
            "metric_status": "valid",
            "latest_error": "",
            "status_file": "host_run_status.json",
            "latest_status_file": "latest_run_status.json",
            "host_next_action": "revise_hypothesis_faithful_implementation",
            "host_transition_gate_status": "blocked",
            "implementation_review_gate_status": "exhausted",
        }
    )

    assert "status: failed_validation" in lines
    assert "runtime_status: incomplete" in lines
    assert "artifact_status: invalid" in lines
    assert "metric_status: valid" in lines
    assert "latest_error: none" in lines
    assert "host_next_action: revise_hypothesis_faithful_implementation" in lines
    assert "host_transition_gate_status: blocked" in lines
    assert "implementation_review_gate_status: exhausted" in lines


def test_build_terminal_key_findings_adds_invalid_artifacts_and_run_manifest_blocker():
    workflow = _build_workflow_stub()

    findings = workflow._build_terminal_key_findings(
        {
            "key_findings": [
                "Final validation report exists but terminal packaging is inconsistent."
            ],
            "host_status": {
                "artifact_probe": {
                    "invalid": ["run_manifest_json"],
                    "details": {
                        "run_manifest_json": {
                            "error": "validation_report_stale_against_current_stage_artifacts"
                        }
                    },
                }
            },
        }
    )

    assert (
        "Final validation report exists but terminal packaging is inconsistent."
        in findings
    )
    assert "invalid artifacts: run_manifest_json" in findings
    assert (
        "run_manifest_json blocker: validation_report_stale_against_current_stage_artifacts"
        in findings
    )


def test_build_paper_gate_mode_line_includes_ignored_blockers_when_loose():
    workflow = _build_workflow_stub()

    line = workflow._build_paper_gate_mode_line(
        {
            "paper_readiness": {
                "paper_gate_mode": "loose",
                "ignored_blocking_issues": [
                    "supervisor_has_not_allowed_paper_entry"
                ],
            }
        }
    )

    assert line == (
        "paper_gate_mode: loose "
        "(ignored blockers: supervisor_has_not_allowed_paper_entry)"
    )


class _DummyStream:
    def __init__(self, encoding="gbk"):
        self.encoding = encoding
        self.calls = []

    def reconfigure(self, **kwargs):
        self.calls.append(dict(kwargs))
        if "encoding" in kwargs:
            self.encoding = kwargs["encoding"]


def test_configure_console_streams_prefers_utf8_on_windows(monkeypatch):
    fake_stdin = _DummyStream()
    fake_stdout = _DummyStream()
    fake_stderr = _DummyStream()
    kernel32_calls = []

    class _Kernel32:
        def SetConsoleOutputCP(self, value):
            kernel32_calls.append(("output", value))
            return 1

        def SetConsoleCP(self, value):
            kernel32_calls.append(("input", value))
            return 1

    fake_ctypes = SimpleNamespace(windll=SimpleNamespace(kernel32=_Kernel32()))

    monkeypatch.setattr(discovery_loop.os, "name", "nt")
    monkeypatch.setattr(discovery_loop.sys, "stdin", fake_stdin)
    monkeypatch.setattr(discovery_loop.sys, "stdout", fake_stdout)
    monkeypatch.setattr(discovery_loop.sys, "stderr", fake_stderr)
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)

    discovery_loop._configure_console_streams()

    assert kernel32_calls == [("output", 65001), ("input", 65001)]
    assert fake_stdin.calls == [{"encoding": "utf-8", "errors": "replace"}]
    assert fake_stdout.calls == [{"encoding": "utf-8", "errors": "replace"}]
    assert fake_stderr.calls == [{"encoding": "utf-8", "errors": "replace"}]


def test_sanitize_console_text_rewrites_mojibake_status_prefixes():
    text = (
        "\u9983\u6b8c Starting research task\n"
        "\u9983\u5e46 Identifying the research domain and translating the goal...\n"
        "\u9983\u6437 Generated new task ID: exp-1\n"
        "\u9241?Detected domain: Protein Structure Prediction\n"
        "\u9983\u6351 [CHECKPOINT] Domain identification completed and saved\n"
        "\u9983\ue765 Retrieving historical findings memory...\n"
        "\u9983\u644e Calling Librarian to retrieve external literature (extended mode)...\n"
        "\u9234\ue168\u7b0d Skipping the literature retrieval stage\n"
        "\u923f\u72c5\u7b0d Literature retrieval failed\n"
        "\u9242?generation task failed after reaching the maximum retry count"
    )

    sanitized = discovery_loop._sanitize_console_text(text)

    assert "[START] Starting research task" in sanitized
    assert "[INFO] Identifying the research domain and translating the goal..." in sanitized
    assert "[INFO] Generated new task ID: exp-1" in sanitized
    assert "[OK] Detected domain: Protein Structure Prediction" in sanitized
    assert "[CHECKPOINT] Domain identification completed and saved" in sanitized
    assert "[INFO] Retrieving historical findings memory..." in sanitized
    assert "[INFO] Calling Librarian to retrieve external literature (extended mode)..." in sanitized
    assert "[SKIP] Skipping the literature retrieval stage" in sanitized
    assert "[WARN] Literature retrieval failed" in sanitized
    assert "[ERROR] generation task failed after reaching the maximum retry count" in sanitized
