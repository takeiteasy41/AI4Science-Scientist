# `codex_skills` Paper Route Development Handoff

## 1. Current Engineering Context

This repository is an AI4S co-scientist project. The scope remains **paper-route work only**. Do not change experiment validation.

The online paper-stage routes still present in the repository are:

- `native`
- `codex_skills`

The planned `P0` through `P6` roadmap is still complete. The remaining work is **runtime verification**, not roadmap expansion.

The important current-state distinction is:

- the route control path is implemented and test-covered
- upstream paper-stage input handoff is **not** the active blocker:
  - `workflows/discovery_loop.py` already backfills sparse resumed paper inputs
  - the shared paper package under `results/paper_multimodal/final_paper_package/` is non-empty again
- the host-side writer / compile / render chain has already succeeded on the real package:
  - `codex_route/reports/paper_codex_route_status.json` shows writer success
  - `multimodal_pdf_status.json` shows `success = true`
  - `codex_route/render/render_manifest.json` shows `success = true`
  - `paper_codex.md` was promoted over `paper.md`
  - `final_paper_package.pdf` exists
- the current real blocker is reviewer execution and reviewer success semantics:
  - the latest live `codex_route/paper_route_status.json` on disk still says `selected_route_result = review_blocked`
  - but the underlying reviewer status from that run reported `success = true` while `parsed_output.status = failed`
  - reviewer stdout / events for that run show `bwrap` / user-namespace errors, so that `revise` result was not a trustworthy content review
- this round hardens reviewer execution instead of expanding scope:
  - reviewer docker execution now mounts the repo root read-only
  - only the route-local reviewer directory is mounted writable
  - the inner Codex command now runs with an effective sandbox that avoids the nested `read-only` `bwrap` failure
  - reviewer success now requires schema-valid output **and** `parsed_output.status = completed`
  - failed / partial reviewer outputs no longer materialize verdict artifacts or count as successful review
  - route summary now ignores failed-reviewer `revise` artifacts and should fail closed on the next live rerun instead of misclassifying the run as `review_blocked`

## 2. Confirmed Relevant Entrypoints, Files, Functions, Classes, and Config

### 2.1 Confirmed code entrypoints

- `workflows/discovery_loop.py`
  - `_build_multimodal_paper_input_results(...)`
  - `_run_paper_stage(...)`
  - `_run_multimodal_only_paper_stage(...)`
- `core/multimodal_paper.py`
  - `prepare_multimodal_project(...)`
  - `run_multimodal_pdf_generation(...)`
  - `prepare_and_run_multimodal_pdf(...)`
- `core/multimodal_codex_route.py`
  - `prepare_and_run_multimodal_pdf_via_codex_route(...)`
  - `_invoke_codex_route_script(...)`
  - `_invoke_codex_reviewer_script(...)`
  - `_route_status_summary(...)`
  - `_build_gate_results(...)`
- `core/paper_codex_docker.py`
  - `build_project_root_mount_plan(...)`
  - `run_codex_exec_via_docker(...)`
- `scripts/multimodal_codex_paper_route.py`
  - writer-side route driver
- `scripts/multimodal_codex_paper_reviewer.py`
  - reviewer-side route driver

### 2.2 Confirmed current route-local artifacts

Current `codex_route/` contract includes:

- `inputs/`
- `draft/`
- `reviewer/`
- `render/`
- `reports/`
- `patch_manifests/`
- `paper_route_status.json`
- `route_audit.json`

Reviewer-relevant current artifacts include:

- `codex_route/reviewer/paper_codex_reviewer_inputs.json`
- `codex_route/reviewer/paper_codex_reviewer_prompt.txt`
- `codex_route/reviewer/review_verdict.json`
- `codex_route/reviewer/review_issue_packet.json`
- `codex_route/reports/paper_codex_reviewer_status.json`
- `codex_route/render/render_manifest.json`
- `codex_route/render/page_summaries.json`

### 2.3 Confirmed current config surface

Confirmed relevant existing config still includes:

- `paper.multimodal_route_mode`
- `paper.multimodal_codex_route_script`
- `paper.multimodal_codex_model`
- `paper.multimodal_codex_timeout_seconds`
- `paper.multimodal_codex_dry_run`
- `paper.multimodal_codex_sandbox`
- `paper.multimodal_codex_skip_git_repo_check`
- `experiment.codex_docker_binary`
- `experiment.codex_docker_image`
- `experiment.codex_docker_timeout_seconds`
- `experiment.codex_ask_for_approval`

Separate writer / reviewer model config is still **not** present.

## 3. Current Development Status

- Roadmap phase: `P6`
- Roadmap phase status: `DONE`
- Current runtime-repair status: `IN_PROGRESS`
- Project can move to the next phase:
  - `No`, because the real live docker-backed `codex_skills` chain has not yet been re-verified end-to-end after the reviewer-runtime fix

Current next action is still runtime verification, not scope expansion.

## 4. Completed Across the Roadmap

- `P0`
  - final design, dev handoff, phase plan, and status docs
