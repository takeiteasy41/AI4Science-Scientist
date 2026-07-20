---
name: ai4s-paper-content-review
description: Review manuscript content for claim-evidence alignment before PDF compilation.
---

# AI4S Paper Content Review

## Goal

Review the draft as a content reviewer, not a layout reviewer.

## Required Checks

1. Claims are not stronger than their evidence.
2. Evidence is used in the right section and role.
3. Main-text versus appendix boundaries are respected.
4. Figure mentions are consistent with allowed figure usage.
5. Citation intents are actually reflected in the draft.
6. Limitations and caveats have not been polished away.

## Required Behavior

- Return structured issues only.
- Ask for downgrade, defer, add-support, or move-to-appendix style fixes.
- Keep the review scoped to content quality and evidence traceability.

## Prohibited Behavior

- Do not review page layout or compiled PDF aesthetics here.
- Do not ask the writer to freely redesign the whole paper.
