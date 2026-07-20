from __future__ import annotations

from typing import Any


DOMAIN_RELEVANCE_CONFIG: dict[str, dict[str, tuple[str, ...]]] = {
    "protein_structure": {
        "positive": (
            "protein",
            "proteins",
            "pdb",
            "structure",
            "structural",
            "residue",
            "residues",
            "amino",
            "peptide",
            "fold",
            "folding",
            "casp",
            "atom",
            "atoms",
            "coordinate",
            "coordinates",
            "backbone",
        ),
        "negative": (
            "iris",
            "wine",
            "adult",
            "fars",
            "tabular",
            "traffic",
            "classification",
        ),
    },
    "molecular_dynamics": {
        "positive": (
            "trajectory",
            "molecular dynamics",
            "md",
            "protein",
            "coordinates",
            "atoms",
            "simulation",
            "gromacs",
            "amber",
            "charmm",
        ),
        "negative": (
            "iris",
            "wine",
            "adult",
            "tabular",
            "classification",
        ),
    },
    "drug_design": {
        "positive": (
            "molecule",
            "molecular",
            "ligand",
            "drug",
            "compound",
            "admet",
            "binding",
            "smiles",
            "chembl",
            "zinc",
            "pubchem",
        ),
        "negative": (
            "iris",
            "wine",
            "adult",
            "traffic",
            "tabular",
        ),
    },
    "materials_design": {
        "positive": (
            "materials",
            "material",
            "crystal",
            "bandgap",
            "formation energy",
            "materials project",
            "mp-",
            "cif",
            "lattice",
        ),
        "negative": (
            "iris",
            "wine",
            "adult",
            "traffic",
            "tabular",
        ),
    },
    "climate_modeling": {
        "positive": (
            "weather",
            "climate",
            "temperature",
            "precipitation",
            "era5",
            "forecast",
            "meteorology",
            "atmospheric",
            "reanalysis",
        ),
        "negative": (
            "iris",
            "wine",
            "adult",
            "protein",
            "molecule",
        ),
    },
}


def assess_dataset_domain_relevance(
    domain: str,
    data_source: dict[str, Any] | None = None,
    *,
    latest_message: str = "",
) -> dict[str, Any]:
    normalized_domain = str(domain or "unknown").strip().lower()
    data_source = data_source if isinstance(data_source, dict) else {}
    rule = DOMAIN_RELEVANCE_CONFIG.get(normalized_domain)
    if not rule:
        return {
            "required": False,
            "relevant": True,
            "reason": "no_domain_specific_dataset_rule",
            "matched_keywords": [],
            "negative_signals": [],
            "evidence_text": _build_evidence_text(data_source, latest_message),
        }

    evidence_text = _build_evidence_text(data_source, latest_message)
    matched_keywords = [
        keyword for keyword in rule.get("positive", ()) if keyword in evidence_text
    ]
    negative_signals = [
        keyword for keyword in rule.get("negative", ()) if keyword in evidence_text
    ]

    if matched_keywords:
        return {
            "required": True,
            "relevant": True,
            "reason": "matched_domain_specific_dataset_keywords",
            "matched_keywords": matched_keywords[:8],
            "negative_signals": negative_signals[:4],
            "evidence_text": evidence_text[:400],
        }

    reason = "domain_specific_dataset_keywords_missing"
    if negative_signals:
        reason = "generic_or_mismatched_dataset_signals_detected"

    return {
        "required": True,
        "relevant": False,
        "reason": reason,
        "matched_keywords": [],
        "negative_signals": negative_signals[:4],
        "evidence_text": evidence_text[:400],
    }


def _build_evidence_text(
    data_source: dict[str, Any] | None = None,
    latest_message: str = "",
) -> str:
    data_source = data_source if isinstance(data_source, dict) else {}
    parts = []
    for key in (
        "source",
        "dataset_name",
        "dataset_id",
        "url",
        "version",
        "citation",
        "provenance",
        "description",
    ):
        value = data_source.get(key, "")
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            parts.extend(str(item) for item in value if str(item).strip())
        else:
            parts.append(str(value))
    if latest_message:
        parts.append(str(latest_message))
    return " ".join(parts).strip().lower()
