from core.stage_io_schema import validate_stage_payload


def test_stage_io_does_not_materialize_checkpoint_migration_shadow():
    is_valid, payload, errors = validate_stage_payload(
        "domain_identification",
        {
            "user_goal": "Original goal",
            "goal": "Normalized goal",
            "search_keywords": "science",
            "domain": "unknown",
        },
    )

    assert is_valid is True
    assert errors == []
    assert "migration_shadow" not in payload
    assert "domain_context_v2" not in payload
    assert "domain_context" not in payload


def test_stage_io_keeps_legacy_domain_context_shape_and_values_opaque():
    legacy_context = {
        "name": "Catalysis",
        "focus": "Catalyst design",
        "key_gaps": ["active-site selectivity"],
        "custom_legacy_field": {"preserve": True},
    }
    is_valid, payload, errors = validate_stage_payload(
        "domain_identification",
        {
            "user_goal": "Original catalyst goal",
            "goal": "Develop catalysts.",
            "search_keywords": "catalyst",
            "domain": "catalysis",
            "domain_context": legacy_context,
        },
    )

    assert is_valid is True
    assert errors == []
    assert payload["domain_context"] == legacy_context


def test_stage_io_malformed_legacy_object_behavior_remains_unchanged():
    is_valid, payload, errors = validate_stage_payload(
        "domain_identification",
        {
            "user_goal": "Original catalyst goal",
            "goal": "Develop catalysts.",
            "search_keywords": "catalyst",
            "domain": "catalysis",
            "domain_context": "malformed context",
        },
    )

    assert is_valid is False
    assert payload["domain_context"] == {"_raw": "malformed context"}
    assert errors == ["$.domain_context: expected object, got str"]
