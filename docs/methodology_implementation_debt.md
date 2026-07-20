# Methodology Implementation Debt Register

This register tracks places where intended scientific behavior, configuration,
runtime behavior, and paper claims do not yet coincide. It follows the current
Agent Scientist workflow and assigns every item to one primary owner region so
that later audits and changes can remain local.

This file is not a run diary and does not replace stage-owned status artifacts.
Current code, tests, configuration, and canonical run artifacts remain the
truth sources. `Methodology.md` must remain no stronger than that evidence.

## Workflow Regions

| Region | Primary ownership | Output boundary |
|---|---|---|
| `R0` | Repository, environment, and reproducibility metadata | Resolvable code/workspace identity |
| `R1` | Goal normalization, domain routing, and capability coverage | Normalized goal and domain context |
| `R2` | Literature retrieval, filtering, ranking, extraction, and benchmark grounding | Literature package and benchmark evidence bundle |
| `R3` | Hypothesis ideation, grounding, validation, debate, selection, and evolution | Selected hypothesis and hypothesis-stage evidence |
| `R4` | Host-supervised experiment validation, artifact gates, and stage FSM | Host-owned scientific stage truth and publication view |
| `R5` | Terminal closure, paper admission, and experiment-to-paper handoff | Normalized handoff with relocatable experiment evidence |
| `R6` | Paper governance, evidence packaging, claim graph, and provenance contracts | Frozen package-local paper evidence |
| `R7` | Paper artifact preparation, plotting, and non-waivable visual QA | Frozen approved figures/tables and visual-QA lineage |
| `R8` | Manuscript planning, citation grounding, writing, normalization, and content review | Promoted canonical manuscript source |
| `R9` | Compile, page budget, render/PDF review, route audit, publish gate, and terminal proof | Canonical PDF/publication status or fail-closed terminal record |

The scientific workflow direction is
`R1 -> R2 -> R3 -> R4 -> R5 -> R6 -> R7 -> R8 -> R9`. `R0` is
cross-cutting but does not own scientific decisions in any workflow region.

## Isolation Rules

1. Every debt item has exactly one primary region. Its full description appears
   only in that region.
2. A downstream region consumes an upstream output as read-only truth. If the
   interface contract itself is wrong, the contract owner receives a separate
   item; downstream code must not silently reinterpret it.
3. A cross-region umbrella is coordination-only. Before implementation, split
   it into one interface-contract item and region-local implementation items.
4. A region-local file-level plan names the existing owner files, the behavior
   affected in each file, and the tests/artifacts that prove acceptance. Files
   from read-only dependency regions do not enter that plan.
5. Prefer correcting, simplifying, or consolidating the existing primary path.
   Do not add a parallel manager, wrapper, fallback framework, duplicate schema,
   or second source of truth when the current owner can be repaired.
6. Treat downstream errors as symptoms until the earliest broken contract is
   identified. Never relax a later gate merely because an upstream step failed
   to produce its required artifact.
7. Resolved items remain in their primary region as regression knowledge. Reopen
   them when their acceptance check fails.
8. Discovery and planning are read-only. Finding a problem does not authorize
   code, configuration, prompt, test, artifact, dependency, or environment
   changes.

## Status And Evidence Rules

- `OPEN`: the intended behavior or evidence is not yet present.
- `IN_PROGRESS`: a bounded implementation or verification task is active.
- `RESOLVED`: the root cause is fixed and the stated acceptance check passes.
- `ACCEPTED_LIMITATION`: the behavior is intentional, documented, and must not
  be represented as a stronger guarantee.
- `ENVIRONMENT_BLOCKED`: resolution depends on unavailable runtime, service, or
  repository metadata rather than a local product-code change.

An item may be marked `RESOLVED` only when its acceptance criteria are covered
by an executable check or an inspectable artifact. A historical artifact is
not rewritten after a code fix; a fresh run is required when acceptance depends
on end-to-end behavior.

## Debt Index

| Region | ID | Priority | Status | Short description |
|---|---|---|---|---|
| `R0` | METH-016 | P3 | ENVIRONMENT_BLOCKED | repository commit/worktree provenance is unavailable |
| `R1` | METH-009 | P2 | ACCEPTED_LIMITATION | cross-domain specialization and validation are uneven |
| `R1` | METH-019 | P1 | RESOLVED | malformed typed routing fields can crash the full workflow |
| `R1` | METH-020 | P2 | RESOLVED | non-English deterministic fallback loses routing-contract semantics |
| `R1` | METH-021 | P2 | RESOLVED | checkpoint promotion drops the complete routing context |
| `R1` | METH-022 | P1 | OPEN | the active mixed-granularity catalog does not implement the target fifteen top-level domains |
| `R2` | METH-001 | P1 | RESOLVED | BM25/TF-IDF weights were discarded by rank-only RRF |
| `R2` | METH-002 | P1 | RESOLVED | active retrieval paths bypassed configured weights |
| `R2` | METH-014 | P2 | OPEN | `dense` retrieval is TF-IDF, not vector retrieval |
| `R2` | METH-015 | P2 | OPEN | strict keyword filtering covers only selected domains |
| `R3` | METH-003 | P1 | RESOLVED | judge tie-break trusted model-reported weighted scores |
| `R3` | METH-010 | P3 | OPEN | external multi-model voting and runoff lack live evidence |
| `R3` | METH-017 | P1 | OPEN | `task_mismatch` can discard slots before host repair |
| `R3` | METH-018 | P1 | OPEN | high-overlap rescue and hard-discard boundaries have drifted |
| `R4` | - | - | - | no confirmed region-local debt registered yet |
| `R5` | METH-013 | P2 | OPEN | copied closure records retain stale absolute source paths |
| `R6` | METH-005 | P1 | RESOLVED | governance exemplar fixture violated discovery policy |
| `R6` | METH-008 | P2 | OPEN | package-local `grounded` is weaker than full provenance |
| `R6` | METH-012 | P2 | OPEN | optional structured-metrics lineage is incomplete |
| `R7` | METH-007 | P1 | OPEN | preserved paper attempt is blocked by method-visual QA |
| `R8` | METH-004 | P1 | RESOLVED | paper light-review variable drift broke publish tests |
| `R9` | METH-006 | P0 | OPEN | no observed canonical end-to-end paper V2 success |
| `R9` | METH-011 | P2 | RESOLVED | paper design text disagreed on the page target |

## R0 - Repository, Environment, And Reproducibility Metadata

### Region Boundary

- Owns: revision identity, worktree state, environment snapshot, and the link
  between code and generated artifacts.
- Output contract: resolvable repository/environment identity, never scientific
  stage truth.
- Must not own: domain, retrieval, hypothesis, experiment, or publication
  decisions.

### Region Audit Focus

- Verify commit/worktree identity before claiming code-to-artifact
  reproducibility.
- Separate repository metadata failures from product-code failures.
- Do not fabricate commit IDs, clean-state claims, environments, model versions,
  hardware, or commands when the workspace cannot provide them.

### METH-016 [P3, ENVIRONMENT_BLOCKED] - Repository provenance is unavailable

- Intended behavior: experiment and paper artifacts can name a resolvable commit
  and worktree state.
- Current evidence: `.git` is not a usable repository metadata directory in the
  audited workspace, so commit and cleanliness cannot be verified locally.
- Impact: code/artifact correspondence is path- and hash-based rather than
  commit-based for this snapshot.
- Modification boundary: repository/workspace setup and run-manifest provenance
  capture only.
- Read-only dependencies: all product regions.
- Explicit non-goals: changing product logic or fabricating a commit identifier.
- Acceptance criteria: restore or use a valid checkout and record a commit plus
  dirty-state policy in new run manifests.

## R1 - Goal Normalization, Domain Routing, And Capability Coverage

### Region Boundary

- Owns: objective normalization, language detection, domain-key selection,
  domain context, search keywords, and truthful capability coverage metadata.
- Input: the user's natural-language scientific objective.
- Output contract: normalized goal and domain context consumed read-only by
  `R2`, `R3`, and `R4`.
- Must not own: retrieval ranking, hypothesis scientific grounding, experiment
  stage truth, or publication decisions.
- Read first: `docs/agent_scientist_overview.md` and current routing symbols and
  tests discovered through CodeGraph.

### Region Audit Focus

- Confirm deterministic fallback and invalid-label handling.
- Distinguish a routable domain from a domain with dedicated grounding,
  validators, datasets, and end-to-end evidence.
- Compare full-workflow and direct-component entry paths for domain-context
  drift.
- Treat cross-domain maturity as a coverage matrix, not a boolean genericity
  claim.

### METH-009 [P2, ACCEPTED_LIMITATION] - Uneven domain specialization and empirical coverage

- Primary region: `R1`.
- Confidence: high.
- Intended behavior: R1 maintains one truthful capability-coverage view that
  distinguishes routability, generic downstream reachability, dedicated
  hypothesis grounding, dedicated benchmark support, experiment evidence, and
  observed paper attempts. A routing label must not imply equal specialization
  or evidence, and dynamic R3/R4/R9 evidence must not be copied into every
  per-request routing payload as if it were static catalog metadata.
