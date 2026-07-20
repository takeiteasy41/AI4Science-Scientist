# `codex_skills` Paper Route Status

## 1. Current Phase

- Roadmap phase: `P6`
- Runtime-repair phase: `post-P6 live-chain validation`

## 2. Current Phase Status

- Roadmap phase status: `DONE`
- Runtime-repair status: `IN_PROGRESS`
- Project can move to the next phase:
  - no further planned roadmap phase remains after `P6`, but the real live docker-backed `codex_skills` chain still needs end-to-end verification after the reviewer-runtime fix

Current runtime-repair evidence from direct package inspection and this round's verification:

- the real package under `results/paper_multimodal/final_paper_package/` currently shows:
  - writer success
  - host-side compile success
  - host-side render success
  - promoted `paper_codex.md -> paper.md`
  - final `final_paper_package.pdf`
- the latest top-level route files on disk still reflect the **pre-fix** live reviewer run:
  - `codex_route/paper_route_status.json`
    - `script_state = succeeded`
    - `compile_state = succeeded`
    - `render_state = succeeded`
    - `review_state = succeeded`
    - `selected_route_result = review_blocked`
    - `published = false`
  - `codex_route/route_audit.json`
    - reviewer timeline step marked `succeeded`
    - final supervisor decision marked `withhold_publish`
- that top-level `review_blocked` state is not trustworthy as content-review evidence because the underlying reviewer script status from that run reports:
  - `success = true`
  - `reason = codex_reviewer_completed`
  - `parsed_output.status = failed`
  - `parsed_output.review_verdict = revise`
- reviewer stdout / events for that run show `bwrap` / user-namespace failures, so the reviewer could not actually inspect the required local inputs and artifacts
- this round changed reviewer runtime semantics so the next live rerun should not repeat that misclassification:
  - docker reviewer now mounts repo root read-only
  - only the route-local reviewer directory is writable
  - the inner Codex command uses an effective sandbox that avoids the nested `read-only` `bwrap` failure
  - reviewer success now requires schema-valid output **and** `parsed_output.status = completed`
  - failed / partial reviewer outputs do not materialize verdict artifacts
  - route summary now ignores failed-reviewer `revise` artifacts instead of treating them as `review_blocked`
- real-package reviewer dry-run now confirms the new runtime shape:
  - `execution_backend = docker`
  - `sandbox = read-only`
  - `docker_execution.effective_sandbox = danger-full-access`
  - docker mount plan:
    - repo root mounted read-only at `/workspace/project`
    - reviewer directory mounted writable at `/workspace/project/results/paper_multimodal/final_paper_package/codex_route/reviewer`
- live writer execution remains blocked by:
  - local docker daemon / config access on this machine
  - explicit approval requirements for transmitting the real package to `https://right.codes/codex/v1`

## 3. Phase Status Table

### P0

- Status: `DONE`
- Status evidence:
  - `resources/codex_skills_paper_route_final_design.md` exists
  - `resources/codex_skills_paper_route_dev_handoff.md` exists
  - `resources/codex_skills_paper_route_phase_plan.md` exists
  - `resources/codex_skills_paper_route_status.md` exists

### P1

- Status: `DONE`
- Status evidence:
  - direct repository inspection confirmed route-mode parsing in `core/settings.py`
  - `workflows/discovery_loop.py` still dispatches between `native` and `codex_skills`
  - `core/multimodal_codex_route.py` still creates deterministic route-local workspace scaffolding

### P2

- Status: `DONE`
- Status evidence:
  - package-derived objects and route input snapshot logic remain present
  - route-input snapshot validation still passes
  - current route inputs remain non-empty on the real package

### P3

- Status: `DONE`
- Status evidence:
  - writer-side structured output materialization logic remains present
  - `scripts/multimodal_codex_paper_route.py` supports docker-backed execution
  - writer / draft artifacts remain present on the real package

### P4

- Status: `DONE`
- Status evidence:
  - render-capture logic remains host-side in `core/multimodal_codex_route.py`
  - reviewer-side structured review contract remains present
  - this round hardened reviewer runtime semantics:
    - read-only-root / writable-reviewer docker mount plan
    - failed / partial reviewer payloads no longer count as success

### P5

- Status: `DONE`
- Status evidence:
  - fail-closed / fallback / publish attribution logic remains in the host route orchestrator
  - this round hardened route summary semantics so failed reviewer artifacts do not masquerade as true review blocks

### P6

- Status: `DONE`
- Status evidence:
  - offline route-comparison tooling remains present at `eval_compare_paper_routes.py`
  - this round did not wire any online comparison behavior into runtime

## 4. Completed In This Context

