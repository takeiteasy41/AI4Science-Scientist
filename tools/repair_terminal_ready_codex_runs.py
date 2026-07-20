from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Repair and optionally prune historical terminal-ready Codex runs."
    )
    parser.add_argument("--run-id", default="", help="Repair one specific Codex run id.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply host-truth repair in place. Default is dry-run inventory only.",
    )
    parser.add_argument(
        "--prune-stale-attempts",
        action="store_true",
        help="When used with --apply, remove stale executor/reviewer attempt directories beyond the committed terminal-ready attempt.",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from core.codex_terminal_ready_cleanup import (
        apply_terminal_ready_cleanup,
        inventory_terminal_ready_cleanup_candidates,
    )

    if args.apply:
        payload = apply_terminal_ready_cleanup(
            project_root=project_root,
            run_id=str(args.run_id or "").strip() or None,
            prune_stale_attempts=bool(args.prune_stale_attempts),
        )
    else:
        payload = inventory_terminal_ready_cleanup_candidates(
            project_root=project_root,
            run_id=str(args.run_id or "").strip() or None,
        )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
