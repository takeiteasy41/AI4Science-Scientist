# What To Verify

- There is a real runnable validation path, not just artifacts.
- The code path is relevant to the hypothesis.
- Proxy or synthetic status is labeled honestly.

## Stage-Specific Blocking Findings

- Entrypoint is a proxy or convenience script unrelated to the intended validation target.
- Artifacts imply execution that the runnable code path does not actually perform.
- Stage 1 claims stronger support than the executed evidence justifies.

## Evidence Expectations

- Runnable entrypoint
- Current stage artifacts
- Selected logs or command traces

## Non-Blocking Limitations

- Small or proxy datasets may be acceptable if disclosed honestly.
- Lightweight implementation is acceptable if it still validates the intended mechanism.

## Read Together

- `references/common/evidence_sources.rules.md`
- `references/common/gate_semantics.rules.md`
