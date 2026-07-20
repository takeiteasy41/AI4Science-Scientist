# Figure 1 / Figure 2 Visual Gate API Cost and Pass-Rate Plan

Date: 2026-07-12

Status: implemented and validated with an isolated real Figure 1 / Figure 2 image-and-review run. The preserved production run was not overwritten.

Adversarial-review corrections incorporated:

- residual `repairable` evidence is never automatically downgraded after one repair;
- fixed non-waivable predicates are independent from VLM-selected issue families;
- exact cache lookup is reached only after the old asset/status is loaded before generation or status overwrite;
- human freeze, `2 + 1`, OCR, global cache, and new manager/module work are deferred;
- production budget defaults are synchronized in `plotting.py`, `settings.py`, and `config.yaml`;
- cost telemetry counts actual generation/edit POST attempts rather than only outer logical candidates;
- Figure 2 now uses the existing snapshots for best-candidate non-regression.

Landed files:

- `core/paper_stage_v2/plotting.py`
- `core/settings.py`
- `config.yaml`
- `tests/test_scientific_plotting.py`
- `tests/test_paper_stage_v2_runner.py`
- this plan document

Local and integration verification completed:

- structured decision/prompt/cache/telemetry tests: passed;
- complete `tests/test_scientific_plotting.py`: `86 passed, 1 skipped`;
- exact two-figure rerun integration: `1 passed`, with the second run asserting zero image POSTs, zero VLM requests, and empty `qa_gate_blocking_ids`;
- runner VLM/visual-gate regression batch: `6 passed`; focused review-retry and local-redraw regressions: `2 passed`;
- local redraw plus exact two-figure cache regression batch after the real-run fixes: `11 passed`;
- Python syntax compilation: passed during implementation checks.

Real isolated evaluation:

- artifact root: `tmp/visual_gate_real_eval_20260712_050139`;
- corrected machine-readable summary: `visual_gate_real_eval_corrected_summary.json`;
- core wall time: `507366.438 ms`;
- first-pass approval: `0/2`;
- final approval after the bounded repair path and deterministic fixes: `2/2`, both `approved_clean`;
- actual core requests: `3` image POSTs and `4` VLM requests;
- external-call time: `390305.828 ms` image plus `81683.891 ms` VLM;
- reconstructed core supplier charge: `$0.141690375` (`$0.12` image plus `$0.021690375` VLM);
- diagnostic follow-up charge: `$0.02628225`, all VLM and zero image POSTs;
- whole isolated evaluation charge: `$0.167972625`;
- provider image responses did not return monetary fields, so image billing uses the provider's public `$0.04/request` catalog; VLM billing is reconstructed from authenticated supplier usage rates and the isolated token ledger rather than claimed as an isolated invoice line.

Decision: do not introduce `2 + 1`. The real blockers were reviewer node-boundary semantics, fallback telemetry undercounting, branch-graph state loss, an ambiguous unlabeled grouping frame, and model/output label conflation. These defects were fixed without any additional image POST. Extra image candidates would increase request cost without addressing the observed causes. Reconsider only after at least 20 fresh cross-domain figures show first-pass approval below 50% due to repeated stochastic composition/layout failures after deterministic reviewer and renderer defects are excluded.

Scope: optimize the generation, VLM review, repair, candidate reuse, and final QA-gate path for the two Codex-managed paper images:

- `prior_method_limitations` (current Figure 1 intent)
- `main_method_overview` (current Figure 2 intent)

The target is to improve the joint outcome of image quality, elapsed time, API cost, first-pass/repair-pass approval rate, and pipeline liveness without weakening non-waivable scientific and artifact-integrity checks.

## 1. User Requirements and Non-Negotiable Constraints

1. Reduce repeated `blocked` outcomes that prevent `paper_stage_v2` from progressing.
2. Balance generation quality, latency, and monetary cost instead of optimizing one dimension in isolation.
3. Keep the workflow AI4S-generic. Do not hard-code proteins, molecules, cells, materials, climate variables, laboratory equipment, or any other single-domain content into shared policy, prompts, issue taxonomies, or tests.
4. Prefer minimal changes in the current implementation. Deepen the existing review/retry module in `plotting.py`; do not add another manager, review framework, or parallel artifact pipeline.
5. Preserve the host-owned fail-close contract for missing/corrupt assets, unavailable required review, scientific contradiction, fabricated content, caption/claim mismatch, and genuinely unreadable primary content.
6. The VLM supplies visual evidence. Fixed Python policy owns the final gate decision. The VLM must not approve its own output merely by returning `approved: true`.
7. `artifact_visual_qa` remains the canonical downstream visual-QA record. The artifact-review adapter remains advisory and may not clear `qa_gate_blocking_ids`.
8. Do not mutate preserved run artifacts while implementing or testing this change. Real image API calls require an explicit later validation run.

## 2. Read-First Evidence

### 2.1 Current code path

The current implementation was inspected in:

- `core/paper_stage_v2/plotting.py`
- `core/settings.py`
- `config.yaml`
- `tests/test_scientific_plotting.py`
- `tests/test_paper_stage_v2_runner.py`
- `core/paper_stage_v2/artifact_planning.py` (downstream authority check only)
- `core/paper_stage_v2/writeup_inputs.py` (downstream freeze check only)

The relevant existing modules and seams are:

- `_build_method_figure_vlm_review_prompt()`
- `_normalize_method_figure_vlm_review_payload()`
- `_run_method_figure_vlm_review()`
- `_merge_method_figure_vlm_review_row()`
- `_run_codex_method_figure_review_retry_loop()`
- `_run_non_method_codex_managed_image_review_retry_loop()`
- `_managed_image_candidate_quality_rank()`
- the existing per-figure status files and attempt snapshots
- the existing `artifact_visual_qa -> qa_gate_blocking_ids` aggregation path

### 2.2 Current cost and control behavior

Current defaults are:

- `MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS = 3`
- `MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS = 3`
- one initial generation plus three repair generations per figure
- up to four outer logical candidates per figure, or eight across Figure 1 and Figure 2
- under the configured size/edit fallback plans, the old two-figure upper envelope can reach 19 image POST attempts rather than eight
- up to three transport attempts for each VLM review request

The VLM transport retry loop already retries the review request against the same image. That behavior should be preserved. A transient VLM failure must not trigger a new image generation.

### 2.3 Root cause in the current gate

`_normalize_method_figure_vlm_review_payload()` currently collapses all review evidence into two outcomes:

- `approved_main_vlm`
- `blocked`

It forces `approved = False` when any of the following is true:

- `problems` is non-empty
- `caption_match == mismatch`
- `aaai_readability == bad`
- `overall_score < 4`
- `scientific_grounding < 4`
- `placement_readability < 4`

This means a minor arrow-endpoint preference, marginal secondary legend, or local whitespace suggestion has the same control effect as fabricated scientific content or a corrupt image. Both retry loops then use the binary review status to decide whether to spend another image call. The control model therefore converts ordinary reviewer advice into repeated expensive regeneration.

The preserved failed run also shows that the artifact-review adapter can report `revision_recommended` while the VLM-owned row still blocks `main_method_overview`. This is expected under current ownership rules: the advisor cannot clear the deterministic QA gate. The fix belongs before QA aggregation, in the fixed visual-gate decision policy that converts VLM evidence into the canonical review row.

## 3. Target Architecture

Deepen the existing visual-review module in `plotting.py`. Its interface should remain the existing review row and retry-loop contract, while its implementation gains four responsibilities:

1. normalize structured VLM evidence;
2. apply a fixed, domain-neutral issue policy;
3. decide `approve`, `repair_once`, or `stop_blocked`;
4. reuse an unchanged reviewed asset by content hash and review-contract hash.

No new manager or package is required.

### 3.1 Control flow

```text
load old status and asset before any generation/status overwrite/snapshot reset
  -> existing valid reusable asset?
       yes -> exact matching approved review cache?
                yes -> reuse asset and review; 0 image POSTs, 0 VLM requests
                no  -> use old asset as candidate; 0 image POSTs, 1 VLM review
  no  -> generate one candidate
          -> deterministic asset/placement preflight
          -> VLM evidence review
          -> fixed Python visual-gate decision
               approve         -> continue pipeline
               repair_once     -> one targeted repair, then review once
               stop_blocked    -> preserve evidence and stop without more redraws

after one targeted repair:
  hard blocker remains       -> stop_blocked
  repairable issue remains   -> stop_blocked
  advisory-only / no issue   -> approve
```

### 3.2 Required decision vocabulary

Keep downstream approved/blocked compatibility, but add an internal decision record with these values:

- `approved_clean`
- `approved_with_advisory`
- `repair_once`
- `blocked_non_waivable`
- `blocked_review_unavailable`
- `blocked_review_contract_invalid`

Only the first two map to an approved `review_status`. `repair_once` is an internal loop action, not a final artifact status. The remaining values map to `blocked`, but they must carry distinct `decision_reason` and `blocker_family` fields so the pipeline does not redraw for reviewer transport or schema failures.

## 4. Domain-Neutral Issue Policy

### 4.1 VLM evidence schema

Change the reviewer output from free-form `problems` as the decision source to structured evidence:

```json
{
  "non_waivable_checks": {
    "scientific_content_consistent": true,
    "caption_claim_aligned": true,
    "directed_flow_invariants_satisfied": true,
    "primary_content_readable": true,
    "main_visual_argument_complete": true
  },
  "issues": [
    {
      "family": "primary_flow_connector_missing",
      "evidence": "Literal, image-grounded observation",
      "affected_region": "short location description",
      "revision_action": "one concrete repair instruction"
    }
  ],
  "preserve_strengths": [],
  "quality_scores": {
    "scientific_grounding": 1,
    "visual_argument": 1,
    "information_density": 1,
    "visual_hierarchy": 1,
    "placement_readability": 1
  },
  "overall_score": 1,
  "visual_summary": "literal description",
  "caption_match": "aligned",
  "aaai_readability": "clear"
}
```

The VLM reports each fixed predicate, an issue family, and image-grounded evidence. Python applies predicate precedence and maps only repair/advice families. The VLM-provided `approved` and free-form severity, if returned for backward compatibility, are recorded but ignored as gate authority. A VLM-selected family cannot override a failed non-waivable predicate.

### 4.2 Fixed severity mapping

#### `hard_block`

Non-waivable conditions that may block final QA:

- `asset_missing_or_corrupt`
- `required_review_unavailable`
- `review_contract_invalid`
- `scientific_content_conflict`
- `fabricated_unsupported_content`
- `caption_or_claim_mismatch`
- `primary_content_unreadable`
- `directed_flow_contradiction`
- `wrong_figure_intent_or_placement_profile`

These rule ids are domain-neutral. Their evidence must be derived from the current brief, claims, caption intent, directed-flow invariants, and declared placement profile.

#### `repairable`

Material quality issues worth at most one targeted repair:

- `primary_flow_connector_missing`
- `primary_label_marginal`
- `core_region_overlap_or_clipping`
- `major_layout_imbalance`
- `main_visual_argument_incomplete`
- `placement_scale_readability_marginal`

#### `advisory`

Issues that should be recorded but should not block pipeline progress:

- `secondary_label_marginal`
- `secondary_legend_marginal`
- `connector_endpoint_cosmetic`
- `local_whitespace_cosmetic`
- `decorative_element_suboptimal`
- `minor_alignment_or_spacing`

An unknown issue family must not silently pass. Request one same-image schema repair/reparse; if the repaired response remains unknown or malformed, treat it as `blocked_review_contract_invalid`, log the raw response, and do not regenerate the image.

### 4.3 Fixed decision rules

1. Run deterministic asset validation before the VLM. Missing, corrupt, wrong-profile, or structurally unreadable assets stop before an expensive review call.
2. Any `hard_block` means the current candidate cannot be approved.
3. On the initial candidate, one or more `repairable` issues with no `hard_block` produce `repair_once`.
4. Only `advisory` issues produce `approved_with_advisory` immediately.
5. After one targeted repair, approve only when all non-waivable predicates pass and no `repairable` issue remains. Repair-budget exhaustion never changes issue severity.
6. A repeated `hard_block` family after the single repair produces `blocked_non_waivable` and stops automatic generation.
7. VLM transport exhaustion produces `blocked_review_unavailable`; it must never enter the image repair loop.
8. Invalid VLM JSON/schema produces `blocked_review_contract_invalid`; it must never enter the image repair loop.
9. Quality scores rank candidates and support telemetry. A score threshold alone must not decide scientific safety.

This policy removes the current failure mode where every reviewer suggestion becomes a hard blocker, while keeping non-waivable scientific and integrity failures closed.

