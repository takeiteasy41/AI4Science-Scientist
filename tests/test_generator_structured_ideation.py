import json

from agents.generator import GeneratorAgent


class _LLMStub:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def chat(self, *args, **kwargs):
        self.calls.append(
            {
                "args": args,
                "kwargs": kwargs,
            }
        )
        if not self._responses:
            return ""
        return self._responses.pop(0)


def _build_generator_stub(responses):
    generator = object.__new__(GeneratorAgent)
    generator.role = "Generator"
    generator.llm = _LLMStub(responses)
    generator.last_generation_metadata = {}
    generator.last_debate_metadata = {}
    generator.last_ideation_metadata = {}
    return generator


def _valid_draft_payload():
    return {
        "title": "Retrieval-Guided Local Geometry Adapter",
        "short_hypothesis": "A retrieval-conditioned local geometry adapter can improve hard-target structure prediction with bounded compute.",
        "primary_baseline": "ESMFold",
        "implementation_diff": [
            "Add a retrieval-conditioned local adapter before the first structure pass.",
            "Inject a short-range pair bias only for local residue neighborhoods.",
        ],
        "mechanism_tags": ["retrieval", "local_geometry", "adapter"],
        "related_work_boundary": "Closest work adds retrieval or memory, but this draft narrows the claim to bounded local geometry improvement under a fixed baseline.",
        "falsifiability_test": "If the retrieval-conditioned adapter fails to beat the baseline on the declared benchmark under matched compute, the claim is false.",
        "compute_budget_risk": "Memory precomputation and retrieval coverage may dominate the MVP runtime.",
        "mvp_scope": "Freeze the backbone and train only the retrieval adapter on a public benchmark subset.",
        "benchmark_plan": {
            "task": "single_state_structure_prediction",
            "dataset_or_benchmark": "cameo",
            "metric": "tm_score",
        },
    }


def test_generate_structured_draft_parses_valid_json():
    payload = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(payload)])

    result = generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
    )

    assert result["title"] == payload["title"]
    assert result["primary_baseline"] == "ESMFold"
    assert result["benchmark_plan"]["dataset_or_benchmark"] == "cameo"
    assert generator.last_ideation_metadata["parse_success"] is True


def test_generate_structured_draft_injects_track_specific_policy():
    payload = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(payload), json.dumps(payload)])

    generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "first_principles"},
        track_profile={
            "track_id": "anchor",
            "label": "Anchor candidate",
            "policy_summary": "Keep this candidate maximally conservative, execution-safe, and benchmark-grounded.",
            "requirements": [
                "Stay close to a strong named baseline and prefer the smallest credible mechanism delta.",
            ],
            "named_comparator_required": True,
            "bounded_compute_required": True,
            "falsifiability_required": True,
            "benchmark_plan_required": True,
            "archive_orthogonal_pressure": "ignore_if_needed",
        },
    )
    generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "cross_domain"},
        track_profile={
            "track_id": "wildcard",
            "label": "Wildcard candidate",
            "policy_summary": "Allow more mechanism-family freedom here, but keep the story bounded, falsifiable, and downstream-compatible.",
            "requirements": [
                "This slot may take a broader mechanism-family leap than anchor or orthogonal.",
                "Even as a wildcard, it must still name a concrete comparator or baseline and remain executable as an MVP.",
            ],
            "named_comparator_required": True,
            "bounded_compute_required": True,
            "falsifiability_required": True,
            "benchmark_plan_required": True,
            "archive_orthogonal_pressure": "optional",
        },
    )

    anchor_prompt = generator.llm.calls[0]["args"][1]
    wildcard_prompt = generator.llm.calls[1]["args"][1]

    assert "CANDIDATE TRACK POLICY:" in anchor_prompt
    assert "- Track ID: anchor" in anchor_prompt
    assert "maximally conservative" in anchor_prompt
    assert "prioritize a stable, conservative MVP" in anchor_prompt

    assert "CANDIDATE TRACK POLICY:" in wildcard_prompt
    assert "- Track ID: wildcard" in wildcard_prompt
    assert "more mechanism-family freedom" in wildcard_prompt
    assert "name a concrete comparator or baseline" in wildcard_prompt
    assert "you may take a wider mechanism-family leap" in wildcard_prompt