- `P1`
  - route selection and route-local workspace scaffold
- `P2`
  - package-derived route inputs and route input snapshot
- `P3`
  - writer-side structured draft contract
- `P4`
  - render capture and reviewer contract
- `P5`
  - patch loop, route status, route audit, fail-closed and native-fallback semantics
- `P6`
  - offline route-comparison helper and regression coverage

## 5. What Was Completed in This Round

- re-read the requested design docs, current code, tests, and latest real package artifacts before changing code
- confirmed on the real package that:
  - writer / compile / render succeeded
  - the current top-level block is reviewer-driven
  - the latest reviewer `revise` came from a failed inspection run rather than a trustworthy completed review
- updated `core/paper_codex_docker.py` so route-local docker execution can mount the repo read-only while exposing only selected subpaths as writable
- updated `scripts/multimodal_codex_paper_reviewer.py` so reviewer docker runs now:
  - use a read-only-root / writable-reviewer mount plan
  - clear stale reviewer verdict artifacts before each run
  - reject schema-valid-but-`status=failed|partial` reviewer payloads
  - validate read-only artifact integrity across the full review execution
- updated `core/multimodal_codex_route.py` so failed reviewer runs do not surface stale `revise` artifacts as `review_blocked`
- added focused regression coverage for the new reviewer/runtime semantics
- reran the user-prioritized regression subset
- reran reviewer docker dry-run on the real package to verify the new mount / sandbox / working-dir configuration
- updated `resources/codex_skills_paper_route_dev_handoff.md`
- updated `resources/codex_skills_paper_route_status.md`

## 6. Modified Files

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

## 7. Remaining Non-Phase Items and Risks

Still not verified as completed:

- a full clean outer workflow rerun through `DiscoveryWorkflow().run(..., start_stage='paper')`
- live docker-backed writer success on the real package
- live docker-backed reviewer success after a fresh docker writer success
- end-to-end route publication on the real package under the docker-backed writer/reviewer path
- separate writer / reviewer model config
- broader dual-Codex runtime separation beyond the current roadmap
- immutable append-only per-round patch-manifest event logging

Known operational notes:

- route top-level `success` for `codex_skills` still means publishable route success, not merely “some files exist on disk”
- the current `paper_route_status.json` / `route_audit.json` under the real package still reflect the **pre-fix** live reviewer run until a fresh live rerun is performed
- the new reviewer dry-run proves the runtime shape is corrected:
  - correct container working directory
  - repo root mounted read-only
  - reviewer directory mounted writable
  - failed reviewer payloads will no longer be treated as successful review
- the writer-side live rerun is still blocked first by local docker daemon access on this machine, and then by explicit approval requirements for transmitting the real package to `https://right.codes/codex/v1`
- the repo's separate local-looking endpoint hint `http://127.0.0.1:3000` is not currently serving requests on this machine, so it is not an immediate safer replacement backend for the live paper route

## 8. Tests Run in This Round

```powershell
$env:PYTHONPATH='.'; python -m pytest tests\test_multimodal_codex_paper_reviewer.py tests\test_multimodal_codex_route.py tests\test_multimodal_codex_paper_route.py tests\test_codex_cli_runner.py -q --basetemp=.pytest_tmp_reviewer_route_batch1
```

```powershell
$env:PYTHONPATH='.'; python scripts/multimodal_codex_paper_reviewer.py --project-dir results/paper_multimodal/final_paper_package --status-path results/paper_multimodal/final_paper_package/codex_route/reports/paper_codex_reviewer_status.json --execution-backend docker --dry-run
```

## 9. Tests Passed in This Round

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

## 10. Tests Failed in This Round

- no regression test in this round failed

## 11. Tests Not Run in This Round and Why

- no live docker-backed reviewer execution was performed because:
  - the real route still needs a fresh writer success first
  - the configured live backend targets `https://right.codes/codex/v1`
  - the local docker / approval blockers were not resolved in this round
- no full host-side end-to-end route rerun was performed because the writer-side live blocker remains upstream of reviewer execution
- no additional shared package-generation tests were run because this round did not modify `workflows/discovery_loop.py` or `core/multimodal_paper.py`

## 12. Current Phase Status and Transition Decision

- Roadmap phase status: `DONE`
- Runtime-repair status: `IN_PROGRESS`
- Project can move to the next phase:
  - `No`, because the live docker-backed chain has not yet been re-verified through writer -> render -> reviewer -> publish after the reviewer fix

## 13. Next Action

- resolve the live writer blocker first:
  - either obtain explicit approval for a live rerun against `https://right.codes/codex/v1`
  - or switch to a materially safer internal/local backend that is actually reachable on this machine
- once writer can complete live again:
  - rerun the standalone docker-backed writer on the current package
  - verify host-side compile / render still happen exactly once and only after writer success
  - run the docker-backed reviewer on the freshly rendered route output
  - confirm the top-level route now distinguishes:
    - real review failure -> `failed` / fail-closed
    - real content-review block -> `review_blocked`
    - explicit native compile fallback -> native-only artifact origin
