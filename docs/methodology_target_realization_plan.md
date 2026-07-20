# Methodology Target Realization Plan

## 1. Purpose and Truth Sources

This document translates the architecture specified in [`Methodology.md`](../Methodology.md) into a code, configuration, experiment, and acceptance roadmap. It answers one question: **what must be changed and what evidence must be produced before the paper can present the Methodology architecture as an implemented and evaluated system?**

The documents have separate responsibilities:

- `Methodology.md` defines the versionless, paper-facing method and its claim boundaries. It must not contain run status, migration history, open debt, or temporary configuration.
- `docs/methodology_implementation_debt.md` is the canonical diagnosis and status registry for confirmed implementation mismatches. Status changes and new debt IDs belong there.
- This document defines execution order, cross-region dependencies, required experiments, and acceptance evidence. It does not replace the debt registry or turn run logs into architecture documentation.
- Code, tests, runtime contracts, and canonical artifacts remain the source of actual behavior. A checked box in this plan cannot override them.

All publication claims must be phrased at the level supported by completed evaluation. Domain-routable architecture, domain-specific specialization, end-to-end success, scientific usefulness, and paper quality are separate claims and require separate evidence.

## 2. Release-Blocking Target Conditions

The Methods architecture is ready for paper freeze only when all of the following conditions hold:

1. The active workflow exposes one versionless paper-synthesis path; legacy manuscript code has been removed or archived outside the runtime, and the method identity contains no `V1` or `V2` suffix.
2. The production experiment profile uses strict paper admission and enforces Stage-2 hypothesis faithfulness. Development-only permissive modes cannot emit canonical paper evidence.
3. Stage 1 and every later scientific stage use real, traceable data for exit evidence. Synthetic and proxy data remain debugging aids only.
4. Structured hypothesis generation obeys its repair, discard, overflow, restart, and diversity contracts.
5. The routing taxonomy, downstream capability selection, checkpoints, datasets, validators, and paper behavior agree on the hierarchical domain contract.
6. Claim provenance resolves package-local evidence, validates file existence and schema, reconciles hashes when present, and distinguishes integrity from scientific sufficiency.
7. At least one fresh admitted experiment package traverses the entire manuscript pipeline and produces reconciled canonical source, PDF, assets, citations, reviews, route audit, and terminal status without weakening a gate.
8. The experiments in Section 6 support every architectural or effectiveness claim retained in the AAAI manuscript.

## 3. Priority Map

| Priority | Work package | Why it blocks the paper claim | Main evidence owner |
|---|---|---|---|
| P0 | Strict experiment-to-paper admission | A permissive gate would allow a manuscript to consume evidence the Methodology declares inadmissible. | R4--R5 |
| P0 | Hypothesis-faithful real-data stage semantics | The staged-validation claim is false if Stage 2 can pass without executing the proposed mechanism. | R4 |
| P0 | Fresh canonical manuscript success | Unit-tested control paths do not establish an observed end-to-end output. | R6--R9 |
| P1 | Structured ideation control-flow repair | The three-track hypothesis algorithm is not reliable if task mismatch or overlap bypasses its specified recovery policy. | R3 |
| P1 | Hierarchical domain migration | Mixed-granularity labels prevent an honest generic AI4S routing claim. | R1 with R2--R9 compatibility |
| P1 | Versionless manuscript consolidation | A migration label must not become the final method name, module identity, output contract, or paper terminology. | Workflow and R5--R9 |
| P1 | Visual-QA closure | Approved multimodal artifacts are a prerequisite for downstream writing and PDF publication. | R7 |
| P2 | Package provenance and relocation | Nonempty path strings are weaker than immutable, relocatable evidence. | R5--R6 |
| P2 | Retrieval naming and domain noise controls | Algorithm names and claimed domain filtering must match executable behavior. | R2 |
| P2 | Live judge/runoff evaluation | Deterministic aggregation tests do not establish independence or stability of external judges. | R3 |
| P3 | Repository and release provenance | Reproducibility claims require a recoverable code snapshot and run identity. | Repository/release setup |

P0 indicates a claim or publication-integrity blocker, not authorization to bypass an upstream owner. If an end-to-end run fails, repair the earliest responsible region and preserve all downstream gates.

## 4. Implementation Work Packages

### WP0 — Freeze the Public Contract and Terminology

