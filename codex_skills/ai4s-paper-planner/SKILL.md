---
name: ai4s-paper-planner
description: Produce a paper plan from projected AI4S paper-stage inputs without drafting manuscript text.
---

# AI4S Paper Planner

## Goal

Turn the current paper-stage bundle into a concrete writing plan.

## Required Output Shape

The plan must decide:

- storyline
- section objectives
- claim allocation
- evidence allocation
- figure requirements
- citation requirements
- main-vs-appendix policy
- claim downgrade rules
- known risks
- blocked items

## Required Behavior

- Use only projected paper-stage inputs.
- Decide how to tell the story without rewriting experiment truth.
- Downgrade or defer weak claims instead of forcing them into the main story.
- Keep figure needs explicit so downstream modules can fulfill them deterministically.

## Prohibited Behavior

- Do not draft manuscript sections.
- Do not edit figures or source files.
- Do not reinterpret experiment results beyond the provided evidence.
