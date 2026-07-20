# AI4S Dataset Registry

This directory is the canonical dataset workspace for AI4S experiments, validation runs, and cached dataset downloads.

Selection order:
1. Reuse curated datasets already available under `ai4s_datasets/`.
2. If local datasets are insufficient, download or cache the next candidate under `ai4s_datasets/huggingface/`.
3. If HuggingFace is insufficient, fallback to `ai4s_datasets/openml/`.
4. Use `ai4s_datasets/uci/` only after the earlier sources are exhausted.

Recommended Directory Layout:
- `ai4s_datasets/`: curated local datasets, legacy flat files, and source-agnostic shared assets.
- `ai4s_datasets/huggingface/`: downloaded HuggingFace datasets or cached exports.
- `ai4s_datasets/openml/`: OpenML downloads and derived cache files.
- `ai4s_datasets/uci/`: UCI downloads and extracted payloads.

Catalog Maintenance Workflow:
1. Check the current registry here before downloading anything new.
2. If a new dataset is needed, follow the source priority above and store the download inside the matching subdirectory under `ai4s_datasets/`.
3. Add or update the corresponding entry in `dataset_catalog.json` with source, modality, domain tags, resolved paths, and status.
4. Mark incomplete or broken downloads explicitly instead of silently treating them as usable datasets.
5. Refresh this README after catalog changes so the registry remains searchable by source, domain, and file layout.

Current Snapshot:
- Registered catalog entries: 4
- Dataset files currently present in root `ai4s_datasets/`: 17
- Preferred policy: `ai4s_datasets_then_hf_then_openml_then_uci`

Key paths:
- Catalog JSON: `/workspace/project/ai4s_datasets/dataset_catalog.json`
- README: `/workspace/project/ai4s_datasets/README.md`

## Registered Datasets

## Local Datasets

Curated datasets already stored inside this workspace and preferred before any remote download.

### protein_structures
- Status: `ready`
- Source: `local:ai4s_datasets/*.pdb`
- Modality: 3D macromolecular structures (PDB)
- Domain Tags: protein, biomolecular_structure, 3d_coordinates, structural_biology, small_real_dataset
- Description: Curated local PDB structure collection for small-scale real-data validation in AI4S workflows. Suitable for biomolecular structure reconstruction, conformation comparison, geometry sanity checks, and method smoke tests on real 3D coordinates.
- Size: ~5.5MB total (15 PDB files)
- Updated At: 2026-03-30T21:20:00
- Resolved Paths:
  - `1AKE.pdb`
  - `1ank.pdb`
  - `1cll.pdb`
  - `1crn.pdb`
  - `1ctr.pdb`
  - `1D3Z.pdb`
  - `1l2y.pdb`
  - `1pgb.pdb`
  - `1UBQ.pdb`
  - `1vii.pdb`
  - `2AK2.pdb`
  - `3DGB.pdb`
  - `...` (3 more entries)
- Notes:
  - Includes single-structure examples plus one NMR ensemble file.
  - Useful as the default local-first Stage 2 candidate before any remote fallback.

### casp14_targets
- Status: `ready`
- Source: `https://predictioncenter.org/download_area/CASP14/targets/casp14.targets.T.public_11.29.2020.tar.gz`
- Modality: Compressed benchmark archive
- Domain Tags: protein, structure_prediction, benchmark_archive, competition_dataset
- Description: Locally stored CASP14 target archive for structure-prediction benchmarking and reference-style external validation.
- Size: ~1.5MB
- Updated At: 2026-03-30T21:20:00
- Resolved Paths:
  - `casp14.targets.T.public_11.29.2020.tar.gz`
- Notes:
  - Archive is stored locally but not yet unpacked into a dedicated subdirectory.
  - Prefer inspecting archive contents before wiring it into automated Stage 2 runs.

### nmr_ensemble
- Status: `ready`
- Source: `local:ai4s_datasets/nmr_ensemble.pdb`
- Modality: 3D structural ensemble (PDB)
- Domain Tags: protein, ensemble, nmr, conformational_dynamics, structural_biology
- Description: Multi-model NMR ensemble for ensemble-aware evaluation, conformational variability analysis, and geometry checks under multiple experimentally derived poses.
- Size: ~1.5MB
- Updated At: 2026-03-30T21:20:00
- Resolved Paths:
  - `nmr_ensemble.pdb`
- Notes:
  - This file is also part of the broader protein_structures collection.
  - Keep it cataloged separately because ensemble-aware experiments often target it directly.

### qm9
- Status: `needs_refresh`
- Source: `local:ai4s_datasets/qm9.mat`
- Modality: Expected molecular property matrix (MAT)
- Domain Tags: chemistry, small_molecule, molecular_property_prediction, quantum_chemistry
- Description: Intended QM9 small-molecule property dataset placeholder. The current file is not a valid MAT payload and should be refreshed before use.
- Size: 162B
- Updated At: 2026-03-30T21:20:00
- Resolved Paths:
  - `qm9.mat`
- Notes:
  - Current file contents are an HTML 404 response, not a usable dataset artifact.
  - Re-download from a valid source before allowing this entry into any experiment run.