## 5. Cost, Retry, and Convergence Policy

### 5.1 Default automatic budget

Change the default image repair budget for both managed figures from three to one:

- initial generation/reused candidate: 1
- targeted repair: at most 1
- total image calls per figure: at most 2
- total image calls across Figure 1 and Figure 2: at most 4

Keep the existing configuration keys so deployments can override the budget. Do not add a second set of retry-budget settings.

### 5.2 Convergence stop

Before spending the one repair call, record a normalized blocker-family set. After repair:

- if the same hard-block family remains, stop;
- if the asset SHA256 is unchanged, stop and reuse the prior review;
- if the same non-waivable blocker family remains after the one repair, stop; aggregate score never overrides blocker-family improvement;
- if the only remaining issues are advisory, approve;
- never spend a new image call for VLM transport, parsing, authentication, quota, or model-capability failure.

### 5.3 Candidate selection

Preserve the existing best-reviewed-candidate non-regression behavior for `prior_method_limitations`. Extend equivalent non-regression selection to the main method figure only if required by its current loop, using existing attempt snapshots rather than a new candidate store.

The selected candidate ranking should prioritize, in order:

1. absence of hard blockers;
2. deterministic asset validity;
3. scientific grounding;
4. placement readability;
5. visual argument and hierarchy;
6. fewer material issues;
7. lower attempt index as the final cost-preserving tie-breaker.

### 5.4 Deferred multi-candidate mode

`2 + 1` is not part of this implementation, configuration surface, or acceptance criteria. Reconsider it only as a separate future change backed by measured first-pass data.

## 6. Hash Cache and Asset Reuse

### 6.1 Reuse existing status files

Do not add a global cache manager or database. Store cache metadata in the existing per-figure status record already written for each managed image.

Required review cache key inputs:

- `figure_id`
- image `asset_sha256`
- `review_contract_sha256`
- `review_context_sha256`
- declared placement profile
- configured and resolved reviewer model identity

`review_contract_sha256` covers the fixed issue taxonomy, policy version, reviewer prompt contract, and normalization rules. `review_context_sha256` covers the compact current brief, caption intent, claim ids, source-evidence ids, and directed-flow invariants. This prevents a stale approval from surviving a changed scientific claim or changed placement.

Required asset-compatibility fingerprint inputs:

- figure id
- prompt kind
- image model
- declared output/placement profile

Caption, claims, source evidence, brief content, directed invariants, and reviewer identity belong to the stricter review cache key. This deliberate split permits an old valid image to be reviewed as a candidate under changed scientific context without claiming an exact review-cache hit.

### 6.2 Reuse rules

Reuse an existing asset without image generation only when:

- the image exists and its SHA256 matches the status record;
- deterministic validation still passes;
- the asset-compatibility fingerprint matches;
- the review cache key matches;
- the cached fixed-policy decision is approved.

If only the asset-compatibility fingerprint matches but the review contract/context changed, reuse the image as a candidate and rerun only the VLM review. If the image hash changed, invalidate the review cache.

### 6.3 Human freeze is deferred

No human-acceptance input, path, contract, or override is added. A future governed design would require independent lineage and current-code recomputation of every non-waivable check; it cannot be represented safely by trusting an input boolean. That work is outside this feature.

## 7. Placement Preflight

Use the existing declared Figure 1/Figure 2 placement profiles before VLM review. Do not add OCR or a new heavy dependency in the first implementation.

Cheap deterministic checks should cover only what current libraries and metadata can reliably establish:

- file existence and decodability;
- image dimensions and aspect ratio;
- alpha/background/cropping rules already required by the figure profile;
- obvious blank/degenerate output;
- expected placement profile identity;
- required asset hash and prompt/status consistency.

Semantic readability, scientific correctness, caption match, and directed flow remain VLM evidence tasks. OCR-based label checks are conditional future work after false-positive/false-negative measurement.

## 8. File-Level Modification Plan

### 8.1 `core/paper_stage_v2/plotting.py` - P0

Purpose: deepen the existing visual-review module and keep generation, review, fixed policy, repair, caching, and status evidence local to one implementation.

Minimal changes:

- Update `_build_method_figure_vlm_review_prompt()`:
  - request enumerated `issues` with `family`, literal evidence, affected region, and repair action;
  - keep current domain brief, claims, source evidence, caption intent, placement rules, and directed-flow invariants;
  - explicitly state that the reviewer reports evidence and does not own gate approval;
  - remove the requirement that every non-perfect issue implies `blocked`;
  - retain strict non-waivable checks.

- Update `_normalize_method_figure_vlm_review_payload()`:
  - normalize and validate structured issues;
  - preserve raw reviewer output for traceability;
  - ignore VLM `approved` as final authority;
  - stop converting every non-empty `problems` list or score below 4 into `blocked`;
  - call one fixed Python decision helper that maps rule ids to `hard_block`, `repairable`, or `advisory`;
  - keep backward compatibility only long enough to fail clearly on an old/unstructured payload; do not guess severity from arbitrary prose.

- Add small private helpers inside `plotting.py`, not a new module:
  - normalize issue rows;
  - map domain-neutral rule ids to severity;
  - compute the fixed decision record;
  - compute blocker-family and convergence state;
  - compute review/generation fingerprints;
  - load a reusable cached review from the existing per-figure status record.

- Update `_run_method_figure_vlm_review()`:
  - run deterministic preflight first;
  - look up an exact review cache hit before calling the VLM;
  - persist cache key parts and policy version;
  - preserve transport retry against the same asset;
  - distinguish `review_unavailable` and `review_contract_invalid` from visual content blockers.

- Update `_merge_method_figure_vlm_review_row()` and `_merge_non_method_managed_image_vlm_review_row()`:
  - write the fixed-policy decision into the canonical review row;
  - retain `problems`/`revision_actions` as compatibility projections from structured issues;
  - map `approved_clean` and `approved_with_advisory` to approved review statuses;
  - preserve advisory evidence without adding the artifact id to `qa_gate_blocking_ids`.

- Update `_run_codex_method_figure_review_retry_loop()`:
  - reuse an unchanged approved asset before generation;
  - allow at most one targeted repair by default;
  - stop immediately for reviewer/backend/schema failures;
  - stop after a repeated hard-block family or no improvement;
  - record `stop_reason`, `cache_hit`, `image_call_count`, `vlm_call_count`, and decision history.

- Update `_run_non_method_codex_managed_image_review_retry_loop()`:
  - apply the same fixed decision and one-repair policy to `prior_method_limitations`;
  - preserve existing candidate snapshots and best-reviewed-candidate restoration;
  - do not introduce a method-only fallback for Figure 1;
  - use the same cache-key and convergence semantics as Figure 2.

- Update `_managed_image_candidate_quality_rank()`:
  - rank absence of hard blockers before aggregate aesthetics;
  - keep scientific grounding and placement readability ahead of cosmetic scores;
  - retain attempt index as a cost-preserving tie-breaker.

- Extend existing status/plot-bundle records in place:
  - `decision_policy_version`
  - `decision_status`
  - `issue_counts_by_severity`
  - `hard_blocker_families`
  - `repair_consumed`
  - `stop_reason`
  - `review_cache_key`
  - `review_contract_sha256`
  - `review_context_sha256`
  - `cache_hit`
  - `logical_candidate_count`
  - `image_post_count`
  - `edit_post_count`
  - `vlm_request_count`
  - `local_fallback_count`

Do not rename canonical artifact ids or canonical artifact keys.

### 8.2 `core/settings.py` - P0

Purpose: reduce default image-generation spend while preserving existing deployment controls.

Minimal changes:

- Keep these existing configuration keys:
  - `paper.multimodal_method_figure_review_repair_attempts`
  - `paper.multimodal_managed_image_review_repair_attempts`
- Change only their defaults from `3` to `1`.
- Keep non-negative validation and override behavior.
- Keep `paper.multimodal_method_figure_vlm_retry_attempts` separate. It retries review transport on the same asset and must not consume an image-generation attempt.
- Do not add a new cost-policy class or a second retry configuration hierarchy.

Synchronize the two local fallback constants in `plotting.py` from `3` to `1` so behavior remains consistent when a test or isolated import bypasses normal settings hydration.

### 8.3 `config.yaml` - P0

Synchronize the two explicit repository production values from `3` to `1`. `settings.py` fallback changes alone do not affect this checkout because the YAML values win.

### 8.4 `tests/test_scientific_plotting.py` - P0

Purpose: verify the fixed policy through the module interface and cover both managed-image paths without external APIs.

Add or update focused tests for:

- advisory-only evidence approves without a repair call;
- one repairable issue triggers exactly one repair;
- residual repairable evidence after the one repair remains blocked;
- scientific contradiction remains blocked after budget exhaustion;
- caption mismatch and unreadable primary content remain non-waivable;
- a VLM transport failure causes zero extra image calls;
- invalid/unknown review schema causes zero extra image calls;
- identical asset/context/contract/model produces a review cache hit;
- changed asset hash invalidates the review cache;
- changed caption/claim context invalidates the review cache;
- changed placement profile invalidates the review cache;
- repeated hard-block family stops after one repair;
- unchanged asset SHA256 is not reviewed twice;
- best-candidate restoration never selects a candidate with a hard blocker over one without a hard blocker;
- Figure 1 and Figure 2 share policy semantics but retain their distinct placement and prompt profiles;
- no domain-specific vocabulary appears in the fixed taxonomy or generic policy prompt unless supplied by the current brief.

Use at least two non-biological fixtures, such as materials discovery and climate modeling, plus one biological fixture supplied through run data. Tests must assert that shared code does not inject another fixture's domain terms.

### 8.5 `tests/test_paper_stage_v2_runner.py` - P0

Purpose: verify integration with canonical review rows, `artifact_visual_qa`, QA blocking ids, status persistence, and resume behavior.

Add or update focused tests for:

- `approved_with_advisory` does not enter `qa_gate_blocking_ids`;
- non-waivable hard blockers still enter `qa_gate_blocking_ids`;
- review transport exhaustion blocks the required review but does not regenerate the image;
- one repair can clear the blocker and continue artifact preparation;
- retry exhaustion records the exact stop reason and call counts;
- cached approved review is reused only when all cache fingerprints match;
- an unchanged approved asset can resume with zero image/VLM calls;
- a changed claim/caption forces review but not necessarily image regeneration;
- the artifact-review advisor still cannot clear `qa_gate_blocking_ids`;
- plot-bundle/status fields reconcile with attempt records and selected assets.

### 8.6 Default no-change files

The first implementation should not modify:

- `core/paper_stage_v2/artifact_planning.py`
- `core/paper_stage_v2/writeup_inputs.py`
- `core/paper_stage_v2/paths.py`
- `core/paper_stage_v2/contracts.py`
- `core/scientific_plotting/package_entry.py`
- `core/paper_stage_v2/compile.py`
- `core/paper_stage_v2/page_budget.py`

Reason: the existing canonical review row already drives `artifact_visual_qa` and downstream fail-close validation. Once the fixed policy writes the correct approved/blocked result at the existing seam, downstream ownership should remain unchanged.

Conditional exception: change a downstream schema/validator only if a focused test proves that additive decision/cache metadata is currently rejected. Prefer placing additive telemetry in existing status/plot-bundle records rather than expanding canonical artifact contracts.

## 9. Implementation Batches

### Batch A - Fixed decision policy

Files:

- `core/paper_stage_v2/plotting.py`
- `tests/test_scientific_plotting.py`
- `tests/test_paper_stage_v2_runner.py`

Deliverables:

- structured issue-family evidence and independent non-waivable predicates;
- fixed hard/repairable/advisory mapping;
- approved-with-advisory behavior;
- fail-close preservation for non-waivable rules;
- no external API calls.

Acceptance gate: all focused policy and QA aggregation tests pass before retry behavior is changed.

### Batch B - One-repair and convergence stop

Files:

- `core/paper_stage_v2/plotting.py`
- `core/settings.py`
- `config.yaml`
- both existing test files

Deliverables:

- default `1 + 1` budget;
- regression protection for the existing no-redraw handling on reviewer failures;
- repeated non-waivable-family stop;
- candidate non-regression.

Acceptance gate: mocked call counts prove the maximum image budget and stop semantics for both figures.

### Batch C - Hash cache and exact-asset reuse

Files:

- `core/paper_stage_v2/plotting.py`
- both existing test files

Deliverables:

- status-local review cache;
- pre-generation asset-compatibility fingerprint and approved review-cache reuse;
- cache invalidation on scientific context, placement, contract, model, or asset changes;

