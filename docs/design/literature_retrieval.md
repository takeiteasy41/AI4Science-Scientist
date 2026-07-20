# Literature Retrieval Design

## Module Goal

The literature retrieval module turns a user research goal into a domain-aware
review package for downstream hypothesis generation. It should gather enough
real literature signal to expose known methods, gaps, benchmark hints, and
candidate evaluation context without making the workflow domain-specific.

## Entry And Call Chain

Primary call chain:

1. `main.py` collects or resumes a goal.
2. `DiscoveryWorkflow.run()` starts the `literature_search` stage.
3. `DomainAdapter.identify_and_translate()` detects the likely AI4S domain and
   returns normalized search context.
4. `LibrarianAgent.search_and_verify_extended()` retrieves and summarizes
   papers.
5. `DiscoveryWorkflow._build_literature_stage_payload()` builds the stage
   payload and benchmark evidence.
6. `ExperimentCheckpoint.save_checkpoint()` persists the literature payload.

Main code:

- `workflows/discovery_loop.py`
- `agents/domain_adapter.py`
- `agents/librarian.py`
- `agents/literature_connectors.py`
- `agents/benchmark_context_builder.py`
- `core/benchmark_protocol.py`
- `core/checkpoint.py`

## Inputs

The module consumes:

- original user research goal
- optional checkpoint payload when resuming
- translated or normalized goal from the domain adapter
- `domain_key`
- `domain_context`
- `domain_keywords`
- `search_keywords`
- literature search config from `config.yaml`

## Outputs

The stage payload built by
`DiscoveryWorkflow._build_literature_stage_payload()` contains:

- `review`: text summary of the retrieved literature
- `extraction_db`: structured extraction database from retrieved papers
- `domain`: normalized domain key
- `benchmark_protocol`: benchmark/task context inferred from literature
- `benchmark_evidence_bundle`: resolution evidence for benchmark context

The checkpoint may also carry legacy top-level literature fields for resume
compatibility, but new docs and validators should prefer the stage payload.

## Key Configuration

`config.yaml` controls the search path:

- `literature_search.min_papers`
- `literature_search.max_papers`
- `literature_search.batch_size`
- `literature_search.use_parallel_search`
- `literature_search.max_parallel_workers`
- `literature_search.use_hybrid_search`
- `literature_search.arxiv_enabled`
- `literature_search.arxiv_serial_mode`
- `literature_search.arxiv_min_interval`
- `literature_search.arxiv_rate_limit_cooldown`

`agents/literature_connectors.py` defines source order:

- literature mode: OpenAlex, arXiv, Crossref, Europe PMC, DuckDuckGo
- benchmark mode: OpenAlex, Europe PMC, arXiv, Crossref

Europe PMC is guarded by a domain allowlist. It is enabled for life-science
domains such as protein structure, drug design, neuroscience, molecular
dynamics, mRNA/LNP, and computational chemistry, and kept off for unrelated
domains such as climate when the policy says so.

## Key Prompts And Resources

- `agents/domain_adapter.py::identify_and_translate()` prompts the LLM to emit
  JSON with detected language, translated goal, domain key, domain keywords, and
  search keywords.
- `agents/librarian.py` contains retrieval, metadata repair, extraction,
  relevance filtering, reranking, and summarization prompts.
- `agents/benchmark_context_builder.py::build_literature_benchmark_context()`
  converts the literature review and extraction database into benchmark
  protocol and evidence bundle inputs for hypothesis generation.

## State And Artifacts

Persistent state:

- checkpoint stage payload under `experiment_checkpoints/`
- literature history in `literature_history.jsonl`
- in-memory literature payload passed into hypothesis generation

Stable stage payload keys:

- `review`
- `extraction_db`
- `domain`
- `benchmark_protocol`
- `benchmark_evidence_bundle`

These are not experiment-validation canonical artifacts. The canonical
experiment artifact keys start later in the experiment stage.

## Success Conditions

The stage is usable when:

- the domain adapter returns a domain payload or a safe fallback
- retrieval returns a non-empty summary and extraction database, or explicitly
  reports that no relevant papers were found
- source policy and domain filtering are applied according to config
- benchmark protocol and evidence bundle are present for downstream use
- the checkpoint records enough literature context for `hypothesis_gen` resume

## Failure Conditions

The stage is blocked or degraded when:

- all configured literature sources fail or return no relevant papers
- extraction produces no usable structured evidence
- metadata repair, relevance filtering, or summarization fails without fallback
- benchmark context cannot be resolved and downstream stages receive only a
  fallback benchmark evidence bundle

A fallback benchmark bundle is allowed as honest context. It must not be
described as resolved benchmark evidence.

## Boundaries With Other Modules

- Domain adaptation supplies search context; literature retrieval should not
  redefine the user goal.
- Literature retrieval supplies review and benchmark context; hypothesis
  generation decides how to use it for candidate generation.
- Literature retrieval does not own experiment-stage truth, artifact validation,
  stage completion, or paper entry.
- Benchmark evidence produced here is planning and grounding context, not a
  scientific validation result.

## Real Code Positions

- `workflows/discovery_loop.py::DiscoveryWorkflow.run()`
- `workflows/discovery_loop.py::_build_literature_stage_payload()`
- `agents/domain_adapter.py::DomainAdapter.identify_and_translate()`
- `agents/librarian.py::LibrarianAgent.search_and_verify_extended()`
- `agents/literature_connectors.py`
- `agents/benchmark_context_builder.py::build_literature_benchmark_context()`
- `core/benchmark_protocol.py`
- `core/checkpoint.py::ExperimentCheckpoint.save_checkpoint()`

## Related Tests

- `tests/test_literature_source_policy.py`
- `tests/test_librarian_end_to_end_smoke.py`
- `tests/test_benchmark_protocol_hypothesis_alignment.py`
- `tests/test_benchmark_reference_policy.py`
- `tests/test_librarian_novelty_grounding.py`
- `tests/test_multimodal_literature_search.py`

## Known Limits And Next Optimization Points

- The librarian remains a large module with retrieval, extraction, filtering,
  repair, and summarization in one file.
- Domain-specific source policy exists and must stay explicit to avoid
  accidental biology-only behavior.
- Search quality depends on external source availability and rate limits.
- Benchmark resolution can degrade to fallback; downstream docs must label that
  honestly.
