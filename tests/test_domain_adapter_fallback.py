import json

import pytest

from agents.domain_adapter import (
    DomainAdapter,
    build_legacy_domain_context_v2,
    normalize_legacy_domain_key,
    resolve_legacy_domain_match,
)


class _SingleResponseLLMStub:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) > 1:
            raise AssertionError("fallback path should not call the LLM again")
        return self.response


def _build_domain_adapter_with_llm(response):
    adapter = object.__new__(DomainAdapter)
    adapter.llm = _SingleResponseLLMStub(response)
    return adapter


def test_module_legacy_matcher_is_the_instance_fallback_owner():
    goal = "Develop calibrated protein structure prediction."

    match = resolve_legacy_domain_match(goal)
    adapter = _build_domain_adapter_with_llm("")

    assert match["domain_key"] == "protein_structure"
    assert match["status"] == "resolved"
    assert match["score"] > 0
    assert match["tied_domain_keys"] == []
    assert adapter._deterministic_identify_domain(goal) == match["domain_key"]


def test_module_legacy_matcher_returns_unknown_for_tied_evidence():
    match = resolve_legacy_domain_match(
        "Use DFT for materials and computational chemistry predictions."
    )

    assert match == {
        "domain_key": "unknown",
        "status": "ambiguous",
        "score": 2,
        "tied_domain_keys": ["computational_chemistry", "materials_design"],
    }


@pytest.mark.parametrize(
    ("raw_key", "expected"),
    [
        (" Protein-Structure ", "protein_structure"),
        ("CLIMATE MODELING", "climate_modeling"),
        ("not-a-registered-domain", "unknown"),
    ],
)
def test_explicit_legacy_domain_key_normalizes_format_or_fails_closed(
    raw_key,
    expected,
):
    assert normalize_legacy_domain_key(raw_key) == expected


@pytest.mark.parametrize("response", ["", "{not valid json}"])
def test_identify_and_translate_llm_failure_uses_deterministic_fallback_once(
    response,
):
    adapter = _build_domain_adapter_with_llm(response)

    result = adapter.identify_and_translate(
        "Improve a scientific workflow with robust validation."
    )

    assert len(adapter.llm.calls) == 1
    assert result["user_goal"] == "Improve a scientific workflow with robust validation."
    assert result["goal"] == "Improve a scientific workflow with robust validation."
    assert result["domain_key"] == "unknown"
    assert result["search_keywords"] == "Improve a scientific workflow with robust validation."


def test_identify_and_translate_llm_failure_preserves_keyword_domain_once():
    adapter = _build_domain_adapter_with_llm("{not valid json}")

    result = adapter.identify_and_translate(
        "Design catalysts with active site selectivity."
    )

    assert len(adapter.llm.calls) == 1
    assert result["domain_key"] == "catalysis"
    assert result["goal"] == "Design catalysts with active site selectivity."
    assert result["search_keywords"] == "Design catalysts with active site selectivity."


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {
            "detected_language": None,
            "goal": "Academic goal",
            "domain_key": "catalysis",
            "domain_keywords": "catalyst, selectivity",
            "search_keywords": "catalyst design",
        },
        {
            "detected_language": "English",
            "goal": [],
            "domain_key": "catalysis",
            "domain_keywords": "catalyst, selectivity",
            "search_keywords": "catalyst design",
        },
        {
            "detected_language": "English",
            "goal": "Academic goal",
            "domain_key": "not_a_domain",
            "domain_keywords": "catalyst, selectivity",
            "search_keywords": "catalyst design",
        },
        {
            "detected_language": "English",
            "goal": "Academic goal",
            "domain_key": "catalysis",
            "domain_keywords": {"bad": "type"},
            "search_keywords": "catalyst design",
        },
        {
            "detected_language": "English",
            "goal": "Academic goal",
            "domain_key": "catalysis",
            "domain_keywords": "catalyst, selectivity",
            "search_keywords": 42,
        },
        {
            "detected_language": "",
            "goal": "",
            "domain_key": "",
            "domain_keywords": "",
            "search_keywords": "",
        },
    ],
)
def test_identify_and_translate_rejects_semantically_invalid_json_objects(payload):
    adapter = _build_domain_adapter_with_llm(json.dumps(payload))
    original_goal = "Improve a scientific workflow with robust validation."

    result = adapter.identify_and_translate(original_goal)

    assert len(adapter.llm.calls) == 1
    assert result["user_goal"] == original_goal
    assert result["goal"] == original_goal
    assert result["domain_key"] == "unknown"
    assert result["search_keywords"] == original_goal
    assert all(
        isinstance(result[field], str)
        for field in (
            "user_goal",
            "detected_language",
            "goal",
            "domain_key",
            "domain_keywords",
            "search_keywords",
        )
    )
    assert isinstance(result["domain_context"], dict)