def test_generate_structured_draft_injects_stable_frame_policy():
    payload = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(payload)])

    generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "first_principles"},
        track_profile={
            "track_id": "anchor",
            "label": "Anchor candidate",
            "stable_frame": {
                "slot_id": "slot_1_anchor",
                "task_family": "multi_state_structure_prediction",
                "dataset_family": "apo_holo_paired_set",
                "metric_family": "rmsd_mean",
                "baseline_family": "bioemu",
                "mechanism_family_target": "",
                "scientific_lens": "",
                "evidence_requirement": "benchmark_grounded",
                "risk_budget": "bounded",
                "repair_budget": 1,
            },
        },
    )

    prompt = generator.llm.calls[0]["args"][1]

    assert "STABLE FRAME:" in prompt
    assert "- Slot ID: slot_1_anchor" in prompt
    assert "- Task family: multi_state_structure_prediction" in prompt
    assert "- Dataset family: apo_holo_paired_set" in prompt
    assert "- Metric family: rmsd_mean" in prompt
    assert "- Baseline family: bioemu" in prompt
    assert "title, short_hypothesis, benchmark_plan, baseline, MVP scope, and repairs must stay within this frame" in prompt


def test_generate_structured_draft_injects_rejected_pattern_guidance_block():
    payload = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(payload)])

    generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
        negative_guidance_context=(
            "Same-run rejected-pattern guidance:\n"
            "- Rejected pattern 1: title=Candidate One | mechanism_families=retrieval_and_external_context | reason=grounding_unknown_no_rescue"
        ),
    )

    prompt = generator.llm.calls[0]["args"][1]

    assert "REJECTED-PATTERN GUIDANCE:" in prompt
    assert "rejected-pattern guidance" in prompt.lower()
    assert "retrieval_and_external_context" in prompt
    assert "grounding_unknown_no_rescue" in prompt
    assert generator.last_ideation_metadata["negative_guidance_used"] is True


def test_generate_structured_draft_prompt_requires_complete_core_and_scientific_intuition_sentences():
    payload = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(payload)])

    generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
    )

    prompt = generator.llm.calls[0]["args"][1]

    assert "Core Innovation must be exactly one complete sentence" in prompt
    assert "scientific_story must be 1-3 complete sentences" in prompt
    assert "Specific Method must stay tightly aligned to the baseline" in prompt
    assert "\"short_hypothesis\": \"one complete sentence stating the core hypothesis\"" in prompt


def test_finalize_structured_draft_prompt_requires_complete_sentences_and_baseline_aligned_method():
    draft = _valid_draft_payload()
    generator = _build_generator_stub(["invalid finalize response"])

    generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    prompt = generator.llm.calls[0]["args"][1]

    assert "Render Core Innovation as a complete sentence." in prompt
    assert "Render Scientific Intuition, if present, as complete sentence(s) only" in prompt
    assert "Render Specific Method so Architecture, Loss Function, and Training Strategy remain explicitly tied to the named baseline" in prompt


def test_reflect_structured_draft_falls_back_to_original_when_revision_is_invalid():
    draft = _valid_draft_payload()
    generator = _build_generator_stub(["not json"])

    revised = generator.reflect_structured_draft(
        draft,
        domain="protein_structure",
        novelty_grounding="Potential overlap with retrieval-style methods.",
        round_idx=1,
    )

    assert revised == draft
    assert generator.last_ideation_metadata["fallback_used"] is True
    assert generator.last_ideation_metadata["parse_success"] is False


