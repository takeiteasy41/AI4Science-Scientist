import agents.domain_adapter as domain_adapter_module
import agents.domain_keywords as domain_keywords_module

from agents.domain_adapter import (
    DOMAIN_KEYWORDS as ADAPTER_DOMAIN_KEYWORDS,
    LEGACY_DOMAIN_KEY_MAP,
    TARGET_DOMAIN_CONFIG,
    DomainAdapter,
    resolve_legacy_domain_routing,
)
from agents.domain_keywords import (
    DOMAIN_KEYWORD_WHITELIST,
    get_domain_from_goal,
)
from agents.literature_connectors import EUROPE_PMC_DOMAIN_ALLOWLIST


def _adapter_catalog_domains():
    return set(DomainAdapter.DOMAIN_CONFIG) - {"unknown"}


def test_direct_routing_fallback_delegates_without_a_second_keyword_catalog(
    monkeypatch,
):
    calls = []

    def _fake_resolver(goal):
        calls.append(goal)
        return {
            "domain_key": "catalysis",
            "status": "resolved",
            "score": 2,
            "tied_domain_keys": [],
        }

    monkeypatch.setattr(
        domain_keywords_module,
        "resolve_legacy_domain_match",
        _fake_resolver,
    )

    assert get_domain_from_goal("upstream goal") == "catalysis"
    assert calls == ["upstream goal"]
    assert not hasattr(domain_keywords_module, "FALLBACK_DOMAIN_KEYWORDS")


def test_adapter_domain_keywords_match_adapter_catalog_domains():
    adapter_domains = _adapter_catalog_domains()
    keyword_domains = set(ADAPTER_DOMAIN_KEYWORDS)

    assert keyword_domains == adapter_domains
    assert all(ADAPTER_DOMAIN_KEYWORDS[domain] for domain in adapter_domains)


def test_optional_domain_keyword_filters_reference_catalog_domains_only():
    adapter_domains = _adapter_catalog_domains()

    # DomainKeywordFilter coverage is intentionally partial; it must not drift
    # into unknown domains while the catalog remains split.
    assert set(DOMAIN_KEYWORD_WHITELIST).issubset(adapter_domains)
    assert all(
        DOMAIN_KEYWORD_WHITELIST[domain].get("required_keywords")
        for domain in DOMAIN_KEYWORD_WHITELIST
    )


def test_europe_pmc_domain_allowlist_references_catalog_domains_only():
    adapter_domains = _adapter_catalog_domains()

    # Europe PMC is a source-specific allowlist, not the full AI4S domain catalog.
    assert set(EUROPE_PMC_DOMAIN_ALLOWLIST).issubset(adapter_domains)
    assert "unknown" not in EUROPE_PMC_DOMAIN_ALLOWLIST


def test_shadow_target_catalog_is_exact_without_live_activation():
    assert set(TARGET_DOMAIN_CONFIG) == {
        "ai4bio",
        "ai4chem",
        "ai4materials",
        "ai4physics",
        "ai4climate",
        "ai4energy",
        "ai4math",
        "ai4robotics",
        "ai4engineering",
        "ai4medicine",
        "ai4neuroscience",
        "ai4astronomy",
        "ai4geoscience",
        "ai4ocean",
        "ai4agriculture",
        "unknown",
    }
    assert set(DomainAdapter.DOMAIN_CONFIG) == set(ADAPTER_DOMAIN_KEYWORDS) | {
        "unknown"
    }
    assert "ai4bio" not in DomainAdapter.DOMAIN_CONFIG
    assert "protein_structure" not in TARGET_DOMAIN_CONFIG
    assert not hasattr(domain_adapter_module, "CAPABILITY_CONFIG")


def test_legacy_mapping_is_reader_only_and_ambiguous_values_downgrade_to_unknown():
    assert LEGACY_DOMAIN_KEY_MAP["protein_structure"] == "ai4bio"
    assert LEGACY_DOMAIN_KEY_MAP["materials_design"] == "ai4materials"

    resolved = resolve_legacy_domain_routing("protein_structure")
    ambiguous = resolve_legacy_domain_routing("molecular_dynamics")
    missing = resolve_legacy_domain_routing("not_a_legacy_domain")

    assert resolved == {
        "domain_key": "ai4bio",
        "status": "resolved",
        "legacy_input": "protein_structure",
        "reason": "unambiguous_legacy_domain_mapping",
    }
    assert ambiguous["domain_key"] == "unknown"
    assert ambiguous["status"] == "ambiguous"
    assert missing["domain_key"] == "unknown"
    assert missing["status"] == "unknown"
