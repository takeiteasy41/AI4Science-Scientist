# What To Verify

- The executed path is hypothesis-faithful on real, traceable data.
- Real-data provenance is explicit in the artifacts.
- The method path is not silently downgraded to a proxy execution.

## Stage-Specific Blocking Findings

- The run never reaches the real-data execution path.
- Claimed validation relies only on data loading or placeholder evidence.
- Dataset provenance is too weak to support the Stage 2 claim.

## Evidence Expectations

- Real-data dataset manifest
- Run manifest stage evidence
- Logs or commands showing the real-data path actually executed

## Non-Blocking Limitations

- Limited dataset size is acceptable if still real and traceable.
- Negative results remain valid if the method path and provenance are faithful.

## Read Together

- `references/common/evidence_sources.rules.md`
- `references/common/gate_semantics.rules.md`
