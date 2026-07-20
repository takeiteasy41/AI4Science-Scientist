import pytest

from core.codex_schema_registry import (
    build_codex_schema_root,
    build_executor_output_schema_path,
    build_reviewer_output_schema_path,
    load_json_schema,
    validate_codex_structured_output_schema,
)


def test_codex_schema_registry_paths_exist_under_resources():
    schema_root = build_codex_schema_root()
    executor_schema = build_executor_output_schema_path()
    reviewer_schema = build_reviewer_output_schema_path()

    assert schema_root.exists()
    assert executor_schema.exists()
    assert reviewer_schema.exists()
    assert executor_schema.parent == schema_root
    assert reviewer_schema.parent == schema_root


def test_codex_schema_registry_loads_executor_and_reviewer_schema():
    executor_schema = load_json_schema(build_executor_output_schema_path())
    reviewer_schema = load_json_schema(build_reviewer_output_schema_path())

    assert executor_schema["properties"]["schema_version"]["const"] == "codex_executor_output_v1"
    assert reviewer_schema["properties"]["schema_version"]["const"] == "codex_reviewer_output_v1"
    assert "artifacts" in executor_schema["required"]
    assert "verdict" in reviewer_schema["required"]
    assert executor_schema["additionalProperties"] is False
    assert reviewer_schema["additionalProperties"] is False
    assert executor_schema["properties"]["artifacts"]["additionalProperties"] is False
    assert (
        reviewer_schema["properties"]["hypothesis_faithfulness"]["additionalProperties"]
        is False
    )


def test_executor_schema_hypothesis_update_proposal_requires_all_declared_properties():
    executor_schema = load_json_schema(build_executor_output_schema_path())
    proposal_schema = executor_schema["properties"]["hypothesis_update_proposal"]

    assert sorted(proposal_schema["required"]) == [
        "change_summary",
        "proposed_text",
        "rationale",
        "status",
    ]
    assert sorted(proposal_schema["properties"].keys()) == [
        "change_summary",
        "proposed_text",
        "rationale",
        "status",
    ]


def test_reviewer_schema_avoids_allof_for_codex_structured_output_compatibility():
    reviewer_schema = load_json_schema(build_reviewer_output_schema_path())

    assert "allOf" not in reviewer_schema
    assert sorted(reviewer_schema["required"]) == sorted(
        reviewer_schema["properties"].keys()
    )


def test_paper_writer_schema_closes_and_requires_revision_response():
    writer_schema = load_json_schema(
        build_codex_schema_root() / "paper_codex_writer_output_schema.json"
    )
    revision_response = writer_schema["properties"]["revision_response"]

    assert sorted(writer_schema["required"]) == sorted(
        writer_schema["properties"].keys()
    )
    assert revision_response["type"] == "object"
    assert revision_response["additionalProperties"] is False
    assert sorted(revision_response["required"]) == sorted(
        revision_response["properties"].keys()
    )


def test_artifact_planner_adapter_schema_is_codex_structured_output_compatible():
    schema = load_json_schema(
        build_codex_schema_root()
        / "paper_stage_v2_artifact_planner_adapter_output_schema.json"
    )
    planning_unit_schema = schema["properties"]["planning_units"]["items"]

    assert sorted(schema["required"]) == sorted(schema["properties"].keys())
    assert sorted(planning_unit_schema["required"]) == sorted(
        planning_unit_schema["properties"].keys()
    )
    plotting_instructions_schema = planning_unit_schema["properties"][
        "plotting_instructions"
    ]
    registry_filter_schema = plotting_instructions_schema["properties"][
        "registry_filter"
    ]

    assert plotting_instructions_schema["additionalProperties"] is False
    assert sorted(plotting_instructions_schema["required"]) == sorted(
        plotting_instructions_schema["properties"].keys()
    )
    assert registry_filter_schema["additionalProperties"] is False
    assert sorted(registry_filter_schema["required"]) == sorted(
        registry_filter_schema["properties"].keys()
    )


def test_all_resource_codex_schemas_are_structured_output_compatible():
    schema_paths = sorted(build_codex_schema_root().glob("*.json"))

    assert schema_paths
    for schema_path in schema_paths:
        load_json_schema(schema_path)


def test_codex_schema_registry_rejects_forbidden_combinators_and_required_drift():
    with pytest.raises(ValueError):
        validate_codex_structured_output_schema(
            {
                "type": "object",
                "properties": {"foo": {"type": "string"}},
                "required": ["foo"],
                "allOf": [],
            }
        )
    with pytest.raises(ValueError):
        validate_codex_structured_output_schema(
            {
                "type": "object",
                "properties": {"foo": {"type": "string"}, "bar": {"type": "string"}},
                "required": ["foo"],
            }
        )


def test_resource_and_skill_schema_copies_stay_in_sync():
    project_root = build_codex_schema_root().parents[1]
    resource_executor = build_executor_output_schema_path().read_text(encoding="utf-8")
    resource_reviewer = build_reviewer_output_schema_path().read_text(encoding="utf-8")
    skill_executor = (
        project_root
        / "codex_skills"
        / "ai4s-experiment-executor"
        / "schemas"
        / "executor_output_schema.json"
    ).read_text(encoding="utf-8")
    skill_reviewer = (
        project_root
        / "codex_skills"
        / "ai4s-implementation-reviewer"
        / "schemas"
        / "reviewer_output_schema.json"
    ).read_text(encoding="utf-8")

    assert resource_executor == skill_executor
    assert resource_reviewer == skill_reviewer
