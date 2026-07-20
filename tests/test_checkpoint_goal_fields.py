import json

from core.checkpoint import ExperimentCheckpoint
from core.stage_io_schema import validate_stage_payload


def test_validate_stage_payload_preserves_structured_domain_fields():
    is_valid, payload, errors = validate_stage_payload(
        "domain_identification",
        {
            "user_goal": "Design a new catalyst-discovery workflow.",
            "goal": "Develop a new AI method for catalyst design.",
            "search_keywords": "catalyst design, reaction mechanism, active site",
            "domain": "catalysis",
            "domain_key": "catalysis",
            "domain_context": {
                "name": "Catalysis",
                "focus": "Catalyst design and reaction mechanism analysis",
                "key_gaps": ["selectivity", "active-site identification"],
            },
            "domain_keywords": "catalyst, turnover, selectivity",
            "detected_language": "English",
        },
    )

    assert is_valid
    assert not errors
    assert payload["domain_key"] == "catalysis"
    assert payload["domain_context"]["name"] == "Catalysis"
    assert payload["domain_keywords"] == "catalyst, turnover, selectivity"
    assert payload["detected_language"] == "English"


def test_validate_stage_payload_requires_goal_field():
    is_valid, payload, errors = validate_stage_payload(
        "domain_identification",
        {
            "user_goal": "我希望提出一种新的蛋白质结构预测方法",
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "search_keywords": "protein structure prediction, AlphaFold",
            "domain": "protein_structure",
        },
    )

    assert is_valid
    assert not errors
    assert payload["user_goal"] == "我希望提出一种新的蛋白质结构预测方法"
    assert payload["goal"] == "I aim to develop a novel method for protein structure prediction."


def test_extract_goal_reads_goal_field():
    payload = {
        "user_goal": "我希望提出一种新的蛋白质结构预测方法",
        "goal": "I aim to develop a novel method for protein structure prediction.",
    }

    assert (
        ExperimentCheckpoint.extract_goal(payload)
        == "I aim to develop a novel method for protein structure prediction."
    )


def test_save_checkpoint_persists_goal_field(tmp_path):
    checkpoint = ExperimentCheckpoint(checkpoint_dir=str(tmp_path))
    checkpoint.save_checkpoint(
        "protein_structure_001",
        "literature_search",
        {
            "user_goal": "我希望提出一种新的蛋白质结构预测方法",
            "goal": "I aim to develop a novel method for protein structure prediction.",
            "stages": {
                "literature": {
                    "review": "summary",
                    "extraction_db": {},
                    "domain": "protein_structure",
                }
            },
        },
    )

    payload = json.loads((tmp_path / "protein_structure_001.json").read_text(encoding="utf-8"))

    assert payload["data"]["user_goal"] == "我希望提出一种新的蛋白质结构预测方法"
    assert payload["data"]["goal"] == "I aim to develop a novel method for protein structure prediction."