- Actual behavior: `DomainAdapter.DOMAIN_CONFIG` exposes fifteen legacy
  mixed-granularity domains plus `unknown`, while
  `core/hypothesis_domain_packs.py::_DOMAIN_PACKS` registers only
  `protein_structure`. Dedicated benchmark-profile overrides exist only for
  four legacy keys. The preserved experiment and paper-attempt evidence is
  protein-specific. No production consumer reads `capability_coverage`, and
  `get_domain_context()` is propagated through workflow checkpoints and paper
  metadata, so adding cross-region evidence there would create an unconsumed,
  easily stale second truth.
- Earliest divergence: routing membership and capability maturity are different
  facts with different owners, but the previous file-level proposal attempted
  to colocate both in the per-request routing catalog.
- Downstream symptom: the project can count labels, dedicated packs, profiles,
  or historical attempts separately, but cannot honestly summarize them as one
  capability claim without an evidence audit; a static runtime field would
  overstate authority and drift when downstream code or artifacts change.
- Evidence: `agents/domain_adapter.py::DomainAdapter.DOMAIN_CONFIG`,
  `agents/domain_adapter.py::DOMAIN_KEYWORDS`,
  `agents/domain_adapter.py::get_domain_context()`,
  `core/hypothesis_domain_packs.py::_DOMAIN_PACKS`,
  `core/benchmark_profiles.py::DOMAIN_PROFILE_OVERRIDES`, the preserved
  `protein_structure_20260508_015337` checkpoint/paper-attempt artifacts, and
  `tests/test_domain_catalog_consistency.py`. Current literal inspection found
  no production or test consumer for `capability_coverage`.
- First-principles root cause: the earlier plan confused an audit projection
  over several authoritative owners with runtime routing state. Routing state
  belongs at the R1 producer seam; capability evidence remains owned by the
  region or artifact that proves it.
- Impact: `domain-routable` is supported, while `equally validated across AI4S`
  is not. The target fifteen top-level labels are not yet active, so no target
  top-level domain may currently be marked routable.
- Modification boundary: `R1` owns one evidence-backed coverage audit view in
  this register. It does not add a runtime field until a concrete machine
  consumer and refresh rule are defined.
- Read-only dependencies: `R3` domain packs, `R4` experiment evidence, and `R9`
  terminal paper evidence.
- Explicit non-goals: adding a runtime `capability_coverage` field without a
  consumer, adding hypothesis packs, experiment validators, datasets, or paper
  behavior through this umbrella item, or promoting one legacy subdomain's
  evidence to an entire top-level domain.
- Accepted-limitation rationale: uneven specialization is an observed and
  intentionally disclosed project state, not a defect that R1 can close by
  adding routing code. The current matrix is accurate at the audited snapshot,
  every positive or legacy-only claim names an inspectable owner/artifact, and
  no duplicate runtime coverage matrix exists.
- Continuing acceptance criteria: this single matrix is updated from
  inspectable current owners/artifacts whenever a capability claim changes;
  target-label routability changes only after METH-022 is implemented and its
  activation prerequisites pass; no runtime/domain-context matrix is added
  without a separately proven consumer. A stale or overstated matrix reopens
  this item, while ordinary future capability growth does not make the accepted
  limitation a routing implementation blocker.
- Decomposition rule: create separate region-local items in `R3` or `R4` before
  implementing a new domain capability; link them with
  `Related umbrella: METH-009`.

Coverage status vocabulary used below:

- `active`: the target routing label is currently available at the R1 producer.
- `not_active`: the target top-level routing label is not currently emitted.
- `generic_only`: only the safe generic path is applicable; no dedicated
  capability is implied.
- `unverified`: no end-to-end generic-support evidence exists for that target
  label.
- `legacy_subdomain_only`: a dedicated legacy capability exists for a narrower
  key and must not be promoted to the whole top-level domain.
- `not_observed`: no inspected artifact proves the state.
- `legacy_failed_attempt`: a narrower legacy domain has an observed paper
  attempt, but it did not reach canonical publication success.

