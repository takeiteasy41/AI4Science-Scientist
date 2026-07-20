import argparse
import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.checkpoint import ExperimentCheckpoint  # noqa: E402


def _print_summary(summary: dict):
    print(f"  hypothesis artifacts present: {summary.get('has_hypothesis_stage_artifacts', False)}")
    print(f"  candidate count: {summary.get('candidate_count', 0)}")

    final_hypothesis_excerpt = summary.get("final_hypothesis_excerpt")
    if final_hypothesis_excerpt:
        print(f"  final hypothesis: {final_hypothesis_excerpt}")

    for candidate in summary.get("candidates", [])[:3]:
        print(
            "  "
            f"H{candidate.get('index', '?')}: "
            f"grade={candidate.get('overall_grade', 'unknown')} | "
            f"tournament_score={candidate.get('tournament_score')} | "
            f"hypothesis={str(candidate.get('hypothesis', '')).strip()[:120]}"
        )


def main():
    parser = argparse.ArgumentParser(description="Inspect hypothesis-stage checkpoint summaries.")
    parser.add_argument("--experiment-id", help="Only inspect a single checkpoint id.")
    parser.add_argument("--limit", type=int, default=5, help="Number of recent checkpoints to print when no experiment id is provided.")
    parser.add_argument("--history", action="store_true", help="Inspect saved hypothesis-stage snapshots instead of latest checkpoints.")
    parser.add_argument("--json", action="store_true", help="Emit raw JSON summary.")
    args = parser.parse_args()

    checkpoint = ExperimentCheckpoint()

    if args.history:
        snapshots = checkpoint.list_hypothesis_stage_snapshots(
            experiment_id=args.experiment_id,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(snapshots, indent=2, ensure_ascii=False))
            return

        for item in snapshots:
            print(
                f"{item.get('experiment_id')} | stage={item.get('stage')} | "
                f"timestamp={item.get('timestamp')} | snapshot={item.get('snapshot_path')}"
            )
            _print_summary(item.get("hypothesis_stage_summary", {}))
            print("")
        return

    if args.experiment_id:
        data = checkpoint.load_checkpoint(args.experiment_id)
        if not data:
            raise SystemExit(f"Checkpoint not found: {args.experiment_id}")
        summary = checkpoint._extract_hypothesis_stage_summary(data.get("data", {}))
        payload = {
            "experiment_id": args.experiment_id,
            "stage": data.get("stage"),
            "timestamp": data.get("timestamp"),
            "hypothesis_stage_summary": summary,
        }
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return

        print(f"{payload['experiment_id']} | stage={payload['stage']} | timestamp={payload['timestamp']}")
        _print_summary(summary)
        return

    checkpoints = checkpoint.list_checkpoints()[: max(args.limit, 1)]
    if args.json:
        print(json.dumps(checkpoints, indent=2, ensure_ascii=False))
        return

    for item in checkpoints:
        summary = item.get("hypothesis_stage_summary", {})
        print(f"{item.get('experiment_id')} | stage={item.get('stage')} | timestamp={item.get('timestamp')}")
        _print_summary(summary)
        print("")


if __name__ == "__main__":
    main()
