from typing import Dict, List

from agents.domain_adapter import (
    normalize_legacy_domain_key,
    resolve_legacy_domain_match,
)


DOMAIN_KEYWORD_WHITELIST = {
    "protein_structure": {
        "required_keywords": [
            "protein structure", "protein folding", "protein design", "protein prediction",
            "alphafold", "rosettafold", "esm", "folding", "residue", "amino acid",
            "pLDDT", "tm-score", "rmsd", "dockq", "pdb", "casp", "secondary structure",
            "tertiary structure", "protein docking", "protein-protein interaction", "masked modeling",
            "protein conformation", "alternative conformation", "apo holo", "conformer ensemble"
        ],
        "boost_keywords": [
            "equivariant", "diffusion model", "generative", "conditional generation",
            "multi-state", "ensemble prediction", "dynamic", "conformational",
            "apo holo paired set", "state transition", "functional state", "conformer set"
        ],
        "exclude_keywords": [
            "image classification", "nlp", "natural language", "text generation",
            "reinforcement learning game", "computer vision classification",
            "comprehensive survey", "scientific discovery", "multimodal llm", "multimodal llms"
        ]
    },
    
    "molecular_dynamics": {
        "required_keywords": [
            "molecular dynamics", "md simulation", "trajectory", "force field",
            "amber", "charmm", "gromacs", "namd", "lammps", "openmm",
            "free energy", "metadynamics", "replica exchange", "enhanced sampling",
            "mm/pbsa", "gbsa", "binding free energy", "umbrella sampling"
        ],
        "boost_keywords": [
            "machine learning", "neural network", "deep learning", "graph neural network",
            "kernel", "gaussian process", "markov state model", "msm"
        ],
        "exclude_keywords": [
            "image", "vision", "cnn", "transformer nlp", "language model"
        ]
    },
    
    "materials_design": {
        "required_keywords": [
            "materials", "materials design", "materials discovery", "property prediction",
            "dft", "density functional theory", "bandgap", "formation energy",
            "materials project", "crystal", "structure prediction", "inverse design",
            "high-throughput", "screening", "machine learning materials"
        ],
        "boost_keywords": [
            "graph neural network", "crystal graph", "descriptor", "element embedding",
            "composition-based", "stable materials", "catalyst", "battery", "ferroelectric"
        ],
        "exclude_keywords": [
            "image classification", "nlp", "speech", "recommendation system"
        ]
    },
    
    "drug_design": {
        "required_keywords": [
            "drug design", "molecular generation", "molecule", "ligand", "admet",
            "qsar", "molecular property", "binding affinity", "virtual screening",
            "molecular docking", "drug discovery", "bioactivity", "qikprop"
        ],
        "boost_keywords": [
            "graph gan", "vae", "transformer molecule", "reinforcement generation",
            "fragment-based", "de novo design", "lead optimization"
        ],
        "exclude_keywords": [
            "image classification", "protein structure", "materials"
        ]
    },

    "mrna_lnp": {
        "required_keywords": [
            "mrna", "mRNA", "lnp", "lipid nanoparticle", "rna delivery",
            "mrna delivery", "vaccine", "transfection", "ionizable lipid",
            "encapsulation", "delivery vehicle", "nanoparticle formulation"
        ],
        "boost_keywords": [
            "moderna", "biontech", "pfizer", "sirna", "nucleoside modification",
            "endosomal escape", "peg lipid", "biodistribution"
        ],
        "exclude_keywords": [
            "image classification", "materials crystal", "weather forecast", "astronomy"
        ]
    },
    
    "computational_chemistry": {
        "required_keywords": [
            "computational chemistry", "quantum chemistry", "electronic structure",
            "dft", "ccsd", "coupled cluster", "mp2", "post-hf", "wavefunction",
            "reaction energy", "activation barrier", "qm/mm", "solvation"
        ],
        "boost_keywords": [
            "machine learning", "neural network potential", "neural quantum chemistry",
            "atomistic", "energy prediction", "force prediction"
        ],
        "exclude_keywords": [
            "vision", "nlp", "game", "robotics"
        ]
    },

    "catalysis": {
        "required_keywords": [
            "catalysis", "catalyst", "catalysts", "catalytic",
            "heterogeneous catalysis", "homogeneous catalysis",
            "electrocatalysis", "photocatalysis", "active site",
            "turnover", "selectivity", "reaction mechanism", "adsorption",
            "activation barrier", "volcano plot", "tafel", "surface reaction"
        ],
        "boost_keywords": [
            "machine learning potential", "graph neural network", "dft",
            "density functional theory", "microkinetic", "sabatier",
            "descriptor", "high-throughput", "catalyst design",
            "active-site design", "reaction pathway"
        ],
        "exclude_keywords": [
            "image classification", "nlp", "natural language", "text generation",
            "speech recognition", "astronomy", "weather forecast",
            "recommendation system"
        ]
    },
    
    "quantum_ml": {
        "required_keywords": [
            "quantum", "qubit", "quantum computing", "quantum machine learning",
            "vqe", "qaoa", "quantum circuit", "nisq", "quantum advantage",
            "variational quantum", "quantum neural network", "qnn"
        ],
        "boost_keywords": [
            "quantum chemistry", "quantum simulation", "quantum optimization",
            "entangling", "parameterized circuit"
        ],
        "exclude_keywords": [
            "classical", "image classification", "nlp"
        ]
    },
    
    "climate_modeling": {
        "required_keywords": [
            "climate", "weather", "forecast", "meteorology", "atmospheric",
            "gcm", "climate model", "weather prediction", " ENSO", "El Nino",
            "climate change", "reanalysis", "climate projection"
        ],
        "boost_keywords": [
            "deep learning", "neural network", "graph neural network",
            "physics-informed", "data-driven", "weather forecast"
        ],
        "exclude_keywords": [
            "protein", "molecule", "drug"
        ]
    },
    
    "neuroscience": {
        "required_keywords": [
            "brain", "neuron", "neural", "fmri", "eeg", "meg",
            "brain network", "connectome", "brain imaging", "neuroscience",
            "neural decoding", "brain-computer interface", "bci"
        ],
        "boost_keywords": [
            "deep learning", "graph neural network", "functional connectivity",
            "temporal dynamics"
        ],
        "exclude_keywords": [
            "materials", "chemistry", "climate"
        ]
    }
}