def test_reflect_structured_draft_injects_anchor_preservation_contract():
    draft = _valid_draft_payload()
    generator = _build_generator_stub([json.dumps(draft)])

    revised = generator.reflect_structured_draft(
        draft,
        domain="protein_structure",
        novelty_grounding="Novelty risk: high\nGrounding queries: retrieval adapter esmfold",
        benchmark_contract="Task: single_state_structure_prediction\nDataset or benchmark: CAMEO\nTarget metric: TM-score",
        round_idx=2,
    )

    prompt = generator.llm.calls[0]["args"][1]

    assert revised == draft
    assert "ANCHOR PRESERVATION CONTRACT:" in prompt
    assert "Primary baseline family: ESMFold" in prompt
    assert "Benchmark task family: single_state_structure_prediction" in prompt
    assert "Benchmark dataset family: cameo" in prompt
    assert "Benchmark metric family: tm_score" in prompt
    assert "Canonical mechanism vocabulary to preserve when still applicable: retrieval, local_geometry, adapter" in prompt
    assert "Mechanism anchor tokens to keep semantically present when still applicable:" in prompt
    assert "Implementation anchors to keep semantically aligned when possible:" in prompt
    assert "keep the same baseline family, benchmark family, task family, and metric family whenever the core idea is unchanged" in prompt
    assert "Do not rename stable anchors into broader, vaguer, or custom wording" in prompt


def test_generate_structured_draft_drops_scientific_story_that_smuggles_technical_content():
    payload = _valid_draft_payload()
    payload["scientific_story"] = "Use AlphaFold2 as the baseline on CASP with a diffusion decoder."
    generator = _build_generator_stub([json.dumps(payload)])

    result = generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
    )

    assert "scientific_story" not in result


def test_generate_structured_draft_keeps_scientific_story_sentence_complete():
    payload = _valid_draft_payload()
    payload["scientific_story"] = (
        "Orphan proteins and dark proteome sequences lack detectable homologous sequences for MSA construction, "
        "leading to severe accuracy degradation in MSA-reliant structure prediction methods. "
        "This proposal leverages universal, MSA-independent physicochemical properties of amino acids that directly "
        "mediate local backbone and structure formation as auxiliary inputs to a pre-trained multi-state structure "
        "prediction model, without modifying core model weights or sampling logic."
    )
    generator = _build_generator_stub([json.dumps(payload)])

    result = generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
    )

    assert result["scientific_story"].endswith(".")
    assert "local backbone and structure formation" in result["scientific_story"]
    assert "directly mediate local backbone and." not in result["scientific_story"]


def test_finalize_structured_draft_accepts_valid_markdown_from_llm():
    draft = _valid_draft_payload()
    markdown = """
**Core Innovation**: A retrieval-conditioned adapter improves local geometry under bounded compute.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add retrieval-conditioned local features. - [EMPIRICAL] - Compare against ESMFold.

**Specific Method**:
- Architecture: Extend ESMFold with a local adapter.
- Loss Function: Use the baseline loss plus a minimal auxiliary term.
- Training Strategy: Freeze the backbone.

**Mathematical Formalization**: Minimal equations are deferred.

**Falsifiability Conditions**: If the adapter does not improve TM-score, the claim fails.

**Feasibility**:
- Data Source: CAMEO
- Compute: 1 GPU
- Concrete Baselines: ESMFold
- Validation Metrics: TM-score

**MVP Plan**:
- MVP Scope: Adapter only.
- MVP Baseline: ESMFold
- MVP Budget: Small benchmark subset.
- MVP Success Test: Improve TM-score.

**Novelty**: Narrowed retrieval conditioning under a fixed baseline.
""".strip()
    generator = _build_generator_stub([markdown])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert result == markdown
    assert generator.last_ideation_metadata["fallback_used"] is False
    assert generator.last_ideation_metadata["parse_success"] is True


def test_finalize_structured_draft_preserves_scientific_story_channel():
    draft = _valid_draft_payload()
    draft["scientific_story"] = (
        "The intuition is that flexible local residue neighborhoods may need explicit access "
        "to nearby alternative conformations rather than a single deterministic fold path."
    )
    markdown = """
**Core Innovation**: A retrieval-conditioned adapter improves local geometry under bounded compute.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add retrieval-conditioned local features. - [EMPIRICAL] - Compare against ESMFold.

**Specific Method**:
- Architecture: Extend ESMFold with a local adapter.
- Loss Function: Use the baseline loss plus a minimal auxiliary term.
- Training Strategy: Freeze the backbone.

**Mathematical Formalization**: Minimal equations are deferred.

**Falsifiability Conditions**: If the adapter does not improve TM-score, the claim fails.

**Feasibility**:
- Data Source: CAMEO
- Compute: 1 GPU
- Concrete Baselines: ESMFold
- Validation Metrics: TM-score

**MVP Plan**:
- MVP Scope: Adapter only.
- MVP Baseline: ESMFold
- MVP Budget: Small benchmark subset.
- MVP Success Test: Improve TM-score.

**Novelty**: Narrowed retrieval conditioning under a fixed baseline.
""".strip()
    generator = _build_generator_stub([markdown])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert "Scientific Intuition:" in result
    assert "flexible local residue neighborhoods" in result
    assert generator.last_ideation_metadata["fallback_used"] is False
    assert generator.last_ideation_metadata["parse_success"] is True


