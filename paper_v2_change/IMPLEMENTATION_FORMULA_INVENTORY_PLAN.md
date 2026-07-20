# Paper Stage V2 Implementation Formula Inventory Plan

## Scope

This plan adds one small formula-evidence feature to the existing multimodal paper stage v2 path.

Goal:

- During the existing `evidence_packaging` seam, inspect only experiment-validation execution artifacts and Python scripts that are provably tied to the current run.
- Extract a compact implementation formula inventory with deterministic provenance checks.
- Freeze that inventory as a normal evidence-packaging output.
- Pass only validated, compact formula guidance through the existing bundle, manifest, IO contract, writeup input, planner, writer, normalization, content review, and compile path.

Non-goals:

- No parallel paper-generation framework.
- No new business subflow.
- No writer-side repository scan.
- No formulas invented for style when no grounded formula exists.
- No relaxation of citation verification, content review, promote, compile, page budget, PDF review, visual QA, or other fail-close gates.
- No protein-specific default terms in generic logic or prompts unless the current run evidence explicitly contains those terms.

Default implementation strategy:

- Prefer private helpers in existing modules before creating a new module.
- Add exactly one canonical downstream artifact first: `paper_stage_v2/implementation_formula_inventory.json`.
- Do not add prompt/output/status trace paths to `paths.py` in the first implementation. If audit traces become necessary, keep them inside the inventory `validation_summary` or a non-writer-facing audit/debug block.
- Keep formulas as attached formalization guidance or `formalization_rows`, not as new paper-plan evidence ids by default.
- Treat this document as an implementation plan only. The feature is not landed until Batch A production code and focused tests pass.
- Use deterministic validation around any LLM-assisted extraction.

## Current Code Facts Behind This Plan

The external review findings are mostly correct after checking the current code:

- `build_evidence_packaging_payloads()` returns payloads and output file lists, but the actual evidence-packaging JSON files are written by `core/paper_stage_v2/runner.py` in the existing evidence-packaging write block. Therefore Batch A must include `runner.py`; updating only `evidence_packaging.py` would create a declared-but-not-written artifact risk.
- `core/paper_stage_v2/status.py::build_io_contract()` copies `input_dependencies` and `expected_outputs` from `BUSINESS_SUBFLOW_SPECS`. Therefore adding the inventory to bundle payloads is not enough; `core/paper_stage_v2/contracts.py` must explicitly declare the new expected output and downstream input dependency.
- `core/paper_stage_v2/paper_plan.py::validate_paper_plan_payload()` enforces strict agreement between `evidence_decisions`, section `required_evidence_ids`, and section `evidence_payloads`. Therefore the minimal route is not to create a new `evidence_id` for every formula. Formula guidance should be attached to existing section packet/planner structures unless there is a deliberate, tested paper-plan schema change.
- `core/paper_stage_v2/compile.py` already preserves common inline/display math and rejects unsafe math commands. Therefore `compile.py` is not a default modification file; it is only touched if a real validated formula syntax fails existing compile behavior.
- `core/paper_stage_v2/writeup_inputs.py` has its own `WRITEUP_INPUT_DEPENDENCIES`, `WRITEUP_INPUT_SOURCE_PATH_KEYS`, `direct_source_canonical_paths`, and `direct_source_sha256` lineage. Therefore Batch B must update the writeup bundle lineage, not only `BUSINESS_SUBFLOW_SPECS`.
- `core/paper_stage_v2/runner.py::_manifest_payload()` hard-codes `paper_package_outputs`. Therefore Batch A must explicitly add the inventory path to that manifest field.
- `core/paper_stage_v2/evidence_packaging.py::build_evidence_packaging_payloads()` hard-codes `bundle_payload["expected_outputs"]`. Therefore Batch A must update that bundle field too, not only `_EVIDENCE_PACKAGING_OUTPUT_SPECS`, `materialized_outputs`, hashes, and `BUSINESS_SUBFLOW_SPECS`.
- `core/paper_stage_v2/content_review.py` currently builds and loads review inputs from paper plan, draft, grounding, figure/table inventory, and section packets. It does not load the evidence inventory. Therefore content review must not inspect `excluded_candidates` unless that inventory is added as a declared review input.

