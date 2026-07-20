# agents/domain_adapter.py
"""
Domain Adapter for AI4S Hypothesis Generation
Automatically adapts hypothesis generation strategy based on target domain
"""
import json
import re
from copy import deepcopy

from agents.base import BaseAgent
from core.domain_context import (
    build_routing_identity,
    build_unresolved_domain_context_v2,
)
from core.llm import LLMProvider
from core.settings import HypothesisConfig


DOMAIN_KEYWORDS = {
    "protein_structure": [
        "protein", "fold", "residue", "amino acid", "peptide", "alpha helix", "beta sheet",
        "secondary structure", "tertiary structure", "quaternary structure", "pLDDT",
        "RMSD", "TM-score", "DockQ", "CAPRI", "PDB", "casp", "alphafold", "ESM",
        "RosettaFold", "protein design", "protein docking", "protein-protein interaction"
    ],
    "mathematical_discovery": [
        "theorem", "proof", "conjecture", "lemma", "axiom", "formal verification",
        "lean", "coq", "isabelle", "ATP", "automated theorem proving", "formal proof",
        "mathematical reasoning", "symbolic", "algebra", "geometry", "topology", "number theory"
    ],
    "mrna_lnp": [
        "mrna", "lnp", "lipid nanoparticle", "vaccine", "vaccination", "moderna",
        "biontech", "pfizer", "transfection", "delivery", "lipid", "ionizable lipid",
        "encapsulation", "immunogenicity", "booster"
    ],
    "molecular_dynamics": [
        "molecular dynamics", "md simulation", "trajectory", "force field", "amber",
        "charmm", "gieff", "gromacs", "namd", "lammps", "nvt", "npt", "ensemble",
        "free energy", "mm/pbsa", "membrane", "protein folding", "conformational"
    ],
    "materials_design": [
        "materials", "catalyst", "battery", "energy storage", "DFT",
        "bandgap", "electronic structure", "first principles", "ab initio", "VASP",
        "materials project", "materials genome", "inverse design", "property prediction",
        "solid state", "crystal", "phonon", "thermoelectric", "superconductor"
    ],
    "computational_chemistry": [
        "quantum chemistry", "computational chemistry", "molecular orbital", "DFT",
        "post-HF", "CCSD", "MP2", "coupled cluster", "reaction energy", "activation energy",
        "QM/MM", "solvation", "chemical reaction", "reaction mechanism", "transition state",
        "wavefunction", "electronic structure"
    ],
    "quantum_ml": [
        "quantum", "qubit", "quantum computing", "quantum machine learning", "VQE",
        "quantum circuit", "entanglement", "quantum neural network", "QNN", "QAOA",
        "variational quantum", "quantum error", "NISQ", "quantum advantage", "quantum simulation",
        "IBMQ", "braket", "cirq", "qiskit"
    ],
    "climate_modeling": [
        "climate", "weather", "forecast", "meteorology", "atmospheric", "GCM", "climate model",
        "global warming", "temperature prediction", "precipitation", "ENSO", "El Nino",
        "climate change", "WRF", "CESM", "NCEP", "reanalysis", "climate projection"
    ],
    "neuroscience": [
        "brain", "neuron", "neural", "fMRI", "EEG", "MEG", "brain network", "connectome",
        "brain imaging", "neuroscience", "cognitive", "synapse", "neural signal",
        "brain atlas", "neuronal", "neural decoding", "brain-computer interface", "BCI"
    ],
    "drug_design": [
        "drug", "ligand", "molecule", "ADMET", "QSAR", "molecular docking", "virtual screening",
        "drug discovery", "compound", "pharmacophore", "molecular property", "bioactivity",
        "binding affinity", "lead compound", "hit identification", "molecule generation"
    ],
    "catalysis": [
        "catalyst", "catalytic", "turnover", "selectivity", "reaction mechanism",
        "heterogeneous catalysis", "homogeneous catalysis", "enzyme", "Sabatier principle",
        "volcano plot", "activation barrier", "active site", "Tafel", "kinetics"
    ],
    "astronomy": [
        "galaxy", "astronomy", "telescope", "exoplanet", "spectrum", "gravitational wave",
        "cosmology", "astrophysics", "stellar", "planet formation", "dark matter",
        "JWST", "HST", "LSST", "SDSS", "spectral analysis", "celestial"
    ],
    "fluid_dynamics": [
        "fluid dynamics", "fluid flow", "CFD", "turbulence", "Navier", "Stokes", "aerodynamic", "Reynolds",
        "computational fluid", "laminar", "turbulent", "boundary layer", "pressure",
        "wind tunnel", "flow simulation", "combustion", "multiphase"
    ],
    "seismology": [
        "earthquake", "seismic", "seismology", "fault", "magnitude", "tsunami",
        "seismic wave", "hypocenter", "earthquake prediction", "seismogram", "P-wave",
        "S-wave", "surface wave", "Richter", "moment magnitude", "seismic hazard"
    ],
    "electronics": [
        "semiconductor", "transistor", "chip", "device", "electronics", "silicon",
        "FET", "Moore law", "integrated circuit", "VLSI", "device simulation",
        "TCAD", "device physics", "carrier transport"
    ]
}


def normalize_legacy_domain_key(domain_key):
    """Normalize an explicit legacy routing key without inferring another one."""

    normalized = re.sub(
        r"[\s-]+",
        "_",
        str(domain_key or "").strip().lower(),
    )
    if normalized in DOMAIN_KEYWORDS or normalized == "unknown":
        return normalized
    return "unknown"


def resolve_legacy_domain_match(goal):
    """Return deterministic legacy routing evidence from the single live catalog."""

    goal_lower = str(goal or "").lower()
    scored_domains = []
    for domain_key, keywords in DOMAIN_KEYWORDS.items():
        score = sum(
            1
            for keyword in keywords
            if str(keyword or "").lower() in goal_lower
        )
        if score > 0:
            scored_domains.append((domain_key, score))

    if not scored_domains:
        return {
            "domain_key": "unknown",
            "status": "unknown",
            "score": 0,
            "tied_domain_keys": [],
        }

    best_score = max(score for _, score in scored_domains)
    tied_domain_keys = sorted(
        domain_key
        for domain_key, score in scored_domains
        if score == best_score
    )
    if len(tied_domain_keys) > 1:
        return {
            "domain_key": "unknown",
            "status": "ambiguous",
            "score": best_score,
            "tied_domain_keys": tied_domain_keys,
        }
    return {
        "domain_key": tied_domain_keys[0],
        "status": "resolved",
        "score": best_score,
        "tied_domain_keys": [],
    }