Acceptance gate: unchanged rerun uses zero image and zero VLM calls; changed caption/claim reuses the image but reruns review.

### Batch D - Real controlled validation

No code changes unless the controlled run finds a reproducible defect.

Run one preserved-input copy or new isolated output directory with real configured image/VLM services. Do not overwrite the existing failed run. Compare old and new telemetry for both figures.

Do not add `2 + 1` or human freeze in Batch D; they require separate review and authorization.

## 10. Verification Commands

Start narrow because the broad runner file is large.

```powershell
E:\miniconda3\python.exe -m pytest tests\test_scientific_plotting.py -q -k "visual_gate or fourth_candidate or regenerates_after_vlm_block or restores_best_candidate"
```

```powershell
E:\miniconda3\python.exe -m pytest -q tests\test_paper_stage_v2_runner.py -k "vlm_review or visual_gate"
E:\miniconda3\python.exe -m pytest -q tests\test_paper_stage_v2_runner.py::test_run_artifact_preparation_rendering_retries_after_vlm_review_block tests\test_paper_stage_v2_runner.py::test_run_artifact_preparation_rendering_keeps_local_redraw_after_local_vlm_block
```

```powershell
E:\miniconda3\python.exe -m pytest -q tests\test_paper_stage_v2_runner.py::test_visual_gate_exact_rerun_reuses_both_managed_images_without_api_calls
```

```powershell
E:\miniconda3\python.exe -m py_compile core\paper_stage_v2\plotting.py core\settings.py tests\test_scientific_plotting.py tests\test_paper_stage_v2_runner.py
```

After the narrow suites pass, run the complete plotting suite:

```powershell
E:\miniconda3\python.exe -m pytest tests\test_scientific_plotting.py -q
```

Real API validation must report exact command/config, output directory, model names, image/VLM call counts, elapsed time, selected asset hashes, cache hits, final decision statuses, and `qa_gate_blocking_ids`.

## 11. Acceptance Metrics

Measure separately for Figure 1 and Figure 2 and aggregate across runs.

Required correctness metrics:

- non-waivable false-pass count: `0`
- advisor-cleared QA blockers: `0`
- stale cache reuse after asset/context/contract change: `0`
- cross-domain hard-coded term leakage: `0`

Target efficiency metrics:

- normal first-run image calls: `1` per figure
- maximum automatic image calls: `2` per figure
- unchanged approved rerun image calls: `0`
- unchanged approved rerun VLM calls: `0`
- VLM transport failure extra image calls: `0`

Target liveness/quality metrics for the controlled validation set:

- advisory-only candidates progress without repair;
- repairable-only candidates consume at most one repair;
- final `blocked` outcomes identify a non-waivable blocker, review unavailability, or review-contract failure rather than generic cosmetic advice;
- selected output never regresses from a no-hard-block candidate to a hard-block candidate;
- scientific grounding and primary placement readability do not decrease relative to the selected baseline candidate.

Do not claim a numeric pass-rate improvement until multiple controlled runs have been measured. Record first-pass approval, repair-pass approval, hard-block rate, reviewer-failure rate, median/p95 call counts, and median/p95 elapsed time.

## 12. Expected Cost Envelope

| Path | Current worst case for two figures | Target first implementation |
|---|---:|---:|
| Both pass initially | normally 2 image POSTs + 2 VLM requests | unchanged; first-pass cost is not reduced |
| Both need one real repair | internal fallback plans can raise POSTs; old upper envelope about 19 image POSTs / 24 VLM requests | configured upper envelope about 9 image POSTs / 12 VLM requests |
| Reviewer transport fails | current inner retry already reuses the same image | unchanged and regression-protected: 0 extra image POSTs |
| Unchanged approved rerun | normally regenerates/reviews | 0 image POSTs + 0 VLM requests after exact early cache hit |
| Only advisory issues remain | currently can become `blocked` | approved with advisory |
| Same hard blocker remains after repair | can continue serial redraw | stop after one repair with explicit evidence |

The table is a control-path envelope, not a pricing claim. Monetary savings depend on the configured providers and billing rules.

## 13. Risks and Mitigations

### Risk: severity taxonomy hides a real scientific error

Mitigation: scientific consistency, caption/claim alignment, directed-flow invariants, primary readability, and main visual-argument completeness are independent non-waivable predicates. Unknown issue families receive one same-image schema repair, then fail closed without redraw.

### Risk: VLM selects an incorrect issue family

Mitigation: require literal image evidence, retain raw response, test adversarial mappings, and keep deterministic asset checks separate. The fixed policy controls severity; it does not infer scientific truth from scores alone.

### Risk: cache approves stale content

Mitigation: include asset hash, review contract, scientific context, placement profile, and reviewer model in the key. Any mismatch invalidates the review cache.

### Risk: automatic approval after one repair tolerates too much

Mitigation: approval after repair requires all non-waivable predicates and zero repairable issues. Repair-budget exhaustion never downgrades an issue.

### Risk: implementation grows another framework

Mitigation: keep private helpers in `plotting.py`, reuse per-figure status and snapshots, retain existing configuration keys, and leave downstream canonical modules unchanged unless a focused test forces a schema adjustment.

## 14. Explicit Non-Goals

- Do not remove required VLM review.
- Do not let the artifact-review advisor own approval.
- Do not approve solely because `overall_score >= 3` or another scalar threshold passes.
- Do not increase serial repair attempts beyond the current budget.
- Do not add `2 + 1` candidate generation in this implementation.
- Do not add human freeze or any user-authored approval override.
- Do not add OCR, a vector database, a cache service, or a new dependency in the first implementation.
- Do not hard-code a scientific domain into shared prompts, policies, examples, or fallback drawings.
- Do not change Figure 1/Figure 2 scientific ownership, LaTeX placement, captions, or artifact ids as part of this control-path change.
- Do not rewrite preserved output JSON to force approval.

## 15. Final Implementation Completion Criteria

The implementation is complete only when all of the following are true:

1. VLM output is structured evidence, and fixed Python policy owns the decision.
2. `hard_block`, `repairable`, and `advisory` are distinguishable in persisted evidence.
3. Advisory-only review does not create `qa_gate_blocking_ids`.
4. Non-waivable scientific/integrity failures still fail closed.
5. Default automatic image budget is one initial candidate plus one repair.
6. VLM transport/schema failures cause no image regeneration.
7. A repeated non-waivable blocker family stops the loop; aggregate score never overrides scientific improvement.
8. Exact unchanged approved assets can be reused with zero image/VLM calls.
9. Cache invalidation covers asset, scientific context, placement, policy contract, and reviewer model.
10. Figure 1 and Figure 2 use the same domain-neutral policy while preserving their distinct figure intents and placement profiles.
11. Existing downstream artifact planning, visual QA, writeup freeze, and host ownership remain intact.
12. Focused tests and the full scientific plotting suite pass.
13. One isolated real-service validation records quality, latency, cost-proxy call counts, and final QA state without overwriting preserved artifacts.

## 16. Implementation and Real-Run Findings on 2026-07-12

This section records the implementation actually landed and the controlled service evidence. The preserved source run was not overwritten; validation copies were created under `results/paper_multimodal_v2/`.

### 16.1 Root causes confirmed from the preserved run

- The original `qa_gate_blocking_ids:prior_method_limitations,main_method_overview` was not caused by deterministic asset presence, dimensions, layout, or caption-card checks. Both PNGs passed those checks.
- The first liveness failure was reviewer transport: the OpenAI-compatible VLM client inherited a 15-second connect timeout and repeatedly failed while uploading the figure. A figure-specific `(60, 180)` connect/read timeout now reaches the real reviewer without regenerating the image.
- Reusing a blocked image previously allowed transport evidence to leak into redraw feedback. Transient reviewer failures are now excluded from repair feedback and from reusable review caches; an exact recorded PNG may be reused for review-only retry by SHA256.
- Image-edit field compatibility retries amplified one connection failure into four nearly identical POSTs. Connection/SSL/timeout failures now stop field-candidate amplification immediately.
- A completed edit or generation candidate is still subject to the fixed scientific gate. No score threshold or advisory policy can override failed directed-flow, claim-alignment, scientific-consistency, primary-readability, or main-argument predicates.

### 16.2 Figure 1 policy correction

The reviewer prompt version is now `paper_stage_v2_visual_gate_prompt_v3`.

- Formal figure titles, figure numbers, page headers, and caption paragraphs that duplicate or replace the LaTeX caption remain disallowed.
- One brief-grounded scientific conclusion callout is not automatically a title or caption violation.
- Optional callout or secondary-label marginality maps to `secondary_label_marginal` or `placement_scale_readability_marginal`; `primary_content_readable=false` is reserved for essential primary nodes, relations, or routes that do not survive placement.
- This did not falsely approve the preserved Figure 1. One real VLM request completed in about 24.96 seconds and correctly changed the blocker from the former callout/title interpretation to a substantive scientific issue: the bitmap overgeneralizes that generic fragment methods inherently omit local geometry, while the brief only supports a narrower weak-template/global-template and leakage-controlled-memory boundary. The callout itself was retained as a strength; its density was only repairable.

### 16.3 Figure 2 API-first repair routing

The real reviewer consistently identified three non-waivable topology defects in the preserved API image:

- the query representation does not continuously terminate at the shared k-NN matching node;
- the filtered offline memory/index chain does not continuously terminate at that same matching node;
- the downstream model output is not continuously connected to the predicted-structure and TM-score evaluation chain.

A content-preserving API edit was attempted once and returned an image, but the next VLM review still found the same blocker family. This confirms that raster editing is unreliable for graph-topology repair even when the API call succeeds.

The repair selector now uses the existing review decision evidence:

- directed-flow, primary-connector, or main-visual-argument blockers -> one fresh API generation using the route ledger and reviewer feedback;
- typography, spacing, local overlap, and other visual repair issues -> API image edit;
- no configured image backend -> existing local emergency path;
- an API-configured historical-feedback resume no longer defaults to local SVG.

A deterministic SVG redraw was tested and passed the VLM gate with zero image POSTs, but its visual quality was rejected by the user. It is therefore not the normal topology-repair route and is retained only as an emergency backend path.

### 16.4 Real API telemetry

| Controlled path | Image POSTs | Edit POSTs | VLM requests | Result |
|---|---:|---:|---:|---|
| Preserved Figure 1, prompt v3 review | 0 | 0 | 1 | blocked on scientific overclaim; callout not treated as a hard title/caption violation |
| Preserved Figure 2 plus one API edit | 1 | 1 | 2 | edit returned, but directed-flow blocker remained |
| Figure 2 deterministic topology redraw experiment | 0 | 0 | 1 current request | approved, but rejected for visual quality and removed from the normal route |
| Figure 2 fresh API regeneration attempt 1 | 1 | 0 | 0 after generation failure | async task accepted; polling failed after about 46.61 seconds with transient SSL EOF; original image preserved; no SVG fallback |
| Figure 2 fresh API regeneration attempt 2 | 1 | 0 | 0 before local termination | async task remained provider-side `processing` for more than 10 minutes; local polling was terminated; no SVG fallback |

The provider does not expose a reliable monetary bill in the local response. POST counts and elapsed milliseconds remain the reproducible cost proxies; vendor billing must be reconciled from the provider account.

### 16.5 Additional latency and telemetry controls

- Async poll consecutive request-error tolerance increased from 3 to 6 GET attempts. These are status checks, not new image generations.
- Async image-generation waiting is capped at 600 seconds instead of 1800 seconds, preventing a single provider queue from blocking the pipeline for 30 minutes.
- Cached/reused VLM evidence with `vlm_request_count=0` now contributes `0` current-run VLM latency instead of replaying historical elapsed time into telemetry.
- Fresh topology generation disables automatic SVG fallback on image failure. The original candidate is preserved and the run remains explicitly blocked.

### 16.6 Current decision on `2 + 1`

Do not introduce `2 + 1` yet. The controlled evidence shows that the dominant remaining problems are provider async reliability and scientific prompt/route correctness, not insufficient candidate count. Adding a second parallel candidate now would increase image billing while the polling and topology contracts are still the binding constraints.

### 16.7 Files changed by the implementation

- `core/paper_stage_v2/plotting.py`: reviewer policy wording, prompt version, timeout propagation, exact-asset review reuse, transient-cache rules, repair routing, POST/latency telemetry, image-edit failure handling, async polling limits.
- `core/settings.py`: figure-specific VLM connect/read timeout settings.
- `config.yaml`: configured timeout defaults.
- `tests/test_scientific_plotting.py`: prompt-policy, cache, timeout, telemetry, transport, and repair-selector regression tests.
- `tests/test_paper_stage_v2_runner.py`: API-first resume, edit failure, exact-cache, async polling, and fail-close integration coverage.

