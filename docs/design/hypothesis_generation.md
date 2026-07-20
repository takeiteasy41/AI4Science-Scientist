# Hypothesis Generation Design

## Module Goal

The hypothesis generation module converts domain, literature, benchmark, and
memory context into a small pool of testable AI4S hypotheses. It should produce
plain-text hypotheses that remain compatible with existing validator, debate,
judge, experiment, and checkpoint interfaces while preserving enough structured
stage metadata for audit and improvement.

## Entry And Call Chain

Primary call chain:

1. `DiscoveryWorkflow.run()` enters `hypothesis_gen`.
2. Findings memory builds prior-failure and prior-hypothesis context.
3. `build_hypothesis_stage_brief()` collects upstream goal, domain,
   literature, memory, and benchmark frames.
4. `DiscoveryWorkflow._generate_initial_hypotheses()` selects the structured
   ideation loop when enabled.
5. `DiscoveryWorkflow._generate_initial_hypotheses_with_ideation_loop()` runs
   slot-level draft, grounding, repair, reflection, finalize, quality, and pool
   acceptance logic.
6. If structured ideation cannot produce enough candidates, the legacy
   generator path supplements the pool.
7. `HypothesisQualityValidator` validates candidates.
8. Critic, generator debate, cross-debate, grafting, judge, and optional math
   verification refine selection.
9. `DiscoveryWorkflow._build_hypothesis_stage_artifacts()` records candidates,
   stage metrics, evolution outcome, and stage brief.

Main code:

- `workflows/discovery_loop.py`
- `agents/generator.py`
- `agents/hypothesis_validator.py`
- `agents/critic.py`
- `agents/cross_debate.py`
- `agents/hypothesis_grafting.py`
- `agents/judge.py`
- `core/hypothesis_stage_brief.py`
- `core/hypothesis_domain_packs.py`
- `core/hypothesis_evidence_engine.py`
- `core/memory.py`

## Inputs

The module consumes:

- original user goal
- translated or normalized goal
- `domain_key`
- `domain_context`
- literature review
- extraction database
- benchmark protocol
- benchmark evidence bundle
- findings-memory context
- hypothesis configuration

## Outputs

Primary downstream output:

- selected plain-text hypothesis

Stage artifacts include:

- `candidates`
- `stage_metrics`
- `evolution_outcome`
- `hypothesis_stage_brief`

Candidate records are derived from the plain-text hypothesis plus quality
reports. Downstream interfaces still consume plain text and `QualityReport`
objects rather than requiring a new structured hypothesis package.

## Key Configuration

`config.yaml` controls:

- `hypothesis.candidate_count`
- `hypothesis.ideation_loop_enabled`
- `hypothesis.ideation_reflection_rounds`
- `hypothesis.ideation_grounding_top_k`
- `hypothesis.ideation_archive_enabled`
- `hypothesis.ideation_use_benchmark_contract`
- `hypothesis.ideation_finalize_require_grounding`
- `hypothesis.validator_require_strict_json`
- `hypothesis.min_feasibility_for_b`
- `hypothesis.min_claim_clarity_for_b`
- `hypothesis.judge_enable_adaptive_branching`
- `hypothesis.judge_close_call_max_vote_margin`
- `hypothesis.diversity_similarity_threshold`
- `hypothesis.findings_memory_enabled`
- `hypothesis.track_stage_metrics`

## Key Prompts And Resources

- `core/prompts.py` contains legacy generator, critic, debate, judge, and
  grafting prompt builders.
- `agents/generator.py` contains structured draft, reflection, finalization,
  debate, and evolution prompt logic.
- `agents/hypothesis_validator.py` builds structured evaluation prompts and
  parses dimensions such as specificity, feasibility, novelty, measurability,
  and claim clarity.
- `core/hypothesis_domain_packs.py` and
  `core/hypothesis_evidence_engine.py` keep domain and evidence-tier logic out
  of ad hoc prompt text when possible.
