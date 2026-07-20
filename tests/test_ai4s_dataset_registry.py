import json
from pathlib import Path

import pytest

from core.ai4s_dataset_registry import (
    build_ai4s_dataset_catalog_path,
    build_ai4s_dataset_readme_path,
    is_ai4s_dataset_entry_usable,
    load_ai4s_dataset_catalog_entries,
    mark_ai4s_dataset_needs_refresh,
    record_ai4s_dataset_download_failed,
    record_ai4s_dataset_download_started,
    record_ai4s_dataset_download_succeeded,
)


def test_record_dataset_download_started_creates_catalog_entry_and_refreshes_readme(
    tmp_path,
):
    entry = record_ai4s_dataset_download_started(
        project_root=tmp_path,
        dataset_name="qm9",
        source="https://example.com/qm9.tar.gz",
        source_family="huggingface",
        target_dir="huggingface/qm9",
        description="QM9 refresh in progress.",
        modality="Molecular property matrix",
        domain_tags=["chemistry", "qm9"],
        notes=["Refresh requested by experiment validation."],
    )

    assert entry["status"] == "incomplete_download"
    assert entry["acquisition_state"]["download_state"] == "started"
    assert entry["acquisition_state"]["target_dir"] == "huggingface/qm9"
    assert build_ai4s_dataset_catalog_path(project_root=tmp_path).exists()
    assert build_ai4s_dataset_readme_path(project_root=tmp_path).exists()
    assert any(
        dataset["name"] == "qm9"
        for dataset in load_ai4s_dataset_catalog_entries(project_root=tmp_path)
    )
    assert "### qm9" in build_ai4s_dataset_readme_path(project_root=tmp_path).read_text(
        encoding="utf-8"
    )


def test_record_dataset_download_succeeded_normalizes_resolved_paths_and_clears_partial_state(
    tmp_path,
):
    datasets_root = tmp_path / "ai4s_datasets"
    (datasets_root / "huggingface" / "qm9").mkdir(parents=True, exist_ok=True)
    file_a = datasets_root / "huggingface" / "qm9" / "data.arrow"
    file_b = datasets_root / "huggingface" / "qm9" / "metadata.json"
    file_a.write_text("payload", encoding="utf-8")
    file_b.write_text("{}", encoding="utf-8")

    record_ai4s_dataset_download_started(
        project_root=tmp_path,
        dataset_name="qm9",
        source="https://example.com/qm9.tar.gz",
        source_family="huggingface",
        target_dir="huggingface/qm9",
    )
    entry = record_ai4s_dataset_download_succeeded(
        project_root=tmp_path,
        dataset_name="qm9",
        source="https://example.com/qm9.tar.gz",
        source_family="huggingface",
        target_dir="huggingface/qm9",
        resolved_paths=[
            file_a,
            str(file_a),
            "huggingface/qm9/metadata.json",
            file_b,
        ],
        size="2 files",
        notes=["Ready for Stage 2 reuse."],
    )

    assert entry["status"] == "ready"
    assert entry["resolved_paths"] == [
        "huggingface/qm9/data.arrow",
        "huggingface/qm9/metadata.json",
    ]
    assert entry["acquisition_state"]["download_state"] == "completed"
    assert entry["acquisition_state"]["partial_paths"] == []
    assert entry["acquisition_state"]["failure_count"] == 0
    assert is_ai4s_dataset_entry_usable(entry) is True


def test_record_dataset_download_failure_marks_entry_unusable_and_preserves_partial_paths(
    tmp_path,
):
    datasets_root = tmp_path / "ai4s_datasets"
    partial_file = datasets_root / "openml" / "protein_structure" / "partial.csv"
    partial_file.parent.mkdir(parents=True, exist_ok=True)
    partial_file.write_text("partial", encoding="utf-8")

    entry = record_ai4s_dataset_download_failed(
        project_root=tmp_path,
        dataset_name="protein_structure_openml",
        source="https://api.openml.org/d/46588",
        source_family="openml",
        target_dir="openml/protein_structure",
        failure_status="incomplete_download",
        error_message="connection dropped mid-download",
        partial_paths=[partial_file],
        notes=["Retry from existing cache is allowed."],
    )

    assert entry["status"] == "incomplete_download"
    assert entry["acquisition_state"]["integrity_state"] == "incomplete"
    assert entry["acquisition_state"]["partial_paths"] == [
        "openml/protein_structure/partial.csv"
    ]
    assert entry["acquisition_state"]["last_error"] == "connection dropped mid-download"
    assert entry["acquisition_state"]["failure_count"] == 1
    assert is_ai4s_dataset_entry_usable(entry) is False


def test_mark_dataset_needs_refresh_preserves_existing_resolved_paths(
    tmp_path,
):
    datasets_root = tmp_path / "ai4s_datasets"
    ready_file = datasets_root / "qm9.mat"
    ready_file.parent.mkdir(parents=True, exist_ok=True)
    ready_file.write_text("payload", encoding="utf-8")

    record_ai4s_dataset_download_succeeded(
        project_root=tmp_path,
        dataset_name="qm9",
        source="local:ai4s_datasets/qm9.mat",
        source_family="local",
        target_dir=".",
        resolved_paths=[ready_file],
        notes=["Initial placeholder resolved."],
    )
    entry = mark_ai4s_dataset_needs_refresh(
        project_root=tmp_path,
        dataset_name="qm9",
        refresh_reason="checksum mismatch after validation probe",
    )

    assert entry["status"] == "needs_refresh"
    assert entry["resolved_paths"] == ["qm9.mat"]
    assert entry["acquisition_state"]["integrity_state"] == "needs_refresh"
    assert (
        entry["acquisition_state"]["refresh_reason"]
        == "checksum mismatch after validation probe"
    )
    assert is_ai4s_dataset_entry_usable(entry) is False


def test_record_dataset_rejects_paths_outside_ai4s_datasets_root(tmp_path):
    outside_path = tmp_path / "outside.txt"
    outside_path.write_text("bad", encoding="utf-8")

    with pytest.raises(ValueError):
        record_ai4s_dataset_download_succeeded(
            project_root=tmp_path,
            dataset_name="bad_dataset",
            source="https://example.com/bad.zip",
            source_family="huggingface",
            target_dir="huggingface/bad_dataset",
            resolved_paths=[outside_path],
        )


def test_catalog_payload_written_with_schema_version(tmp_path):
    record_ai4s_dataset_download_failed(
        project_root=tmp_path,
        dataset_name="broken_qm9",
        source="https://example.com/qm9.tar.gz",
        source_family="huggingface",
        target_dir="huggingface/broken_qm9",
        failure_status="broken",
        error_message="checksum mismatch",
    )

    payload = json.loads(
        build_ai4s_dataset_catalog_path(project_root=tmp_path).read_text(
            encoding="utf-8"
        )
    )

    assert payload["schema_version"] == "ai4s_dataset_registry_v1"
    assert payload["datasets"][0]["status"] == "broken"