## Artifact Contract

Canonical artifact:

```text
paper_stage_v2/implementation_formula_inventory.json
```

Suggested inventory shape:

```json
{
  "schema_version": "paper_stage_v2_implementation_formula_inventory_v1",
  "paper_stage_impl": "multimodal_v2",
  "status": "completed",
  "source_resolution": {
    "resolved_source_files": [
      {
        "source_ref": "source_001",
        "project_relative_path": "results/exp/run.py",
        "portable_path": "results/exp/run.py",
        "sha256": "...",
        "role": "executed_entrypoint",
        "line_count": 240
      }
    ],
    "unresolved_sources": []
  },
  "formula_candidates": [
    {
      "formula_id": "formula_method_query_pooling",
      "section_target": "methodology",
      "required_for_main_text": true,
      "latex": "\\[ q_w = \\mathrm{AvgPool}(f_{\\mathrm{enc}}(x_w)) \\]",
      "plain_english": "Window encoder states are pooled into a retrieval query.",
      "variables": {
        "x_w": "window-level input segment",
        "f_enc": "encoder used in the validated implementation",
        "q_w": "retrieval query"
      },
      "source_ref": "source_001",
      "source_line_start": 88,
      "source_line_end": 103,
      "source_excerpt_sha256": "...",
      "linked_claim_ids": [],
      "linked_evidence_ids": [],
      "validation_status": "validated"
    }
  ],
  "excluded_candidates": [],
  "absence_reason": "",
  "validation_summary": {
    "validated_formula_count": 1,
    "excluded_formula_count": 0,
    "unsafe_latex_count": 0,
    "domain_specific_hallucination_count": 0
  }
}
```

Allowed statuses:

- `completed`: at least one grounded, validated candidate exists.
- `completed_absent`: no grounded executable formula was found on a verified execution path. This is not a paper-stage failure and must not force writer equations.
- `source_resolution_failed`: run artifacts claim source paths, but the files cannot be resolved or validated. This is a fail-close evidence-packaging error state, not an allowed completed-bundle state.
- `extraction_failed`: extraction failed or returned unusable output, and no validated candidate can be created. This is a fail-close evidence-packaging error state, not an allowed completed-bundle state.

Completed evidence-packaging bundles may freeze only `completed` or `completed_absent` inventory payloads. `source_resolution_failed` and `extraction_failed` may appear only in failure diagnostics; they must not be silently treated as `completed_absent`.

Only `completed` with validated candidates can create required writer formalization guidance.

## Batch Count

Total planned implementation batches: **4**.

Stop after Batch A if the artifact cannot be made fully frozen and contract-visible without scope expansion. Stop after Batch B if compact section-packet projection becomes too invasive.

## Batch A: Inventory Landing And Evidence Bundle Freeze

Purpose:

Create and freeze `implementation_formula_inventory.json` as a first-class output of the existing `evidence_packaging` seam.

Files:

- `core/paper_stage_v2/paths.py`
- `core/paper_stage_v2/contracts.py`
- `core/paper_stage_v2/evidence_packaging.py`
- `core/paper_stage_v2/runner.py`
- `tests/test_paper_stage_v2_runner.py`

Changes:

- In `paths.py`, add only:
  - `implementation_formula_inventory_path`
- Do not add these first-round path keys:
  - `implementation_formula_extraction_prompt_path`
  - `implementation_formula_extraction_output_path`
  - `implementation_formula_extraction_status_path`
- In `contracts.py`:
  - add `PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION`
  - add `paper_stage_v2/implementation_formula_inventory.json` or the established relative artifact spelling to `BUSINESS_SUBFLOW_SPECS.evidence_packaging.expected_outputs`
- In `evidence_packaging.py`, add private helpers inside the existing module:
  - `_resolve_implementation_source_candidates(...)`
  - `_build_formula_extraction_prompt(...)` only if the first code batch actually calls an LLM adapter
  - `_run_formula_extraction_adapter(...)` only if the first code batch actually calls an LLM adapter
  - `_validate_formula_inventory_payload(...)`
  - `_build_absent_formula_inventory_payload(...)`
  - `_build_implementation_formula_inventory_payload(...)`
