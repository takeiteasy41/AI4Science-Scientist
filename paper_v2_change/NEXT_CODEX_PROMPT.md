# Prompt For Next Codex

Continue the `paper_stage_v2` A-block redesign in:

```text
E:\01_project\ai4s_scientist\Agent_Scientist
```

First read the real files. Do not edit code from memory or from this prompt alone.

Read these design files first:

```text
E:\01_project\ai4s_scientist\Agent_Scientist\AGENTS.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\README.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\A_BLOCK_CONTRACT.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\A_BLOCK_MIGRATION_PLAN.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\A_BLOCK_HANDOFF.md
```

Then inspect the real implementation, at least:

```text
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\runner.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\contracts.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\status.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\evidence_packaging.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\artifact_planning.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\plotting.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\hash_refresh.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\writeup_inputs.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\scientific_plotting\planner.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\scientific_plotting\renderer.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\scientific_plotting\package_entry.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\scientific_plotting\table_sidecars.py
```

Goal: follow the design in `paper_v2_change` and gradually move A block from:

```text
evidence_packaging
-> artifact_planning
-> artifact_plan_local_plotting
-> route_plot_hash_refresh
-> writeup_inputs_and_bundle_materialization
-> codex_planner
```

to:

```text
evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

Important constraints:

1. Do not split A block into many tiny external subflows. Expose only three core subflows.
2. Keep A block AI4S-generic. Do not default to the protein-structure task. Terms such as CASP14, ESMFold, RMSD, TM-score, and Angstrom may only be used when present in current task evidence.
3. Table canonical assets must be `.tex`; `.csv` is the data asset; PNG is preview only.
4. Data-figure canonical assets should prefer `.pdf`; SVG can be editable/vector sidecar; PNG is preview only.
5. `route_plot_hash_refresh` freeze semantics should eventually move into `writeup_input_materialization`, but do not remove compatibility outputs before checking downstream dependencies.
6. LLM/skill should own artifact choice, main-vs-appendix placement, table columns, label compression, and revision suggestions. Fixed code should own schema validation, evidence IDs, file writing, renderer execution, hashes, and fail-closed gates.
7. Start with a small contract/compatibility change. Do not rewrite the whole A block at once.
8. Keep the codebase simple. Prefer in-place refactors. If a new file replaces old logic, migrate callers and remove or shrink the old code rather than leaving long-lived parallel old/new implementations.
9. Compatibility aliases and mirror outputs are allowed only as temporary transition aids. Each must have a clear removal condition.

Before editing code, output a file-level modification plan with:

```text
file path
planned change
reason
compatibility risk
verification command
whether the file is modify-in-place, new replacement, temporary shim, or delete-after-migration
```

After the plan is clear, start with Phase 1 from `A_BLOCK_MIGRATION_PLAN.md`:

```text
1. Add or adjust compatibility naming for subflow/contract concepts.
2. Make canonical asset vs preview asset fields explicit.
3. Do not immediately delete `paper_package_artifact_plan.json` or `hash_refresh_bundle.json`.
4. Add focused tests.
```

Suggested verification:

```powershell
$env:PYTHONPATH='.'
pytest -q tests -k "paper_stage_v2 and artifact"
pytest -q tests -k "paper_stage_v2 and writeup"
pytest -q tests -k "paper_stage_v2 and plotting"
```

If actual test names differ, search the test suite first and run the smallest meaningful tests. Avoid starting with broad timeout-prone test slices.

Please communicate with the user in Chinese.
