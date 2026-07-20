from workflows.discovery_loop import DiscoveryWorkflow
from core.checkpoint import ExperimentCheckpoint
from core.stage_registry import (
    MAIN_STAGE_ORDER,
    CHECKPOINT_STAGE_ORDER,
    EXPERIMENT_SUBSTAGE_ORDER,
    STAGE_PREREQUISITES,
    normalize_stage,
)
import sys
import os
import json
import re
from datetime import datetime


STAGE_ORDER = MAIN_STAGE_ORDER


STAGES = [
    ("full", "Full workflow (start from scratch)"),
    ("literature_search", "Literature retrieval stage"),
    ("hypothesis_gen", "Hypothesis generation stage"),
    ("experiment", "Experiment validation stage"),
    ("paper", "Paper writing stage"),
]

_EXPERIMENT_ID_SAFE_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")


def print_menu():
    print("\n" + "="*60)
    print("Agent Scientist - Run Mode Selection")
    print("="*60)
    for i, (stage_id, desc) in enumerate(STAGES, 1):
        print(f"{i}. {desc}")
    print("0. Exit")
    print("="*60)


def list_checkpoints():
    checkpoint = ExperimentCheckpoint()
    checkpoints = checkpoint.list_checkpoints()
    
    if not checkpoints:
        print("\nNo checkpoints available")
        return []
    
    print("\nAvailable checkpoints:")
    print("-"*60)
    for i, cp in enumerate(checkpoints, 1):
        stage = cp.get('stage', 'N/A')
        has_lit = "[x]" if cp.get('has_literature') else "[ ]"
        has_hyp = "[x]" if cp.get('has_hypothesis') else "[ ]"
        print(f"{i}. ID: {cp.get('experiment_id', 'N/A')[:12]}")
        print(f"   Latest stage: {stage}")
        print(f"   Literature: {has_lit} | Hypothesis: {has_hyp}")
        ts = cp.get('timestamp', 'N/A')
        print(f"   Time: {ts[:19] if ts else 'N/A'}")
        print()
    
    return checkpoints