| Target top-level domain | Routable now | Generic downstream support | Dedicated hypothesis grounding | Dedicated benchmark support | Experiment-validated | Paper-attempt observed | Current evidence ceiling |
|---|---|---|---|---|---|---|---|
| `ai4bio` | `not_active` | `unverified` | `legacy_subdomain_only` | `legacy_subdomain_only` | `legacy_subdomain_only` | `legacy_failed_attempt` | Protein-structure-only legacy specialization/evidence cannot represent all AI4Bio. |
| `ai4chem` | `not_active` | `unverified` | `not_observed` | `legacy_subdomain_only` | `not_observed` | `not_observed` | A legacy drug-design benchmark profile is narrower than AI4Chem. |
| `ai4materials` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | Legacy routing context is not target-domain validation. |
| `ai4physics` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4climate` | `not_active` | `unverified` | `not_observed` | `legacy_subdomain_only` | `not_observed` | `not_observed` | A legacy climate-modeling profile is narrower than complete AI4Climate support. |
| `ai4energy` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4math` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | Legacy mathematical routing is not dedicated downstream evidence. |
| `ai4robotics` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4engineering` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4medicine` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4neuroscience` | `not_active` | `unverified` | `not_observed` | `legacy_subdomain_only` | `not_observed` | `not_observed` | A legacy neuroscience profile does not prove complete target-domain support. |
| `ai4astronomy` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | Legacy astronomy routing is not target-label validation. |
| `ai4geoscience` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | Legacy seismology routing is narrower than AI4Geoscience. |
| `ai4ocean` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `ai4agriculture` | `not_active` | `unverified` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | No target-label evidence inspected. |
| `unknown` | `active` | `generic_only` | `not_observed` | `not_observed` | `not_observed` | `not_observed` | Safety fallback only; never evidence of domain capability. |

| Existing file | Existing owner/symbol | Minimal future change | Why this file must change | Acceptance test/artifact |
|---|---|---|---|---|
| `docs/methodology_implementation_debt.md` | `METH-009` coverage matrix | Keep the one canonical audit matrix here and update only from current owner symbols and inspectable artifacts; do not inject it into `domain_context`. | METH-009 is a coordination umbrella, while production capability facts remain owned by R3/R4/R9. This preserves locality without creating a second runtime truth. | A region audit can resolve every non-`not_observed` cell to a named current symbol or artifact and finds no competing active coverage matrix. |

### METH-019 [P1, RESOLVED] - Malformed typed routing fields can crash the full workflow

- Primary region: `R1`.
- Confidence: high.
- Intended behavior: `DomainAdapter.identify_and_translate()` returns the typed
  JSON routing contract described by its prompt and `Methodology.md`; invalid or
  unusable model output takes the deterministic fallback, and an invalid domain
  label becomes `unknown`.
- Pre-resolution behavior: after JSON parsing, only `domain_key` membership was checked.
  `goal`, `detected_language`, `domain_keywords`, and `search_keywords` are
  accepted with arbitrary types or explicit `null`. A valid JSON response with
  `domain_key="catalysis"` and `search_keywords=null` returns `None`; the active
  full-workflow path then evaluates `search_keywords[:60]` and raises
  `TypeError` before the domain checkpoint is written.
- Earliest divergence: `agents/domain_adapter.py::identify_and_translate()`
  constructs and returns the routing payload without validating the complete
  producer contract at the R1 owner seam.
- Downstream symptom: `DiscoveryWorkflow.run()` can fail during domain-result
  reporting or propagate incoherent metadata even though the response was
  syntactically valid JSON.
- Evidence: `agents/domain_adapter.py::identify_and_translate()` lines handling
  `result.get(...)`; `workflows/discovery_loop.py::DiscoveryWorkflow.run()` at
  the `search_keywords[:60]` use; and `tests/test_domain_adapter_fallback.py`,
  which covers empty and non-JSON responses but not typed-field violations. A
  local no-service stub returning JSON with `search_keywords: null` reproduced
  `TypeError: 'NoneType' object is not subscriptable`.
- First-principles root cause: syntactic JSON parsing is treated as semantic
  contract validation, leaving the first type assumption to downstream code.
- Impact: one malformed model field can abort a full run before checkpointing;
  other wrong-typed fields can corrupt routing metadata and later artifacts.
- Modification boundary: the existing `DomainAdapter.identify_and_translate()`
  normalization/validation branch only.
- Read-only dependencies: `DiscoveryWorkflow` and all `R2-R9` consumers remain
  read-only for this item.
- Explicit non-goals: changing the LLM provider, adding a second schema layer,
  weakening invalid-label-to-`unknown`, or patching downstream slices and
  consumers to tolerate arbitrary producer output.
- Acceptance criteria: table-driven tests cover missing, empty, `null`, list,
  object, numeric, invalid-label, and valid payloads; every returned payload has
  the canonical field types, preserves `user_goal`, and invokes deterministic
  fallback once when the model payload is unusable.
- Resolution: `DomainAdapter.identify_and_translate()` now validates the complete
  model-produced routing object at the producer seam. Non-object JSON, missing,
  empty, `null`, list, object, or numeric contract fields take the existing
  deterministic fallback once; legal labels are normalized to canonical key
  formatting before membership validation. No downstream tolerance layer or
  duplicate schema was added.
- Verification: `tests/test_domain_adapter_fallback.py` covers malformed typed
  objects, invalid labels, a valid typed control, and the existing parse/empty
  fallback paths. The broader R1 regression set passes with external calls
  stubbed or disabled.
- File-level change list: implemented.

| Existing file | Existing owner/symbol | Minimal future change | Why this file must change | Acceptance test/artifact |
|---|---|---|---|---|
| `agents/domain_adapter.py` | `DomainAdapter.identify_and_translate()` | Validate and normalize all routing fields in the existing return branch; route unusable typed payloads through the existing deterministic fallback once. | This is the earliest producer seam and fixing it once protects every caller without downstream tolerance code. | A stubbed malformed JSON-object matrix always returns a canonical payload and never raises in the full-workflow field uses. |
| `tests/test_domain_adapter_fallback.py` | `identify_and_translate` fallback tests | Extend the existing stub tests with wrong-type, explicit-null, missing-field, invalid-label, and valid-control cases. | The current tests prove parse failure fallback only and allow semantically invalid JSON objects to pass. | Parameterized tests assert one LLM call, exact canonical types, original-goal preservation, and deterministic fallback behavior. |

### METH-020 [P2, RESOLVED] - Non-English deterministic fallback loses routing-contract semantics

- Primary region: `R1`.
- Confidence: high.
- Intended behavior: the primary LLM path preserves the exact original
  objective, reports language, produces a professional English normalization,
  and selects a legal domain. When that path is unavailable, deterministic
  fallback must return a canonical typed payload and degrade honestly; it must
  not pretend that arbitrary-language translation or reliable classification
  occurred.
- Pre-resolution behavior: `_deterministic_identify_translate()` always emitted
  `detected_language="Unknown"`, copies the original text unchanged into both
  `goal` and `search_keywords`, and matches against English-only catalog keyword
  lists. In a no-service stub reproduction, a Chinese catalysis objective with
  an unparsable model response became `domain_key="unknown"`, retained the
  untranslated goal, and reported `Unknown` language.
- Earliest divergence: the fallback exposes the same interface as the LLM
  normalizer while implementing only substring routing and raw-text copying.
- Downstream symptom: non-English fallback queries remain untranslated, the
  configured domain becomes unreachable without shared acronyms or English
  tokens, and downstream code can mistake raw original text for a normalized
  English goal.
- Evidence: `agents/domain_adapter.py::DOMAIN_KEYWORDS`,
  `DomainAdapter._keyword_match()`, and
  `DomainAdapter._deterministic_identify_translate()`; all 15 fallback key sets
  align with the catalog, but their terms are English/domain acronyms. Existing
  `tests/test_domain_adapter_fallback.py` exercises English inputs only.
- First-principles root cause: an offline deterministic matcher cannot provide
  general translation. The implementation nevertheless used one return shape
  without preserving the semantic difference between successful model
  normalization and safety fallback.
- Impact: R1 can overstate normalization completeness and can force a weak
  domain guess from incomplete evidence.
- Modification boundary: the existing deterministic return and broad-cue
  matching logic inside `DomainAdapter` only. No new persistent status field is
  justified until a real consumer and finite state semantics are defined.
- Read-only dependencies: retrieval, hypothesis, experiment, and paper consumers
  remain unchanged and continue to consume the canonical R1 payload.
- Explicit non-goals: adding an external translation service, promising complete
  multilingual vocabulary coverage, changing retrieval ranking/source policy,
  adding question-specific multilingual aliases, adding a parallel
  router/fallback framework, or persisting `goal_normalization_status` without a
  consumer.
- Acceptance criteria: offline tests preserve exact `user_goal`, always return
  canonical field types, classify only when broad catalog evidence is explicit,
  return `unknown` for ambiguous/cross-domain/non-English-without-reliable-cue
  inputs, and never assert that unchanged fallback text is a successful English
  normalization. Documentation must describe fallback as degraded safety
  behavior rather than equivalent translation.
- Resolution: the existing catalog matcher no longer uses hidden priority
  weighting to force a winner. Equal top evidence now degrades to `unknown`, and
  unusable primary-path payloads still enter one deterministic safety path. The
  fallback preserves exact original text and its existing `Unknown` language
  value; `Methodology.md` and the repository overview now state explicitly that
  this is degraded routing, not successful translation or language detection.
  No task-level aliases, multilingual test-task phrases, external translator, or
  new persistent status field was added.
- Verification: offline tests cover ambiguous cross-domain evidence,
  non-English input without reliable catalog cues, exact original-text
  preservation, canonical field types, and a valid primary-path control.
- File-level change list: implemented.

| Existing file | Existing owner/symbol | Minimal future change | Why this file must change | Acceptance test/artifact |
|---|---|---|---|---|
| `agents/domain_adapter.py` | `_keyword_match()`, `_deterministic_identify_translate()` | Keep one catalog-owned broad-cue matcher, preserve exact original text, return `unknown` when evidence is weak, and make the fallback payload canonical without claiming successful translation. Do not add task-level or hidden-test aliases. | This is the existing safety-path implementation and the earliest place the semantic overclaim occurs. | Offline ambiguous, cross-domain, acronym, and non-English synthetic cases return canonical types and never invent a translated goal. |
| `tests/test_domain_adapter_fallback.py` | deterministic fallback tests | Add non-English-without-reliable-cue, ambiguous multi-domain, acronym, original-text preservation, and canonical-type cases using unrelated synthetic goals. | Existing tests cover English parse failures only and cannot detect false translation or forced routing. | No-service tests assert exact `user_goal`, safe `unknown` behavior, canonical strings, and one fallback invocation. |
| `Methodology.md` | `Goal Normalization and Domain Routing` | After the code contract passes, distinguish successful LLM-produced English normalization from deterministic degraded fallback that may preserve original text and return `unknown`. | The current methodology defines `g` as professional English normalization without limiting that claim on the fallback path. | A code/document audit finds no statement that deterministic fallback performs equivalent translation. |
| `docs/agent_scientist_overview.md` | `Workflow Data Flow` | After the code contract passes, document primary and degraded fallback return semantics separately. | The current overview describes the return value as translated/normalized English without a fallback qualification. | The overview names exact preserved fields and the degraded capability ceiling without adding a new runtime status field. |

### METH-021 [P2, RESOLVED] - Checkpoint promotion drops the complete routing context

- Primary region: `R1`.
- Confidence: high.
- Intended behavior: the R1 routing context remains coherent across checkpoint,
  resume, fresh-experiment seeding, and later workflow stages: original goal,
  normalized goal, domain key, domain context, domain/search keywords, and
  detected language describe the same request. Reusing one workflow instance
  must not carry the prior request's routing state into a new run.
- Pre-resolution behavior: `ExperimentCheckpoint.save_checkpoint()` writes the payload
  supplied by its caller and is not the first loss point. The workflow's
  literature and hypothesis checkpoint producers rebuild narrower dictionaries;
  the experiment checkpoint builder preserves `domain` but not the rest of the
  R1 projection; and fresh seed copying omits `domain_key`, `domain_context`,
  `domain_keywords`, and `detected_language`. In addition,
  `DiscoveryWorkflow.run()` does not reset `current_domain_info`, and the
  experiment/paper skip-literature resume branch updates `current_domain`
  without restoring `current_domain_info`. `_current_domain_payload()` then
  prefers the stale dictionary over the newly loaded domain.
- Earliest divergence: workflow-owned checkpoint producers omit the existing
  `_current_domain_payload()` projection, and run-owned routing state is not
  reset/restored at every active entry branch.
- Downstream symptom: resumed runs can retain the correct domain label while
  silently losing the language and keyword evidence that produced it. On a
  reused workflow instance, a new checkpoint domain can be recombined with the
  previous request's goal, keywords, context, and domain key, then written into
  later checkpoint or paper metadata.
- Evidence: `core/checkpoint.py::ExperimentCheckpoint.save_checkpoint()` and
  `_build_fresh_experiment_seed_data()`;
  `workflows/discovery_loop.py::DiscoveryWorkflow.run()`,
  `_current_domain_payload()`, and
  `_restore_current_domain_info_from_checkpoint_payload()`; and
  `agents/experiment_coordinator.py::build_experiment_checkpoint_payload()` as a
  read-only downstream builder. Local no-service reproduction showed
  `_current_domain_payload()` returning an old `protein_structure` goal/domain
  after `current_domain` had been set to `catalysis`; fresh seed inspection kept
  only `domain`, `goal`, `hypothesis`, `search_keywords`, and `user_goal` from a
  complete routing payload.
- First-principles root cause: one routing truth exists in live workflow state,
  but stage producers manually reconstruct overlapping subsets of it. Missing
  locality makes replace-style checkpoint serialization expose omissions, while
  mutable instance state supplies stale values when restoration is skipped.
- Impact: resume and fresh direct-experiment entry are less traceable and can
  mix a surviving or new domain key with missing or previous-request metadata.
- Modification boundary: the existing `DiscoveryWorkflow._current_domain_payload()`
  projection, run-start/reset and restore branches, workflow-owned checkpoint
  writes, and fresh seed field preservation. `save_checkpoint()` keeps its
  replace semantics; stage-schema changes require separate evidence and are not
  part of the minimum fix.
- Read-only dependencies: R2 literature payloads, R3 hypothesis algorithms, R4
  experiment coordinator/backend, and R5-R9 paper consumers.
- Explicit non-goals: changing stage decisions, merging arbitrary checkpoint
  payloads globally, changing `save_checkpoint()` to merge, modifying R3/R4
  algorithms, adding a second state object, or borrowing missing legacy fields
  from the current workflow instance.
- Acceptance criteria: a full routing payload survives domain -> literature ->
  hypothesis -> experiment checkpoint promotion, normal resume, fresh experiment
  seed creation, direct experiment/paper resume, and two different goals run on
  the same workflow instance without domain/goal/metadata drift. Legacy
  incomplete checkpoints degrade from their own data only and never borrow
  state from a previous run instance.
- Resolution: `DiscoveryWorkflow.run()` now clears run-owned routing state before
  reading a new request, restores the complete routing projection in active
  resume branches that skip domain identification or literature retrieval, and
  reuses `_current_domain_payload()` for domain, literature, hypothesis,
  experiment, and paper-bearing checkpoint writes. Fresh experiment seed
  creation copies the same routing fields while retaining replace semantics and
  excluding prior execution/paper state. The logic remains in the existing
  workflow and checkpoint owners; no second state object or merge framework was
  introduced.
- Verification: regressions cover consecutive-run stale-state reset, complete
  literature checkpoint projection, direct experiment/paper resume, fresh-seed
  preservation, and the interactive fresh-experiment entry. Static inspection
  confirms that the same projection is merged at the hypothesis, experiment,
  and paper checkpoint write seams without changing downstream stage logic. The
  complete R1 routing fields remain mutually coherent in captured payloads.
- File-level change list: implemented.

| Existing file | Existing owner/symbol | Minimal future change | Why this file must change | Acceptance test/artifact |
|---|---|---|---|---|
| `workflows/discovery_loop.py` | `run()`, `_current_domain_payload()`, `_restore_current_domain_info_from_checkpoint_payload()`, and workflow-owned checkpoint writes | Reset run-owned routing state before reading the new request; restore it explicitly in every branch that skips domain identification; merge the existing canonical projection into every R1-bearing literature, hypothesis, experiment, and paper checkpoint payload. Keep the logic in the existing functions. | This module owns live routing state and the narrow producer dictionaries that currently discard or recombine it. | One workflow regression promotes a complete projection through all stages, resumes experiment/paper directly, and runs two different domains on one instance without stale-field reuse. |
| `core/checkpoint.py` | `_build_fresh_experiment_seed_data()` | Copy the same complete R1 projection when preparing a fresh experiment seed while continuing to exclude old execution, final-closure, and paper state. Do not change `save_checkpoint()` replace semantics. | Fresh direct-experiment entry independently drops routing fields before the new run begins. | Fresh-seed regression preserves the complete routing projection and proves that prior experiment/paper state is absent. |
| `tests/test_discovery_workflow_preflight.py` | checkpoint restore/resume tests | Exercise the real producer chain, same-instance consecutive runs, direct experiment/paper skip branches, and legacy incomplete checkpoints. | Current tests restore hand-built complete payloads and do not expose producer loss or stale instance state. | Tests fail on any goal/domain/context/keyword/language mismatch or prior-run borrowing. |
| `tests/test_checkpoint_fresh_experiment_seed.py` | fresh experiment seed tests | Add complete routing fields to the source fixture and assert exact preservation plus old-state removal. | Existing assertions prove only that selected old experiment fields are stripped. | Seed artifact contains only allowed upstream data and the complete canonical R1 projection. |
| `tests/test_main_experiment_stage_entry.py` | interactive fresh-experiment entry | Assert that the real menu/direct-entry path creates and forwards a fresh seed with complete R1 routing context. | Helper-only tests do not prove the active entry preserves the contract. | Captured entry payload matches the source routing projection and contains no prior experiment state. |

### METH-022 [P1, OPEN] - Active routing taxonomy does not implement the target fifteen top-level domains

- Primary region: `R1`.
- Confidence: high.
- Intended behavior: the production routing interface emits exactly the target
  top-level keys `ai4bio`, `ai4chem`, `ai4materials`, `ai4physics`,
  `ai4climate`, `ai4energy`, `ai4math`, `ai4robotics`, `ai4engineering`,
  `ai4medicine`, `ai4neuroscience`, `ai4astronomy`, `ai4geoscience`,
  `ai4ocean`, `ai4agriculture`, plus internal `unknown`. The LLM classifies the
  runtime normalized goal using broad domain descriptions. Hidden evaluation
  tasks are not encoded as labels, aliases, fixtures, prompts, or task keys.
- Actual behavior: `DomainAdapter.DOMAIN_CONFIG`, `DOMAIN_KEYWORDS`, and the
  active prompts use fifteen legacy mixed-granularity keys such as
  `protein_structure`, `mrna_lnp`, `drug_design`, `catalysis`, and
  `fluid_dynamics`. `tests/test_domain_catalog_consistency.py` requires the
  separate R1 keyword table and R2 fallback table to equal that legacy catalog.
  Runtime inspection returned none of the target top-level keys.
- Earliest divergence: the canonical routing-label interface in
  `DomainAdapter` is still the legacy taxonomy and repeats its label truth in
  hard-coded prompt text and keyword tables.
- Downstream symptom: the system cannot return the requested top-level labels.
  Conversely, replacing only the catalog immediately makes exact-key R3/R4 and
  paper specializations unreachable or sends them through protein defaults.
- Evidence: `agents/domain_adapter.py::DomainAdapter.DOMAIN_CONFIG`,
  `DOMAIN_KEYWORDS`, `identify_domain()`, `identify_and_translate()`,
  `tests/test_domain_catalog_consistency.py`, and current runtime catalog
  inspection. Read-only impact evidence includes
  `core/hypothesis_domain_packs.py::_DOMAIN_PACKS`,
  `core/benchmark_profiles.py::DOMAIN_PROFILE_OVERRIDES`,
  `agents/experiment_coordinator.py` domain defaults,
  `agents/codex_experiment_agent.py` checkpoint fallback,
  `core/dataset_selector.py` protein fallback, and paper-domain string checks.
- First-principles root cause: one overloaded `domain` string evolved into both
  a user-facing routing category and a downstream specialization selector.
  Changing its granularity is therefore an interface migration, not a catalog
  text edit. Duplicate active label lists make the migration non-local.
- Impact: the target black-box routing evaluation cannot pass honestly, while a
  one-file switch would silently remove existing narrow specialization and
  preserve incorrect protein defaults.
- Modification boundary: R1 defines and validates the new top-level routing
  interface in the existing `DomainAdapter` and existing workflow restore seam.
  Production activation occurs only after read-only downstream owners have
  explicit compatibility items and tests; this sequencing rule is not a new
  manager, feature framework, or persistent state.
- Read-only dependencies: R2 source/filter/direct-entry behavior, R3
  specialization and benchmark selection, R4 direct experiment/dataset
  defaults, and R5-R9 paper specialization.
- Explicit non-goals: landing or listing the hidden per-domain tasks, adding
  `task_key` or a subdomain registry, globally mapping `ai4bio` to
  `protein_structure`, automatically deriving R2 whitelists from routing cues,
  bulk-renaming datasets/checkpoints/artifact IDs, or modifying downstream
  files under this R1 item.
- Acceptance criteria: the canonical R1 catalog contains exactly the fifteen
  target keys plus `unknown`; active LLM prompts and legal-label validation are
  derived from that catalog; deterministic fallback uses broad non-task cues and
  returns `unknown` on ambiguity; repository tests contain no hidden-task or
  persistent task-level registry; legacy checkpoint values are normalized only
  when an existing R1 seam can do so unambiguously; and new labels are not
  production-enabled until every active R2-R9 exact-key consumer has a
  region-owned compatibility decision and the required checks pass.
- Activation rule: implement downstream compatibility first and switch the R1
  production catalog last in the same coordinated release. A downstream region
  may explicitly accept generic behavior where that is truthful; it must not
  silently retain a legacy exact-key assumption. Do not add a second catalog or
  a long-lived feature flag merely to stage the migration.

Legacy-input normalization oracle:

- Normalize input by trimming whitespace, lowercasing, and converting internal
  spaces/hyphens to single underscores.
- Current target keys and `unknown` pass through unchanged.
- The mapping below applies only while reading legacy routing input. It is not
  an active catalog, is not included in prompts/fallback cues, and does not
  select a dedicated pack, benchmark, dataset, validator, or paper path.
- An empty, illegal, or explicitly ambiguous legacy value returns `unknown`.

| Public legacy routing input | Canonical top-level output | Decision basis |
|---|---|---|
| `protein_structure` | `ai4bio` | Narrow biology routing category; does not imply that all AI4Bio uses protein specialization. |
| `mathematical_discovery` | `ai4math` | Unique target parent in the approved taxonomy. |
| `materials_design` | `ai4materials` | Unique target parent by the legacy category's stated materials scope. |
| `computational_chemistry` | `ai4chem` | Unique target parent by the legacy category's stated chemistry scope. |
| `quantum_ml` | `ai4physics` | Unique available target parent for the legacy quantum-physics routing category. |
| `climate_modeling` | `ai4climate` | Unique target parent in the approved taxonomy. |
| `neuroscience` | `ai4neuroscience` | Direct target-parent correspondence. |
| `astronomy` | `ai4astronomy` | Direct target-parent correspondence. |
| `seismology` | `ai4geoscience` | Narrow geoscience routing category. |
| `mrna_lnp` | `unknown` | Ambiguous between biology and medicine. |
| `molecular_dynamics` | `unknown` | Ambiguous across biology, chemistry, materials, and physics. |
| `drug_design` | `unknown` | Ambiguous between chemistry and medicine. |
| `catalysis` | `unknown` | Ambiguous across chemistry, materials, and energy. |
| `fluid_dynamics` | `unknown` | Ambiguous across physics, engineering, climate, and ocean science. |
| `electronics` | `unknown` | Ambiguous across engineering, physics, and materials. |

Migration-checklist status vocabulary:

- `ready`: the decision and acceptance check are complete.
- `accepted_no_change`: current behavior is explicitly retained and tested.
- `pending_region_item`: a region-local debt/decision and acceptance check are
  still required; this row blocks production taxonomy activation.
- `pending_r1`: the R1 implementation or regression is not yet complete.

Finite compatibility checklist for production activation:

| Region | Existing owner/symbol | Exact-key dependency or stable identifier | Required compatibility decision | Acceptance test/artifact | Region-local debt | Status |
|---|---|---|---|---|---|---|
| `R1` | `agents/domain_adapter.py::DOMAIN_CONFIG`, routing prompts, `_keyword_match()`, `identify_and_translate()` | Active routing labels and prompt/legal-label truth | Switch to the exact target catalog only after every blocking row below is closed. | Exact 15+`unknown` catalog/prompt/fallback tests. | `METH-022` | `pending_r1` |
| `R1` | `workflows/discovery_loop.py::run()`, `_restore_current_domain_info_from_checkpoint_payload()`, `_current_domain_payload()` | Per-run routing state and complete checkpoint projection | Reset before each run, restore from checkpoint-owned data, and re-emit the complete current routing projection without borrowing prior instance state. | Consecutive-run, direct experiment/paper resume, stage projection, and fresh-seed regressions. | `METH-021` | `ready` |
| `R1` | `workflows/discovery_loop.py::_restore_current_domain_info_from_checkpoint_payload()`, `_current_domain_payload()` | Legacy checkpoint taxonomy input and future canonical top-level re-emission | Apply the normalization oracle only as part of the coordinated taxonomy activation; never select narrow specialization from the broad mapped key. | Legacy table-driven normalization plus exact canonical checkpoint serialization after activation. | `METH-022` | `pending_r1` |
| `R1` | `core/prompts.py::PromptBuilder.domain_identify()` | Stale legacy label list, no repository caller found | Keep outside the completion gate unless a caller appears; deletion/delegation is optional cleanup. | CodeGraph repository caller count remains zero, or a discovered caller gets an explicit migration decision. | none required while inactive | `accepted_no_change` |
| `R2` | `agents/librarian.py::_configure_domain_state_for_search()` | Direct-entry inference can overwrite an explicit upstream domain | Separate explicit canonical input from per-call inference and mutable prior state. | Full-workflow explicit-domain preservation plus two consecutive direct calls. | new R2 item required | `pending_region_item` |
| `R2` | `agents/domain_keywords.py` | `FALLBACK_DOMAIN_KEYWORDS` is a second routing table; whitelist is partial retrieval policy | Delegate/delete direct routing truth while retaining evidence-backed partial whitelist ownership. | Direct librarian and keyword-filter policy regressions. | new R2 item required | `pending_region_item` |
| `R2` | `agents/literature_connectors.py::EUROPE_PMC_DOMAIN_ALLOWLIST` | Source eligibility uses legacy exact keys | Decide target-key eligibility without deriving it mechanically from the R1 catalog. | Source-policy tests for allowed and disallowed target domains. | new R2 item required | `pending_region_item` |
| `R2` | `core/domain_relevance.py` | Retrieval relevance rules use legacy exact keys | Retain only evidence-backed target rules; uncovered targets use documented generic behavior. | Positive/hard-negative retrieval fixtures. | new R2 item required | `pending_region_item` |
| `R3` | `agents/domain_adapter.py::SCIENTIFIC_LENS_LIBRARY`, `select_scientific_lens()` | Protein-only legacy exact-key specialization inside the physical R1 file | Decide generic default versus runtime-evidence-based narrow selection; never map all `ai4bio` to protein. | Protein-evidence and non-protein-AI4Bio lens tests. | new R3 item required | `pending_region_item` |
| `R3` | `agents/domain_adapter.py::CRITIC_PERSPECTIVES`, `get_critic_perspective()` | Several legacy keys select specialized critique text | Define target-key generic/specialized decisions explicitly. | Domain-perspective selection tests. | new R3 item required | `pending_region_item` |
| `R3` | `core/memory.py::FindingsMemory._entry_matches()` | Domain history reuse requires exact equality | Decide whether broad target domains may reuse narrow legacy memory; default must prevent cross-task contamination. | Broad-to-narrow and exact-target memory isolation tests. | new R3 item required | `pending_region_item` |
| `R3` | `core/hypothesis_domain_packs.py::resolve_hypothesis_domain_pack()` | `protein_structure` is the only dedicated pack selector | Preserve legacy capability ID and select narrow behavior only from existing runtime evidence, otherwise generic. | Generic AI4Bio, evidence-backed protein, and legacy direct cases. | new R3 item required | `pending_region_item` |
| `R3` | `core/benchmark_profiles.py`, `agents/benchmark_context_builder.py` | Dedicated profiles/task defaults use legacy keys | Separate broad routing profile from narrow benchmark specialization. | Broad/generic versus dedicated protocol tests. | new R3 item required | `pending_region_item` |
| `R3` | `agents/judge.py::domain_weights` | Legacy keys select judge weights | Define target weights or explicitly use generic weights; do not copy narrow-task weights blindly. | Deterministic weight-selection tests. | new R3 item required | `pending_region_item` |
| `R4` | `agents/experiment_coordinator.py`, `agents/experiment_backend_factory.py`, `agents/codex_experiment_agent.py` | Missing domain defaults and resume fallback use `protein_structure` | Use `unknown` for missing routing category while preserving explicit legacy artifact/capability IDs. | Direct, backend, and resume passthrough tests. | new R4 item required | `pending_region_item` |
| `R4` | `core/dataset_selector.py` | Routing default and unsupported domains select the protein pool | Unknown/non-protein fails honestly or uses an explicit generic path; stable dataset names/IDs remain unchanged. | Non-protein/unknown selection plus protein dataset regression. | new R4 item required | `pending_region_item` |
| `R4` | `core/stage1_dataset_slice.py` | Protein dataset selection IDs and fixed file names are stable artifact identifiers | Preserve unchanged; do not treat them as routing labels. | Existing fixed-slice tests continue to pass after taxonomy migration. | none if tests prove stability | `accepted_no_change` |
| `R4` | `agents/result_analyzer.py::assess_scientific_utility()` | Protein scientific assessment partly depends on `domain == "protein_structure"` | Select protein-specific metric expectations from experiment/task evidence, not the broad top-level key. | Missing-RMSD protein evidence and non-protein metric tests. | new R4 item required | `pending_region_item` |
| `R4` | `agents/experiment_objective.py` | Prompt preference names `protein_structure` as a routing selector | Base metric preference on explicit experiment/benchmark evidence. | Objective prompt/contract tests for protein and non-protein cases. | new R4 item required | `pending_region_item` |
| `R5-R9` | `core/multimodal_paper.py` protein-domain checks | Narrow paper behavior uses protein markers/domain strings | Decide from normalized goal plus experiment/benchmark evidence; do not globally alias `ai4bio`. | Protein/non-protein paper-input tests. | new owning-region item required | `pending_region_item` |
| `R5-R9` | `core/multimodal_writeup/perform_writeup.py` protein reference backfill | Reference backfill inspects domain/goal/hypothesis protein markers | Verify content-evidence triggering under new top-level labels and prevent non-protein AI4Bio backfill. | Synthetic package tests for protein and non-protein contexts. | new owning-region item required | `pending_region_item` |

Closure rule: `METH-022` cannot become `RESOLVED` and the production catalog
cannot switch while any checklist row is `pending_region_item` or `pending_r1`.
Rows owned by R2-R9 are read-only leads in this R1 review; their debt IDs and
code changes must be created in their own region reviews rather than inserted
into the R1 file-level implementation table.
- File-level change list: read-only future proposal.

| Existing file | Existing owner/symbol | Minimal future change | Why this file must change | Acceptance test/artifact |
|---|---|---|---|---|
| `agents/domain_adapter.py` | `DomainAdapter.DOMAIN_CONFIG`, `DOMAIN_KEYWORDS`, `identify_domain()`, `identify_and_translate()`, `_keyword_match()`, `get_domain_context()` | Replace the active label catalog with the exact fifteen top-level keys plus `unknown`; generate active prompt descriptions, legal labels, and broad deterministic cues from that one catalog; normalize case/format and only unambiguous legacy labels inside the existing module; keep `user_goal` exact and do not add task-level data. | This is the current canonical routing producer seam and the earliest taxonomy divergence. Concentrating label truth here provides locality and removes duplicate active lists. | Catalog tests assert the exact target set, prompt/legal-label agreement, broad-cue discipline, unknown ambiguity behavior, original-goal preservation, and absence of task-level fields. |
| `workflows/discovery_loop.py` | `_restore_current_domain_info_from_checkpoint_payload()` and `_current_domain_payload()` | Use the adapter's canonical normalization when reading legacy checkpoint domain values and emit only canonical top-level routing keys for new payloads; do not infer specialization or borrow current instance state. | Legacy checkpoint compatibility enters the active workflow here, and METH-021 already owns this restore/projection seam. | Legacy unambiguous checkpoints restore to a canonical top-level key; ambiguous/incomplete values degrade to `unknown`; new checkpoints never re-emit a legacy routing key. |
| `tests/test_domain_catalog_consistency.py` | catalog consistency tests | Replace legacy three-table key-equality assertions with exact canonical R1 catalog checks. Keep R2 whitelist/source-policy coverage partial and region-owned instead of requiring equality. | Current tests freeze duplicate legacy truth and would force R2 policy to masquerade as R1 routing coverage. | Tests fail for missing/extra target labels, duplicate active label sources, hidden task fields, or an R2 whitelist incorrectly required to cover all domains. |
| `tests/test_domain_adapter_fallback.py` | routing producer/fallback tests | Add unrelated synthetic examples for each broad top-level family, ambiguity, invalid labels, case/format normalization, and non-English degradation without embedding the hidden evaluation tasks. | Current tests exercise only the legacy English catalog and parse failures. | Every returned key belongs to the target set; ambiguous evidence returns `unknown`; fixtures contain no task registry or copied hidden prompts. |
| `tests/test_discovery_workflow_preflight.py` | legacy restore and checkpoint projection tests | Add unambiguous legacy-key normalization, ambiguous legacy degradation, and canonical re-emission cases alongside METH-021 state tests. | Unit catalog tests do not prove checkpoint/resume migration behavior. | Resume artifacts contain canonical target labels and never silently promote a narrow legacy capability to an entire top-level domain. |

## R2 - Literature Retrieval, Evidence Distillation, And Benchmark Grounding

### Region Boundary

- Owns: query construction, source eligibility, retrieval, deduplication,
  metadata repair, relevance handling, ranking, extraction, and benchmark
  evidence-bundle resolution.
- Input: normalized goal and domain context from `R1`.
- Output contract: literature/extraction package and benchmark evidence bundle
  with explicit resolution status and claim ceiling.
- Must not own: hypothesis acceptance, experiment performance, or stage truth.
- Read first: `docs/design/literature_retrieval.md`, then current librarian,
  benchmark-contract, configuration, and test symbols through CodeGraph.

### Region Audit Focus

- Trace every user-facing configuration value to its runtime consumer.
- Verify that source, deduplication, filtering, ranking, and fallback semantics
  match their names and documentation.
- Keep best-effort metadata/relevance enrichment distinct from fail-closed
  benchmark and downstream evidence contracts.
- Prevent fallback or unresolved benchmark context from becoming a measured
  result without experiment evidence.

### METH-001 [P1, RESOLVED] - Weighted RRF discarded channel weights

- Intended behavior: changing `bm25_weight` and `dense_weight` changes the
  relative contribution of BM25 and TF-IDF ranks.
- Root cause: `HybridSearcher.search()` scaled raw channel scores before
  `_reciprocal_rank_fusion()`, but fusion consumed only rank positions and
  discarded those scores.
- Resolution: fusion now applies each positive active channel weight to its
  reciprocal-rank contribution after normalizing by the mean active weight.
  Equal weights preserve the previous score scale.
- Evidence: `agents/librarian.py::_reciprocal_rank_fusion()` and
  `tests/test_methodology_algorithm_fidelity.py`.
- Acceptance criteria: conflicting BM25/TF-IDF lists reverse order when their
  weights are exchanged; equal default weights retain the prior RRF score.

### METH-002 [P1, RESOLVED] - Active retrieval paths bypassed configuration

- Intended behavior: `config.yaml::literature_search` owns the BM25, TF-IDF,
  and citation weights used by every active hybrid-search path.
- Root cause: serial and parallel call sites passed hard-coded `0.5/0.1/0.4`
  values instead of `LiteratureSearchConfig`.
- Resolution: both call sites now pass `BM25_WEIGHT`, `DENSE_WEIGHT`, and
  `CITATION_WEIGHT`. The current profile therefore uses `0.4/0.4/0.2`.
- Evidence: active search calls in `agents/librarian.py` and the parameterized
  serial/parallel regression test in
  `tests/test_methodology_algorithm_fidelity.py`.
- Acceptance criteria: monkeypatched configuration values reach the hybrid
  searcher unchanged on both paths.

### METH-014 [P2, OPEN] - The `dense` channel is TF-IDF

- Intended behavior: names, configuration, and methodology identify the
  retrieval algorithm that actually runs.
- Current behavior: `_compute_dense()` delegates to TF-IDF similarity. This is
  disclosed in `Methodology.md`, but the legacy name can still be mistaken for
  embedding-based dense retrieval.
- Impact: configuration and ablation reports are easy to mislabel.
- Modification boundary: existing `HybridSearcher`, configuration schema, and
  backward-compatible consumers within `R2`.
- Read-only dependencies: `R1` domain context and downstream literature-package
  consumers.
- Explicit non-goals: rewriting weighted RRF or weakening the regressions in
  METH-001/METH-002.
- Acceptance criteria: either migrate the surface to `tfidf` compatibly, or add
  a separately named and tested vector channel. Never change only paper wording.

### METH-015 [P2, OPEN] - Strict keyword filtering covers selected domains only

- Intended behavior: domain-aware retrieval has explicit, tested noise controls
  wherever strict filtering is claimed.
- Current behavior: deterministic routing is broad, but strict whitelist rules
  exist only for a subset of domains; other domains use an include-all fallback.
- Impact: retrieval remains source- and query-aware, but noise control is uneven.
- Modification boundary: retrieval filtering and its region-local fixtures.
- Read-only dependencies: `R1` domain labels/context.
- Explicit non-goals: changing domain identification in `R1` or treating a
  whitelist as proof of domain specialization.
- Acceptance criteria: add rules only with representative positives and hard
  negatives, and measure false-negative risk per domain.
- Truth-source rule: this file owns status/acceptance; the older
  `docs/implementation_gap_register.md` is supporting evidence, not a second
  status owner.

## R3 - Hypothesis Ideation, Grounding, Selection, And Evolution

### Region Boundary

- Owns: hypothesis-stage brief construction, slot generation, benchmark
  alignment, novelty grounding, quality validation, reflection/repair, debate,
  grafting, tournament selection, evolution, and hypothesis checkpoints.
- Input: normalized goal/domain context from `R1` and literature/benchmark
  evidence from `R2`.
- Output contract: selected hypothesis plus quality, critique, grounding,
  selection, and evolution evidence consumed by `R4`.
- Must not own: literature truth, measured performance, experiment transition,
  or publication.
- Read first: `docs/design/hypothesis_generation.md`, then current orchestration
  symbols and tests through CodeGraph.

### Region Audit Focus

- Verify slot, repair, rescue, discard, overflow, and restart ordering from
  control flow rather than prompt intent.
- Trace each quality threshold and domain weight to its deterministic consumer.
- Distinguish model-authored judgments from host-recomputed values.
- Audit fallback behavior, checkpoint completeness, and stable candidate IDs
  across debate, grafting, judge, and evolution.

### METH-003 [P1, RESOLVED] - Judge trusted self-reported weighted scores

- Intended behavior: domain weights deterministically control the score used
  after vote ties.
- Root cause: domain weights appeared in the prompt, but the parser accepted the
  model's `weighted_score` and the host averaged that untrusted derived value.
- Resolution: the host recomputes utility from novelty, soundness, feasibility,
  and impact. It accepts only complete finite non-boolean criterion values in
  `[0,10]` with valid nonnegative weights. Invalid scores do not erase valid
  votes, and boolean winners are rejected.
- Evidence: `agents/judge.py::_recompute_weighted_score()`,
  `agents/judge.py::_normalize_judge_result()`, and
  `tests/test_methodology_algorithm_fidelity.py`.
- Acceptance criteria: forged derived scores cannot alter a tied vote and
  malformed criteria cannot enter score aggregation.

### METH-010 [P3, OPEN] - Live multi-model judge and runoff evidence

- Intended behavior: independent external judges produce votes and a close-call
  branch can execute a focused runoff.
- Current evidence: local tests cover parsing, host-side score recomputation,
  vote aggregation, and deterministic tie handling, not external-model
  independence or live runoff reliability.
- Impact: the project can claim an implemented control path, not validated
  external-model behavior.
- Modification boundary: live/replayable integration evidence around the
  existing judge path.
- Read-only dependencies: current host score recomputation from METH-003.
- Explicit non-goals: rewriting deterministic aggregation or trusting
  model-reported weighted scores again.
- Acceptance criteria: record model IDs, raw responses, retry/abstention
  outcomes, margins, runoff mapping, and final aggregation in a replayable,
  secret-safe, cost-bounded evaluation.

### METH-017 [P1, OPEN] - `task_mismatch` bypasses slot repair

- Intended behavior: an off-target orthogonal or wildcard draft traverses
  configured host enforcement, repair/reflection, and overflow policy before a
  final hard discard when that policy is enabled.
- Current evidence: five scaffold regressions show `task_mismatch` discarding
  drafts before expected repair is consumed, collapsing or failing the pool.
- Evidence tests:
  `test_generate_initial_hypotheses_records_target_mutation_family_state_in_metrics`,
  `test_batch2_orthogonal_host_enforcement_blocks_off_target_prompt_drift_before_grounding`,
  `test_generate_initial_hypotheses_repairs_off_target_orthogonal_before_grounding`,
  `test_generate_initial_hypotheses_advances_across_slots_even_when_anchor_slot_fails`,
  and
  `test_generate_initial_hypotheses_uses_overflow_to_backfill_missing_slot_and_preserves_slot_order`.
- Impact: the three-slot diversity policy can collapse before bounded recovery.
- Modification boundary: region-local slot orchestration, benchmark-alignment
  gate order, and mutation-family host enforcement.
- Read-only dependencies: `R2` benchmark evidence bundle.
- Acceptance criteria: later slots continue after an earlier failure, overflow
  preserves order, and metrics record the actual repair/discard branch.

### METH-018 [P1, OPEN] - High-overlap rescue and hard-discard drift

- Intended behavior: novelty grounding distinguishes bounded wildcard rescue
  from repeated/high-overlap candidates that must be discarded.
- Current evidence: one expected rescue records `rescue_triggered=no`; two
  expected hard discards retain `anchor_passed=1` and reach finalization.
- Evidence tests:
  `test_generate_initial_hypotheses_keeps_hard_discard_boundary_after_wildcard_rescue`,
  `test_generate_initial_hypotheses_keeps_high_overlap_anchor_candidate_discarded_without_repair`,
  and
  `test_generate_initial_hypotheses_discards_repeated_high_overlap_candidate_and_restarts`.
- Impact: near-duplicates may survive while wildcard recovery is skipped.
- Modification boundary: novelty/rescue classification and slot restart within
  `R3`.
- Read-only dependencies: grounded literature evidence from `R2`.
- Acceptance criteria: one authoritative classification table routes each
  overlap/novelty/slot/retry state exactly once without lowering thresholds just
  to pass tests.
- Sequencing rule: analyze METH-017 and METH-018 together because they share
  orchestration, but produce separate file-level plans and do not implement them
  concurrently.

## R4 - Host-Supervised Experiment Validation

### Region Boundary

- Owns: experiment backend resolution, execution, host supervision,
  implementation review, artifact validation, phase FSM, stage transition,
  resume behavior, and terminal completed packaging.
- Input: selected hypothesis from `R3`, benchmark evidence from `R2`, and stage
  policy/configuration.
- Output contract: validated canonical artifacts, stage snapshot, host status,
  transition gate, publication view, and optional final closure.
- Must not own: upstream hypothesis selection or downstream manuscript content.
- Read first: `docs/design/experiment_validation.md`, then current coordinator,
  backend, supervision, state-machine, artifact-contract, and progression
  symbols through CodeGraph.

### Region Audit Focus

- Verify that the executor cannot declare stage passage and the host alone owns
  transition truth.
- Trace each stage/config switch to runtime behavior, including resume,
  same-stage repair, budgets, and terminal packaging.
- Check artifact keys, schema/path maps, writer contracts, and validators for
  declared-but-inert fields.
- Re-run passing/no-action transitions to test idempotency and stale-artifact
  invalidation.
- Keep proxy/synthetic labels and real-data stage requirements aligned with the
  current stage contracts.

### Registered Debt

No confirmed region-local debt is currently assigned to `R4`. This is not a
clean-bill-of-health claim. Add an ID only after current code, tests,
configuration, or run artifacts demonstrate a behavior mismatch.

## R5 - Terminal Closure, Paper Admission, And Evidence Handoff

### Region Boundary

- Owns: terminal closure normalization, publication-view/paper-entry transfer,
  handoff field mapping, path relocation, and selection of package-local
  experiment evidence.
- Input: immutable host-owned truth and canonical artifacts from `R4`.
- Output contract: normalized, relocatable handoff consumed by `R6`.
- Must not own: experiment truth, claim-level paper provenance, rendering,
  manuscript content, or publication decisions.
- Read first: `docs/design/paper_stage_boundary.md`, then current closure,
  admission, handoff, and relocation symbols through CodeGraph.

### Region Audit Focus

- Resolve package-local evidence before historical source paths.
- Keep experiment artifacts immutable while normalizing handoff references.
- Verify paper entry cannot bypass host-owned publication truth.
- Test relocation after moving the project/package root.

### METH-013 [P2, OPEN] - Stale absolute paths in copied closure records

- Intended behavior: a copied result bundle resolves evidence from package-local
  lineage without depending on a previous checkout location.
- Current behavior: copied closure material retains historical absolute source
  paths, while package-local copies are the usable evidence.
- Impact: naive consumers can follow stale paths and misdiagnose missing data.
- Modification boundary: closure/handoff path normalization and relocation only.
- Read-only dependencies: immutable `R4` experiment artifacts.
- Explicit non-goals: rewriting experiment artifacts or adding a global path
  manager.
- Acceptance criteria: consumers resolve package-relative copies first, retain
  historical paths only as provenance metadata, and pass relocation tests.

## R6 - Paper Governance, Evidence Packaging, And Provenance Contracts

### Region Boundary

- Owns: venue/governance freeze, exemplar policy, paper request normalization,
  evidence copying, manifest/registry, claim graph, formula inventory, and
  package-local provenance semantics.
- Input: normalized handoff from `R5`.
- Output contract: frozen package-local evidence consumed read-only by `R7-R9`.
- Must not own: visual rendering, manuscript prose, compile, or publish outcome.
- Read first: `docs/design/paper_stage_boundary.md`, paper governance policy,
  and current governance/evidence-packaging symbols and tests through CodeGraph.

### Region Audit Focus

- Separate required artifact failures from optional inventory gaps.
- Verify file existence, type, schema, hash, and relocation only at boundaries
  that explicitly claim each guarantee.
- Keep style exemplars separate from citation candidates and scientific evidence.
- Avoid a new all-purpose provenance manager; preserve distinct ownership for
  claim provenance, optional inventory, and handoff relocation.

### METH-005 [P1, RESOLVED] - Governance exemplar fixture violated policy

- Intended behavior: style exemplars are discovered only inside venue-prefixed
  directories such as `references/AAAI2026/`.
- Root cause: the test used root-level `references/style_reference.md` and
  expected product discovery to select it.
- Resolution: the fixture now follows the venue-directory policy; the product
  scanner was not broadened.
- Evidence: `core/paper_stage_v2/governance.py` and
  `tests/test_paper_stage_v2_governance.py`.
- Acceptance criteria: governance tests select venue-scoped exemplars and reject
  unrelated root-level files.

### METH-008 [P2, OPEN] - Package-local `grounded` is not full provenance

- Intended behavior: publication claims resolve to existing, immutable,
  content-consistent evidence artifacts.
- Current behavior: `_claim_provenance_state()` labels a claim `grounded` when
  it has evidence IDs and nonempty `copied_source_path` or `source_file` strings.
- Impact: the label alone does not prove path existence, hash validity, schema
  validity, or scientific sufficiency.
- Modification boundary: claim-level package provenance/attestation in `R6`.
- Read-only dependencies: `R5` handoff and downstream gate consumers.
- Explicit non-goals: simultaneously rewriting producer and publish consumer,
  or silently changing the existing label's meaning.
- Acceptance criteria: a separate fail-closed validator resolves local paths,
  verifies available hashes, distinguishes optional gaps, and has tamper and
  missing-file regressions.

### METH-012 [P2, OPEN] - Optional structured-metrics lineage gaps

- Intended behavior: declared structured metrics retain traceable source and
  package copies.
- Current evidence: the audited registry reports five missing optional
  `structured_metrics.json` source/copy entries among 67 rows.
- Impact: required keys may remain valid, but optional inventory completeness
  cannot be claimed.
- Modification boundary: optional structured-metrics schema, inventory, and
  materialization only.
- Read-only dependencies: `R5` handoff and required artifact contracts.
- Explicit non-goals: redefining general claim provenance from METH-008.
- Acceptance criteria: materialize/hash optional files or omit undeclared rows
  under an explicit schema rule; required and optional gaps stay distinct.

## R7 - Paper Artifact Preparation, Plotting, And Visual QA

### Region Boundary

- Owns: figure/table planning, local or model-assisted rendering, artifact
  contracts, non-waivable visual review, repair budgets, and approved-asset
  freeze.
- Input: frozen evidence package from `R6`.
- Output contract: approved visual assets, metadata, hashes, and visual-QA
  lineage consumed by `R8` and compile paths.
- Must not own: evidence truth, manuscript claims, page-budget policy, or
  publication decisions.

### Region Audit Focus

- Reproduce visual blockers from real assets and structured rubric output.
- Repair content/layout rather than bypassing non-waivable checks.
- Keep retry/edit/regeneration budgets bounded and artifact versions hash-linked.
- Test that fixtures exercise the current structured VLM contract.

### METH-007 [P1, OPEN] - Method-visual QA blocks the preserved paper attempt

- Intended behavior: method figures are scientifically aligned, readable, and
  accepted by the non-waivable rubric before downstream writing.
- Current evidence: artifact preparation records blocking IDs
  `prior_method_limitations` and `main_method_overview` in the preserved status
  and subflow ledger.
- Impact: downstream subflows in that attempt remain unobserved.
- Modification boundary: figure generation/presentation and visual-QA repair in
  `R7`.
- Read-only dependencies: frozen `R6` evidence and downstream layout constraints.
- Explicit non-goals: weakening visual gates, changing manuscript prose, or
  modifying publish logic.
- Acceptance criteria: reproduce exact findings, repair the assets, and rerun
  until artifact preparation freezes approved outputs and hashes.

## R8 - Manuscript Planning, Writing, Normalization, And Content Review

### Region Boundary

- Owns: section plan, citation candidate grounding, writer input/output,
  normalization/hydration, full/light content review, bounded text repair, and
  promotion of canonical manuscript source.
- Input: frozen evidence from `R6` and approved assets from `R7`.
- Output contract: reviewed and promoted canonical manuscript source for `R9`.
- Must not own: experiment truth, visual evidence mutation, compile/page budget,
  PDF review, or publication decision.

### Region Audit Focus

- Keep claims, citations, section packets, and active artifact hashes aligned.
- Verify mandatory sections through every normalization/hydration path.
- Test repair idempotency on already-passing canonical artifacts.
- Diagnose missing downstream records from the earliest writer/review failure,
  not from publish-gate symptoms.

### METH-004 [P1, RESOLVED] - Light-review variable drift broke publish tests

- Intended behavior: active TeX placement checks use the loaded TeX source and
  allow downstream fixtures to reach their intended decision.
- Root cause: `_collect_light_review_issues()` bound `tex_source` but passed the
  undefined `paper_tex_text`, raising `NameError` before the required patch
  record could be created.
- Resolution: the helper receives `tex_source`; no downstream gate was weakened.
- Evidence: `core/paper_stage_v2/light_content_review.py` and named light-review
  and publish-outcome tests in `tests/test_paper_stage_v2_runner.py`.
- Acceptance criteria: active-TeX placement tests and all three publish outcomes
  reach their contract assertions without undefined-name failure.

## R9 - Compile, PDF Review, Publish Control, And Terminal Proof

### Region Boundary

- Owns: formal venue compilation, page-budget adjustment, render capture, PDF
  review, post-review bounded patch routing, route audit, pure publish decision,
  terminal status, and end-to-end success evidence.
- Input: promoted manuscript source from `R8`, approved assets from `R7`, and
  frozen contracts from `R6`.
- Output contract: canonical PDF and published lineage, or a structured
  publish-blocked/upstream-rework/failure record.
- Must not own: upstream evidence, visuals, or manuscript content except through
  an explicitly routed bounded repair.

### Region Audit Focus

- Keep compile, page-budget, render, PDF-review, route-audit, and publish gates
  fail-closed.
- Verify terminal decisions consume current active-version hashes and all
  required upstream records.
- Treat an end-to-end milestone as verification, not authorization to patch
  whatever upstream component happens to fail.
- Separate profile configuration values from stable methodology invariants.

### METH-006 [P0, OPEN] - No observed canonical end-to-end paper V2 success

- Item type: verification-only milestone.
- Intended behavior: an admitted experiment package traverses all paper regions
  and produces canonical `paper.md`, `paper.pdf`, and final lineage.
- Current evidence: preserved run `protein_structure_20260508_015337` reports
  `success=false`, `published=false`, `paper_source_mode=v2_scaffold`, and
  `current_phase=partial_development`; no `paper.pdf` exists. Canonical status:
  `results/paper_multimodal_v2/protein_structure_20260508_015337/paper_stage_v2/paper_stage_v2_status.json`.
- Impact: isolated control paths/tests do not prove observed manuscript success.
- Modification boundary: none until a fresh run identifies the earliest failing
  owner region.
- Read-only dependencies: outputs and terminal records from `R4-R8`.
- Explicit non-goals: modifying `runner.py`, relaxing gates, adding a bypass, or
  fixing an upstream region under this umbrella ID.
- Acceptance criteria: a fresh run reaches terminal publish status, required
  subflows have non-placeholder states, hashes reconcile, and PDF/render/route
  audits pass. A blocked terminal run validates fail-close routing but not the
  manuscript-success milestone.
- Decomposition rule: if the run fails upstream, add a new item in the earliest
  failing region and link it from METH-006.

### METH-011 [P2, RESOLVED] - Conflicting page-target documentation

- Intended behavior: page count is a venue-profile configuration value.
- Root cause: `docs/paper_stage_vfinal_design.md` simultaneously described
  eight and seven exact main-text pages.
- Resolution: the design now refers to the configured exact target and records
  seven as the current AAAI-profile value. `Methodology.md` treats seven as
  configuration-specific rather than invariant.
- Acceptance criteria: design and methodology contain no active eight-page
  requirement for the current profile.

## New Debt Item Template

Add a finding only after reading current code and obtaining concrete test,
configuration, log, or artifact evidence.

```markdown
### METH-NNN [priority, status] - Short behavior mismatch