No new manager, cache service, reviewer framework, dependency, or scientific-domain-specific module was added.

## 17. Follow-up Real Run: Figure 2 Localized Flow Repair

The next real `multimodal_v2` run approved Figure 1 and generated two API candidates for `main_method_overview`, but the stage still failed closed with `qa_gate_blocking_ids:main_method_overview`.

### 17.1 Artifact evidence

- Attempt 1 asset SHA256: `f5aa837539ba462fbb5a650132beefd089e81668d6874b24e842edaeba55c288`.
- Attempt 2 asset SHA256: `b3821e2e8c325938dc571e8fab9cd3c56709dd5705357e7f99c163f3a436df21`.
- The final candidate selector correctly restored attempt 1 because it had stronger information density than attempt 2.
- Attempt 1 retained a high-quality five-stage layout, but visibly routed the model prediction toward the independently labeled reference/ground-truth node and left required retrieval/injection connections ambiguous.
- Attempt 2 removed that exact geometry but introduced a new bypass from retrieved aggregate evidence directly to a final 3D output and displayed two competing predicted-output nodes.
- The final image SHA matched the final VLM review cache asset SHA. The block was therefore not caused by stale review evidence or candidate restoration.

### 17.2 Corrected root cause

The earlier rule in Section 16.3 was too coarse. Treating every directed-flow blocker as a reason for fresh full-image generation discarded an already strong composition and resampled all nodes and edges. The two real candidates demonstrate non-convergence: full regeneration changed the layout while preserving the blocker family and creating new topology errors.

The root cause is repair-operation selection, not an over-strict gate. For a readable, visually strong raster whose blocker families are limited to directed-flow contradiction, missing primary connectors, and incomplete main flow, the minimum-risk operation is a constrained API image edit over the selected candidate.

### 17.3 Implemented routing refinement

- A high-quality flow-only candidate now prefers one surgical API image edit.
- Surgical eligibility requires `information_density`, `visual_hierarchy`, and `placement_readability` to each be at least 3, plus at least one localized directed-flow issue family and no unrelated blocker family.
- Low-quality topology candidates and non-local scientific-content conflicts still use fresh API generation.
- The surgical edit contract preserves macro-stage geometry, labels, scientific glyphs, typography, palette, and unaffected regions. It only permits reviewer-identified connector repair, removal of a duplicate primary output, and minimal spacing changes needed for arrowheads.
- A surgical edit failure does not fall back to local SVG. The best existing raster candidate is preserved and the gate remains fail closed.
- The automatic repair budget remains one repair. No `2 + 1`, new manager, or domain-specific topology code was added.

### 17.4 Strengthened domain-neutral route ledger

The existing directed-flow interface now states that:

- retrieved evidence may not connect directly to a final output and must first terminate at the depicted integration/injection operation;
- exactly one primary predicted/estimated output appears on the evaluated route;
- that output receives an edge from the downstream model/analysis and sends an edge to comparison/evaluation;
- the reference/ground-truth target has no incoming model or prediction edge and enters comparison/evaluation independently.

These are graph semantics applicable across AI4S domains and do not encode protein-specific modules, datasets, or metrics.

## 18. Retry-Exhaustion Governance After the 2026-07-13 Real Run

The 2026-07-13 run again failed closed with both `prior_method_limitations` and
`main_method_overview` in `qa_gate_blocking_ids`. The two blocks have different
semantics and must not be handled by one unconditional "retry exhausted => pass"
rule.

### 18.1 Real artifact diagnosis

- Figure 1 selected asset SHA256:
  `17f842b82ca64f6f51da6ff8ec1c6fb35c52a37d109852c09db567990cc85e0f`.
  Its caption is aligned, AAAI placement readability is `marginal`, overall score
  is 3, scientific grounding is 4, and visual argument is 4. The only failed
  non-waivable predicate is `primary_content_readable`; the only hard-family
  evidence is the equivalent readability family. This is a bounded readability
  disagreement after two candidates, not a scientific-content disagreement.
- Figure 2 selected asset SHA256:
  `0f9ef9eeb7cbe79c3e9bf22be3385fd155b4a69b10ddef90f040153982768213`.
  Its failed predicates are `scientific_content_consistent`,
  `caption_claim_aligned`, `directed_flow_invariants_satisfied`, and
  `main_visual_argument_complete`. The visible query/retrieval/injection/model/
  evaluation route remains contradictory. This is not safe to waive merely
  because the raster looks polished.
- Figure 2 attempt 1 SHA256 is
  `091cc36a134b219853d4d32e2cfdcf66b52207ddb3dc97cd7f584e9c686d8a7d`;
  attempt 2 is the selected asset above. Both were fresh image generations. The
  loop stopped on a repeated non-waivable blocker family before exercising the
  already implemented surgical image-edit route.

### 18.2 First-principles policy

Retry exhaustion is a cost/control signal, not scientific evidence. It can end
automatic optimization, but it cannot prove a wrong scientific route correct.
Therefore the existing Python-owned visual gate now permits a bounded exhaustion
resolution only when all of the following evidence is machine-readable and
known:

1. the configured retry budget has actually been consumed;
2. the structured decision is current rather than legacy, has no unknown issue
   family, and has no missing non-waivable predicate;
3. either no hard predicate/family remains, or the sole remaining failure is
   marginal primary readability with aligned caption, overall score at least 3,
   scientific grounding at least 4, and visual argument at least 4.

Scientific inconsistency, fabricated content, caption/claim mismatch, directed
flow contradiction, asset corruption, unreadable essential content, and an
incomplete main visual argument remain fail-closed. The resolution writes an
auditable `exhaustion_resolution` record containing the original outcome,
checks, blocker families, attempt budget, reason, and any waived readability
check. It does not erase the historical VLM evidence.

### 18.3 Minimal implementation

- `core/paper_stage_v2/plotting.py`
  - deepens the existing visual-gate decision seam with the bounded exhaustion
    resolver;
  - applies it to the selected Figure 1/Figure 2 candidate before final QA
    aggregation;
  - preserves the original blocker evidence in the audit record;
  - allows one bounded transition from repeated fresh-generation failure to the
    existing surgical image-edit path when the selected candidate is otherwise
    high-quality and the remaining defects are localized flow defects;
  - records the selected attempt's effective final review status.
- `core/settings.py` and `config.yaml`
  - add one explicit exhaustion-governance switch;
  - increase only the main-method repair budget from one to two repairs, enabling
    the sequence `initial generation -> one fresh regeneration -> one surgical
    API edit`;
  - leave the Figure 1 managed-image repair budget at one repair.
- `tests/test_scientific_plotting.py` and
  `tests/test_paper_stage_v2_runner.py`
  - cover repairable-only exhaustion approval, the narrowly constrained marginal
    readability exception, scientific-flow non-waivability, and the bounded
    fresh-generation-to-surgical-edit transition.

No new manager, reviewer framework, cache service, dependency, local SVG-first
path, or domain-specific rule was added.

### 18.4 Expected next-run behavior

- The current Figure 1 evidence is eligible for
  `approved_main_vlm_after_exhaustion`; downstream QA can continue while the
  original readability warning remains auditable.
- The current Figure 2 evidence is not eligible for exhaustion approval. A new
  run has one additional bounded repair opportunity and should route the selected
  high-quality flow-only candidate through the image API edit path rather than a
  third full resampling.
- If that edit still leaves a scientific, caption, directed-flow, integrity, or
  main-argument failure, Figure 2 remains blocked. An unconditional automatic
  pass would convert a cost-limit event into a false scientific approval and is
  intentionally not implemented.

## 19. API-First Managed-Image Failure Handling

The next real run exposed a separate pre-review failure in
`prior_method_limitations`. The configured `gpt-image-2` request was attempted,
but the POST failed after about 21.17 seconds with `WinError 10060`. The old
managed-image policy classified that connection error as permission to render
`local_prior_limitations_png_fallback`, overwrote the previous raster, and then
spent a VLM request reviewing the generic local image.

This was not a visual-gate severity problem. It was an implicit backend-
degradation policy in the generation seam.

The existing seam now has these rules:

- a connection-level `request_error` with no provider task id receives one
  bounded retry at the same requested size;
- an accepted async task is never re-POSTed merely because polling fails;
- automatic local fallback is controlled by
  `multimodal_managed_image_allow_local_fallback` and is disabled in the
  production configuration;
- a cached local fallback is not reused while API-first mode is active;
- a hash-matching stale local fallback in the final figure path is removed before
  the API attempt, so a failed API request cannot leave a misleading local PNG
  masquerading as the current candidate;
- if a current, hash-matching API raster exists and the new request fails, that
  raster is preserved and re-reviewed rather than overwritten;
- if no verified API raster exists and both safe POST attempts fail, generation
  remains explicitly blocked without producing a local replacement.

The preserved-candidate check requires the current PNG SHA256 to match the prior
status review cache or selected-candidate snapshot. A valid-looking but
unproven raster is not relabeled as an API asset.

Implementation remains inside the existing managed-image invocation, reuse,
configuration, and test seams. No new backend manager or domain-specific module
was introduced.

## 20. Failed-Generation Ledger and Derived Flow-Mismatch Repair

The subsequent real run failed with both `prior_method_limitations` and
`main_method_overview` blocked, but for two independent reasons.

### 20.1 Figure 1 did make two POST attempts

`image_generation_trace.jsonl` records two Figure 1 submissions. Both failed
before a provider task id was returned:

- attempt 1: connection-level `WinError 10060`, about 21.16 seconds;
- safe same-size retry: the same error, about 21.12 seconds.

No PNG was generated, and API-first mode correctly avoided local fallback. The
apparent absence of generation history was caused by the non-method review loop
skipping an unsuccessful initial result before it created an attempt snapshot or
review-attempt record. Only the lower-level transport trace retained the POSTs.

Initial and retry generation failures now use one common failure-recording path.
The status and review-attempt ledger record the prompt/output snapshot, backend,
failure reason, actual image POST count, elapsed transport attempts, zero VLM
requests, and blocked review status. A failed generation still does not fabricate
an image or invoke the VLM.

### 20.2 Figure 2 stopped before the valid surgical repair operation

The run produced two new API candidates:

- attempt 1 SHA256:
  `00f77c3c78ec6a385b9ded40ebee358d239434017cef868ab197ca88aadbd253`,
  with three actual POSTs and a successful candidate after connection failures;
- selected attempt 2 SHA256:
  `1dabf4e3c2e8c2c7a80003918c82a18bfd007b30799070b77b0f614ecb52126f`,
  generated in about 236.56 seconds.

The selected candidate is readable and well placed, but the Structure Module
arrow bypasses the separately drawn Predicted Structure node and terminates at
Evaluation. The reviewer therefore reports directed-flow failure plus
`caption_or_claim_mismatch`. In this case the caption mismatch is derived from
the same localized final-route error; it is not an independent scientific-
content conflict.

The surgical selector now permits `caption_or_claim_mismatch` only as a derived
issue family when a localized flow family is also present and information
density, hierarchy, and placement readability are each at least 3. Independent
scientific-content conflict, fabrication, corruption, wrong figure intent, and
other unrelated blocker families still force fresh generation or remain blocked.

The three-step integration test now includes this derived caption mismatch and
confirms the operation sequence remains:

`fresh generation -> improved flow-only generation -> surgical API edit`.

No unconditional approval, extra image budget, new manager, or domain-specific
topology rule was added.

## 21. Accepted-Task Poll Failure, Method-Figure Local Fallback, and Review-Only Recovery

The 2026-07-13 preserved run exposed a second API-first routing gap after the
non-method Figure 1 fallback fixes in Section 19. The gap was specific to the
`main_method_overview` method-figure path: its generation, edit, reuse, and
candidate-restoration seams still had independent permission to produce or
restore `local_structured_svg_fallback`, even though
`multimodal_managed_image_allow_local_fallback` was `false`.

### 21.1 Real artifact root cause

Figure 1 and Figure 2 failed for different transport reasons and must remain
separate in the audit trail.

- Figure 1 completed one image-generation POST and produced a valid API raster.
  The provider accepted task
  `task_8283fc781d87410caeaad29b7d5f9bed`; generation completed after 45 poll
  records and about 246.59 seconds. The selected PNG SHA256 is
  `4083b66abc6003f766ec897d3284118a10f02b964052a9e6a3c2e34120414014`.
  The subsequent VLM review made three requests against that raster and exhausted
  on `ConnectTimeout`. The asset itself remained a successful
  `direct_image_generation` candidate.