**Objective.** Make the paper, runtime entry point, configuration, artifacts, and documentation describe one method: `Agent Scientist` with a `multimodal manuscript synthesis` stage.

Required changes:

1. Define the final public vocabulary in one short design note: `paper stage`, `multimodal manuscript synthesis`, `paper package`, `paper status`, and `paper source mode`.
2. Distinguish method identity from schema evolution. Fields such as `schema_version` may retain numeric values because they describe serialized contract compatibility; module names, public functions, configuration namespaces, status fields, source-mode values, output directories, and paper prose must be versionless.
3. Inventory active source, tests, schemas, configuration, generated outputs, archived migration notes, and temporary artifacts separately. A repository-wide text replacement is unsafe because many hits are historical or generated.
4. After the multimodal route is frozen and legacy manuscript runtime code is removed with explicit user approval, rename the active surfaces as one coordinated migration:

   - `core/paper_stage_v2/` to a versionless package such as `core/paper_stage/`;
   - `prepare_and_run_paper_stage_v2` to `prepare_and_run_paper_stage`;
   - `stage_v2_*` settings to `paper_stage_*` or a nested `paper.stage.*` namespace;
   - `multimodal_v2` implementation/source-mode values to versionless values;
   - `results/paper_multimodal_v2` to `results/paper_multimodal`;
   - `paper_stage_v2_status.json` and checkpoint fields to versionless status names;
   - active schema filenames, tests, and documentation to the same vocabulary.

5. Provide a bounded reader migration only for canonical artifacts that must remain resumable. The migration reads old fields and emits only the new contract. Remove the reader at the end of the agreed compatibility window; if no preserved artifact requires resume, omit this compatibility layer entirely. Do not keep two active paper implementations.
6. Keep historical migration plans and preserved result bundles explicitly archived or excluded from runtime/public documentation. Their old names do not define the final method.

Acceptance evidence:

- The active call chain contains one paper-stage entry point.
- Active configuration contains one paper-stage implementation choice or no choice when only one implementation remains.
- Fresh checkpoints and outputs contain only versionless method-identity fields.
- During migration, a targeted repository scan finds old version labels only in an approved compatibility reader, migration notes, changelogs, or archived artifacts. In the final active release, source, configuration, tests, schemas, and generated contracts contain no version-suffixed method identity.
- Resume, schema-registry, workflow-handoff, and paper-stage test suites pass after the rename.

### WP1 — Align Experiment Admission with the Methodology Contract

**Observed seams.** The production configuration sets `paper_gate_mode: loose` and `enforce_stage2_hypothesis_faithfulness: false`. The loose readiness branch admits states that the final Methodology defines as blockers.

Required changes:

1. Set the canonical evidence-producing profile to strict paper admission.
2. Make an explicit supervisor denial, incomplete Stage 5, blocked implementation review, incomplete analysis, invalid artifacts, or failed validator non-waivable for canonical paper entry.
3. Enable Stage-2 hypothesis-faithfulness enforcement in the canonical profile. A disabled gate must not be counted as satisfied in an evidence-producing run.
4. Retain permissive modes only for local development or diagnostic replay. Their outputs must be labeled noncanonical and must not enter manuscript synthesis.
5. Verify that Stage 1 contracts, manifest requirements, artifact validators, prompts, and tests all require a real, traceable, small dataset for stage exit.
6. Add configuration validation that rejects contradictory publication profiles before execution begins.

Required tests:

- Negative tests for every non-waivable paper-entry blocker.
- A paired strict/diagnostic-mode test proving only strict mode can create a canonical publication view.
- Stage-2 transition tests in which data are real but the hypothesis mechanism is bypassed; transition must fail.
- Stage-1 synthetic/proxy-only exit tests across contract, manifest, validator, resume, and summary paths.
- Idempotency tests for already-passing transitions and stale-artifact invalidation after evidence changes.

Acceptance criterion: the paper-entry decision is a deterministic projection of host-owned stage truth and cannot be made true by an executor claim, a permissive default, or a disabled faithfulness switch.

### WP2 — Repair Structured Hypothesis Ideation

**Canonical debt.** `METH-017` and `METH-018` in `docs/methodology_implementation_debt.md`.

Required changes:

1. Define one authoritative transition table over slot type, task alignment, novelty/overlap class, repair budget, retry count, overflow state, and final action.
2. Route recoverable `task_mismatch` through host enforcement and bounded repair before hard discard.
3. Continue later slots when an earlier slot fails; preserve anchor--orthogonal--wildcard output order.
4. Use overflow candidates only to backfill missing slots and record their semantic slot assignment.
5. Separate one-time wildcard rescue from repeated/high-overlap hard discard. A rescue must not lower the global novelty threshold or allow a duplicate anchor candidate to survive.
6. Record the actual branch, repair consumption, discard reason, retry, rescue state, and slot lineage in metrics and checkpoints.
7. Keep the existing quality vector, feasibility/claim-clarity requirements, and host-recomputed judge utility unchanged unless a separate evidence-backed change is approved.

Acceptance tests include the eight regressions already named under `METH-017` and `METH-018`, plus composition tests covering repair followed by novelty failure, restart followed by overflow, reverse slot order at the API boundary, and checkpoint resume after a partial pool.

Acceptance criterion: all three semantic tracks are either filled by contract-valid candidates or reported as explicitly missing after their bounded policies are exhausted; no off-target or repeated candidate reaches final selection through a branch-order accident.

### WP3 — Migrate to Hierarchical AI4S Domain Routing

**Canonical debt.** `METH-022`; related accepted scope boundary `METH-009`.

The target top-level routing labels are `ai4bio`, `ai4chem`, `ai4materials`, `ai4physics`, `ai4climate`, `ai4energy`, `ai4math`, `ai4robotics`, `ai4engineering`, `ai4medicine`, `ai4neuroscience`, `ai4astronomy`, `ai4geoscience`, `ai4ocean`, and `ai4agriculture`, plus internal `unknown`.

Required changes:

1. Separate the public top-level routing label from narrow capability identifiers. A broad label such as `ai4bio` must not automatically select a protein-specific pack, dataset, metric, or paper behavior.
2. Derive prompt labels, legal-label validation, broad fallback cues, and routing descriptions from one canonical catalog.
3. Normalize legacy checkpoint values only where the mapping is unambiguous; ambiguous legacy values degrade to `unknown`.
4. Give every exact-key consumer in R2--R9 an explicit compatibility decision before activating the new catalog. This includes source eligibility, relevance rules, scientific lenses, memory matching, hypothesis packs, benchmark profiles, judge weights, experiment defaults, dataset selection, result analysis, and paper behavior.
5. Use task, benchmark, goal, or experiment evidence to select narrow capabilities. Do not encode hidden evaluation tasks into routing labels or a persistent task registry.
6. Activate the new production catalog last, in the same coordinated release that closes all blocking compatibility rows in `METH-022`.

Acceptance evidence:

- Exact-catalog and prompt/legal-label agreement tests.
- Positive, hard-negative, ambiguity, case/format, non-English, and `unknown` fallback tests.
- Two consecutive goals with different domains on the same workflow instance without state leakage.
- Checkpoint/resume and fresh-experiment seed tests that preserve the complete routing projection.
- Protein and non-protein AI4Bio tests proving that narrow specialization is evidence-selected rather than top-level-label-selected.
- Source, dataset, metric, validator, and manuscript-input tests for every compatibility decision.

### WP4 — Make Retrieval and Benchmark Claims Executable

**Canonical debt.** `METH-014` and `METH-015`.

Required changes:

1. Rename the existing `dense` surface to `tfidf` with a bounded compatibility reader, or implement a genuinely vector-based channel under a distinct name. The paper, configuration, logs, and ablation labels must match the executable algorithm.
2. Keep source eligibility separate from routing taxonomy and strict keyword filtering separate from broad fallback cues.
3. Add strict domain filters only when representative positives and hard negatives support them. Uncovered domains must use documented generic relevance behavior rather than an untested whitelist.
4. Preserve benchmark-resolution status and prevent fallback/unresolved bundles from entering measured claims.
5. Record per-source queries, identifiers, deduplication decisions, rejection reasons, rank-channel scores, source failures, latency, and request counts for replayable evaluation.

Acceptance criterion: changing each configured ranking weight affects every active serial and parallel path as specified; source/filter behavior is measured per domain; unresolved benchmark context remains below the experiment-evidence boundary.

### WP5 — Validate Multi-Judge Selection and Runoff

**Canonical debt.** `METH-010`.

Required changes and evidence:

1. Record secret-safe model identifiers, prompts or prompt hashes, raw structured responses, retries, abstentions, criterion vectors, host-recomputed utilities, votes, margins, runoff mappings, and final decision.
2. Replay each aggregation offline to prove that the same captured inputs yield the same winner.
3. Test forged weighted scores, missing criteria, NaN/boolean/out-of-range values, tied votes, response-order reversal, partial judge failure, and retry duplication.
4. Run a cost-bounded live study that compares single-judge, multi-judge, and runoff policies on a fixed candidate set. Report agreement, winner stability, abstention rate, retry rate, latency, and request cost.

Acceptance criterion: the paper claims deterministic host aggregation from captured judge evidence; it claims judge independence or improved selection stability only if the live study supports those claims.

### WP6 — Close Evidence Packaging and Provenance

**Canonical debt.** `METH-013`, `METH-008`, and `METH-012`.

Required changes:

1. Resolve package-relative copies before historical absolute paths in every handoff consumer. Preserve old paths as metadata only.
2. Add a separate fail-closed provenance validator instead of silently strengthening an existing ambiguous `grounded` label.
3. Validate evidence identifiers, local path containment, existence, regular-file type, declared schema, content hash when available, and the allowed relation between evidence type and claim type.
4. Keep integrity and scientific sufficiency distinct. Hash-valid data can still be scientifically insufficient and must remain reviewable.
5. Either materialize and hash optional structured metrics or omit undeclared rows under an explicit schema rule. Required and optional gaps must remain distinguishable.
6. Add missing-file, tamper, path-traversal, wrong-schema, stale-absolute-path, hash-mismatch, and relocated-package tests.

Acceptance criterion: a copied paper package remains fully resolvable after moving the project root, and any mutation of admitted evidence invalidates the dependent claim/publish lineage.

### WP7 — Finalize Multimodal Artifacts and the Manuscript Pipeline

**Canonical debt.** `METH-007` and verification milestone `METH-006`.

Required sequence:

1. Reproduce the earliest visual-QA blockers from their frozen evidence and active rubric.
2. Repair scientific alignment, data transformation, labels, captions, and layout in the owning artifact stage. Do not waive non-waivable findings.
3. Freeze approved assets and hashes, then execute planning, citation grounding, writing, normalization, content review, bounded patching, promotion, compile, page-budget adjustment, render capture, PDF review, route audit, and publish gate.
4. On failure, register or update the earliest owning-region debt and resume from the invalidated boundary. Do not patch downstream status files to simulate progress.
5. After one successful canonical route, run negative controls that tamper with evidence, citations, asset hashes, manuscript source, and PDF lineage. Each must fail closed at the correct boundary.
6. Complete the versionless migration in WP0 and run a fresh final route so the paper evidence contains no migration label.

Canonical success evidence must include:

- immutable input handoff and governance snapshot;
- package manifest, registry, claim graph, and formula inventory;
- approved figures/tables with source data, reviews, versions, and hashes;
- frozen paper plan and verified citation candidate set;
- reviewed canonical Markdown/LaTeX source;
- compile logs, page-budget record, rendered-page captures, and PDF review;
- route audit, pure publish decision, terminal status, and reconciled hashes;
- canonical PDF and a machine-readable inventory linking every output to its producer.

### WP8 — Reproducibility and Release Snapshot

**Canonical debt.** `METH-016`.

Required changes:

1. Restore a usable repository history or create an immutable release snapshot under an approved version-control workflow.
2. Record commit or snapshot ID, dirty-state policy, dependency lock, interpreter and tool versions, model/provider identifiers, configuration hash, dataset versions, seeds, commands, hardware, request counts, and wall-clock/compute cost in run manifests.
3. Define secret redaction and public/private artifact boundaries before releasing a paper package.
4. Reproduce at least one representative run from the frozen snapshot in a clean environment.

Acceptance criterion: another researcher can identify the exact code, configuration, data, commands, and outputs used for every reported result without relying on an untracked working directory.

## 5. Recommended Execution Order

The dependency-aware order is:

1. Freeze the Methodology and public terminology contract.
2. Correct strict paper admission, Stage-2 faithfulness, and Stage-1 real-data semantics.
3. Repair structured ideation regressions.
4. Complete downstream compatibility decisions, then activate hierarchical routing.
5. Align retrieval names and domain relevance policies.
6. Close handoff relocation and claim provenance.
7. Stabilize visual artifacts and the complete manuscript path.
8. Remove the legacy manuscript runtime, perform the coordinated versionless rename, and rerun all affected tests.
9. Freeze the evaluation protocol before collecting paper-facing results.
10. Run component experiments, cross-domain experiments, and the fresh canonical manuscript route.
11. Freeze the reproducible release snapshot and derive manuscript tables and figures only from reconciled artifacts.