def find_all_checkpoints_for_stage(stage_id: str):
    """Find all checkpoints for a given stage."""
    stage_id = normalize_stage(stage_id) or stage_id
    checkpoint_dir = "experiment_checkpoints"
    
    if not os.path.exists(checkpoint_dir):
        return []
    
    extended_stage_order = CHECKPOINT_STAGE_ORDER
    
    checkpoints = []
    
    for exp_id in os.listdir(checkpoint_dir):
        cp_file = os.path.join(checkpoint_dir, exp_id)
        if not cp_file.endswith('.json'):
            continue
        if not os.path.exists(cp_file):
            continue
        
        try:
            import json
            with open(cp_file, 'r', encoding='utf-8') as f:
                cp = json.load(f)
            if str(cp.get("checkpoint_kind", "") or "").strip() == ExperimentCheckpoint.FRESH_EXPERIMENT_SEED_KIND:
                continue
            
            cp_stage_raw = cp.get("stage", "")
            cp_stage = normalize_stage(cp_stage_raw)
            cp_data = cp.get("data", {})

            has_literature = bool(
                cp_data.get("stages", {}).get("literature", {}).get("review")
                or cp_data.get("literature_review")
            )
            has_hypothesis = bool(cp_data.get("hypothesis"))
            has_experiment = bool(
                cp_data.get("stages", {}).get("experiment")
                or cp_data.get("experiment_results")
                or cp_stage in [*EXPERIMENT_SUBSTAGE_ORDER, "experiment", "paper"]
            )
            
            # Get the index of requested stage
            if stage_id in extended_stage_order:
                stage_idx = extended_stage_order.index(stage_id)
            else:
                stage_idx = -1
            
            # Get the index of checkpoint stage
            if cp_stage in extended_stage_order:
                cp_stage_idx = extended_stage_order.index(cp_stage)
            else:
                # Unknown stage name: do not discard directly; fallback to data-based checks below
                cp_stage_idx = -1
            
            # Include if checkpoint stage >= requested stage OR is a valid prerequisite
            valid_prerequisite = STAGE_PREREQUISITES.get(stage_id, [])
            
            experiment_checkpoint_stages = {"hypothesis_gen", "experiment", "paper", *EXPERIMENT_SUBSTAGE_ORDER}
            paper_ready_stages = {"experiment", "paper", *EXPERIMENT_SUBSTAGE_ORDER[1:]}

            if stage_id == "experiment":
                # For experiment stage, include checkpoints that have enough context to execute experiments
                if has_hypothesis or cp_stage in experiment_checkpoint_stages:
                    checkpoints.append({
                        "experiment_id": exp_id.replace('.json', ''),
                        "stage": cp_stage_raw,
                        "timestamp": cp.get("timestamp", ""),
                        "data": cp_data
                    })
            elif stage_id == "hypothesis_gen":
                if has_literature or cp_stage in experiment_checkpoint_stages:
                    checkpoints.append({
                        "experiment_id": exp_id.replace('.json', ''),
                        "stage": cp_stage_raw,
                        "timestamp": cp.get("timestamp", ""),
                        "data": cp_data
                    })
            elif stage_id == "paper":
                if (has_hypothesis and has_experiment) or cp_stage in paper_ready_stages:
                    checkpoints.append({
                        "experiment_id": exp_id.replace('.json', ''),
                        "stage": cp_stage_raw,
                        "timestamp": cp.get("timestamp", ""),
                        "data": cp_data
                    })
            elif cp_stage_idx >= stage_idx or cp_stage in valid_prerequisite:
                checkpoints.append({
                    "experiment_id": exp_id.replace('.json', ''),
                    "stage": cp_stage_raw,
                    "timestamp": cp.get("timestamp", ""),
                    "data": cp_data
                })
        except:
            continue
    
    # Sort by timestamp (newest first)
    checkpoints.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return checkpoints


def is_goal_contaminated(goal: str, hypothesis: str) -> bool:
    goal = (goal or "").strip()
    hypothesis = (hypothesis or "").strip()
    if not goal:
        return True
    if hypothesis and (goal == hypothesis or goal[:120] == hypothesis[:120]):
        return True
    suspicious_markers = [
        "Refined Hypothesis",
        "[MATH VERIFICATION REPORT]",
        "### **Refined Hypothesis**",
        "Core Innovation",
    ]
    return any(marker in goal for marker in suspicious_markers)


def normalize_goal_for_match(goal: str) -> str:
    text = (goal or "").strip().lower()
    return "".join(text.split())


def resolve_checkpoint_goal(data: dict) -> str:
    return ExperimentCheckpoint.extract_goal(data if isinstance(data, dict) else {})


def _build_fresh_experiment_run_id(source_checkpoint: dict) -> str:
    checkpoint_payload = source_checkpoint if isinstance(source_checkpoint, dict) else {}
    checkpoint_data = (
        checkpoint_payload.get("data", {})
        if isinstance(checkpoint_payload.get("data", {}), dict)
        else {}
    )
    literature_stage = (
        checkpoint_data.get("stages", {}).get("literature", {})
        if isinstance(checkpoint_data.get("stages", {}), dict)
        and isinstance(checkpoint_data.get("stages", {}).get("literature", {}), dict)
        else {}
    )
    domain = str(
        checkpoint_data.get("domain", "")
        or literature_stage.get("domain", "")
        or "experiment"
    ).strip()
    safe_domain = _EXPERIMENT_ID_SAFE_PATTERN.sub("_", domain).strip("._-") or "experiment"
    return f"{safe_domain}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def _prepare_fresh_experiment_run_checkpoint(
    checkpoint_store: ExperimentCheckpoint,
    source_checkpoint: dict,
) -> dict:
    base_id = _build_fresh_experiment_run_id(source_checkpoint)
    candidate_id = base_id
    suffix = 1
    while os.path.exists(checkpoint_store.get_checkpoint_path(candidate_id)):
        candidate_id = f"{base_id}_{suffix}"
        suffix += 1
    return checkpoint_store.create_fresh_experiment_seed_checkpoint(
        source_checkpoint=source_checkpoint,
        new_experiment_id=candidate_id,
    )