# A0 migration-only broad catalog. Live routing continues to use DOMAIN_KEYWORDS
# and DomainAdapter.DOMAIN_CONFIG until the separately reviewed activation gate.
TARGET_DOMAIN_CONFIG = {
    "ai4bio": {"name": "AI for Biology"},
    "ai4chem": {"name": "AI for Chemistry"},
    "ai4materials": {"name": "AI for Materials"},
    "ai4physics": {"name": "AI for Physics"},
    "ai4climate": {"name": "AI for Climate"},
    "ai4energy": {"name": "AI for Energy"},
    "ai4math": {"name": "AI for Mathematics"},
    "ai4robotics": {"name": "AI for Robotics"},
    "ai4engineering": {"name": "AI for Engineering"},
    "ai4medicine": {"name": "AI for Medicine"},
    "ai4neuroscience": {"name": "AI for Neuroscience"},
    "ai4astronomy": {"name": "AI for Astronomy"},
    "ai4geoscience": {"name": "AI for Geoscience"},
    "ai4ocean": {"name": "AI for Ocean Science"},
    "ai4agriculture": {"name": "AI for Agriculture"},
    "unknown": {"name": "General AI for Science"},
}


# This table is a legacy checkpoint reader, not a fresh-run classifier. Legacy
# values that can reasonably belong to more than one broad field are omitted and
# therefore downgrade to unknown instead of guessing a parent field.
LEGACY_DOMAIN_KEY_MAP = {
    "protein_structure": "ai4bio",
    "mathematical_discovery": "ai4math",
    "materials_design": "ai4materials",
    "computational_chemistry": "ai4chem",
    "quantum_ml": "ai4physics",
    "climate_modeling": "ai4climate",
    "neuroscience": "ai4neuroscience",
    "astronomy": "ai4astronomy",
    "seismology": "ai4geoscience",
    "unknown": "unknown",
}


def resolve_legacy_domain_routing(legacy_domain_key):
    legacy_input = str(legacy_domain_key or "unknown").strip() or "unknown"
    mapped_domain_key = LEGACY_DOMAIN_KEY_MAP.get(legacy_input)
    if mapped_domain_key and mapped_domain_key != "unknown":
        return {
            "domain_key": mapped_domain_key,
            "status": "resolved",
            "legacy_input": legacy_input,
            "reason": "unambiguous_legacy_domain_mapping",
        }
    if legacy_input in DOMAIN_KEYWORDS:
        return {
            "domain_key": "unknown",
            "status": "ambiguous",
            "legacy_input": legacy_input,
            "reason": "ambiguous_legacy_domain_mapping",
        }
    return {
        "domain_key": "unknown",
        "status": "unknown",
        "legacy_input": legacy_input,
        "reason": (
            "explicit_unknown_legacy_domain"
            if legacy_input == "unknown"
            else "unrecognized_legacy_domain"
        ),
    }


def build_legacy_domain_context_v2(
    *,
    legacy_domain_key,
    task_descriptor="",
    activation_state="shadow",
):
    routing = resolve_legacy_domain_routing(legacy_domain_key)
    routing_identity = build_routing_identity(
        domain_key=routing["domain_key"],
        task_descriptor=str(task_descriptor or "").strip(),
        resolution={
            "status": routing["status"],
            "source": "legacy_reader",
            "legacy_input": routing["legacy_input"],
            "reason": routing["reason"],
        },
    )
    return build_unresolved_domain_context_v2(
        routing_identity=routing_identity,
        legacy_projection={
            "domain_key": routing["legacy_input"],
            "mapped_domain_key": routing["domain_key"],
            "mapping_status": routing["status"],
            "reason": routing["reason"],
        },
        activation_state=activation_state,
    )


def _deep_merge_dicts(base, override):
    merged = deepcopy(base) if isinstance(base, dict) else {}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_dicts(merged.get(key, {}), value)
        else:
            merged[key] = deepcopy(value)
    return merged