- The smallest acceptable Batch A may stop at deterministic source resolution, schema validation, `completed_absent`, and a test-stubbed candidate validator. A live LLM extraction adapter can be added after that freeze/validation frame is proven.
- Source resolution must use only current-run evidence, such as:
  - canonical artifact paths from `experiment_materials_handoff`
  - `run_manifest_json`
  - `run_manifest.entrypoint`
  - safely parseable `run_manifest.command`
  - stage summary artifact paths that explicitly reference executed `.py` files
- Do not scan the whole repository.
- Do not accept unresolved, stale, non-run-linked, or dead-code Python files as formula evidence.
- Validate every candidate before inclusion:
  - source file exists
  - source file hash matches the resolved file record
  - line span is valid
  - source excerpt hash matches the selected line span
  - LaTeX passes unsafe-math screening
  - plain-English explanation is present
  - target section is one of `methodology`, `experiments`, or `appendix`
  - domain-specific terms not present in source evidence are excluded, not validated
- Put invalid candidates in `excluded_candidates`; do not pass them downstream.
- Add `implementation_formula_inventory_json` to `_EVIDENCE_PACKAGING_OUTPUT_SPECS`.
- Add `paper_stage_v2/implementation_formula_inventory.json` or the established relative artifact spelling to `bundle_payload["expected_outputs"]`.
- Add inventory path to `bundle_payload.materialized_outputs`.
- Add inventory hash to `bundle_payload.frozen_output_sha256`.
- Extend `load_and_validate_evidence_packaging_bundle(...)` to validate `payload["expected_outputs"]` against the current evidence-packaging expected-output contract, not only `materialized_outputs` and output hashes.
- Extend `load_and_validate_evidence_packaging_bundle(...)` to validate inventory path, schema version, file existence, and hash.
- Extend `load_and_validate_evidence_packaging_bundle(...)` to reject completed bundles whose inventory status is `source_resolution_failed` or `extraction_failed`.
- Add inventory path to `build_evidence_packaging_payloads(...).output_files`.
- In `runner.py`, write `evidence_packaging_payloads["implementation_formula_inventory"]` to `paths["implementation_formula_inventory_path"]` inside the existing evidence-packaging write block, next to the existing package manifest, registry, claim graph, and evidence bundle writes.
- In `runner.py`, update `_manifest_payload().paper_package_outputs` to include `implementation_formula_inventory_path`.
- Ensure the subflow ledger, manifest materialized output map, and IO contract all see the same artifact path through existing runner/status machinery.
- On evidence-packaging failure, do not let a stale inventory from a previous attempt appear as a successful current output. Either clean the stale file before retrying this seam or make the failed ledger/status point only to failure diagnostics, not completed outputs.

Tests:

- Runner real path test: running the existing paper-stage preparation path through evidence packaging writes `implementation_formula_inventory.json` without manual ledger edits.
- Subflow output test: `evidence_packaging` `output_files` includes the inventory path.
- IO contract test: `evidence_packaging.expected_outputs` declares the inventory artifact.
- Evidence bundle test: `evidence_packaging_bundle.expected_outputs` declares the inventory artifact.
- Manifest test: `paper_stage_v2_manifest.json.paper_package_outputs` includes `implementation_formula_inventory_path`.
- Bundle validation test: stale or missing `evidence_packaging_bundle.expected_outputs` inventory entry fails close.
- Bundle validation test: missing inventory fails close.
- Bundle validation test: stale or hash-mismatched inventory fails close.
- Bundle validation test: `source_resolution_failed` and `extraction_failed` are rejected for completed bundles.
- Completed-absent test: no linked Python source yields `completed_absent` and does not fail the paper stage.
- Valid extraction test: fake grounded extraction creates a validated formula candidate.
- Invalid extraction tests: unsafe LaTeX, invalid line span, source excerpt hash mismatch, unresolved source file, non-run-linked source file, and domain-specific hallucination are excluded or fail-closed according to the declared status.
- AI4S-generic test: for a non-protein source excerpt that does not contain terms such as `CASP`, `ESMFold`, `RMSD`, `TM-score`, or `Angstrom`, those terms cannot appear in validated candidates.
- Retry hygiene test: a failed rerun does not leave a stale previous inventory visible as a current completed output.

Exit criteria:

- Focused inventory/evidence-packaging tests pass.
- The inventory is a real file written by the runner path, not only a helper-returned payload.
- The inventory is frozen in bundle hashes and declared in the IO contract.
- No writer prompt or paper text behavior changes yet.

## Batch B: Writeup Input Projection

Purpose:

Project validated inventory rows into writer-scoped inputs without exposing raw scripts, full source excerpts, or LLM trace material to planner/writer.

Files:

- `core/paper_stage_v2/contracts.py`
- `core/paper_stage_v2/writeup_inputs.py`
- `tests/test_paper_stage_v2_runner.py`

Changes:

- In `contracts.py`, add the inventory artifact to `BUSINESS_SUBFLOW_SPECS.writeup_input_materialization.input_dependencies`.
- In `writeup_inputs.py`, add the inventory artifact to `WRITEUP_INPUT_DEPENDENCIES`.
- In `writeup_inputs.py`, add `("implementation_formula_inventory_json", "implementation_formula_inventory_path")` to `WRITEUP_INPUT_SOURCE_PATH_KEYS`, unless implementation proves the inventory is consumed only through `evidence_packaging_bundle_json` and the frozen hash is explicitly revalidated before projection. The default should be direct source-path/hash lineage to avoid hidden inputs.
- In `writeup_inputs.py`, read and validate the frozen inventory through the existing evidence-packaging bundle boundary before projection.
- Add compact `formalization_rows` to existing section packets only:
  - `writeup_inputs/section_packets/methodology.json`
  - `writeup_inputs/section_packets/experiments.json`
  - `writeup_inputs/section_packets/appendix.json`
- Do not create a separate `writeup_inputs/formalization_guidance.json` unless section packets become objectively unmaintainable.
- Each `formalization_rows` item should include only compact downstream fields:
  - `formula_id`
  - `latex`
  - `plain_english`
  - `variables`
  - `source_ref`
  - `source_line_start`
  - `source_line_end`
  - `required_for_main_text`
  - `linked_claim_ids`
  - `linked_evidence_ids`
- Keep full provenance in the inventory using `source_ref`, portable paths, project-relative paths, line spans, and sha256 hashes. Local resolved absolute paths may appear only in non-writer-facing debug diagnostics, not in canonical frozen inventory fields.
- `source_ref` in section packets should be a compact stable reference, such as a source index plus line span, not a local absolute path.
- Do not include raw `.py` source text, full extraction prompts, full LLM responses, debug traces, or absolute local source paths in section packets.
- Let existing section-packet hashing in `_materialized_input_sha256(...)` carry lineage for projected rows.
- Projection counts may be added as observability metadata, but counts must not replace hash lineage.

Tests:

- IO contract test: `writeup_input_materialization.input_dependencies` declares the inventory artifact.
- Writeup bundle lineage test: `writeup_inputs_bundle.input_dependencies` declares the inventory artifact.
- Writeup source hash test: `writeup_inputs_bundle.direct_source_canonical_paths` and `direct_source_sha256` include the inventory artifact, or the test proves an explicit indirect frozen-hash validation path if direct lineage is intentionally not used.
- Section-packet projection test: validated candidates appear only in their target section packet `formalization_rows`.
- Completed-absent test: `completed_absent` inventory produces no `formalization_rows` and no required formula obligation.
- Exclusion test: `excluded_candidates` never reach section packets.
- Path portability test: frozen inventory and projected `formalization_rows` do not contain Windows absolute source paths or repo-local absolute source paths.
- Visibility test: planner visible inputs remain scoped section packet paths and do not include raw `.py` paths as writer-facing inputs.
- Lineage test: tampering with projected `formalization_rows` changes the existing section-packet materialized hash and fails the existing stale-input checks.

Exit criteria:

- Focused writeup input tests pass.
- Writer receives no new direct source-scanning ability.
- No planner schema or writer prompt changes yet unless existing section-packet consumption naturally exposes the rows.

## Batch C: Planner And Writer Minimal Consumption

Purpose:

Let the existing planner/writer path use compact formalization rows while preserving strict paper-plan evidence-id contracts.

Files:

