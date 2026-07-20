from pathlib import Path

from core.persisted_file_audit import (
    diff_allowed_tree_group_snapshots,
    diff_allowed_tree_snapshots,
    snapshot_allowed_tree,
    snapshot_allowed_trees,
)


def test_snapshot_allowed_tree_records_relative_files(tmp_path):
    root = tmp_path / "results_scope"
    (root / "stage1").mkdir(parents=True)
    (root / "metrics.json").write_text('{"a":1}', encoding="utf-8")
    (root / "stage1" / "report.md").write_text("# report\n", encoding="utf-8")

    snapshot = snapshot_allowed_tree(root)

    assert sorted(snapshot.keys()) == ["metrics.json", "stage1/report.md"]
    assert snapshot["metrics.json"]["size"] > 0
    assert snapshot["stage1/report.md"]["mtime_ns"] > 0


def test_diff_allowed_tree_snapshots_reports_created_updated_deleted(tmp_path):
    root = tmp_path / "run_root"
    root.mkdir(parents=True)
    file_a = root / "a.txt"
    file_b = root / "b.txt"

    file_a.write_text("v1", encoding="utf-8")
    file_b.write_text("keep", encoding="utf-8")
    before = snapshot_allowed_tree(root)

    file_a.write_text("v2-updated", encoding="utf-8")
    file_b.unlink()
    (root / "c.txt").write_text("created", encoding="utf-8")
    after = snapshot_allowed_tree(root)

    diff = diff_allowed_tree_snapshots(before, after)

    assert diff["created"] == ["c.txt"]
    assert diff["updated"] == ["a.txt"]
    assert diff["deleted"] == ["b.txt"]
    assert diff["unchanged"] == []


def test_diff_allowed_tree_group_snapshots_handles_multiple_roots(tmp_path):
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()
    (root_a / "a.txt").write_text("1", encoding="utf-8")
    (root_b / "b.txt").write_text("1", encoding="utf-8")

    before = snapshot_allowed_trees(
        {"a": root_a, "b": root_b}
    )

    (root_a / "a.txt").write_text("2", encoding="utf-8")
    (root_b / "c.txt").write_text("new", encoding="utf-8")

    after = snapshot_allowed_trees(
        {"a": root_a, "b": root_b}
    )
    diff = diff_allowed_tree_group_snapshots(before, after)

    assert diff["a"]["updated"] == ["a.txt"]
    assert diff["b"]["created"] == ["c.txt"]


def test_snapshot_allowed_tree_skips_inaccessible_nodes(tmp_path, monkeypatch):
    root = tmp_path / "audit_root"
    root.mkdir()
    good = root / "good.txt"
    blocked = root / "blocked.txt"
    good.write_text("ok", encoding="utf-8")
    blocked.write_text("skip", encoding="utf-8")

    original_is_file = Path.is_file

    def _patched_is_file(self):
        if self.name == "blocked.txt":
            raise OSError("inaccessible")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _patched_is_file)

    snapshot = snapshot_allowed_tree(root)

    assert snapshot == {
        "good.txt": snapshot["good.txt"],
    }
