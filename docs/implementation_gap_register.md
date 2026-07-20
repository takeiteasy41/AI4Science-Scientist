# Implementation Gap Register

This register records places where documentation, comments, or module shape can
sound broader than the current implementation. It is not a run log.

## Domain Keyword Filtering Coverage

- claim/source: `docs/agent_scientist_overview.md` and
  `docs/design/literature_retrieval.md` describe an AI4S-generic workflow with
  domain identification, domain keywords, and domain-aware literature retrieval.
- actual code evidence:
  - `agents/domain_adapter.py::DomainAdapter.DOMAIN_CONFIG` lists multiple AI4S
    domains.
  - `agents/domain_keywords.py::FALLBACK_DOMAIN_KEYWORDS` now covers the same
    broad fallback categories for direct librarian entry.
  - `agents/domain_keywords.py::DOMAIN_KEYWORD_WHITELIST` still has explicit
    filtering rules only for a subset of domains.
  - `DomainKeywordFilter.score_paper()` returns an include-all fallback when a
    domain has no whitelist config.
- why it is overpromised or incomplete: deterministic domain inference is
  broader than the keyword-filter implementation. For domains without a
  whitelist, literature retrieval remains domain-aware at the source/search
  context level but does not apply strict domain keyword filtering.
- impact: current full workflow can still identify and route these domains, but
  retrieval quality for whitelist-missing domains may be noisier. The mainline
  does not depend on this filter to decide the research domain.
- recommended next action: add explicit keyword whitelist/filter tests one
  domain at a time when a domain has real retrieval examples and acceptable
  false-negative risk.
- current mainline depends on it: partially. The mainline depends on
  `DomainKeywordFilter` as a best-effort retrieval quality gate, not as the
  owner of domain identification or stage routing.