- `core/paper_stage_v2/codex_draft.py`
- `core/paper_stage_v2/paper_plan.py` only if a narrow, tested schema allowance is unavoidable
- `tests/test_paper_stage_v2_runner.py`

Changes:

- In `codex_draft.py`, extend the existing formalization guidance path to read compact `formalization_rows` from section packets or from planner-attached fields.
- Writer prompt projection must further minimize provenance: expose `formula_id`, `latex`, `plain_english`, `variables`, `source_ref`, and line span at most; never expose absolute local source paths or raw `.py` contents.
- Keep the current rule: if grounded `formalization_guidance` exists, use only listed plan-supplied math; if absent, do not invent equations for style.
- Prefer attaching formula guidance to existing section execution structures rather than adding new evidence ids.
- Do not add `payload_kind: "implementation_formula"` as a new evidence payload id by default.
- If `paper_plan.py` must change, make the smallest possible allowance:
  - formula rows are an attached field, not a new `evidence_id`
  - `evidence_decisions`, `required_evidence_ids`, and `evidence_payloads` equality remains strict
  - add a focused validator test proving `section_execution_plan_evidence_payloads_mismatch` is not weakened
- Keep `_hydrate_writer_markdown_section_density(...)` as recovery only, not the primary mechanism.
- Keep `_validate_writer_output(...)` fail-closed when required grounded formalization is missing.
- Do not include raw scripts, long source excerpts, extraction prompts, or LLM trace files in writer prompts.

Tests:

- Writer prompt test: prompt contains compact `formalization_guidance`, not raw `.py` contents, source excerpts, extraction prompt text, or LLM trace paths.
- Writer prompt minimization test: prompt does not contain absolute local paths, raw source file contents, or unredacted `.py` paths from the inventory.
- End-to-end guidance test: section packet `formalization_rows` are converted into the existing writer `formalization_guidance` seam.
- Writer output test: missing required formula fails with `writer_missing_grounded_formalization:<section>` or the current equivalent fail-close reason.
- Writer hydration test: hydration can recover missing grounded formula from plan/section guidance without inventing unrelated math.
- Completed-absent test: no formula inventory candidates means no forced equations and no missing-formula failure.
- Paper-plan contract test: formula guidance does not create undeclared evidence ids and does not weaken evidence payload equality.
- AI4S-generic test: a non-protein task does not inherit protein-specific terms unless those terms are present in validated `formalization_rows` or existing section-packet fields.

Exit criteria:

- Existing formalization tests still pass.
- New planner/writer focused tests pass.
- No new paper-generation framework, subflow, or writer source-scan route exists.

## Batch D: Review And Compile Guard

Purpose:

Ensure grounded formulas remain consistent with contract-visible formalization rows and safe through review/compile without widening compile behavior unnecessarily.

Files:

- `core/paper_stage_v2/contracts.py` only if content review needs direct inventory access for excluded-candidate checks
- `core/paper_stage_v2/content_review.py`
- `core/paper_stage_v2/compile.py` only if a real validated formula syntax fails existing compile behavior
- `tests/test_paper_stage_v2_runner.py`

Changes:

- First-pass deterministic guard should use only contract-visible section packet `formalization_rows` and existing section-packet fields:
  - required formula ids appear in target sections
  - formula target section is respected
  - writer text does not introduce unsupported domain-specific terms by exact hit when those terms are absent from contract-visible `formalization_rows` and existing section-packet fields
- Defer broad semantic checks such as variable explanation contradiction or unsupported mechanism reasoning unless they can be made deterministic and contract-visible.
- Do not check `excluded_candidates` in the first pass, because excluded rows are intentionally not projected into section packets.
- If excluded-candidate exact-match review is required later, then Batch D must also:
  - update `contracts.py` so `content_review_full` and any relevant patch-loop input dependencies declare `paper_stage_v2/implementation_formula_inventory.json`
  - update `content_review.py` bundle construction, visible input paths, and `_load_inputs(...)` to load the frozen inventory explicitly
  - validate inventory path/hash against the evidence-packaging bundle before using excluded rows
  - add tests for content-review bundle input declarations and inventory hash mismatch
- Do not add a new review subflow.
- In `compile.py`, default to no production change.
- Reuse existing math preservation and unsafe-command behavior first.
- Only modify `compile.py` if a focused test with a validated formula demonstrates a real compile failure that current helpers should support.
- Never relax unsafe LaTeX rejection.