class DomainKeywordFilter:
    def __init__(self, domain_key: str = "unknown"):
        self.domain_key = domain_key
        self.config = DOMAIN_KEYWORD_WHITELIST.get(domain_key, {})
    
    def get_required_keywords(self) -> List[str]:
        return self.config.get("required_keywords", [])
    
    def get_boost_keywords(self) -> List[str]:
        return self.config.get("boost_keywords", [])
    
    def get_exclude_keywords(self) -> List[str]:
        return self.config.get("exclude_keywords", [])
    
    def score_paper(self, title: str, abstract: str = "") -> Dict:
        title = title or ""
        abstract = abstract or ""
        text = (title + " " + abstract).lower()
        
        required = self.get_required_keywords()
        boost = self.get_boost_keywords()
        exclude = self.get_exclude_keywords()
        
        if not required:
            return {"score": 5.0, "reason": "unknown_domain", "should_include": True}
        
        required_matches = sum(1 for kw in required if kw.lower() in text)
        boost_matches = sum(1 for kw in boost if kw.lower() in text)
        exclude_matches = sum(1 for kw in exclude if kw.lower() in text)
        
        base_score = 3.0
        score = base_score + required_matches * 1.5 + boost_matches * 0.8
        
        if exclude_matches > 0:
            score -= exclude_matches * 2.0
        
        should_include = score >= 3.0 and exclude_matches == 0
        
        return {
            "score": max(0, min(10, score)),
            "required_matches": required_matches,
            "boost_matches": boost_matches,
            "exclude_matches": exclude_matches,
            "should_include": should_include,
            "reason": f"required:{required_matches}, boost:{boost_matches}, exclude:{exclude_matches}, score:{score:.1f}"
        }
    
    def filter_papers(self, papers: List[Dict]) -> List[Dict]:
        if self.domain_key == "unknown" or not self.config:
            return papers
        
        filtered = []
        for paper in papers:
            title = paper.get("title") or ""
            abstract = paper.get("abstract") or paper.get("description") or ""
            
            result = self.score_paper(title, abstract)
            
            if result["should_include"]:
                paper["domain_keyword_score"] = result["score"]
                filtered.append(paper)
        
        return filtered


def get_domain_from_goal(goal: str) -> str:
    """Deterministic fallback for direct literature search paths."""
    return resolve_legacy_domain_match(goal)["domain_key"]
