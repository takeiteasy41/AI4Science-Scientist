import json
from pathlib import Path

from core.atomic_persistence import (
    atomic_replace,
    atomic_write_json,
    atomic_write_text,
)


def test_atomic_write_text_replaces_destination_without_tmp_residue(tmp_path):
    target = tmp_path / "report.md"

    atomic_write_text(target, "# report\n")

    assert target.read_text(encoding="utf-8") == "# report\n"
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob("report.md.*.tmp")) == []


def test_atomic_write_json_writes_parseable_payload(tmp_path):
    target = tmp_path / "run_manifest.json"
    payload = {"stage": "stage1_basic_validation", "metric": 1.23}

    atomic_write_json(target, payload, sort_keys=True)

    assert json.loads(target.read_text(encoding="utf-8")) == payload
    assert list(tmp_path.glob("run_manifest.json.*.tmp")) == []


def test_atomic_replace_moves_source_into_destination(tmp_path):
    source = tmp_path / "artifact.tmp"
    destination = tmp_path / "artifact.json"
    source.write_text('{"status":"ok"}', encoding="utf-8")

    result = atomic_replace(source, destination)

    assert result == str(destination.resolve())
    assert destination.read_text(encoding="utf-8") == '{"status":"ok"}'
    assert not source.exists()