Tests:

- Content review fails closed if a required formula is absent.
- Content review fails closed if a formula appears in the wrong target section.
- Content review fails closed on exact-hit unsupported domain terms when those terms are absent from contract-visible `formalization_rows` and existing section-packet fields.
- If excluded-candidate review is implemented later, content review fails closed if paper text uses an excluded formula fingerprint and the review bundle explicitly declares/validates the inventory input.
- Existing compile math preservation tests continue to pass.
- Existing unsafe LaTeX rejection tests continue to pass.
- Add only narrow compile tests for validated syntax that currently fails and is needed by real inventory candidates.

Exit criteria:

- Focused content review and compile tests pass.
- Compile gate remains fail-closed.
- Content review becomes stricter or equivalent, never looser.

## Verification Discipline

Do not run full `python main.py` for this feature during local development unless explicitly requested.

Suggested compile check after code implementation:

```powershell
$env:PYTHONPATH='.'; python -m py_compile core\paper_stage_v2\paths.py core\paper_stage_v2\contracts.py core\paper_stage_v2\evidence_packaging.py core\paper_stage_v2\runner.py core\paper_stage_v2\writeup_inputs.py core\paper_stage_v2\codex_draft.py core\paper_stage_v2\content_review.py tests\test_paper_stage_v2_runner.py
```

Suggested focused pytest selector after code implementation:

```powershell
$env:PYTHONPATH='.'; pytest tests\test_paper_stage_v2_runner.py -k "formula_inventory or formalization_rows or formalization_guidance or writer_missing_grounded_formalization or latex_conversion_preserves_math or latex_conversion_rejects_unsafe or unsafe_latex" -q
```

Real-run replay discipline:

- Use `build_paper_stage_v2_paths(...)`.
- Prefer backup/restore or non-mutating local replay before touching a real run directory.
- Persistently rewrite a real run only when the same seam has passed focused tests and the user explicitly asks to advance that seam.

## Implementation Boundaries

Keep:

- Existing business subflow graph.
- Existing bundle, manifest, IO contract, and status ownership.
- Existing writer formalization seam in `codex_draft.py`.
- Existing content review issue packet/verdict route.
- Existing compile unsafe math fail-close.

Avoid:

- New top-level service, manager, framework, or paper route.
- New long-running daemon or watcher.
- New business subflow.
- Writer reading raw `.py` files directly.
- Prompting writer with full source code.
- Treating LLM extraction as verified fact without deterministic validation.
- Adding formulas to generic prompts when no grounded formula exists.
- Adding protein-specific assumptions to generic extraction, projection, planner, writer, or review logic.

Acceptable future split:

- If private helpers in `evidence_packaging.py` grow too large after Batch A is proven, split them into `core/paper_stage_v2/formula_inventory.py`.
- This split should be justified by real maintainability pressure and tests, not done as the first move.

## Review Checklist For This Plan

- Does Batch A write a real inventory file through `runner.py`, not only return a helper payload?
- Does `BUSINESS_SUBFLOW_SPECS` declare the inventory as an evidence-packaging expected output and writeup-input dependency?
- Does `load_and_validate_evidence_packaging_bundle(...)` reject stale `expected_outputs` in the evidence bundle?
- Does `load_and_validate_evidence_packaging_bundle(...)` reject missing, stale, or hash-mismatched inventory files?
- Does `load_and_validate_evidence_packaging_bundle(...)` reject failed inventory statuses in completed bundles?
- Does `_manifest_payload().paper_package_outputs` expose the inventory path?
- Does `writeup_inputs_bundle.input_dependencies` and `direct_source_sha256` expose the inventory as a real writeup input?
- Does the planner/writer path consume compact rows without raw scripts or LLM traces?
- Does the plan avoid new evidence ids unless `paper_plan.py` is explicitly and narrowly tested?
- Does `completed_absent` avoid forcing equations?
- Are `source_resolution_failed` and `extraction_failed` fail-close states rather than silent no-formula states?
- Are AI4S-generic constraints enforced at extraction/projection time, not only writer time?
- Are compile changes deferred unless real validated syntax fails existing helpers?