DEFAULT_PAPER_ADAPTER_CONFIG = {
    "plotting": {
        "metric_semantics": {
            "preferred_metric_tokens": [],
            "metric_label_map": {},
            "cohort_order": [],
            "ablation_component_order": [],
        }
    },
    "artifact_plan": {
        "appendix_repro_claim_text": (
            "The appendix should expose reproducibility-facing evidence for dataset "
            "partitions, evaluation cohort counts, control rules, and the established "
            "ablation protocol."
        ),
        "main_comparison_title_template": "Matched baseline versus model {metric_label} comparison",
        "main_comparison_caption_stub_template": "Matched baseline and model {metric_label} summary rows.",
        "main_comparison_caption_intent_template": (
            "Visualize the matched baseline-versus-model {metric_label} comparisons "
            "that support the main experiments claim on {dataset_excerpt}."
        ),
        "main_ablation_title_template": "Controlled ablation {metric_label} summary",
        "main_ablation_caption_stub_template": "Controlled ablation {metric_label} on representative comparison rows.",
        "main_ablation_summary_requirements": [
            "Cover the most decision-relevant ablation components together.",
            "Keep component, cohort, comparison, and metric semantics recoverable from the plotted rows.",
        ],
        "appendix_method_pipeline_caption_stub": (
            "Appendix pipeline summary for dataset partitioning, reference/context "
            "construction, controlled conditioning, and evaluation."
        ),
        "appendix_method_pipeline_caption_intent": (
            "Expose the method pipeline in appendix form so reviewers can trace the "
            "controlled data preparation, reference/context construction, intervention "
            "path, and evaluation flow without relying on prose alone."
        ),
        "appendix_leakage_control_caption_stub": (
            "Appendix summary of partition controls, cohort construction, and fairness checks."
        ),
        "appendix_leakage_control_caption_intent": (
            "Make the control path explicit by summarizing partition boundaries, "
            "evaluation-control rules, and cohort target counts in one appendix artifact."
        ),
        "appendix_repro_table_caption_stub": (
            "Appendix table for dataset partitions, cohort counts, control rules, "
            "training configuration, artifact index, and placeholder disclosure fields."
        ),
        "appendix_repro_table_caption_intent": (
            "Provide a reviewer-facing reproducibility table for dataset partitions, "
            "cohort target counts, control rules, training configuration, artifact index, "
            "and placeholder disclosure fields."
        ),
    },
    "appendix": {
        "method_pipeline_steps": [
            {
                "step": "1. Dataset partition",
                "description": (
                    "Build the evaluation slice from the exported real-data package and "
                    "keep the declared evaluation partitions explicit."
                ),
                "evidence": "dataset_manifest_json",
            },
            {
                "step": "2. Reference context",
                "description": (
                    "Construct the frozen reference/context pool from the exported "
                    "upstream slice before the controlled intervention is applied."
                ),
                "evidence": "experiment_materials_handoff.ablation_summary.controlled_fairness_check",
            },
            {
                "step": "3. Context retrieval",
                "description": (
                    "Retrieve supporting context or prototypes under the configured "
                    "candidate-pool and scoring controls."
                ),
                "evidence": "stage4_exploration_summary.multi_dataset_validation",
            },
            {
                "step": "4. Controlled intervention",
                "description": (
                    "Inject the targeted modeling change and compare controlled variants "
                    "under matched evaluation conditions."
                ),
                "evidence": "stage5_component_ablation.ablation_table",
            },
            {
                "step": "5. Task evaluation",
                "description": (
                    "Evaluate the exported main metric and ablation effects on the "
                    "declared evaluation partitions with cohort-level reporting when available."
                ),
                "evidence": "paired_metric_rows + ablation_rows",
            },
        ],
        "leakage_control_steps": [
            {
                "step": "Partition control",
                "description": (
                    "Keep reference/context sources separated from the evaluation "
                    "partitions described in the exported package."
                ),
                "evidence": "dataset manifest + stage4 exploration summary",
            },
            {
                "step": "Cohort accounting",
                "description": (
                    "Track declared evaluation cohorts explicitly instead of collapsing "
                    "them into one aggregate summary."
                ),
                "evidence": "multi_dataset_validation",
            },
            {
                "step": "Fair ablations",
                "description": (
                    "Keep shared training and evaluation conditions fixed so only the "
                    "targeted ablation changes."
                ),
                "evidence": "controlled_fairness_check",
            },
            {
                "step": "Protocol anchor",
                "description": (
                    "Retain the established reference path as an explicit controlled "
                    "comparison rather than silently replacing it."
                ),
                "evidence": "stage4 exploration report",
            },
        ],
        "reproducibility_fields": {
            "control_rule_field": "control_rule",
            "control_rule_value": (
                "Keep declared evaluation partitions and control rules explicit in "
                "the exported validation path."
            ),
            "control_rule_evidence": "stage exploration summary + controlled_fairness_check",
            "reference_pool_field": "reference_pool",
            "reference_pool_template": "reference/context items={reference_count}",
            "reference_pool_evidence": "dataset_manifest_json.memory_files",
            "training_protocol_template": (
                "seed_scope={seed_scope}; same_seed={same_seed}; protocol=controlled ablation"
            ),
        },
    },
}