- Figure 2 also completed exactly one image-generation POST, and the provider
  accepted task `task_248d0c43ec12455f92b8655eb7cd91a6`. Polling first returned
  ten `in_progress` records and then six consecutive request errors. The final
  image transport result was
  `method_figure_image_async_poll_request_error`, with the accepted task id still
  present in the status and trace.
- The old method-figure routing then interpreted that accepted-task poll failure
  as permission to call the deterministic local renderer. It wrote
  `local_structured_svg_fallback` to the canonical Figure 2 SVG/PNG paths before
  VLM review began. The resulting PNG SHA256 is
  `a31afd0713c2ef3dabfdf070e62b1eb97c46ca8a3a3521202aefccae69c20036` and the
  SVG SHA256 is
  `8745ce087c5a23a84914dec1a0b24f334fa4d8d31bdcbc314ec0c5fb8be05d1f`.
- Figure 2's VLM reviewer then made three requests against the already-local PNG
  and also exhausted on `ConnectTimeout`. The VLM timeout did not trigger the
  local redraw; the local redraw had already occurred after the image-task poll
  failure.

For this preserved run, the externally relevant request ledger is therefore:

| Measure | Figure 1 | Figure 2 | Total |
|---|---:|---:|---:|
| Logical managed-image candidates | 1 | 1 | 2 |
| Image-generation POSTs | 1 | 1 | 2 |
| Image-edit POSTs | 0 | 0 | 0 |
| Accepted provider task ids | 1 | 1 | 2 |
| Async poll GET records | 45 | 16 | 61 |
| VLM requests | 3 | 3 | 6 |
| Asset reuse/cache hits | 0 | 0 | 0 |
| Local renders | 0 | 1 | 1 |

This count separates logical candidates from billed/transport-facing calls. An
accepted async task is not re-POSTed merely because its poll route fails.

### 21.2 The local-reuse trap

The previous reusable-asset loader rejected only
`local_prior_limitations_png_fallback`. It did not reject
`local_structured_svg_fallback`. Because the Figure 2 status contained a valid
PNG, a transient VLM review, and a selected-snapshot SHA matching the canonical
PNG, an unchanged rerun would have produced this route:

`reuse local Figure 2 -> zero image POSTs -> retry only VLM on the local image`.

A direct replay of the preserved status through the real reusable-candidate
loader confirmed that pre-fix behavior: the loader returned
`managed_image_asset_reused_before_generation`, backend
`local_structured_svg_fallback`, and `image_post_count = 0`. This was a pass-rate
and quality regression disguised as a cache saving.

### 21.3 Landed changes in the existing deep seam

The implementation stays in `core/paper_stage_v2/plotting.py`; no backend
manager, retry controller, cache service, candidate manager, or parallel figure
system was added.

- `_invoke_codex_method_figure` now derives one effective local-fallback
  permission from the existing configuration switch. When an image backend is
  configured and the switch is false, accepted-task poll failures and ordinary
  generation failures cannot route to local SVG.
- The method-figure invocation now reads the prior status and selected/review
  SHA evidence before generation. A hash-proven disabled local fallback is
  removed before the API-first request. A valid hash-proven API raster is
  preserved and re-reviewed when a new generation request fails instead of being
  overwritten or relabeled.
- `_method_figure_image_failure_allows_local_redraw` and the image-edit retry
  path now obey the same existing permission seam. With production fallback
  disabled, an edit failure records
  `preserved_source_candidate_on_edit_failure` and leaves the source API raster
  available for best-candidate restoration.
- `_load_reusable_managed_image_candidate` now rejects every non-API backend when
  an image backend is configured and local fallback is disabled. This closes the
  Figure 2 `local_structured_svg_fallback` reuse trap while preserving Figure 1
  direct-raster reuse after transient review failure.
- Candidate quality ranking now places API-first backend eligibility ahead of
  visual-score tie breakers. A disabled local candidate cannot outrank a usable
  API raster merely because its later heuristic scores are higher.
- VLM transport retries continue to use one unchanged PNG. Each retry-ledger row
  now records the same `asset_sha256`, while transport exhaustion still returns
  blocked and cannot become scientific approval.
- Existing call telemetry now distinguishes logical candidates, image POSTs,
  edit POSTs, accepted provider task ids, VLM requests, asset reuse, exact-review
  cache hits, and local fallback renders. The prior-limitations local backend is
  included in local-render counting.
- Explicit emergency local fallback remains testable by setting the existing
  switch to true. The no-image-backend legacy path is not silently removed.

`artifact_visual_qa.json` remains the canonical visual approval record. None of
these routing changes allow status summaries, review adapters, retry exhaustion,
or human-readable strings to clear a scientific, caption, directed-flow,
integrity, or unreadable-primary-content blocker.

### 21.4 Mock regression status without paid APIs

No real image-generation or VLM request was made during implementation testing.
The regression suite uses mocked relays, generated fixture PNGs, preserved status
shapes, and local replay only.

The added or updated mock coverage exercises:

- request failure and accepted-task poll failure with API-first local fallback
  disabled;
- no duplicate image POST after an accepted provider task id;
- source API-raster preservation after image-edit failure;
- rejection of Figure 1 and Figure 2 local candidates by the reusable-asset
  loader while API-first mode is active;
- API-raster preference during candidate selection;
- transient VLM retries against one unchanged asset SHA;
- rerun behavior with zero image POSTs and review-only retry for a successful API
  raster;
- explicit emergency local fallback when the existing switch is enabled;
- telemetry separation for logical candidates, actual POSTs, accepted task ids,
  VLM requests, reuse/cache hits, and local renders.

Final verification completed without paid API calls:

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py
  tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- Twenty-three explicit node ids expanded to 26 pytest cases and passed with
  `26 passed, 224 warnings in 100.10s`. These nodes cover API-first generation
  failure, accepted-task poll failure, edit failure, same-SHA VLM retry,
  cross-run review-only reuse, explicit emergency local fallback, canonical QA
  ownership, non-waivable scientific flow blockers, and bounded exhaustion.
- `python -m pytest -q tests/test_scientific_plotting.py` passed with
  `106 passed, 85 warnings in 5.28s`.

The warnings are existing Pillow `Image.getdata()` deprecations. The complete
`tests/test_paper_stage_v2_runner.py` file was intentionally not run, so this
section does not claim that the entire runner suite is green.

### 21.5 Expected next-run behavior

- Figure 1 should load the current verified API PNG before generation, report
  zero image POSTs, invalidate the transient review as a reusable decision, and
  retry only VLM review on SHA256
  `4083b66abc6003f766ec897d3284118a10f02b964052a9e6a3c2e34120414014`.
- Figure 2 must reject the current `local_structured_svg_fallback` status as a
  reusable API-first candidate. Its hash-proven stale local asset is removed, and
  the next attempt returns to the configured image backend.
- If the new Figure 2 image request succeeds but VLM transport fails, the direct
  API raster remains canonical and the stage fails closed. The following rerun
  can then reuse that raster with zero image POSTs and retry review only.
- If a surgical image edit fails, the source API raster remains selected or is
  restored as the best candidate; no production local SVG is generated.
- If VLM returns a real scientific, caption, directed-flow, corruption, or
  primary-readability failure, the existing non-waivable gate and bounded repair
  policy still apply. Transport recovery does not weaken scientific review.

### 21.6 Residual cross-process task-resume risk

The current seam prevents duplicate POSTs inside one logical attempt after a
provider task id has been accepted. It does not yet resume an accepted but
unresolved provider task across a later Python process. If polling exhausts before
the raster is downloaded and no prior verified API candidate exists, the current
run blocks without local fallback, but a later independent run may submit a new
image POST.

That is a remaining cost risk, not a scientific-gate defect. Adding durable
cross-process provider-task resumption would expand the persistence and provider
contract and is intentionally not introduced in this local routing repair. The
accepted task id and poll ledger are retained so a future change can be grounded
in measured recurrence rather than adding a new task manager speculatively.

## 22. Distributed Topology Routing and Surgical-Edit Contract Locality

The next preserved run, completed on 2026-07-13, confirmed that the Section 21
API-first transport fixes worked: Figure 2 produced no local SVG, completed one
direct generation and one direct edit, and received normal VLM responses for
both candidates. The remaining blocker was real scientific directed-flow
failure rather than transport unavailability.

### 22.1 Real run evidence

Figure 2 attempt 1 was a `direct_image_generation` raster with SHA256
`31c475e78b5792aab05dcfa07349440dbc9deae3b0a97f90aa5ac7bc4d22beef`.
The VLM reported six structured issues spanning the input-to-retrieval,
retrieval-to-adapter, adapter-to-model, model-to-output, output-to-evaluation,
and captioned primary-route regions. Although the issue families were all
flow-derived, the defect was distributed across the diagram rather than local
to one connector.

The old operation selector discarded `decision.issues` and `affected_region`
when building review feedback. It therefore saw only allowed family names and
quality scores and incorrectly selected
`fresh_generation_to_surgical_image_edit`.

Attempt 2 was a successful `direct_image_edit_retry` raster with SHA256
`cf957c3728469b0f5fe7eb88946b39e983bd7ae765788eeaf4a63cf39e61d1d6`.
It improved some scores but still disconnected the downstream model from the
predicted output, omitted a retrieval-result connector, clipped an unlabeled
endpoint, and overprinted a primary title. The canonical gate correctly kept
`qa_gate_blocking_ids = ["main_method_overview"]` and stopped on
`repeated_non_waivable_blocker_family`.

Figure 2 used two logical candidates, one generation POST, one edit POST, two
accepted provider tasks, two VLM requests, zero cache hits, and zero local
renders. Image time was about 195.58 seconds and VLM time about 59.92 seconds.

### 22.2 Prompt-contract contradiction

The supposed surgical edit prompt simultaneously required preservation of the
source macro-stage geometry and injected the generic redraw instruction that
the previous geometry, card count, row count, and spacing were replaceable and
that the full layout could be recomposed. The real edit changed a five-stage
layout into four stages; only about 8.19% of pixels remained identical, while
about 20.80% had a per-channel delta greater than 50. The operation was
therefore not behaving as a bounded local edit.

### 22.3 Landed changes in the existing plotting seam

No manager, retry framework, cache layer, or new production module was added.

- `_method_figure_review_feedback` now retains normalized structured issues,
  including family, severity, evidence, affected region, and revision action.
- `_method_figure_feedback_prefers_surgical_image_edit` now permits surgical
  routing only for a bounded structured flow scope. Distributed multi-region
  topology defects use the existing fresh-generation path even when their
  family names are otherwise surgical-compatible.
- `_method_figure_composition_framework` now receives explicit
  `allow_layout_recomposition` intent instead of inferring it from the mere
  presence of reviewer feedback.
- A true surgical edit no longer receives the full-layout `revision_mode` and
  carries structured affected-region evidence in its prompt. Non-surgical
  regeneration retains the existing layout-recomposition capability.

The repeated-family stop, retry budgets, exhaustion approval, local-fallback
policy, candidate selection, VLM transport retry, and canonical
`artifact_visual_qa.json` ownership remain unchanged.

### 22.4 Mock regression results

The initial RED command covered distributed routing, the surgical prompt
contract, and the full generation-to-generation-to-edit sequence. Before the
production change it failed all three nodes. After the change:

- the same three nodes passed with `3 passed, 40 warnings in 18.59s`;
- sixteen focused routing, prompt, fail-close, exhaustion, candidate, and edit
  nodes passed with `16 passed, 176 warnings in 82.71s`;
- `python -m pytest -q tests/test_scientific_plotting.py` passed with
  `107 passed, 85 warnings in 5.62s`;
- `py_compile` passed for `plotting.py` and both changed test files.

All tests used mock relays and local fixtures. No paid image or VLM request was
made during implementation.

### 22.5 Expected next run

The current blocked API raster and review cache may be reused as the initial
candidate. Its six-region feedback now routes to fresh API generation rather
than a preserve-layout edit. If that new candidate reduces the remaining
problem to a genuinely localized flow defect, the final bounded repair may use
one surgical edit whose prompt cannot authorize full layout recomposition.

Any remaining scientific, caption, directed-flow, corruption, or primary
readability error still blocks the canonical visual gate. The change improves
operation choice and prompt consistency; it does not guarantee approval or
weaken fail-close behavior.

## 23. Same-Asset Review Evidence and Exhaustion-Before-Selection

The next preserved 2026-07-13 run failed closed with both
`prior_method_limitations` and `main_method_overview` in
`qa_gate_blocking_ids`. Direct inspection of the two final PNGs, their attempt
snapshots, both status files, `figure_review.json`, `artifact_visual_qa.json`,
`image_generation_trace.jsonl`, and `plot_bundle.json` showed that the two
blockers again had different meanings.

