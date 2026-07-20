---
name: ai4s-paper-evidence-gate
description: Guard paper-draft quality by forcing claim calibration, evidence traceability, figure discipline, and limitation disclosure for AI4S writeup work.
---

# AI4S Paper Evidence Gate

Use this skill alongside the paper writer skill when Codex must improve a paper draft from experiment outputs.

## Focus

- Claim strength should match evidence strength.
- Main text should reflect the actual experiment-validation path, not an idealized one.
- Figure references should be consistent with rendered and approved artifacts.
- Limitations and open risks should remain visible instead of being polished away.

## Minimum Checks

1. Every major result claim should be traceable to explicit evidence artifacts.
2. Method claims should match the exported hypothesis and experiment protocol.
3. Main-paper figure references should point only to available main figures.
4. Appendix-style implementation details should stay secondary unless required for comprehension.
5. If evidence is partial, say so directly.

## Red Flags

- Strong conclusion wording with only proxy or incomplete evidence.
- References to metrics or comparisons not present in the package.
- Figure mentions with no rendered support.
- Hidden caveats around data scope, ablation coverage, or failed review loops.