- Primary region: R0-R9.
- Intended behavior: what the existing contract/configuration says should happen.
- Actual behavior: what current code or artifacts demonstrably do instead.
- Evidence: exact symbols, files, tests, configuration keys, commands, or artifacts.
- First-principles root cause: earliest ownership/data-flow break, not a downstream symptom.
- Impact: scientific, runtime, reproducibility, or paper-claim consequence.
- Modification boundary: existing owner seam that may change in a future task.
- Read-only dependencies: upstream/downstream contracts that must not be edited.
- Explicit non-goals: adjacent refactors, new frameworks, gate relaxation, or cleanup.
- Acceptance criteria: deterministic tests or inspectable artifacts that close the item.
- File-level change list: read-only proposal; one line per file with its reason.
```

## Region-By-Region Review Procedure

1. Read the region boundary and its upstream/downstream contracts.
2. Use CodeGraph for structural flow, callers, callees, and impact. Use literal
   search only for configuration keys, messages, comments, and artifact fields.
3. Compare intended behavior with current code, tests, configuration, and
   canonical artifacts. Separate designed, configured, implemented, tested, and
   observed behavior.
4. Revalidate existing open and resolved items before adding new IDs. Do not
   preserve a stale finding merely because it is already documented.
5. Add only evidence-backed mismatches. Keep speculative improvements in audit
   notes rather than this register.
6. Produce a region-local file-level change list, but do not modify code during
   the discovery pass.
7. Finish one region report before moving to the next. Split any cross-region
   implementation before it becomes actionable.
8. Never use this register to override stage-owned status, scientific evidence,
   or publication gates.
