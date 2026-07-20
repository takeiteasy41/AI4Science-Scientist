---
name: ai4s-paper-pdf-review
description: Review the compiled AI4S paper PDF for page-budget, layout, and deliverable quality.
---

# AI4S Paper PDF Review

## Goal

Review the rendered PDF as a final-paper artifact.

## Required Checks

1. Main-text page budget and appendix boundary.
2. Layout density and obvious readability failures.
3. Figure placement, caption alignment, and page organization.
4. Appendix structure and spillover problems.
5. Any clearly visible presentation issue that should block delivery.

## Required Behavior

- Focus on the rendered artifact.
- Use only render assets and PDF review context.
- Treat page-budget violations as blocking.
- For an exact main-text budget, explicitly verify the `References` start window:
  it is valid only when `References` begins after body text on the final main-text
  page, or at the top of the next page.

## Prohibited Behavior

- Do not redo deep scientific content review here unless the PDF visibly overstates claims.
- Do not request broad manuscript replanning from this role.