def test_identify_and_translate_accepts_complete_typed_payload():
    payload = {
        "detected_language": "English",
        "goal": "Develop selective catalysts with controllable active sites.",
        "domain_key": "catalysis",
        "domain_keywords": "catalysis, active site, selectivity",
        "search_keywords": "catalyst design, reaction mechanism, active site",
    }
    adapter = _build_domain_adapter_with_llm(json.dumps(payload))

    result = adapter.identify_and_translate("Original catalyst objective.")

    assert len(adapter.llm.calls) == 1
    assert result["user_goal"] == "Original catalyst objective."
    assert result["detected_language"] == "English"
    assert result["goal"] == payload["goal"]
    assert result["domain_key"] == "catalysis"
    assert result["domain_keywords"] == payload["domain_keywords"]
    assert result["search_keywords"] == payload["search_keywords"]


def test_deterministic_fallback_returns_unknown_for_tied_domain_evidence():
    adapter = _build_domain_adapter_with_llm("")
    goal = "Use DFT for materials and computational chemistry predictions."

    result = adapter.identify_and_translate(goal)

    assert result["domain_key"] == "unknown"
    assert result["goal"] == goal
    assert result["search_keywords"] == goal
    assert result["detected_language"] == "Unknown"


def test_deterministic_fallback_preserves_non_english_original_without_guessing():
    adapter = _build_domain_adapter_with_llm("{not valid json}")
    goal = "使用机器学习改进复杂科学系统的验证流程。"

    result = adapter.identify_and_translate(goal)

    assert result["user_goal"] == goal
    assert result["goal"] == goal
    assert result["search_keywords"] == goal
    assert result["detected_language"] == "Unknown"
    assert result["domain_key"] == "unknown"


def test_protein_goal_builds_ai4bio_routing_shadow_without_changing_live_legacy_result():
    payload = {
        "detected_language": "English",
        "goal": "Develop a new single-sequence protein structure method.",
        "domain_key": "protein_structure",
        "domain_keywords": "protein structure, single sequence",
        "search_keywords": "single-sequence protein structure prediction",
    }
    adapter = _build_domain_adapter_with_llm(json.dumps(payload))

    result = adapter.identify_and_translate("Original protein objective.")
    shadow_context = build_legacy_domain_context_v2(
        legacy_domain_key=result["domain_key"],
        task_descriptor=result["goal"],
        activation_state="shadow",
    )

    assert result["domain_key"] == "protein_structure"
    assert set(result) == {
        "user_goal",
        "detected_language",
        "goal",
        "domain_key",
        "domain_context",
        "domain_keywords",
        "search_keywords",
    }
    assert not {
        "schema_version",
        "activation_state",
        "routing_identity",
        "capability_resolution",
        "stage_snapshots",
        "host_validation_projection",
        "legacy_projection",
    }.intersection(result["domain_context"])
    assert shadow_context["routing_identity"]["domain_key"] == "ai4bio"
    assert shadow_context["capability_resolution"]["status"] == "unresolved"
    assert shadow_context["capability_resolution"]["primary_capability_key"] is None


def test_ambiguous_legacy_domain_builds_unknown_shadow_without_goal_reclassification():
    shadow_context = build_legacy_domain_context_v2(
        legacy_domain_key="molecular_dynamics",
        task_descriptor="A protein-looking goal must not override the legacy ambiguity.",
        activation_state="shadow",
    )

    resolution = shadow_context["routing_identity"]["resolution"]
    assert shadow_context["routing_identity"]["domain_key"] == "unknown"
    assert resolution["status"] == "ambiguous"
    assert resolution["legacy_input"] == "molecular_dynamics"
    assert shadow_context["capability_resolution"]["status"] == "unresolved"