- Current domain-pack coverage is intentionally uneven: `DomainAdapter`
  recognizes multiple AI4S domains, but `core/hypothesis_domain_packs.py`
  currently has a dedicated `ProteinStructureHypothesisDomainPack` only for
  `protein_structure`; other domains resolve to `GenericHypothesisDomainPack`.

## State And Artifacts

Persistent state:

- hypothesis snapshots and stage payloads through `core/checkpoint.py`
- findings memory through `core/memory.py`
- hypothesis stage metrics in checkpoint payloads when enabled

Important stage artifact keys:

- `candidates`
- `stage_metrics`
- `evolution_outcome`
- `hypothesis_stage_brief`

These are hypothesis-stage artifacts, not the experiment-validation canonical
artifact keys.

## Success Conditions

The stage is usable when:

- at least one candidate hypothesis is generated and parsed
- the configured candidate count is met, or a partial pool is explicitly
  labeled as partial
- quality validation returns usable reports
- selected hypothesis remains plain-text compatible with debate, judge, and
  experiment validation
- benchmark and grounding status are represented honestly, including fallback
  or weak evidence
- checkpoint payload records enough context for experiment validation resume

## Failure Conditions

The stage is failed or degraded when:

- structured ideation and legacy generation both produce an empty candidate
  pool
- generated candidates cannot be parsed into hypotheses
- all candidates fail quality, grounding, or diversity gates
- benchmark evidence is absent but the output overclaims benchmark resolution
- downstream interfaces are broken by requiring a new structured candidate type

## Boundaries With Other Modules

- Literature retrieval supplies review and benchmark context; hypothesis
  generation must not rewrite literature truth.
- Hypothesis generation may reject, repair, or supplement candidates, but it
  does not validate scientific performance.
- Experiment validation receives the selected hypothesis and owns execution
  evidence under host control.
- Hypothesis generation must remain AI4S-generic. Domain-specific benchmark or
  grounding rules should live in domain packs or explicit evidence logic.

## Real Code Positions

- `workflows/discovery_loop.py::_generate_initial_hypotheses()`
- `workflows/discovery_loop.py::_generate_initial_hypotheses_with_ideation_loop()`
- `workflows/discovery_loop.py::_generate_initial_hypotheses_legacy()`
- `workflows/discovery_loop.py::_build_hypothesis_stage_artifacts()`
- `agents/generator.py::GeneratorAgent`
- `agents/hypothesis_validator.py::HypothesisQualityValidator`
- `agents/cross_debate.py::CrossDebateAgent`
- `agents/hypothesis_grafting.py::HypothesisGraftingAgent`
- `agents/judge.py::TournamentJudgeAgent`
- `core/hypothesis_stage_brief.py::build_hypothesis_stage_brief()`
- `core/memory.py::FindingsMemory.build_hypothesis_generation_context()`

## Related Tests

- `tests/test_hypothesis_generation_scaffold.py`
- `tests/test_generator_structured_ideation.py`
- `tests/test_hypothesis_stage_brief.py`
- `tests/test_hypothesis_stage_metrics.py`
- `tests/test_hypothesis_validator.py`
- `tests/test_librarian_novelty_grounding.py`
- `tests/test_benchmark_protocol_hypothesis_alignment.py`
- `tests/test_wizwand_broad_discovery.py`
- `tests/test_hypothesis_evidence_engine.py`
- `tests/test_cross_debate_display.py`

## Known Limits And Next Optimization Points

- `DiscoveryWorkflow._generate_initial_hypotheses_with_ideation_loop()` remains
  a large orchestration function.
- Older resources described multiple helper-extraction batches and run-specific
  behavior; those have been replaced by this stable design summary and tests.
- Domain-specific behavior should continue moving into domain packs or evidence
  rules rather than generic orchestration.
- The stable downstream interface is still plain-text hypothesis plus
  `QualityReport`; any future structured candidate interface needs explicit
  migration across validator, debate, judge, checkpoint, and experiment
  consumers.