def main():
    checkpoint = ExperimentCheckpoint()
    while True:
        print_menu()
        choice = input("Select an option (0-5): ").strip()
        
        try:
            choice_idx = int(choice)
        except:
            print("Invalid selection")
            continue
        
        if choice_idx == 0:
            print("Exiting")
            break
        
        if not (1 <= choice_idx <= len(STAGES)):
            print("Invalid selection")
            continue
        
        stage_id, stage_desc = STAGES[choice_idx - 1]
        
        if stage_id == "full":
            print(f"\n=== {stage_desc} ===")
            run_new_experiment()
            break
        
        if stage_id == "literature_search":
            print(f"\n=== {stage_desc} ===")
            goal = input("Enter the research goal: ").strip()
            if not goal:
                print("Research goal cannot be empty")
                continue

            target_goal = normalize_goal_for_match(goal)
            reusable = []
            for cp in find_all_checkpoints_for_stage("domain_identification"):
                data = cp.get("data", {})
                cp_goal = normalize_goal_for_match(data.get("user_goal"))
                if cp_goal and cp_goal == target_goal:
                    reusable.append(cp)

            resume_exp_id = None
            if reusable:
                print(f"\nFound {len(reusable)} checkpoint(s) with the same goal that can be reused to skip repeated steps:")
                for i, cp in enumerate(reusable[:5], 1):
                    print(f"  [{i}] ID: {cp.get('experiment_id','')[:20]} Stage: {cp.get('stage','')} Time: {cp.get('timestamp','')[:19]}")
                shown = reusable[:5]
                selection = input("Select a checkpoint to reuse (0=skip reuse, 1-n=reuse that checkpoint): ").strip()
                if not selection.isdigit():
                    print("Invalid input, continuing with a new task")
                else:
                    idx = int(selection)
                    if idx == 0:
                        print("Continuing with a new task")
                    elif 1 <= idx <= len(shown):
                        resume_exp_id = shown[idx - 1].get("experiment_id")
                    else:
                        print("Selection out of range, continuing with a new task")

            lab = DiscoveryWorkflow()
            lab.run(goal, start_stage="literature_search", resume_exp_id=resume_exp_id)
            break
        
        print(f"\n=== {stage_desc} ===")
        
        # Find ALL checkpoints for this stage
        all_checkpoints = find_all_checkpoints_for_stage(stage_id)
        
        if not all_checkpoints:
            print("No usable checkpoint was found. Earlier stages must be run first.")
            print("  -> Required first: literature retrieval")
            continue
        
        print(f"\nFound {len(all_checkpoints)} usable checkpoint(s):")
        
        # Display all checkpoints
        for i, cp in enumerate(all_checkpoints):
            exp_id = cp.get("experiment_id", "")
            timestamp = cp.get("timestamp", "")[:19]
            cp_stage = cp.get("stage", "")
            data = cp.get("data", {})
            goal = resolve_checkpoint_goal(data)
            hypothesis = data.get("hypothesis", "")
            
            print(f"\n[{i+1}] ID: {exp_id[:12]}")
            print(f"    Stage: {cp_stage}")
            print(f"    Time: {timestamp}")
            if goal:
                tag = " (possibly overwritten by hypothesis text)" if is_goal_contaminated(goal, hypothesis) else ""
                print(f"    Goal{tag}: {goal[:80]}...")
            elif hypothesis:
                print(f"    Hypothesis: {hypothesis[:80]}...")
        
        # User selection
        if len(all_checkpoints) == 1:
            selected_idx = 0
            print("\nOnly one checkpoint is available. Selecting it automatically.")
        else:
            print(f"\nSelect a checkpoint (1-{len(all_checkpoints)}), or press Enter to use the first one:")
            choice = input("> ").strip()
            if choice:
                try:
                    selected_idx = int(choice) - 1
                    if not (0 <= selected_idx < len(all_checkpoints)):
                        print("Invalid selection, using the first checkpoint")
                        selected_idx = 0
                except:
                    print("Invalid selection, using the first checkpoint")
                    selected_idx = 0
            else:
                selected_idx = 0
        
        selected_cp = all_checkpoints[selected_idx]
        exp_id = selected_cp.get("experiment_id")
        cp_data = selected_cp
        
        print("\nSelected checkpoint:")
        print(f"  ID: {exp_id[:12]}")
        print(f"  Stage: {cp_data.get('stage')}")
        print(f"  Time: {cp_data.get('timestamp', '')[:19]}")
        
        data = cp_data.get("data", {})
        hypothesis = data.get("hypothesis", "")
        goal = resolve_checkpoint_goal(data)
        
        if goal:
            tag = " (possibly overwritten by hypothesis text)" if is_goal_contaminated(goal, hypothesis) else ""
            print(f"  Goal{tag}: {goal[:100]}...")
        if stage_id in ["hypothesis_gen", "experiment", "paper"] and hypothesis:
            print(f"  Hypothesis: {hypothesis[:100]}...")

        if is_goal_contaminated(goal, hypothesis):
            print("\nWarning: the goal field in the checkpoint appears to have been overwritten by hypothesis content.")
            if stage_id in ["hypothesis_gen", "paper"]:
                repaired_goal = input("Enter the translated research goal to continue: ").strip()
                if repaired_goal:
                    goal = repaired_goal
                else:
                    print("No goal was provided. A placeholder goal will be used to continue, but re-entering it is recommended for semantic consistency.")
            else:
                print("This stage does not require an immediate goal repair. Continuing with the recovered goal.")
        
        confirm = input(f"\nContinue from [{stage_desc}]? (y/n): ").strip().lower()
        if confirm != 'y':
            print("Cancelled")
            continue

        if stage_id == "experiment":
            print("\nExperiment launch mode:")
            print("  [1] Resume the selected experiment task")
            print("  [2] Start a new experiment run from this checkpoint context")
            launch_mode = input("Select a mode (default: 1): ").strip()
            if launch_mode == "2":
                fresh_checkpoint = _prepare_fresh_experiment_run_checkpoint(
                    checkpoint,
                    selected_cp,
                )
                exp_id = fresh_checkpoint.get("experiment_id", exp_id)
                cp_data = fresh_checkpoint
                print(f"\nPrepared a fresh experiment run context: {exp_id[:24]}")
        
        if stage_id == "paper":
            lab = DiscoveryWorkflow()
            lab.run(goal, start_stage=stage_id, resume_exp_id=exp_id)
        else:
            lab = DiscoveryWorkflow()
            run_goal = goal if (goal and not is_goal_contaminated(goal, hypothesis)) else "[Recovered from checkpoint: goal missing]"
            lab.run(run_goal, start_stage=stage_id, resume_exp_id=exp_id)
        break


def run_new_experiment():
    if len(sys.argv) > 1:
        goal = sys.argv[1]
    else:
        print("Enter your scientific research goal:")
        goal = input("Goal > ").strip()
        
    if not goal:
        goal = (
            "Explore a new graph neural network architecture for predicting protein-ligand binding "
            "affinity, addressing poor generalization of existing models on unseen targets."
        )
        print(f"Using default test goal: {goal}")
    
    lab = DiscoveryWorkflow()
    lab.run(goal, start_stage="full")


if __name__ == "__main__":
    main()