def test_finalize_structured_draft_does_not_emit_half_sentence_scientific_intuition():
    draft = _valid_draft_payload()
    draft["scientific_story"] = (
        "Orphan proteins and dark proteome sequences lack detectable homologous sequences for MSA construction, "
        "leading to severe accuracy degradation in MSA-reliant structure prediction methods. "
        "This proposal leverages universal, MSA-independent physicochemical properties of amino acids that directly "
        "mediate local backbone and structure formation as auxiliary inputs to a pre-trained multi-state structure "
        "prediction model, without modifying core model weights or sampling logic."
    )
    generator = _build_generator_stub(["invalid finalize response"])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert "Scientific Intuition:" in result
    assert "local backbone and structure formation" in result
    assert "directly mediate local backbone and." not in result


def test_generate_structured_draft_keeps_scientific_story_when_below_soft_limit():
    payload = _valid_draft_payload()
    payload["scientific_story"] = (
        "Sentence one explains why orphan proteins lack homologous context for MSA construction. "
        "Sentence two explains why MSA-independent physicochemical priors could preserve local structure cues. "
        "Sentence three explains that the mechanism should bias early geometry without changing core weights. "
        "Sentence four explains that this is intended as bounded narrative framing only. "
        "Sentence five restates that the intuition should remain narrative and non-technical. "
        "Sentence six emphasizes that the causal story should remain coherent even when compressed. "
        "Sentence seven adds extra narrative padding so the payload clearly exceeds the soft preservation limit."
    )
    compressed_story = (
        "Orphan proteins lack homologous context for MSA construction, so MSA-independent physicochemical priors may preserve early local structure cues without changing core weights."
    )
    generator = _build_generator_stub([json.dumps(payload), compressed_story])

    result = generator.generate_structured_draft(
        goal="Improve protein structure prediction",
        domain_focused_prompt="Protein structure context",
        strategy={"angle": "data_driven"},
    )

    assert result["scientific_story"] == payload["scientific_story"]
    assert len(generator.llm.calls) == 1


def test_compress_scientific_story_uses_llm_only_when_over_soft_limit():
    generator = _build_generator_stub(["compressed intuition."])
    overlong_story = " ".join(["Narrative sentence."] * 120)

    result = generator._compress_scientific_story_if_needed(overlong_story)

    assert result == "compressed intuition."
    assert len(generator.llm.calls) == 1
    assert "Condense the following scientific intuition" in generator.llm.calls[0]["args"][1]


def test_finalize_structured_draft_uses_deterministic_markdown_fallback():
    draft = _valid_draft_payload()
    draft["scientific_story"] = "The intuition is that the fold landscape should be modeled as locally ambiguous before global commitment."
    generator = _build_generator_stub(["invalid finalize response"])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert "**Core Innovation**" in result
    assert "**Innovation Components**" in result
    assert "**Specific Method**" in result
    assert "**Falsifiability Conditions**" in result
    assert "**Feasibility**" in result
    assert "**MVP Plan**" in result
    assert "**Novelty**" in result
    assert "ESMFold" in result
    assert "Scientific Intuition:" in result
    assert generator.last_ideation_metadata["fallback_used"] is True
    assert generator.last_ideation_metadata["parse_success"] is False