### 23.1 Real call ledger and visual evidence

The complete run used five logical candidates, seven image POSTs, five accepted
provider task ids, nine VLM requests, and zero local renders. The measured
external time was 1,214,607.619 ms, about 20.24 minutes. This is transport
telemetry, not a provider invoice; the artifacts do not establish an exact
currency cost.

- Figure 1 used two logical candidates, two image POSTs, two accepted tasks, and
  five VLM requests. Attempt 1 produced a direct API PNG with SHA256
  `a68bb5e38fd46d6981c9ef55740037292acd308e1fef3200686c7a0edf00e62b`.
  Its first VLM request timed out and its second returned a complete decision:
  scientific content, caption/claim alignment, directed flow, and the main
  visual argument all passed. The sole failed non-waivable check was
  `primary_content_readable`; readability was `marginal`, overall score was 3,
  scientific grounding was 5, and visual argument was 5.
- Figure 1 attempt 2 submitted a repair task, but the accepted task ended in an
  image poll/read failure and produced no new raster. The API-first preservation
  path retained the exact attempt-1 SHA. The same asset, contract, context, and
  model had the same review cache key
  `e325eedd0752f04d7338289997ded37d6afce345fff2c863089320abb9dc8fc9`,
  but the generation-only status overwrite hid the completed review. Three more
  VLM requests were made against the unchanged SHA and all ended in
  `ConnectTimeout`.
- Figure 2 used three logical attempts, five image POSTs, three accepted tasks,
  and four VLM requests. Attempt 1 received a valid VLM response with real
  scientific-content, directed-flow, and main-argument failures. Attempt 2's
  accepted generation task timed out without an asset. Attempt 3 produced a new
  direct API raster with SHA256
  `f42b006898704c7e00168b25c9fb8407e94ab0905ed54ce173520fd450219d49`,
  then all three VLM requests timed out on that same SHA.

Visual inspection agrees with the structured boundary. Figure 1 is a polished,
scientifically coherent motivation diagram whose numerous labels become
marginal at single-column placement scale. Figure 2 is visually polished, but
the latest raster still appears to route the structure module toward the ground
truth, leaves the predicted-structure node without a clear model input, and
omits a continuous retrieval-result connector. It cannot be approved without a
successful scientific review and, likely, a localized connector repair.

### 23.2 Root cause

The bounded exhaustion policy itself was already correct. Replaying the real
Figure 1 attempt-1 review through `_resolve_visual_gate_retry_exhaustion` with
`attempt_count = max_total_attempts = 2` returned
`approved_main_vlm_after_exhaustion`, reason
`marginal_readability_only`, and waived only
`primary_content_readable`.

The defect was the order of operations in both candidate loops:

1. candidates were ranked before exhaustion resolution;
2. a transport-only review has no structured decision, so its empty hard-family
   set was interpreted by the raw rank as zero hard blockers;
3. that row outranked the completed Figure 1 review despite having default
   quality scores of one;
4. exhaustion resolution was then applied only to the already selected
   transport row, which had no decision and correctly remained blocked.

This hid an eligible evidence-backed candidate without changing the canonical
gate itself. Separately, exact review cache lookup read only the just-overwritten
status file and ignored the completed asset-bound review already present in the
current review row.

### 23.3 Minimal implementation in the existing seam

No manager, cache service, policy framework, production module, dependency, or
domain-specific rule was added.

- `_run_method_figure_vlm_review` now considers the current review row and the
  persisted status as exact-cache sources. Both paths still require the existing
  full review-cache key to match and reject transient reviews. A repair backend
  failure that preserves identical pixels can therefore reuse the completed
  review with zero additional VLM requests; a changed asset, caption/context,
  contract, or model still invalidates the cache.
- `_select_best_managed_image_candidate` centralizes the already duplicated
  final selection step. It first applies the existing bounded exhaustion
  resolver independently to every candidate, recomputes the existing quality
  rank from the effective review, and then selects the maximum.
- Both the main-method and non-method managed-image retry loops use that shared
  selection seam. The selected attempt ledger receives the effective rank and
  approval status.
- `_resolve_visual_gate_retry_exhaustion`, the non-waivable check set, issue
  families, retry budgets, VLM timeouts, image relay, local-fallback policy, and
  canonical `artifact_visual_qa.json` ownership are unchanged.

The distinction for different assets remains fail-closed. The new Figure 2 SHA
has no valid review decision, so it is retained as a review-recovery candidate
but is not scientifically approved. A previous hard scientific decision is not
converted into approval by transport exhaustion.

### 23.4 Mock regression and real-artifact replay

All implementation tests used mocked clients, generated fixture PNGs, or
read-only replay of the preserved run. No real image-generation or VLM API was
called.

- The two new RED nodes initially failed: the same-asset review issued a second
  VLM request, and the shared candidate selector did not exist. After the
  production change both passed.
- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py
  tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- `python -m pytest -q tests/test_scientific_plotting.py` passed with
  `109 passed, 85 warnings in 5.68s`.
- Seven explicit runner nodes covering canonical QA, VLM timeout preservation,
  cross-run review-only reuse, scientific-budget fail-close, edit-failure source
  preservation, accepted-task poll failure, and API-first request failure passed
  with `7 passed, 160 warnings in 63.05s`.
- Read-only replay of the latest Figure 1 candidates now selects attempt 1 with
  `approved_main_vlm_after_exhaustion`, reason
  `marginal_readability_only`, and only the readability waiver. Equivalent
  replay of Figure 2 still selects attempt 3 as `blocked`, with no exhaustion
  resolution.

The warnings are existing Pillow `Image.getdata()` deprecations. The complete
runner test file was not run, so this section does not claim that all runner
tests are green.

### 23.5 Expected next run

- Both current PNGs remain direct API rasters; no production local SVG should be
  created while the configured image backend is active and local fallback is
  false.
- The current transient statuses allow each hash-proven raster to be loaded
  before generation. The first operation is review-only with zero image POSTs.
  If that review approves the asset, the figure stops without regeneration.
- If Figure 1 again receives the same complete marginal-only decision and its
  bounded compact repair fails while preserving the same SHA, the completed
  review is reused without three duplicate VLM requests, and the existing
  exhaustion policy can approve it without weakening scientific checks.
- Figure 2 remains blocked until the current API raster receives a valid review.
  A localized flow-only result may use the existing bounded surgical edit; a
  distributed or scientific-content error remains on the fresh-generation or
  fail-closed path.
- A transport timeout never becomes scientific approval. It preserves the API
  raster for a later review-only run.

## 24. Method-Figure VLM Transport Failover Without Asset or Gate Downgrade

### 24.1 Latest run evidence and first-principles diagnosis

The preserved 2026-07-13 run passed `prior_method_limitations` and left only
`main_method_overview` in the canonical `artifact_visual_qa.json` blocking
list. The main figure was not a local fallback and was not rejected by a
scientific reviewer:

- `codex_method_figure_status.json` reports `success = true`,
  `reason = method_figure_image_generated`, and
  `asset_generation_backend = direct_image_generation`.
- The selected PNG is 1536x1024, SHA256
  `ec224174c88fe91936590d48c3616fcbaf682da0a60cf8d9f62d6d7c6da20ca6`, with
  one image POST and no SVG/local render.
- The required VLM review sent three requests for that same SHA. Every
  request received HTTP 524 `Response Timeout by Origin Server` from the
  configured OpenAI-compatible endpoint. The provider returned no structured
  visual or scientific decision.
- Figure 1 received one complete VLM decision and passed all non-waivable
  checks, which explains why the terminal showed four VLM client initializations
  while only the main figure remained blocked.

The completion contract is therefore `usable raster + completed VLM decision +
canonical policy approval`. The raster existed, but the decision count was
zero. Fail-close was correct; increasing image retries, approving on timeout,
or replacing the raster with local SVG would have violated the contract.

The existing configuration already contains an image-capable VLM fallback
(`glm-4.6v`) and keeps the method review retry budget at three. The dedicated
method-figure review seam nevertheless recreated only the primary reviewer on
all three transport attempts. That left a configured recovery path unused.
The exact review cache also compared only the primary client-model key, so a
successful review produced by the configured fallback could not be reused on a
later review-only run.

There was also a cross-version asset-reuse gap. Section 23 recorded a transient
main-figure raster with SHA `f42b...`, while this run submitted one new image
POST and selected SHA `ec224...`. Replaying the latest status now returns
`managed_image_asset_reused_before_generation`, but the prior overwritten
status is no longer available for direct replay. Code inspection and a legacy
status fixture showed the missing compatibility case: a transient status could
retain the exact PNG SHA in `vlm_review.review_cache` while lacking
`candidate_selection.snapshot`, and the loader ignored that SHA proof. The
result was an avoidable new image request rather than a review-only retry.

### 24.2 File-level change list and locality boundary

No new manager, policy framework, cache service, parallel image pipeline, or
domain-specific logic was introduced.

- `core/paper_stage_v2/plotting.py`
  - Deep seam: `_run_method_figure_vlm_review` and its existing transport retry
    and exact-cache branches.
  - `_load_reusable_managed_image_candidate` accepts a legacy transient status
    whose selected snapshot is missing when its review cache contains a
    matching PNG SHA (and, when present, matching compatibility SHA). This is
    asset-only reuse; the transient review is always retried.
  - Add a local candidate resolver that starts with the configured primary and
    retains only configured image-capable VLM fallbacks.
  - Keep the existing three transport slots: primary, primary, then the first
    configured fallback on the final slot. A fallback setup error returns to the
    primary within that same slot; no additional request budget is created.
    The pre-existing same-client schema-repair request for malformed JSON is
    unchanged and remains separately visible in the existing ledger.
  - Record `requested_model`, resolved `client_model`, fallback setup problems,
    and the candidate list in the existing retry ledger. Every response still
    passes the existing JSON normalizer, non-waivable checks, candidate ranking,
    exhaustion resolver, and canonical `artifact_visual_qa` writer.
  - Permit exact-cache reuse when the cached client model is the current
    primary or configured fallback, but recompute and compare the full cache key
    for that client model. A completed exact review does not require a fresh
    client setup; transient/blocked transport reviews remain excluded.
  - Explicitly leave image generation/edit routing, local fallback policy,
    repair budgets, exhaustion approval, and canonical gate ownership unchanged.

- `tests/test_scientific_plotting.py`
  - Add a mocked transport regression for primary/primary/fallback on one SHA,
    followed by fallback exact-cache reuse with zero new VLM requests.
  - Verify that a fallback response carrying a real
    `directed_flow_contradiction` remains blocked by the normal scientific gate.

- `tests/test_paper_stage_v2_runner.py`
  - Extend the existing method-figure ConnectTimeout runner node to a second
    rendering invocation. The first invocation exhausts review transport while
    preserving the direct API PNG; the second recovers review for the same SHA
    and must perform zero image POSTs, one VLM request, and no local SVG render.

- `paper_v2_change/VISUAL_GATE_API_COST_PASS_RATE_FILE_LEVEL_PLAN_20260712.md`
  - This section records the evidence, scope, tests, and residual risks. No
    separate change-plan or architecture report is created.

Adjacent settings/configuration, image-generation budgets, local fallback
switches, surgical-edit routing, canonical gate ownership, and scientific issue
families are intentionally not modified because the latest artifacts do not
show a defect in those boundaries.

### 24.3 Mock verification

All verification used local fixtures and mocked image/VLM clients. No paid image
or VLM API was called.

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- Eight explicit regression nodes covering fallback transport/cache, scientific
  hard-block preservation, source-raster preservation after edit failure,
  local-fallback exclusion, candidate ordering, method-figure timeout recovery,
  cross-run review-only reuse, and async poll failure passed (`8 passed`,
  `104 warnings`).
- `python -m pytest -q tests/test_scientific_plotting.py` passed (`110 passed`,
  `85 warnings`). Warnings are existing Pillow `Image.getdata()` deprecations.
- A focused legacy-status, configured-fallback, and two-run main-figure command
  passed (`3 passed`, `40 warnings`).
- Three explicit runner nodes for timeout preservation, cross-run review-only
  reuse, and accepted-task poll failure passed (`3 passed`, `104 warnings`).

The complete `test_paper_stage_v2_runner.py` file was not run; no full-runner
green claim is made.

### 24.4 Expected next run and residual risk