Each implementation step should begin with a file-level change list and end with focused regression tests before a broader suite is run.

## 6. AAAI Evaluation Program

The following experiment matrix is a proposed minimum. Exact datasets, task counts, seeds, and statistical tests must be frozen before execution based on domain norms, compute, and API budget.

| Claim under test | Comparison or negative control | Primary measurements | Required analysis |
|---|---|---|---|
| Hierarchical routing maps goals to appropriate AI4S contexts. | Model routing vs deterministic fallback; ambiguous and out-of-catalog goals. | Top-1 accuracy, macro-F1, `unknown` precision/recall, calibration, field-validity rate. | Per-domain confusion matrix and error taxonomy over all 15 top-level labels. |
| Multi-source retrieval improves scientific evidence coverage. | Single source, BM25 only, TF--IDF only, unweighted fusion, no citation boost, full policy. | Recall@k, nDCG@k, identifier validity, domain relevance, source diversity, benchmark-resolution rate, latency, requests, cost. | Paired query-level intervals; source failure and false-negative analysis. |
| Three-track ideation improves diversity without sacrificing target alignment. | Single-pass generation, anchor-only, no repair, no novelty grounding, full method. | Valid-pool rate, slot completion, task alignment, duplicate rate, expert novelty, feasibility, testability, repair success, tokens/cost. | Blind expert rubric, inter-rater agreement, paired comparisons, failure taxonomy. |
| Host-recomputed multi-judge selection is stable. | Single judge, model-reported derived scores, host recomputation, runoff enabled/disabled. | Winner agreement, order sensitivity, tie frequency, runoff frequency, abstention, retry, latency, cost. | Replay determinism, malformed-output negative controls, bootstrap intervals. |
| Host supervision prevents false experimental completion. | Executor self-report, missing artifact, proxy data, unfaithful method, stale artifact, full gate. | False-admission rate, true-admission rate, repair rounds, time to valid closure. | Mutation tests and adversarial stage-transition cases. |
| Staged validation yields reproducible scientific evidence. | Stage-wise baselines and ablations appropriate to each task. | Domain metrics, effect sizes, variance, runtime, memory, data/compute budget. | Multiple seeds, confidence intervals, paired tests where valid, leakage audit. |
| Evidence packaging prevents unsupported manuscript claims. | Missing file, wrong schema, altered hash, unsupported claim, stale absolute path. | Detection rate, boundary localization, false-block rate, relocation success. | Complete negative-control matrix and claim--evidence audit. |
| Multimodal synthesis produces grounded, venue-compliant papers. | No visual QA, no content review, no provenance gate, full pipeline. | Claim support precision, citation correctness, figure/table correctness, compile success, page compliance, PDF-QA pass rate, expert manuscript scores, latency, cost. | Blind review with fixed rubric; gate ablations reported as safety diagnostics, not alternative publish modes. |
| The workflow generalizes beyond one scientific task. | Representative tasks across distinct data/source regimes. | Stage success, failure location, human utility, evidence completeness, total cost. | Report per-domain outcomes and failures; do not collapse heterogeneous scientific metrics into one performance score. |

### Evaluation tiers

- **Tier A — Routing breadth:** evaluate all fifteen top-level domains plus `unknown` using manually adjudicated objectives, paraphrases, multilingual inputs, ambiguous cases, and hard negatives.
- **Tier B — Component breadth:** evaluate retrieval and hypothesis generation across every domain for which source policy and expert adjudication are available. Domains without adequate evaluators remain explicitly out of scope.
- **Tier C — Scientific depth:** select a preregistered set of representative domains spanning distinct data modalities and validation regimes. Each task must have a traceable dataset, fair baselines, domain metrics, multiple seeds where stochasticity applies, and a complete stage ledger.
- **Tier D — Manuscript depth:** produce canonical multimodal papers from more than one representative evidence package when budget permits. At minimum, the paper must not generalize manuscript quality from a single successful example.

### Statistical and reporting rules