- re-read the requested design docs, current code, tests, and latest real package artifacts before changing code
- confirmed on the real package that writer / compile / render succeeded and the current block is reviewer-side
- updated `core/paper_codex_docker.py` so docker execution can mount the repo read-only while exposing only selected subpaths as writable
- updated `scripts/multimodal_codex_paper_reviewer.py` so reviewer runs now:
  - clear stale verdict artifacts before each run
  - validate `parsed_output.status = completed`
  - enforce read-only artifact integrity across the whole review execution
- updated `core/multimodal_codex_route.py` so failed reviewer runs do not surface stale `revise` artifacts as `review_blocked`
- added focused regression coverage for the new reviewer/runtime semantics
- reran the user-prioritized regression subset
- reran reviewer docker dry-run on the real package
- updated `resources/codex_skills_paper_route_dev_handoff.md`
- updated `resources/codex_skills_paper_route_status.md`

## 5. Modified Files

Modified in this round:

- `core/paper_codex_docker.py`
- `core/multimodal_codex_route.py`
- `scripts/multimodal_codex_paper_reviewer.py`
- `tests/test_multimodal_codex_route.py`
- `tests/test_multimodal_codex_paper_reviewer.py`
- `resources/codex_skills_paper_route_dev_handoff.md`
- `resources/codex_skills_paper_route_status.md`

Note on git-derived diff evidence:

- `git status --short` still fails under the current sandbox user with a dubious ownership error
- the file list above therefore reflects direct file inspection and this round's actual edits, not a successful git metadata query

## 6. Tests Run

Tests run in this context:

```powershell
$env:PYTHONPATH='.'; python -m pytest tests\test_multimodal_codex_paper_reviewer.py tests\test_multimodal_codex_route.py tests\test_multimodal_codex_paper_route.py tests\test_codex_cli_runner.py -q --basetemp=.pytest_tmp_reviewer_route_batch1
```

```powershell
$env:PYTHONPATH='.'; python scripts/multimodal_codex_paper_reviewer.py --project-dir results/paper_multimodal/final_paper_package --status-path results/paper_multimodal/final_paper_package/codex_route/reports/paper_codex_reviewer_status.json --execution-backend docker --dry-run
```

## 7. Tests Passed

- `tests\test_multimodal_codex_paper_reviewer.py`
- `tests\test_multimodal_codex_route.py`
- `tests\test_multimodal_codex_paper_route.py`
- `tests\test_codex_cli_runner.py`
- Batch result: `38 passed`
- real-package reviewer dry-run:
  - exit code `0`
  - `paper_codex_reviewer_status.json` now shows:
    - `execution_backend = docker`
    - `sandbox = read-only`
    - `docker_execution.effective_sandbox = danger-full-access`
  - docker command now mounts:
    - repo root as read-only
    - reviewer directory as writable

## 8. Tests Failed

- no regression test in this round failed

## 9. Tests Not Run And Why

- no live docker-backed reviewer execution was performed because:
  - the real route still needs a fresh writer success first
  - the configured live backend targets `https://right.codes/codex/v1`
  - the local docker / approval blockers were not resolved in this round
- no full host-side end-to-end route rerun was performed because the writer-side live blocker remains upstream of reviewer execution
- `tests\test_multimodal_paper_adapter.py`, `tests\test_multimodal_paper_figures.py`, and `tests\test_discovery_multimodal_only_paper_pipeline.py` were not rerun because this round did not modify shared package-generation or paper-stage entry logic

## 10. Current Block Problems

- the roadmap is complete, but the real live docker-backed `codex_skills` chain has still not been re-verified end-to-end after the reviewer-runtime fix
- the current top-level real-package `paper_route_status.json` / `route_audit.json` still describe the pre-fix live reviewer run
- current on-disk draft/render/reviewer artifacts must still not be used as success evidence without a fresh live rerun
- the next live writer attempt is blocked first by local docker daemon access on this machine, and then by execution-policy approval requirements for the external endpoint `https://right.codes/codex/v1`
- the repo's separate local-looking endpoint hint `http://127.0.0.1:3000` is not currently serving requests, so there is no already-running safer local backend ready to substitute into this paper-route live rerun
- `git status --short` still fails under the current sandbox user with a dubious ownership error

## 11. Next Action

- resolve the live writer blocker first:
  - either obtain explicit approval for a live rerun against `https://right.codes/codex/v1`
  - or switch to a materially safer internal/local backend that is actually reachable on this machine
- once writer can complete live again:
  - rerun the standalone docker-backed writer against the current package
  - if writer succeeds, verify host-side compile / render and then run the docker-backed reviewer
  - inspect whether:
    - `paper_route_status.json` now records true fail-closed vs true review-blocked outcomes correctly
    - `route_audit.json` correctly distinguishes publish / fail-closed / explicit native compile fallback
    - no native fallback is mislabeled as `codex_skills` success
    - no disk-only PDF presence is interpreted as publication success

## 12. Completion Discipline Reminder

- Do not label native fallback success as `codex_skills` success
- Do not label stale on-disk artifacts as route publication success
- Do not treat docker dry-run as live writer/reviewer success