The next `python main.py` run should load the SHA-proven direct API raster before
generation, reject the transient cached review, and use the existing three
review transport slots as primary, primary, and configured vision fallback. A
successful fallback decision can approve the unchanged high-quality raster
without another image POST. A fallback scientific, caption, directed-flow,
corruption, or severe-readability finding still follows the existing repair or
fail-closed path; transport failover does not waive it. If all reviewers remain
unavailable, the run remains blocked but preserves the raster for a later
review-only retry.

This improves recovery probability and avoids repeated image cost; it cannot
guarantee that the current main figure's potentially ambiguous directed-flow
arrows will pass once a reviewer is reachable. That visual/scientific judgment
must continue to come from the canonical structured VLM review.

## 25. Missing Managed Rasters After Package Recreation and Async Task Contract Failure

### 25.1 Latest artifact evidence and first-principles diagnosis

The latest preserved run at
`results/paper_multimodal_v2/protein_structure_20260508_015337` has no
`figures/prior_method_limitations.png`, no
`figures/main_method_overview.png`, and no managed Figure 2 SVG. The two status
files both report `success=false`, `png_path=""`, direct image generation, and
`method_figure_image_async_task_failed:failed:id_is_required`. The canonical
`artifact_visual_qa.json` therefore blocks both figure ids because there is no
reviewable asset; it does not block a generated raster on an aesthetic or
scientific decision.

The image trace contains one Figure 1 POST and three Figure 2 POSTs. Every POST
returned an accepted provider task, the first poll was `in_progress`, and the
next poll was `failed` with the provider error `id is required`. There were zero
VLM requests, zero edits, zero raster candidates, and zero local renders. The
configured values loaded at runtime were:

- `MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL=gpt-image-2`
- `MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_RETRY_ATTEMPTS=1`
- `MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK=false`
- method-figure review repair attempts `=2`
- managed-image review repair attempts `=1`
- exhaustion approval flag `=true`
- VLM connect/read timeout `=60/180` seconds
- image relay timeout `=1800` seconds

The inner size-candidate seam already stops after an accepted task fails and
already preserves a verified prior API raster. The excess Figure 2 POSTs came
from the outer method review-repair loop, which treated a generation failure
before VLM review as a repairable visual candidate. Filesystem timestamps also
show that the package directory, `figures`, and `render` were recreated at the
start of this run, after the prior run's raster/status files. The current
repository runner and plotting module do not remove the whole package; an
external run initialization or manual cleanup therefore removed the old raster
before plotting began. The code cannot recover bytes that no longer exist, but
it must preserve and reuse them whenever the current package still contains
cryptographic asset evidence.

### 25.2 Minimal file-level implementation

No manager, policy framework, cache service, parallel image pipeline, new
dependency, or domain-specific rule was added.

- `core/paper_stage_v2/plotting.py`
  - Deep seam `_invoke_method_figure_image_relay` keeps the existing async
    operation as the default. Only the exact provider contract failure
    `right.codes + accepted task + failed:id_is_required` permits one bounded
    transition to the same endpoint with the optional `async` field omitted.
    The transition uses the same prompt and requested size and remains API
    raster generation; it never selects local SVG/PNG.
  - The relay now writes an accepted-task response sidecar separately from the
    final poll response and records operation mode, source task id, provider
    error, accepted task ids, and actual image POST count. A failed transition
    remains schema-invalid and fail-closed.
  - The existing attempt status now records `asset_entry_state` (PNG
    existence, prior status success, backend, expected/current SHA, and API
    candidate eligibility) so an external package cleanup is distinguishable
    from an in-stage relay failure.
  - `_run_codex_method_figure_review_retry_loop` stops after a direct-image
    generation transport/provider terminal failure before VLM review. Such a
    failure no longer consumes the method visual repair budget or submits the
    same complete generation operation two more times.
  - `_load_reusable_managed_image_candidate` accepts a status whose overall
    `success` flag is false only when the status still proves a direct API
    raster (valid file plus existing asset/SHA evidence). A transient review is
    retried against that unchanged raster with zero image POSTs; the review
    decision and canonical gate are still recomputed and remain fail-closed.
  - Existing local-fallback, candidate-selection, edit routing, non-waivable
    scientific checks, exhaustion resolver, and canonical
    `artifact_visual_qa.json` ownership are unchanged.

- `tests/test_paper_stage_v2_runner.py`
  - Added a mocked async-task `failed:id_is_required` to synchronous API
    transition test. It asserts one accepted task, two actual POSTs, separate
    accepted/final response records, and a valid API PNG.
  - Extended the existing selected-asset preservation test to cover a failed
    sync transition; the prior raster bytes remain unchanged and no SVG is
    created.

- `tests/test_scientific_plotting.py`
  - Added an outer-loop regression proving a terminal generation failure makes
    one logical candidate and no repeated review-generation POST.
  - Extended the transient review reuse fixture to cover a `success=false`
    status with a SHA-proven direct API raster.
  - Added a full method review-loop regression proving that a failed status with
    a valid direct API raster performs one review-only call and zero generation
    calls while preserving the raster SHA.

- `paper_v2_change/VISUAL_GATE_API_COST_PASS_RATE_FILE_LEVEL_PLAN_20260712.md`
  - This section records the current artifact evidence, scope, tests, and
    residual risk. No duplicate change plan was created.

Adjacent `core/settings.py` and `config.yaml` are intentionally unchanged:
their loaded values already express API-first mode, disabled local fallback,
bounded repair budgets, and fail-close exhaustion behavior. The poll URL is
also unchanged because existing tests and historical traces establish the
current `/v1/tasks/{task_id}` route; the provider documentation endpoint was
not available to this run, so no speculative `id` field or URL rewrite was
introduced.

### 25.3 Mock verification

No real image-generation or VLM API was called. Verification used local PNG
fixtures, mocked `urllib` responses, and the preserved run artifacts.

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- `python -m pytest -q tests/test_scientific_plotting.py` passed (`112 passed`,
  `85 warnings`; warnings are existing Pillow `Image.getdata()` deprecations).
- Eighteen explicit `test_paper_stage_v2_runner.py` image relay, async poll,
  API-first preservation, no-local-fallback, and review-only reuse nodes passed
  (`18 passed`, `64 warnings`).
- Thirteen explicit scientific visual-gate, VLM transport, exhaustion,
  directed-flow/surgical-edit, source-raster preservation, and outer-loop
  nodes passed (`13 passed`).

The complete `test_paper_stage_v2_runner.py` file was not run and is not
claimed green.

### 25.4 Expected next run and residual risk

If the next run starts with a valid SHA-proven direct API raster, the loader
should perform review-only recovery with zero image POSTs, regardless of an old
transient/blocked status's top-level `success` flag. A VLM transport timeout
will preserve that raster and remain blocked until a structured review is
available.

If no raster exists, each managed figure will use the existing async API
operation. For the observed `failed:id_is_required` task contract, it will try
at most one same-size synchronous API operation. If that operation succeeds,
the API PNG proceeds to the normal VLM review; if it fails, the run remains
blocked, writes the accepted-task/final-error ledger, and does not create a
local SVG. Figure 2 will no longer spend all three review-repair attempts on
the same pre-VLM provider failure.

The synchronous transition is intentionally narrow and provider-error
specific. It improves recovery when the async task worker is the failing
operation, but it cannot guarantee provider availability or scientific review
approval. A future provider contract change should be handled by a new
artifact-backed test before broadening this transition.

## 26. Artifact Review Adapter Startup Retry and Canonical QA Preservation

### 26.1 Current run evidence

The preserved run at
`results/paper_multimodal_v2/protein_structure_20260508_015337` did not
contain an `artifact_review_adapter_output.json` or parsed output. Its status
record shows `gpt-5.6-terra` as the resolved Codex model, but the Docker runner
ended with `execution_status=startup_timeout`,
`container_started=false`, and
`backend_failure_reason=docker_startup_timeout:container_id_not_confirmed:90.0_seconds`.
The stdout, stderr, and events files were empty, so no adapter model request or
business response occurred. `review_revision_advice_required` was not a schema
field; it was a fixed suffix in the empty-output exception and therefore
misdescribed the transport failure.

The in-memory fixed-Python `artifact_visual_qa_payload` already contained the
canonical blockers `prior_method_limitations` and `main_method_overview`, but
it was only written after the advisory adapter returned. The startup failure
therefore also left no canonical `artifact_visual_qa.json` on disk.

### 26.2 Minimal implementation

- `core/paper_stage_v2/plotting.py`
  - `_invoke_artifact_review_adapter` now follows the existing artifact-planner
    pattern: at most two attempts, with the second attempt using separate
    parsed/stdout/stderr/events sidecars. A retry is allowed only when there is
    no business output and the runner reports a bounded transient Docker/Codex
    backend reason (including the observed startup timeout). A non-empty
    schema-invalid response is never retried as transport.
  - The invocation result now records the attempt ledger, selected attempt,
    retry exhaustion, and the final backend/validation reason.
  - `_materialize_artifact_review_adapter_output` persists the fixed-Python
    visual QA payload before invoking the advisory adapter. If all explicitly
    retryable transport attempts fail with zero business output, it writes an
    auditable `deterministic_transport_fallback` advice record derived from the
    already canonical artifact/review rows. The record stays `blocked`, reuses
    existing problems/actions, and cannot alter canonical
    `qa_gate_blocking_ids` or approved flags. Schema-invalid model output and
    unknown artifact/evidence ids still fail closed with the actual reason.

- `resources/codex_schemas/paper_stage_v2_artifact_review_adapter_output_schema.json`
  - The execution mode now distinguishes real `codex_skill_adapter_output`
    from `deterministic_transport_fallback`; fixed validation binds each mode
    to its compatibility status so a transport fallback cannot masquerade as
    model review.

- `tests/test_paper_stage_v2_runner.py`
  - Added startup-timeout recovery and persistent-timeout fallback/provenance
    tests.
  - The existing schema-invalid/usage-only test now asserts no transport retry
    and precise fail-close reporting. The persistent-timeout test also verifies
    that canonical QA blockers are preserved on disk.

No new manager, module, dependency, fallback drawing, image/VLM generation
route, or scientific-gate rule was added. `config.yaml` remains unchanged:
`gpt-5.6-terra` is the primary VLM/Codex model and `glm-4.6v` is an explicitly
configured VLM transport fallback used only after the primary's transient
review requests fail. The adapter itself remains Terra-only; its observed
failure was local Docker startup before model invocation.

### 26.3 Mock verification

All adapter calls were mocked; no real image, VLM, or Codex API was called.

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py core/paper_stage_v2/artifact_planning.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- Ten explicit adapter contract, startup recovery/fallback, canonical gate,
  Docker failure classification, downstream bundle, and VLM model-routing
  nodes passed (`10 passed`).
- `python -m pytest -q tests/test_scientific_plotting.py` passed (`112 passed`,
  `85 warnings`; warnings are existing Pillow `Image.getdata()` deprecations).

The complete `test_paper_stage_v2_runner.py` file was not run and is not
claimed green.

## 27. Artifact Planner Adapter Docker Startup Taxonomy Alignment

### 27.1 Current run evidence

The next preserved run at
`results/paper_multimodal_v2/protein_structure_20260508_015337` failed in the
artifact planner adapter before plotting. Its status was generated at
`2026-07-13T15:15:50Z` and recorded:

- `execution_status=startup_timeout`;
- `container_started=false`;
- `backend_failure_reason=docker_startup_timeout:container_id_not_confirmed:90.0_seconds`;
- `adapter_retry_attempt_count=1`, `adapter_retry_max_attempts=2`;
- `transient_backend_failure=false`, `retry_reason=""`,
  `adapter_retry_exhausted=false`.

The planner already had the retry loop and the existing
`generated_backend_exhausted_compatibility_fallback`; the first attempt exited
early because its classifier only consulted the generic Codex prefix set, which
did not include the Docker startup reason. The Docker image preflight itself
was available, and no planner business output was produced.

### 27.2 Minimal implementation

- `core/paper_stage_v2/codex_draft.py`
  - Added an artifact-adapter-specific reason taxonomy and retry predicate for
    the existing Codex transient reasons plus
    `docker_startup_timeout:` and `docker_backend_unavailable:`.
  - The writer's generic retry prefix set is unchanged, so a writer startup
    timeout does not silently acquire an extra 90-second retry.

- `core/paper_stage_v2/artifact_planning.py`
  - `_artifact_planner_adapter_attempt_record` now uses the shared
    artifact-adapter classifier. The existing two-attempt ledger, sidecars,
    partial-stream handling, and compatibility fallback are unchanged.

- `core/paper_stage_v2/plotting.py`
  - The review adapter's local transport guard now consumes the same shared
    taxonomy while retaining its stricter non-empty-business-output guard.
    Planner and review adapter reason classification can no longer diverge on
    the same Docker failure family.