1. Declare the independent analysis unit for every metric. Queries, hypotheses, seeds, datasets, figures, claims, and reviewer ratings are not interchangeable units.
2. Report the number of tasks, runs, seeds, raters, and API requests. Distinguish standard deviation, standard error, and confidence intervals.
3. Use paired tests when two methods operate on the same tasks or queries; otherwise use an appropriate independent-sample or hierarchical analysis. Correct for multiple comparisons when several primary hypotheses are tested.
4. Report effect sizes and uncertainty, not only $p$-values. Preserve failed and blocked runs in denominators unless the exclusion rule was preregistered.
5. Separate logical loop counts from actual model/API requests. Report latency, tokens, monetary cost, compute, and human review time.
6. Freeze prompts, model/provider versions, temperature and retry policy, dataset splits, seeds, baselines, and evaluation rubrics before collecting final results.
7. Never treat a gate ablation that permits unsafe output as a deployable alternative. Such ablations measure the contribution of safeguards.

## 7. Verification Commands and Test Gates

The following commands are evidence anchors, not a substitute for the work packages. Run the smallest owning-region selector first, then broaden.

Existing focused checks:

```powershell
pytest -q tests/test_methodology_algorithm_fidelity.py
pytest -q tests/test_domain_catalog_consistency.py tests/test_domain_adapter_fallback.py
pytest -q tests/test_hypothesis_validator.py
pytest -q tests/test_experiment_stage_exit_gates.py
pytest -q tests/test_discovery_multimodal_only_paper_pipeline.py
pytest -q tests/test_paper_stage_v2_governance.py tests/test_paper_stage_v2_runner.py
```

Before the versionless rename, collect the affected selectors with `pytest --collect-only`. After the rename, update test filenames and selectors to the versionless vocabulary; the old names above then become historical migration references and must be removed from active instructions.

Required new test groups:

- canonical-vs-diagnostic publication profile tests;
- Stage-2 method-faithfulness negative controls;
- complete structured-ideation transition-table tests;
- top-level routing and downstream capability-selection compatibility tests;
- package relocation, tamper, schema, and hash tests;
- versionless checkpoint and artifact migration tests;
- full paper success plus fail-closed terminal-route tests;
- clean-environment reproducibility smoke test.

Do not run paid writer, judge, visual-model, or image-generation calls as part of routine local verification. Live evaluation requires an explicit frozen budget, secret-safe logging, and user authorization.

## 8. Paper-Freeze Acceptance Checklist

### Architecture and naming

- [ ] `Methodology.md` contains no migration labels, run status, temporary configuration, or unverified empirical result.
- [ ] Active source, config, tests, schemas, checkpoints, and fresh outputs use one versionless paper-stage identity.
- [ ] Schema versioning is documented as contract evolution, not method naming.
- [ ] The main call chain and every stage owner are represented accurately in the architecture figure and Methods text.

### Scientific contracts

- [ ] Strict paper admission is the only canonical publication profile.
- [ ] Stage 1 exits only on real traceable small data.
- [ ] Stage 2 requires executed hypothesis components and domain-relevant real data.
- [ ] The host alone records stage transitions and publication admission.
- [ ] Required artifact keys, schemas, paths, and hashes reconcile.

### Component correctness

- [ ] Structured ideation repair/discard/overflow/restart regressions pass.
- [ ] The domain taxonomy and every downstream exact-key consumer have compatible semantics.
- [ ] Retrieval and ranking names match the executable algorithms.
- [ ] Judge aggregation is replayable from captured evidence.
- [ ] Evidence packages survive relocation and reject tampering.

### End-to-end manuscript evidence

- [ ] Approved multimodal assets and visual-QA lineage are frozen.
- [ ] Claims, evidence, citations, formulas, and artifacts are linked by stable identifiers and hashes.
- [ ] Content review, compilation, page budget, render capture, PDF review, route audit, and publish gate all consume active versions.
- [ ] A fresh versionless run produces the canonical manuscript package.
- [ ] Negative controls fail at the intended owning boundary.

### AAAI evidence

- [ ] Each paper claim maps to a completed experiment, artifact, table, or figure.
- [ ] Baselines, ablations, seeds, analysis units, statistics, latency, compute, and request cost are reported.
- [ ] Cross-domain wording matches the evaluated domains and does not imply uniform specialization.
- [ ] Limitations distinguish architecture availability from empirical coverage.
- [ ] The submitted paper is generated from a frozen, reproducible, secret-safe release snapshot.

Only after this checklist is supported by immutable artifacts should the Methodology text be treated as a description of the evaluated release rather than the design contract for the release.
