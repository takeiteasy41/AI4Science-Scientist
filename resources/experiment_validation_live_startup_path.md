# Experiment Validation Live Startup Path

## Current Assumptions

- The repository provides a checked-in image build helper at [tools/build_ai4s_codex_executor_image.ps1](../tools/build_ai4s_codex_executor_image.ps1).
- The checked-in menu launcher [tools/launch_main_with_inputs.ps1](../tools/launch_main_with_inputs.ps1) only wraps `python main.py` menu input. It is not an image build path.
- The default live image configured in [config.yaml](../config.yaml) is `ai4s-codex-executor:latest`.

## Build The Repository-Owned Image

The repository now provides a checked-in build path:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build_ai4s_codex_executor_image.ps1
```

Optional overrides:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build_ai4s_codex_executor_image.ps1 `
  -ImageTag ai4s-codex-executor:latest `
  -BaseImage pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime
```

This build path stages the host Codex Linux ELF into a temporary Docker build context and bakes it into `/usr/local/bin/codex` inside the image.

## Current Minimum Blocker

Before any real live experiment-validation run can start, the repository-owned image build above must succeed or an equivalent compatible image must already be tagged as `ai4s-codex-executor:latest`.

Without that, the live path cannot start even though the host-side code path is ready.

## Shortest Live Smoke Path

Use a direct non-interactive Python entry instead of the `main.py` menu:

```powershell
@'
from agents.experiment_coordinator import ExperimentCoordinator

result = ExperimentCoordinator().run_full_pipeline(
    hypothesis="Stage 1 live smoke test for an AI4S method-validation workflow.",
    domain="materials_design",
    user_goal="Run a real stage1 AI4S experiment-validation smoke test.",
    skip_execution=False,
    start_stage="stage1_basic_validation",
)

print(result["experiment_id"])
print(result["stage_snapshot"]["current_stage"])
print(result["stage_snapshot"]["next_action"])
'@ | E:/miniconda3/envs/pytorch_py3.11.9/python.exe -
```

Expected outcome shape:

- live Codex executor path runs in Docker
- host returns a stage-owned `stage_snapshot`
- `stages.execution.host_status` is persisted under `experiment_results/codex_runs/<run_id>/`
- when config still requests inner `workspace-write`, the live Docker path currently resolves the effective Codex sandbox to `danger-full-access` and relies on the outer workspace-copy plus bind-mount boundary instead of container-internal `bwrap`

## Shortest Full Stage1-Stage5 Host-Auto-Transition Path

If the image is available and you want the real host-controlled stage loop:

```powershell
@'
from agents.experiment_coordinator import ExperimentCoordinator

result = ExperimentCoordinator().run_full_pipeline(
    hypothesis="Full live AI4S validation pass through stage1 to stage5.",
    domain="materials_design",
    user_goal="Run real experiment validation with host-controlled stage transitions.",
    skip_execution=False,
    start_stage="stage1_basic_validation",
    stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
)

print(result["experiment_id"])
print(result["stage_loop"]["stop_reason"])
print(result["stage_snapshot"]["current_stage"])
print(result["stage_snapshot"]["next_action"])
'@ | E:/miniconda3/envs/pytorch_py3.11.9/python.exe -
```

Notes:

- Host-auto-transition may legitimately take more than five total executor/reviewer iterations when a stage needs host-directed runtime repair or reviewer-requested same-stage reruns before advancing.
- The current checked-in config keeps `codex_docker_observable_mode: true`, so live Docker containers are observable by default in this workspace. Set it to `false` explicitly if you want quieter non-debug live runs.
- Even in observable mode, the host-side runner should stop/rm the named container after exit or timeout so Docker Desktop does not accumulate stale stage containers across retries.
- In live host-auto-transition mode, executor work now reuses one stage-scoped executor session per scientific stage; a reviewer-requested same-stage rerun should stay on that session, while the next scientific stage should start a fresh executor session.
- Reviewer rounds remain separate container launches, and the host-owned `artifact_validation` / `stage_transition` gates still run without opening extra containers.
- When the final Stage 5 run is already transition-ready, the host should commit the terminal `stage_transition` and rewrite the persisted next action to completed packaging without reopening executor or reviewer containers.
- That terminal host-only packaging step should also persist a paper-facing `final_closure.json` under the Codex run tree, built from the saved stage manifests, reports, metrics, and reviewer/validator outputs rather than from a fresh executor run.
- A resume launched after that terminal-ready state should return directly from persisted host truth; it should not create a new Stage 5 executor invocation or reviewer round just to reach the same completed-packaging boundary again.
- For archived runs created before this fix, use `python tools/repair_terminal_ready_codex_runs.py` first to inventory residue, then rerun with `--apply` (and optionally `--prune-stale-attempts`) if you want the host truth and leftover attempt directories repaired in place.

## Optional Menu Path

If you prefer the interactive menu instead of the direct entry:

```powershell
E:/miniconda3/envs/pytorch_py3.11.9/python.exe main.py
```

Then choose:

1. `4` for experiment validation
2. a usable checkpoint if prompted
3. `y` to continue

The direct Python entry above is shorter and better for reproducible live smoke testing.