- `tests/test_paper_stage_v2_runner.py`
  - Added startup-timeout recovery and startup-timeout exhaustion tests for the
    planner adapter.
  - Added a taxonomy test proving the writer classifier remains unchanged.

No manager, retry controller, Docker runner change, configuration change,
image/VLM change, scientific-gate change, or new dependency was added.

### 27.3 Mock verification

No real API was called.

- `python -m py_compile core/settings.py core/paper_stage_v2/codex_draft.py core/paper_stage_v2/artifact_planning.py core/paper_stage_v2/plotting.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- Thirteen explicitly named planner/review adapter boundary nodes passed
  (`13 passed in 8.22s`). This set includes startup-timeout recovery,
  startup-timeout exhaustion through the existing compatibility fallback,
  stream/timeout-wrapper/5xx recovery, missing-output fail-close behavior,
  review-adapter startup handling, and writer-taxonomy isolation.
- `python -m pytest -q tests/test_scientific_plotting.py` passed
  (`112 passed, 85 warnings in 6.07s`; warnings are existing Pillow
  `Image.getdata()` deprecations).
- Replaying the preserved attempt-1 `runner_result` through the classifiers
  returned the exact `docker_startup_timeout:` reason for the artifact-adapter
  classifier and an empty reason for the generic writer classifier. The
  historical status remains unchanged at one of two attempts and accurately
  records the pre-fix decision.

The complete `test_paper_stage_v2_runner.py` file was not run and is not
claimed green.

## 28. Empty VLM Response Must Stay Review-Unavailable, Not Cacheable

### 28.1 Current run evidence

The preserved run at
`results/paper_multimodal_v2/protein_structure_20260508_015337` generated both
managed rasters successfully with `asset_generation_backend=direct_image_generation`.
The visual inspection showed readable, non-corrupt PNGs; the canonical gate did
not approve them because required VLM review was unavailable.

For both `prior_method_limitations` and `main_method_overview`, the review
ledger used the same asset SHA for all three requests:

- Terra attempt 1: HTTP 524 response timeout;
- Terra attempt 2: HTTP 524 response timeout;
- GLM attempt 3: `ValueError: VLM response contained no assistant text after normalization.`

The first two failures were correctly transient. The final empty-response
failure was incorrectly persisted as `retryable=false`, which made
`_method_figure_vlm_review_is_transient_backend_failure()` return false. The
next-run cache path would therefore reuse the raster (zero image POSTs) and
also reuse the blocked review (zero VLM requests), permanently retaining a
transport/normalization failure as if it were a stable scientific judgment.

### 28.2 Minimal implementation

- `core/paper_stage_v2/plotting.py`
  - Classifies the precise no-assistant-text response family as a transient
    reviewer-unavailable failure, without changing the review loop budget.
  - Recognizes legacy persisted no-text records even when their old
    `retryable` field is false, so the current API rasters can be reused while
    the VLM review is retried.
  - Keeps the result blocked and fail-closed; no approval, redraw, local SVG,
    or canonical QA mutation is introduced.

- `tests/test_scientific_plotting.py`
  - Added a Terra-524/Terra-524/GLM-empty-response mock replay. It asserts one
    SHA, three review requests, `retryable=true`, and
    `vlm_retry_exhausted=true` while the review remains blocked.
  - Replays the same response in the legacy `retryable=false` shape and asserts
    the exact review cache is bypassed and a new VLM request is made.

No changes were made to `config.yaml`, model fallback order, VLM/image budgets,
`vlm.py`'s rejection of empty responses, provider adapters, image generation,
local fallback policy, exhaustion approval, or canonical `artifact_visual_qa`
ownership. No manager, cache service, policy framework, or new dependency was
added.

### 28.3 Verification

All calls in the regression tests were mocked; no real image, VLM, or Codex API
was called.

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- Six focused plotting nodes passed (`6 passed in 4.11s`), including the
  Terra-524/Terra-524/GLM-empty-response replay and exact-cache recovery.
- Four adjacent runner nodes passed (`4 passed in 55.85s`), including
  connect-timeout raster preservation, transient review rerun, HTTP 502 retry,
  and text-only reviewer fail-close.
- `python -m pytest -q tests/test_scientific_plotting.py` passed
  (`113 passed, 85 warnings in 6.56s`). Warnings are existing Pillow
  `Image.getdata()` deprecations.
- A read-only replay of both preserved production statuses returned
  `cache_hit=false`, `vlm_request_count=1`, and `approved_main_vlm` with a mock
  reviewer for both figures; no image generation call was made. This confirms
  the old `retryable=false` records are now review-retryable.

## 29. External Figure Caption Contract and Independent Visual Loose Mode

### 29.1 Current run evidence

The preserved run at
`results/paper_multimodal_v2/protein_structure_20260508_015337` was inspected
from the actual PNGs, not only from JSON:

- `main_method_overview.png` is a successful
  `direct_image_generation` raster, but it renders a complete bottom caption
  beginning with `Figure 1: Overview of the proposed method.` The top numbered
  stage headings are useful internal operation labels; the bottom paragraph is
  external figure metadata and must not be inside the bitmap.
- `prior_method_limitations.png` also contains a title-like top banner
  (`Existing template- and fragment-based methods`) despite the older negative
  prompt. The image provider can therefore ignore an implicit negative
  instruction; the contract must be explicit in both generation and review
  seams.
- Figure 1 reached a deferred transient VLM state after three requests on one
  API raster. Figure 2 ended with a schema-repair empty-response exception
  recorded as `retryable=false` after the same two 524 attempts and a GLM empty
  response. The latter bypassed the existing transient/deferred merge path.
- The existing `experiment.paper_gate_mode: loose` is an experiment-to-paper
  entry gate. It is intentionally not a visual QA setting and was not reused.

### 29.2 First-principles policy

An image-generation prompt is not evidence that the provider obeyed the prompt;
an unavailable VLM review is not evidence that the image is scientifically
correct. The visual gate therefore has two independent controls:

1. `multimodal_visual_gate_approve_after_retry_exhaustion` remains the existing
   bounded exhaustion switch for structured repairable/advisory or strict
   marginal-readability cases.
2. `paper.multimodal_visual_gate_mode` is a separate `strict|loose` visual
   operating mode. In `loose`, a verified direct API raster may proceed only
   after the VLM transport budget is exhausted and the existing deferred
   transient-review seam proves that no review result was available. The outer
   gate status records an operational warning; nested `vlm_review.approved`
   and `supports_claim` remain false.

`loose` never clears a known scientific, caption/claim, directed-flow,
fabrication, integrity, wrong-intent, corrupt-asset, unreadable-primary, or
main-argument blocker. A prior candidate with such a blocker marks the whole
candidate set unsafe for transport-only release. Missing/unknown review
contracts and non-transient failures also remain fail-closed.

### 29.3 Minimal implementation

- `core/settings.py`
  - Adds `PaperConfig.MULTIMODAL_VISUAL_GATE_MODE`, normalized to `strict` by
    default and `loose` only for explicit `paper.multimodal_visual_gate_mode`.
  - Does not alter `ExperimentConfig.PAPER_GATE_MODE` or experiment-stage
    paper-entry semantics.
- `config.yaml`
  - Enables the explicitly requested visual mode with
    `multimodal_visual_gate_mode: loose`; the existing bounded exhaustion switch
    remains enabled.
- `core/paper_stage_v2/plotting.py`
  - `_build_method_figure_image_prompt`,
    `_build_method_figure_image_edit_prompt`, and
    `_build_managed_image_figure_image_prompt` now state that LaTeX supplies the
    title/caption and prohibit formal titles, `Figure/Fig.` numbers, caption
    paragraphs, bottom strips, footer prose, and page headers. Stage/operation
    labels remain allowed. The contradictory `one short title` wording was
    changed to `one short label`.
  - `_build_method_figure_vlm_review_prompt` makes embedded title/caption a
    review-visible failure condition, and the review prompt contract version is
    bumped.
  - `_build_local_method_figure_svg` and its PIL renderer now follow the same
    external-caption contract: the visible `Method Overview` heading, generic
    subtitle, and footer sentence were removed while operation/stage labels
    remain. Explicit emergency local mode therefore cannot reintroduce metadata
    that the API prompt forbids.
  - `_run_method_figure_vlm_review` classifies schema-repair exceptions through
    the existing retry predicate, retries the same SHA when the outer budget
    remains, and records retryability, exhaustion, cache metadata, timeout
    ledger, and elapsed time. The transient detector recognizes both ordinary
    and schema-repair backend exception families.
  - `_resolve_visual_gate_retry_exhaustion` gains the bounded loose transport
    branch. It is applied through the existing candidate selector, carries API
    backend/SHA proof, preserves nested VLM non-approval, and writes an
    auditable `exhaustion_resolution` with `policy_mode`, reason, request budget,
    and asset hash. Candidate selection also carries persisted non-waivable
    blocker history so a later timeout cannot hide an earlier scientific error.
  - The existing review-cache compatibility seam now includes
    `MANAGED_IMAGE_GENERATION_PROMPT_VERSION`. Old rasters generated under the
    title/caption-ambiguous contract are rejected once and regenerated; later
    attempts under the same contract retain zero-POST review-only reuse.
    Compatibility is also required by the existing generation-failure
    preservation branches for both Figure 1 and Figure 2: a compatible API
    raster is preserved, while a legacy raster may remain on disk for data
    safety but is not reported as a successful candidate or sent through loose
    approval.
  - `_review_row_has_non_waivable_blocker` treats an unapproved legacy review as
    blocker history. A later transport timeout therefore cannot hide an older
    directed-flow, caption, or scientific problem merely because the old record
    predates structured blocker-family fields.
  - Canonical `artifact_visual_qa` remains fixed-Python-owned and now records
    the visual mode and any exhaustion provenance in the artifact row. The
    review adapter and summaries still cannot set `approved` or clear blocking
    IDs.

No new manager, module, cache service, policy framework, OCR dependency, local
fallback route, provider adapter, or domain-specific rule was added.

### 29.4 Mock verification

No real image-generation, VLM, or Codex API was called.

- `python -m py_compile core/settings.py core/paper_stage_v2/plotting.py tests/test_scientific_plotting.py tests/test_paper_stage_v2_runner.py` passed.
- `python -m pytest -q tests/test_scientific_plotting.py` passed with
  `117 passed, 93 warnings`; warnings are existing Pillow `Image.getdata()`
  deprecations.
- Explicit plotting nodes cover title/caption prompts and local SVG output,
  schema-repair empty responses, strict/loose transport exhaustion, structured
  and legacy blocker history, prompt-compatible asset reuse, and complete
  non-waivable checks. The strict/loose test also cross-sets
  `ExperimentConfig.PAPER_GATE_MODE` to prove the two gate settings are
  behaviorally independent.
- Explicit runner nodes passed in focused groups, including the full mocked
  strict-blocked -> loose-review-unavailable -> strict-recovery sequence
  (`test_run_artifact_preparation_rendering_preserves_direct_image_after_vlm_connect_timeout_exhausted`, `1 passed in 23.94s`), hard review-budget fail-close plus canonical strict/loose provenance (`2 passed in 24.11s`), failed-edit preservation plus surgical-edit retry (`2 passed in 39.24s`), and direct Figure 2 generation-failure preservation (`1 passed in 12.72s`).
- The experiment-entry loose gate retained its own behavior in two explicit
  `tests/test_experiment_stage_exit_gates.py` nodes (`2 passed in 1.74s`); it is
  not imported or consumed by the visual resolver.

The complete `tests/test_paper_stage_v2_runner.py` file was not run and is not
claimed green; unrelated formula, LaTeX, and Windows atomic-file tests remain
outside this seam.

### 29.5 Expected next run

- The current Figure 1/2 statuses have old generation-prompt compatibility and
  will not be reused as compliant candidates. With the configured image backend,
  the next run should submit fresh API generations using the explicit
  no-title/no-caption contract; it should not silently render local SVG.
- After a new API raster is produced, VLM transport retries continue on that one
  SHA. In configured `loose` mode, an exhausted deferred transport review may
  let the package continue with `approved_main_loose_after_review_exhaustion`,
  while nested VLM approval remains false and the warning is present in the
  canonical record.
- If the reviewer returns a real caption, scientific, directed-flow, integrity,
  corruption, or main-argument error, the package remains fail-closed and the
  existing bounded repair/edit policy applies.
- Once a new raster has the current prompt-policy compatibility, a later
  transient-review rerun can reuse it with zero image POSTs and only a VLM
  request; the one-time regeneration is the intentional cost of removing the
  old embedded metadata contract.