class DomainAdapter:
    DOMAIN_CONFIG = {
        "protein_structure": {
            "name": "Protein Structure Prediction",
            "focus": "New architectures/features/training paradigms/dynamic modeling",
            "metrics": "RMSD, TM-score, pLDDT, DockQ, CAPRI",
            "key_gaps": [
                "Multi-conformation prediction (ensemble)",
                "Protein-protein dynamic interaction",
                "Zero-shot generalization to unknown targets",
                "Conditional generation",
                "Covalent modification prediction"
            ],
            "sota_keywords": ["AlphaFold", "ESM", "RoseTTAFold", "Equivariant", "Diffusion"],
            "paper_structure": ["Introduction", "Related Work", "Methodology", "Experiments", "Results", "Discussion"],
            "required_sections": [
                "Dataset description (PDB, CASP, SCOPE)",
                "Evaluation metrics (TM-score, RMSD)",
                "Baseline methods (AlphaFold2, RoseTTAFold2)",
                "Ablation study",
                "Limitations analysis"
            ]
        },
        "mathematical_discovery": {
            "name": "Mathematical Discovery & Theorem Proving",
            "focus": "New theorems/constructs/proof strategies/counterexample discovery",
            "metrics": "Proof length, automation degree, novelty, complexity",
            "key_gaps": [
                "Complex conjecture proving",
                "Intuitive reasoning",
                "Cross-domain connections (algebra-geometry)",
                "Counterexample discovery",
                "Conjecture generation"
            ],
            "sota_keywords": ["Lean", "Coq", "ATP", "LLM theorem proving", "formal verification"],
            "paper_structure": ["Introduction", "Background", "Main Results", "Proof Techniques", "Applications", "Discussion"],
            "required_sections": [
                "Formal background",
                "Main theorem statement",
                "Proof strategy explanation",
                "Comparison with existing proofs",
                "Verification notes"
            ]
        },
        "mrna_lnp": {
            "name": "mRNA/LNP Drug Design",
            "focus": "New carriers/formulations/delivery mechanisms/AI design",
            "metrics": "Transfection efficiency, safety, yield, stability, tissue specificity",
            "key_gaps": [
                "Tissue-specific delivery",
                "Large-scale synthesis optimization",
                "AI-driven formulation design",
                "Novel lipid molecule design",
                "In-vivo validation"
            ],
            "sota_keywords": ["LNP", "mRNA vaccine", "lipid nanoparticle", "delivery", "Moderna", "BioNTech"],
            "paper_structure": ["Introduction", "Related Work", "Materials and Methods", "Results", "Discussion", "Conclusion"],
            "required_sections": [
                "Experimental materials",
                "LNP formulation details",
                "In-vitro/in-vivo validation methods",
                "Safety evaluation",
                "Comparison with existing delivery systems"
            ]
        },
        "molecular_dynamics": {
            "name": "Molecular Dynamics Simulation",
            "focus": "Force field development/sampling methods/free energy calculation/enhanced sampling",
            "metrics": "RMSD, RMSF, deviation, free energy barrier, correlation time, energy conservation",
            "key_gaps": [
                "Long-timescale simulation (millisecond)",
                "Coarse-graining and all-atom mapping",
                "Enhanced sampling methods",
                "Force field accuracy improvement",
                "Protein folding pathways"
            ],
            "sota_keywords": ["GROMACS", "AMBER", "CHARMM", "OpenMM", "Metadynamics", "Replica Exchange", "AlphaFold MD"],
            "paper_structure": ["Introduction", "Methods", "Results", "Discussion"],
            "required_sections": [
                "Simulation system description",
                "Force field and parameters",
                "Simulation details (temperature, pressure, timestep)",
                "Analysis metrics definition",
                "Comparison with experimental data"
            ]
        },
        "materials_design": {
            "name": "Materials Design",
            "focus": "Materials discovery/property prediction/inverse design/high-throughput screening",
            "metrics": "Bandgap, formation energy, stability, mobility, thermoelectric figure of merit, Curie temperature",
            "key_gaps": [
                "Inverse design (target-to-material)",
                "Multi-objective optimization",
                "Materials stability prediction",
                "Interface properties",
                "Real-condition simulation"
            ],
            "sota_keywords": ["Materials Project", "DFT", "CGCNN", "MEGNet", "Graph Networks", "Crystal GAN"],
            "paper_structure": ["Introduction", "Methods", "Results", "Discussion"],
            "required_sections": [
                "Computational methods (DFT/ML)",
                "Dataset description",
                "Materials screening criteria",
                "Experimental validation",
                "Stability analysis"
            ]
        },
        "computational_chemistry": {
            "name": "Computational Chemistry",
            "focus": "Electronic structure/reaction mechanism/spectrum prediction/medicinal chemistry",
            "metrics": "Energy error, reaction barrier, vibrational frequency, ionization potential, electron affinity",
            "key_gaps": [
                "High-accuracy (CCSDT-level) efficiency",
                "Excited state calculation",
                "Non-adiabatic dynamics",
                "Solvation effects",
                "Large system calculation"
            ],
            "sota_keywords": ["DFT", "CCSD(T)", "Gaussian", "ORCA", "PySCF", "TDA", "EOM-CC"],
            "paper_structure": ["Introduction", "Computational Methods", "Results", "Discussion"],
            "required_sections": [
                "Computational methods and basis sets",
                "Ground/excited state properties",
                "Reaction mechanism analysis",
                "Comparison with experiments",
                "Error analysis"
            ]
        },
        "quantum_ml": {
            "name": "Quantum Machine Learning",
            "focus": "Quantum algorithms/quantum circuits/quantum classifiers/quantum optimization",
            "metrics": "Accuracy, quantum advantage, circuit depth, fidelity, training time",
            "key_gaps": [
                "NISQ optimization",
                "Quantum-classical hybrid architecture",
                "Quantum error correction",
                "Practical applications (chemistry/optimization)",
                "Scalability"
            ],
            "sota_keywords": ["VQE", "QAOA", "QNN", "QRL", "Quantum CNN", "Parametrized Quantum Circuit", "Pennylane", "Cirq", "Qiskit"],
            "paper_structure": ["Introduction", "Quantum Methods", "Experiments", "Results", "Discussion"],
            "required_sections": [
                "Quantum circuit design",
                "Classical and quantum resource analysis",
                "Benchmark testing",
                "Practical task performance",
                "Noise robustness"
            ]
        },
        "climate_modeling": {
            "name": "Climate & Weather Modeling",
            "focus": "Climate prediction/weather prediction/extreme events/attribution analysis",
            "metrics": "RMSE, ACC, forecast skill, extreme event recall, climate sensitivity",
            "key_gaps": [
                "Subseasonal-to-seasonal prediction (S2S)",
                "Extreme event prediction",
                "Physical consistency constraints",
                "Multi-scale coupling",
                "Attribution analysis"
            ],
            "sota_keywords": ["FourCastNet", "Pangu-Weather", "GraphCast", "Deep Learning Weather", "WRF", "CESM", "ERA5"],
            "paper_structure": ["Introduction", "Methods", "Results", "Discussion"],
            "required_sections": [
                "Model architecture",
                "Training data description",
                "Evaluation metrics and benchmarks",
                "Extreme event analysis",
                "Uncertainty quantification"
            ]
        },
        "neuroscience": {
            "name": "Neuroscience",
            "focus": "Brain network analysis/neural signal decoding/brain-computer interface/neural modeling",
            "metrics": "Decoding accuracy, ROC-AUC, information transfer rate, correlation coefficient",
            "key_gaps": [
                "Multi-modal fusion (fMRI+EEG+MEG)",
                "Causal relationship inference",
                "Few-shot learning",
                "Interpretability",
                "Real-time decoding"
            ],
            "sota_keywords": ["BrainNet", "Graph Neural Network", "BCI", "Neural Decoding", "fMRI analysis", "EEG classification", "Brain connectome"],
            "paper_structure": ["Introduction", "Methods", "Results", "Discussion"],
            "required_sections": [
                "Data acquisition description",
                "Preprocessing pipeline",
                "Model architecture",
                "Neuroscience findings",
                "Clinical significance"
            ]
        },
        "drug_design": {
            "name": "AI Drug Design",
            "focus": "Molecular generation/property prediction/virtual screening/ADMET prediction",
            "metrics": "Binding affinity, ADMET prediction error, validity, novelty, synthesizability",
            "key_gaps": [
                "Controllable generation",
                "Multi-objective optimization",
                "Hit-to-lead optimization",
                "Protein-ligand co-design",
                "Clinical success rate"
            ],
            "sota_keywords": ["Molecular Generation", "GNN", "Transformer", "VAE", "GAN", "DrugGen", "AlphaFold for Drug", "Molecular Property Prediction"],
            "paper_structure": ["Introduction", "Methods", "Results", "Discussion"],
            "required_sections": [
                "Molecular representation",
                "Dataset and splits",
                "Generation/prediction model",
                "Wet lab validation",
                "Medicinal chemistry discussion"
            ]
        },
        "catalysis": {
            "name": "Catalytic Reactions",
            "focus": "Catalyst design/reaction prediction/mechanism discovery/reaction optimization",
            "metrics": "Conversion, selectivity, TOF, activation energy, catalyst stability",
            "key_gaps": [
                "Active site identification",
                "Reaction path prediction",
                "Catalyst stability",
                "Reaction condition optimization",
                "Lab-to-industry scale-up"
            ],
            "sota_keywords": ["Sabatier Principle", "Volcano Plot", "Microkinetic", "DFT for Catalysis", "Catalyst Screening", "Active Site Prediction"],
            "paper_structure": ["Introduction", "Computational Methods", "Results", "Discussion"],
            "required_sections": [
                "Catalyst structure description",
                "DFT calculation parameters",
                "Reaction mechanism analysis",
                "Activity descriptor",
                "Experimental validation"
            ]
        },
        "astronomy": {
            "name": "Astronomical Data Science",
            "focus": "Celestial body classification/anomaly detection/spectral analysis/gravitational wave detection",
            "metrics": "Classification accuracy, anomaly detection F1, parameter estimation error, signal-to-noise ratio",
            "key_gaps": [
                "Large-scale survey data processing",
                "Multi-messenger astronomy fusion",
                "Real-time anomaly detection",
                "Exoplanet detection",
                "Dark matter/energy constraints"
            ],
            "sota_keywords": ["JWST", "LSST", "Vera Rubin", "Gravitational Wave", "PLAsTiCC", "Astronomical Classification", "StarNet"],
            "paper_structure": ["Introduction", "Data and Methods", "Results", "Discussion"],
            "required_sections": [
                "Observation data description",
                "Data preprocessing",
                "Classification/detection method",
                "Astrophysical discoveries",
                "Statistical significance"
            ]
        },
        "fluid_dynamics": {
            "name": "Computational Fluid Dynamics",
            "focus": "Turbulence modeling/flow prediction/optimization design/multiphase flow",
            "metrics": "CFD accuracy, turbulence statistics, pressure difference error, computational efficiency, lift-drag ratio",
            "key_gaps": [
                "Turbulence closure models",
                "High Reynolds number flows",
                "Multiphase flow interfaces",
                "Shape optimization",
                "Real-time simulation"
            ],
            "sota_keywords": ["CFD", "RANS", "LES", "DNS", "Deep Learning CFD", "Physics-Informed NN", "Neural Operator", "DeepONet"],
            "paper_structure": ["Introduction", "Methodology", "Results", "Discussion"],
            "required_sections": [
                "Geometry and mesh",
                "Solver and models",
                "Boundary conditions",
                "Verification and validation",
                "Parametric study"
            ]
        },
        "seismology": {
            "name": "Seismology",
            "focus": "Earthquake prediction/seismic wave inversion/source mechanism/tsunami warning",
            "metrics": "Location error, magnitude error, prediction accuracy, warning time",
            "key_gaps": [
                "Earthquake prediction accuracy",
                "Rapid source localization",
                "Ground motion prediction",
                "Induced earthquake assessment",
                "Subsurface structure imaging"
            ],
            "sota_keywords": ["Seismic Wave", "Earthquake Prediction", "Phase Picking", "Tomography", "GPUquake", "EQTransformer", "Seismic Hazard"],
            "paper_structure": ["Introduction", "Data and Methods", "Results", "Discussion"],
            "required_sections": [
                "Seismic dataset",
                "Signal processing method",
                "Location/prediction model",
                "Case analysis",
                "Early warning system evaluation"
            ]
        },
        "electronics": {
            "name": "Electronic Device Design",
            "focus": "Device simulation/performance prediction/TCAD/chip design",
            "metrics": "Threshold voltage, mobility, power consumption, cutoff frequency, yield",
            "key_gaps": [
                "Nanodevice modeling",
                "Quantum effects",
                "Thermal management",
                "Reliability prediction",
                "3D stacking"
            ],
            "sota_keywords": ["TCAD", "Device Simulation", "MOSFET", "FinFET", "GAA", "Neuromorphic", "Device-Algorithm Co-design"],
            "paper_structure": ["Introduction", "Device Design", "Simulation Results", "Discussion"],
            "required_sections": [
                "Device structure",
                "Physical models",
                "Simulation parameters",
                "Electrical characteristics",
                "Process feasibility"
            ]
        },
        "unknown": {
            "name": "Unknown/Emerging AI4S Task",
            "focus": "New problem definition/new methods/new paradigms/cross-disciplinary exploration",
            "metrics": "Task-specific custom metrics",
            "key_gaps": [
                "Problem identification and definition",
                "Baseline establishment",
                "Evaluation criteria development",
                "Data availability",
                "Domain knowledge integration"
            ],
            "sota_keywords": ["novel problem", "cross-disciplinary", "first principles"],
            "paper_structure": ["Introduction", "Problem Formulation", "Methodology", "Experimental Design", "Discussion", "Future Work"],
            "required_sections": [
                "Problem definition and background",
                "Formal description",
                "Baseline methods",
                "Evaluation protocol",
                "Open problems"
            ]
        }
    }
    SCIENTIFIC_LENS_LIBRARY = {
        "protein_structure": [
            {
                "label": "conformational heterogeneity",
                "aliases": (
                    "multi-conformation",
                    "multi conformation",
                    "ensemble",
                    "conformational",
                    "apo_holo",
                    "apo holo",
                ),
            },
            {
                "label": "zero-shot generalization",
                "aliases": (
                    "zero-shot",
                    "zero shot",
                    "unknown targets",
                    "generalization",
                    "out-of-distribution",
                    "ood",
                ),
            },
            {
                "label": "dynamic interaction / induced-fit behavior",
                "aliases": (
                    "dynamic interaction",
                    "protein-protein dynamic interaction",
                    "induced-fit",
                    "induced fit",
                    "binding dynamics",
                    "interaction",
                ),
            },
            {
                "label": "biophysical or geometric constraint framing",
                "aliases": (
                    "biophysical",
                    "geometric",
                    "geometry",
                    "constraint",
                    "covalent modification",
                ),
            },
            {
                "label": "conditional generation",
                "aliases": (
                    "conditional generation",
                    "conditioning",
                    "conditional",
                ),
            },
        ],
    }
    
    CRITIC_PERSPECTIVES = {
        "molecular_dynamics": {
            "theoretical": """THEORETICAL CRITIQUE (Molecular Dynamics):
1. **Force Field Accuracy**: Are the force field parameters validated?
2. **Sampling Adequacy**: Is the simulation time sufficient to sample relevant conformational space?
3. **Energy Conservation**: Does the system conserve energy properly?
4. **Thermodynamic Consistency**: Do calculated properties match experimental values?""",
            "implementation": """IMPLEMENTATION CRITIQUE (Molecular Dynamics):
1. **Computational Cost**: Can this scale to systems with >100k atoms?
2. **Parallelization**: Is the implementation GPU-efficient?
3. **Trajectory Analysis**: Are analysis methods statistically robust?"""
        },
        "materials_design": {
            "theoretical": """THEORETICAL CRITIQUE (Materials Design):
1. **Stability**: Are predicted materials thermodynamically stable?
2. **Synthesis Path**: Is there a feasible synthesis route?
3. **Property Prediction Accuracy**: Are ML predictions reliable across composition space?""",
            "implementation": """IMPLEMENTATION CRITIQUE (Materials Design):
1. **DFT Accuracy**: Are DFT settings sufficient for the property of interest?
2. **High-throughput Scalability**: Can this screen millions of candidates?
3. **Experimental Validation**: Is there experimental verification?"""
        },
        "quantum_ml": {
            "theoretical": """THEORETICAL CRITIQUE (Quantum ML):
1. **Quantum Advantage**: Does this truly leverage quantum effects?
2. **Noise Resilience**: How does the method perform under realistic quantum noise?
3. **Scalability**: Can this scale beyond proof-of-concept demonstrations?""",
            "implementation": """IMPLEMENTATION CRITIQUE (Quantum ML):
1. **Hardware Requirements**: What quantum hardware is needed?
2. **Circuit Depth**: Are circuits too deep for NISQ devices?
3. **Classical Overhead**: Is the classical preprocessing/postprocessing cost manageable?"""
        },
        "climate_modeling": {
            "theoretical": """THEORETICAL CRITIQUE (Climate Modeling):
1. **Physics Consistency**: Does the model respect conservation laws?
2. **Extreme Events**: Can the model predict rare extreme events accurately?
3. **Chaos and Uncertainty**: How are chaotic effects and model uncertainty handled?""",
            "implementation": """IMPLEMENTATION CRITIQUE (Climate Modeling):
1. **Resolution**: What is the spatial/temporal resolution?
2. **Data Requirements**: Is there sufficient training data for rare events?
3. **Computational Cost**: Can this run in operational forecasting settings?"""
        },
        "drug_design": {
            "theoretical": """THEORETICAL CRITIQUE (Drug Design):
1. **Binding Mechanism**: Is the proposed binding mode physically plausible?
2. **ADMET Prediction**: Are predicted ADMET properties reliable?
3. **Selectivity**: Can the model ensure selectivity over off-targets?""",
            "implementation": """IMPLEMENTATION CRITIQUE (Drug Design):
1. **Data Quality**: Are training data biased toward certain chemotypes?
2. **Generative Diversity**: Does the model explore novel chemical space?
3. **Synthetic Accessibility**: Can generated molecules be synthesized?"""
        }
    }
    
    def __init__(self):
        self.llm = LLMProvider()
    
    def _keyword_match(self, goal):
        match = resolve_legacy_domain_match(goal)
        if match["status"] == "ambiguous":
            tied_domains = match["tied_domain_keys"]
            print(
                "   [Domain] Keyword evidence is ambiguous: "
                f"{', '.join(tied_domains)} all scored {match['score']}"
            )
            return None
        if match["status"] != "resolved":
            return None

        print(
            f"   [Domain] Keyword match: {match['domain_key']} "
            f"(score {match['score']})"
        )
        return match["domain_key"]

    def _deterministic_identify_domain(self, goal):
        return self._keyword_match(goal) or "unknown"
    
    def identify_domain(self, goal):
        keyword_result = self._keyword_match(goal)
        if keyword_result:
            return keyword_result
        
        all_domain_names = ", ".join([f"{k}: {v['name']}" for k, v in self.DOMAIN_CONFIG.items() if k != "unknown"])
        
        domain_descriptions = """
        DOMAIN DESCRIPTIONS:
        - protein_structure: Protein structure prediction, protein design
        - mathematical_discovery: Mathematical theorem proving, formal reasoning
        - mrna_lnp: mRNA vaccine, lipid nanoparticle drug delivery
        - molecular_dynamics: MD simulation, force field, trajectory analysis
        - materials_design: Materials discovery, DFT, property prediction
        - computational_chemistry: Quantum chemistry, electronic structure
        - quantum_ml: Quantum computing, quantum machine learning
        - climate_modeling: Weather forecast, climate prediction
        - neuroscience: Brain analysis, neural signal decoding
        - drug_design: Molecule generation, drug discovery
        - catalysis: Catalyst design, reaction mechanism
        - astronomy: Galaxy classification, exoplanet detection
        - fluid_dynamics: CFD, turbulence modeling
        - seismology: Earthquake prediction, seismic analysis
        - electronics: Semiconductor devices, chip design
        """
        
        prompt = f"""
        TASK: Identify which domain the following research goal belongs to.
        
        RESEARCH GOAL: {goal}
        
        AVAILABLE DOMAINS:
        {all_domain_names}
        
        {domain_descriptions}
        
        OUTPUT: 
        Just output the domain name (one word, lowercase, with underscores if needed).
        Example outputs: "protein_structure", "drug_design", "quantum_ml"
        """
        
        response = self.llm.chat(
            system_prompt="Domain classifier for AI4S research",
            user_prompt=prompt,
            temperature=0.1,
            max_retries=2
        )
        
        if not response:
            return "unknown"
        
        response = response.strip().lower()
        
        for domain_key in self.DOMAIN_CONFIG.keys():
            if domain_key in response or response in domain_key:
                return domain_key
        
        return "unknown"
    
    def get_domain_context(self, domain_key):
        context = deepcopy(
            self.DOMAIN_CONFIG.get(domain_key, self.DOMAIN_CONFIG["unknown"])
        )
        paper_adapter_override = (
            context.get("paper_adapter", {})
            if isinstance(context.get("paper_adapter", {}), dict)
            else {}
        )
        context["paper_adapter"] = _deep_merge_dicts(
            DEFAULT_PAPER_ADAPTER_CONFIG,
            paper_adapter_override,
        )
        return context
    
    def get_domain_for_goal(self, goal):
        domain_key = self.identify_domain(goal)
        context = self.get_domain_context(domain_key)
        return domain_key, context
    
    def identify_and_translate(self, goal):
        domain_descriptions = """
        DOMAIN DESCRIPTIONS:
        - protein_structure: Protein structure prediction, protein design
        - mathematical_discovery: Mathematical theorem proving, formal reasoning
        - mrna_lnp: mRNA vaccine, lipid nanoparticle drug delivery
        - molecular_dynamics: MD simulation, force field, trajectory analysis
        - materials_design: Materials discovery, DFT, property prediction
        - computational_chemistry: Quantum chemistry, electronic structure
        - quantum_ml: Quantum computing, quantum machine learning
        - climate_modeling: Weather forecast, climate prediction
        - neuroscience: Brain analysis, neural signal decoding
        - drug_design: Molecule generation, drug discovery
        - catalysis: Catalyst design, reaction mechanism
        - astronomy: Galaxy classification, exoplanet detection
        - fluid_dynamics: CFD, turbulence modeling
        - seismology: Earthquake prediction, seismic analysis
        - electronics: Semiconductor devices, chip design
        """
        
        prompt = f"""
        TASK: Analyze the research goal and provide structured information for literature search.
        
        RESEARCH GOAL (Original): {goal}
        
        {domain_descriptions}
        
        OUTPUT FORMAT (JSON only, no other text):
        {{
            "detected_language": "Chinese/English/Japanese/etc. or 'English'",
            "goal": "English translation of the research goal. If already English, use as-is but make it more professional/academic",
            "domain_key": "one domain from the list above (e.g., 'protein_structure', 'quantum_ml')",
            "domain_keywords": "5-8 domain-specific keywords separated by comma",
            "search_keywords": "10-15 keywords for academic literature search, separated by comma"
        }}
        
        IMPORTANT:
        - Output ONLY valid JSON
        - goal should be in professional academic English
        - domain_keywords should be specific to the identified domain
        - search_keywords should be diverse: mix of specific terms and general terms
        """
        
        try:
            response = self.llm.chat(
                system_prompt="You are an AI4S research goal analyzer.",
                user_prompt=prompt,
                temperature=0.2,
                max_retries=2
            )
            
            if not response:
                return self._deterministic_identify_translate(goal)
            
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                result = json.loads(json_match.group())

                required_string_fields = (
                    'detected_language',
                    'goal',
                    'domain_key',
                    'domain_keywords',
                    'search_keywords',
                )
                if not isinstance(result, dict) or any(
                    not isinstance(result.get(field), str)
                    or not result.get(field, '').strip()
                    for field in required_string_fields
                ):
                    return self._deterministic_identify_translate(goal)

                domain_key = re.sub(
                    r"[\s-]+",
                    "_",
                    result['domain_key'].strip().lower(),
                )
                if domain_key not in self.DOMAIN_CONFIG:
                    return self._deterministic_identify_translate(goal)
                
                domain_context = self.get_domain_context(domain_key)
                
                return {
                    'user_goal': goal,
                    'detected_language': result['detected_language'].strip(),
                    'goal': result['goal'].strip(),
                    'domain_key': domain_key,
                    'domain_context': domain_context,
                    'domain_keywords': result['domain_keywords'].strip(),
                    'search_keywords': result['search_keywords'].strip(),
                }
        except Exception as e:
            print(f"   [Domain] LLM identification failed: {e}")
        
        return self._deterministic_identify_translate(goal)
    
    def _deterministic_identify_translate(self, goal):
        domain_key = self._deterministic_identify_domain(goal)
        domain_context = self.get_domain_context(domain_key)
        
        return {
            'user_goal': goal,
            'detected_language': 'Unknown',
            'goal': goal,
            'domain_key': domain_key,
            'domain_context': domain_context,
            'domain_keywords': ', '.join(domain_context.get('sota_keywords', [])),
            'search_keywords': goal
        }

    def _fallback_identify_translate(self, goal):
        return self._deterministic_identify_translate(goal)

    def summarize_literature_review(self, goal, literature_review, domain_key):
        if not literature_review:
            return ""

        full_review = literature_review.strip()

        if not HypothesisConfig.LITERATURE_SUMMARY_ENABLED:
            return full_review

        if len(literature_review) <= HypothesisConfig.LITERATURE_SUMMARY_MAX_CHARS:
            return full_review

        context = self.get_domain_context(domain_key)
        prompt = f"""
        TASK: Compress the literature review into a structured hypothesis-generation brief.

        RESEARCH GOAL: {goal}
        TARGET DOMAIN: {context['name']}
        DOMAIN METRICS: {context['metrics']}
        DOMAIN GAPS: {', '.join(context.get('key_gaps', [])[:5])}

        LITERATURE REVIEW:
        {literature_review[:HypothesisConfig.LITERATURE_SUMMARY_MAX_CHARS * 2]}

        OUTPUT FORMAT (JSON ONLY):
        {{
          "dominant_methods": ["method or paradigm", "method or paradigm"],
          "datasets_or_benchmarks": ["dataset/benchmark", "dataset/benchmark"],
          "evaluation_metrics": ["metric", "metric"],
          "validated_findings": ["finding grounded in prior literature"],
          "open_gaps": ["gap or unresolved problem"],
          "quality_risks": ["risk that can make a hypothesis fail in practice"],
          "design_constraints": ["constraint that the new hypothesis should respect"]
        }}

        REQUIREMENTS:
        - Keep each item concise and evidence-oriented.
        - Prefer concrete datasets, benchmarks, metrics, and bottlenecks.
        - Do not invent papers or results not present in the review.
        - Return ONLY valid JSON.
        """

        field_map = [
            ("dominant_methods", "Dominant Methods"),
            ("datasets_or_benchmarks", "Datasets / Benchmarks"),
            ("evaluation_metrics", "Evaluation Metrics"),
            ("validated_findings", "Validated Findings"),
            ("open_gaps", "Open Gaps"),
            ("quality_risks", "Quality Risks"),
            ("design_constraints", "Design Constraints"),
        ]
        for _ in range(HypothesisConfig.LITERATURE_SUMMARY_RETRY_ATTEMPTS):
            response = self.llm.chat(
                system_prompt="You compress literature reviews into structured AI4S research briefs.",
                user_prompt=prompt,
                temperature=0.2,
                max_retries=2,
            )
            if not response:
                continue

            try:
                json_match = re.search(r"\{.*\}", response, re.DOTALL)
                if not json_match:
                    continue

                payload = json.loads(json_match.group())
                sections = []
                for key, title in field_map:
                    values = payload.get(key, [])
                    if not isinstance(values, list):
                        continue
                    cleaned = [str(item).strip() for item in values if str(item).strip()]
                    if cleaned:
                        sections.append(f"{title}: " + "; ".join(cleaned[:5]))

                if sections:
                    return "\n".join(sections).strip()
            except Exception:
                continue

        return full_review
    
    def generate_domain_focused_prompt(self, goal, literature_review, domain_key):
        context = self.get_domain_context(domain_key)
        
        prompt = f"""
        TASK:
        Generate high-quality, publishable AI4S research hypotheses for the following goal.
        
        RESEARCH GOAL: {goal}
        
        TARGET DOMAIN: {context['name']}
        DOMAIN FOCUS: {context['focus']}
        KEY RESEARCH GAPS: {', '.join(context['key_gaps'])}
        
        CONTEXT:
        [Structured Literature Brief]:
        {literature_review}
        
        REQUIREMENTS (Strict):
        1. **Sci-ML Fusion**: Combine AI with domain-specific scientific knowledge
        2. **Theoretical Depth**: Justify WHY it works using first principles
        3. **Feasibility**: Must be implementable with available data and compute
        4. **Measurability**: Define clear success metrics
        
        OUTPUT FORMAT (Strictly follow):
        --- Hypothesis 1 ---
        **Core Innovation**: [1-sentence concept]
        **Specific Method**: 
        - Architecture: [model architecture details]
        - Loss Function: [loss design]
        - Training Strategy: [training approach]
        **Mathematical Formalization**: [LaTeX if applicable]
        **Feasibility**:
        - Data Source: [required data]
        - Compute: [estimated resources]
        - Validation Metrics: {context['metrics']}
        **Novelty**: [How it differs from SOTA]
        
        --- Hypothesis 2 ---
        ...
        """
        
        return prompt

    def _extract_literature_open_gaps(self, literature_review):
        if not literature_review:
            return []

        extracted = []
        for line in str(literature_review).splitlines():
            normalized_line = str(line or "").strip()
            if not normalized_line or not normalized_line.lower().startswith("open gaps:"):
                continue
            payload = normalized_line.split(":", 1)[1] if ":" in normalized_line else ""
            parts = re.split(r";|,", payload)
            extracted.extend(
                str(part or "").strip()
                for part in parts
                if str(part or "").strip()
            )
        return extracted

    def _normalize_scientific_lens(self, value, domain_key):
        text = re.sub(r"\s+", " ", str(value or "")).strip().lower()
        if not text:
            return ""

        for entry in self.SCIENTIFIC_LENS_LIBRARY.get(domain_key, []):
            label = str(entry.get("label", "") or "").strip()
            aliases = [
                label,
                *[
                    str(alias or "").strip()
                    for alias in entry.get("aliases", ())
                    if str(alias or "").strip()
                ],
            ]
            if any(alias.lower() in text for alias in aliases if alias):
                return label

        text = re.sub(r"\([^)]*\)", "", text)
        return re.sub(r"\s+", " ", text).strip(" -/")

    def get_scientific_lens_candidates(self, domain_key, literature_review=""):
        context = self.get_domain_context(domain_key)
        literature_open_gaps = self._extract_literature_open_gaps(literature_review)
        domain_key_gaps = context.get("key_gaps", []) if isinstance(context, dict) else []
        candidate_labels = []
        seen = set()

        for raw_gap in literature_open_gaps + list(domain_key_gaps):
            normalized = self._normalize_scientific_lens(raw_gap, domain_key)
            if normalized and normalized not in seen:
                seen.add(normalized)
                candidate_labels.append(normalized)

        combined_context = " ".join(
            str(item or "").strip()
            for item in literature_open_gaps + list(domain_key_gaps)
            if str(item or "").strip()
        ).lower()
        for entry in self.SCIENTIFIC_LENS_LIBRARY.get(domain_key, []):
            label = str(entry.get("label", "") or "").strip()
            aliases = [
                label,
                *[
                    str(alias or "").strip()
                    for alias in entry.get("aliases", ())
                    if str(alias or "").strip()
                ],
            ]
            if any(alias.lower() in combined_context for alias in aliases if alias):
                if label not in seen:
                    seen.add(label)
                    candidate_labels.append(label)

        for entry in self.SCIENTIFIC_LENS_LIBRARY.get(domain_key, []):
            label = str(entry.get("label", "") or "").strip()
            if label and label not in seen:
                seen.add(label)
                candidate_labels.append(label)

        return candidate_labels

    def select_scientific_lens(self, domain_key, literature_review="", covered_lenses=None):
        normalized_covered = {
            self._normalize_scientific_lens(value, domain_key)
            for value in (covered_lenses or [])
            if self._normalize_scientific_lens(value, domain_key)
        }
        candidates = self.get_scientific_lens_candidates(
            domain_key,
            literature_review=literature_review,
        )
        for candidate in candidates:
            normalized_candidate = self._normalize_scientific_lens(candidate, domain_key)
            if normalized_candidate and normalized_candidate not in normalized_covered:
                return candidate
        return candidates[0] if candidates else ""
    
    def get_critic_perspective(self, domain_key, round_num):
        perspective_key = "theoretical" if round_num == 1 else "implementation"
        
        if domain_key in self.CRITIC_PERSPECTIVES:
            return self.CRITIC_PERSPECTIVES[domain_key].get(perspective_key, "")
        
        if perspective_key == "theoretical":
            return """THEORETICAL CRITIQUE:
1. **Scientific Validity**: Is the method grounded in domain-specific physics/theory?
2. **Novelty**: Does it provide new insight beyond existing methods?
3. **Assumption Validity**: Are the core assumptions reasonable?
4. **Generalization**: Will it work on broader cases?"""
        else:
            return """IMPLEMENTATION CRITIQUE:
1. **Data Availability**: Are sufficient training data available?
2. **Computational Cost**: Is it feasible for practical use?
3. **Reproducibility**: Can others reproduce the results?
4. **Benchmark Validity**: Are comparisons fair and comprehensive?"""
    
    def get_paper_template(self, domain_key):
        context = self.get_domain_context(domain_key)
        return {
            "sections": context["paper_structure"],
            "required_elements": context["required_sections"],
            "metrics": context["metrics"]
        }
