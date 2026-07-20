import argparse
import os.path as osp

from core.multimodal_writeup.perform_writeup import perform_writeup
from core.multimodal_writeup.venue_config import (
    default_page_limit,
    get_writeup_venue_config,
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Repository-local entrypoint for the multimodal paper/PDF generation stage."
    )
    parser.add_argument("--folder", required=True, help="Experiment folder to process.")
    parser.add_argument(
        "--model-writeup",
        default="kimi-k2.5",
        help="LLM model used for the main paper writing/reflection loop.",
    )
    parser.add_argument(
        "--model-writeup-small",
        default="kimi-k2.5",
        help="Smaller model used for citations and VLM-side helpers.",
    )
    parser.add_argument(
        "--model-vlm",
        default="",
        help="Optional VLM model used for figure descriptions and PDF reflection. Leave empty to skip VLM review.",
    )
    parser.add_argument(
        "--num-cite-rounds",
        type=int,
        default=20,
        help="Maximum citation-gathering rounds.",
    )
    parser.add_argument(
        "--writeup-reflections",
        type=int,
        default=3,
        help="Number of reflection loops for the LaTeX writeup.",
    )
    parser.add_argument(
        "--page-limit",
        type=int,
        default=None,
        help="Optional manual page limit override.",
    )
    parser.add_argument(
        "--no-writing",
        action="store_true",
        help="Only compile the existing LaTeX template instead of asking the model to rewrite it.",
    )
    parser.add_argument(
        "--preserve-existing-markdown",
        action="store_true",
        help="Compile from the current paper markdown without letting section-input drafts overwrite it.",
    )
    return parser.parse_args()


def resolve_page_limit(explicit_limit: int | None) -> int:
    if explicit_limit is not None:
        return explicit_limit
    return default_page_limit(None)


def main():
    args = parse_args()
    base_folder = osp.abspath(args.folder)
    if not osp.isdir(base_folder):
        raise FileNotFoundError(f"Experiment folder not found: {base_folder}")

    venue_config = get_writeup_venue_config(None)
    page_limit = resolve_page_limit(args.page_limit)
    print(
        f"[multimodal-writeup] Running {venue_config['display_name']} writeup for: "
        f"{base_folder}"
    )
    success = perform_writeup(
        base_folder=base_folder,
        no_writing=args.no_writing or args.preserve_existing_markdown,
        num_cite_rounds=args.num_cite_rounds,
        small_model=args.model_writeup_small,
        big_model=args.model_writeup,
        vlm_model=args.model_vlm,
        n_writeup_reflections=args.writeup_reflections,
        page_limit=page_limit,
        preserve_existing_markdown=args.preserve_existing_markdown,
    )
    if not success:
        raise SystemExit("Writeup process did not complete successfully.")


if __name__ == "__main__":
    main()
