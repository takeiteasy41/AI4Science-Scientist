from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write inventory and plan files under experiment_results/test_reports.",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from core.codex_artifact_scrub import (
        build_codex_artifact_scrub_plan_markdown,
        inventory_codex_artifact_exposure,
    )

    inventory = inventory_codex_artifact_exposure(project_root=project_root)
    markdown = build_codex_artifact_scrub_plan_markdown(inventory)

    if args.write:
        report_dir = Path("experiment_results") / "test_reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        inventory_path = report_dir / "codex_artifact_scrub_inventory_20260429.json"
        plan_path = report_dir / "codex_artifact_scrub_plan_20260429.md"
        inventory_path.write_text(
            json.dumps(inventory, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        plan_path.write_text(markdown + "\n", encoding="utf-8")
        print(str(inventory_path))
        print(str(plan_path))
        return 0

    print(json.dumps(inventory, ensure_ascii=False, indent=2))
    print()
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