def test_finalize_structured_draft_retries_when_first_markdown_drifts():
    draft = _valid_draft_payload()
    drifted_markdown = """
**Core Innovation**: A diffusion decoder improves global structure generation.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add a diffusion decoder. - [EMPIRICAL] - Compare against AlphaFold2.

**Specific Method**:
- Architecture: Replace the baseline with a diffusion backbone.
- Loss Function: Use denoising objectives.
- Training Strategy: Full-model training.

**Mathematical Formalization**: Diffusion equations are central.

**Falsifiability Conditions**: If RMSD does not improve on CASP, the claim fails.

**Feasibility**:
- Data Source: CASP
- Compute: 8 GPUs
- Concrete Baselines: AlphaFold2
- Validation Metrics: rmsd

**MVP Plan**:
- MVP Scope: Full diffusion training.
- MVP Baseline: AlphaFold2
- MVP Budget: Large benchmark campaign.
- MVP Success Test: Improve RMSD.

**Novelty**: Full diffusion decoding.
""".strip()
    corrected_markdown = """
**Core Innovation**: A retrieval-conditioned adapter improves local geometry under bounded compute.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add retrieval-conditioned local features. - [EMPIRICAL] - Compare against ESMFold.

**Specific Method**:
- Architecture: Extend ESMFold with a local adapter.
- Loss Function: Use the baseline loss plus a minimal auxiliary term.
- Training Strategy: Freeze the backbone.

**Mathematical Formalization**: Minimal equations are deferred.

**Falsifiability Conditions**: If the adapter does not improve TM-score on CAMEO, the claim fails.

**Feasibility**:
- Data Source: cameo
- Compute: 1 GPU
- Concrete Baselines: ESMFold
- Validation Metrics: tm_score

**MVP Plan**:
- MVP Scope: Adapter only.
- MVP Baseline: ESMFold
- MVP Budget: Small benchmark subset for single_state_structure_prediction on cameo.
- MVP Success Test: Improve tm_score.

**Novelty**: Narrowed retrieval conditioning under a fixed baseline.
""".strip()
    generator = _build_generator_stub([drifted_markdown, corrected_markdown])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert result == corrected_markdown
    assert generator.last_ideation_metadata["fallback_used"] is False
    assert generator.last_ideation_metadata["parse_success"] is True
    assert generator.last_ideation_metadata["retry_used"] is True
    assert generator.last_ideation_metadata["semantic_drift_detected"] is True
    assert len(generator.llm.calls) == 2
    assert "STRICT RETRY MODE" in generator.llm.calls[1]["args"][1]


def test_finalize_structured_draft_falls_back_when_retry_still_drifts():
    draft = _valid_draft_payload()
    drifted_markdown = """
**Core Innovation**: A diffusion decoder improves global structure generation.

**Innovation Components** (MUST be independently verifiable):
- Component A: Add a diffusion decoder. - [EMPIRICAL] - Compare against AlphaFold2.

**Specific Method**:
- Architecture: Replace the baseline with a diffusion backbone.
- Loss Function: Use denoising objectives.
- Training Strategy: Full-model training.

**Mathematical Formalization**: Diffusion equations are central.

**Falsifiability Conditions**: If RMSD does not improve on CASP, the claim fails.

**Feasibility**:
- Data Source: CASP
- Compute: 8 GPUs
- Concrete Baselines: AlphaFold2
- Validation Metrics: rmsd

**MVP Plan**:
- MVP Scope: Full diffusion training.
- MVP Baseline: AlphaFold2
- MVP Budget: Large benchmark campaign.
- MVP Success Test: Improve RMSD.

**Novelty**: Full diffusion decoding.
""".strip()
    generator = _build_generator_stub([drifted_markdown, drifted_markdown])

    result = generator.finalize_structured_draft(
        draft,
        domain="protein_structure",
    )

    assert result != drifted_markdown
    assert "**Core Innovation**" in result
    assert "ESMFold" in result
    assert "cameo" in result.lower()
    assert generator.last_ideation_metadata["fallback_used"] is True
    assert generator.last_ideation_metadata["parse_success"] is False
    assert generator.last_ideation_metadata["retry_used"] is True
    assert generator.last_ideation_metadata["semantic_drift_detected"] is True
    assert generator.last_ideation_metadata["drift_issue_count"] > 0
