import os
import hashlib
import pymupdf
import re
import base64
from core.multimodal_writeup.vlm import (
    get_response_from_vlm,
    get_response_from_vlm_once,
    get_batch_responses_from_vlm,
    extract_json_between_markers,
    model_supports_images,
)
from core.multimodal_writeup.llm import _response_choice_contents
from core.multimodal_writeup.pdf_text import load_paper


def encode_image_to_base64(image_data):
    """Encode image data to base64 string."""
    if isinstance(image_data, str):
        with open(image_data, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode("utf-8")
    elif isinstance(image_data, list):
        return base64.b64encode(image_data[0]).decode("utf-8")
    elif isinstance(image_data, bytes):
        return base64.b64encode(image_data).decode("utf-8")
    else:
        raise TypeError(f"Unsupported image data type: {type(image_data)}")


reviewer_system_prompt_base = (
    "You are an AI researcher who is reviewing a paper that was submitted to a prestigious ML venue."
    "Be critical and cautious in your decision."
)

img_cap_ref_review_prompt = """The abstract of the paper is:

{abstract}

You will be given an image via the vision API. As a careful scientist reviewer, your task is to:
  1. Examine the provided image closely.
  2. Describe in detail what the image shows in a scientific manner.
  3. Critically analyze whether the image content aligns with the given caption:

{caption}

  4. We also have references in the main text that mention the figure:

{main_text_figrefs}

You should:
  - Examine the figure in detail: conclude elements in figures (e.g. name of axis) and describe what information is shown (e.g. the line of loss decreases monotonically but plateaus after X epochs)
  - Suggest any potential improvements or issues in the figure itself (e.g., missing legend, unclear labeling, no meaningful conclusion, mismatch with what the caption claims).
  - Critique the caption: does it accurately describe the figure? Is it too long/short? Does it include a concise takeaway?
  - Review how well the main text references (figrefs) explain the figure: are they missing? Do they adequately describe the figure's content, context, or purpose?

Finally, respond in the following format:

THOUGHT:
<THOUGHT>

REVIEW JSON:
```json
<JSON>
```
In <JSON>, provide the review in JSON format with the following fields in the order:
- "Img_description": "<Describe the figure's contents here>"
- "Img_review": "<Your analysis of the figure itself, including any suggestions for improvement>"
- "Caption_review": "<Your assessment of how well the caption matches the figure and any suggestions>"
- "Figrefs_review": "<Your thoughts on whether the main text references adequately describe or integrate the figure>"

In <THOUGHT>, first, thoroughly reason through your observations, analysis of alignment, and any suggested improvements. It is okay to be very long.
Then provide your final structured output in <JSON>.
Make sure the JSON is valid and properly formatted, as it will be parsed automatically."""


img_cap_selection_prompt = """The abstract of the paper is:

{abstract}

You will be given an image via the vision API. As a careful scientist reviewer, your task is to:
  1. Examine the provided image closely.
  2. Describe in detail what the image shows in a scientific manner.
  3. Critically analyze whether the image content aligns with the given caption or layout label:

{caption}

  4. We also have references in the main text that mention the visual item:

{main_text_figrefs}

  5. We have limited pages to present contents:

{reflection_page_info}

You should:
  - Examine the visual item in detail: it may be a figure, a table snapshot, or a whole-page layout screenshot.
  - Critique the caption or layout label: does it accurately describe the visual item? Is it too long/short? Does it include a concise takeaway?
  - Review how well the main text references explain the visual item: are they missing? Do they adequately describe its content, context, or purpose?

After considering all of the above, you should carefully evaluate:
  - Given the current page limit, does this image and its relevant text add significant value to the paper's scientific argument?
  - Given the current page limit, is this visual item too sparse in information? Should it be combined with another figure/table or moved off a singleton page?
  - If this is a whole-page layout snapshot, comment directly on whitespace balance, float placement, and whether a figure or table is stranded on its own page.
  - If the provided context says this page is after the references or in the appendix, do not criticize it merely for failing to save main-text pages. For appendix pages, focus on readability, clipping, information density, and whether nearby appendix visuals should be merged for clarity.
  - Does this visual item contain subfigures or multiple visual regions that should be combined or split?
  - Is this visual item not very informative? For example, some figures may show bars with very similar heights that are difficult to distinguish, or a table/page may waste large areas of space without adding clarity.

Finally, respond in the following format:

THOUGHT:
<THOUGHT>

REVIEW JSON:
```json
<JSON>
```
In <JSON>, provide the review in JSON format with the following fields in the order:
- "Img_description": "<Describe the figure's contents here>"
- "Img_review": "<Your analysis of the figure itself, including any suggestions for improvement>"
- "Caption_review": "<Your assessment of how well the caption matches the figure and any suggestions>"
- "Figrefs_review": "<Your thoughts on whether the main text references adequately describe or integrate the figure>"
- "Overall_comments": "<Your thoughts on whether this figure adds significant value to the paper. Should it be moved to the appendix or not?>"
- "Containing_sub_figures": "<Does this figure contain multiple sub-figures? Do you think the information in this figure is dense? If not, would you suggest combining it with other figures in the main text? If it contains subplots, are their sizes and positions nicely aligned? If not, describe the issues.>"
- "Informative_review": "<Is this figure informative? Does it effectively communicate meaningful differences or patterns? Or does it show data in a way that makes it difficult to distinguish differences (e.g. bars with very similar heights)?>"

In <THOUGHT>, first, thoroughly reason through your observations, analysis of alignment, and any suggested improvements. It is okay to be very long.
Then provide your final structured output in <JSON>.
Make sure the JSON is valid and properly formatted, as it will be parsed automatically."""

img_review_prompt = """

You will be given an image via the vision API. As a careful scientist reviewer, your task is to:
  1. Examine the provided image closely.
  2. Describe in detail what the image shows in a scientific manner.

You should:
  - Examine the figure in detail: conclude elements in figures (e.g. name of axis) and describe what information is shown (e.g. the line of loss decreases monotonically but plateaus after X epochs)
  - Suggest any potential improvements or issues in the figure itself (e.g., missing legend, unclear labeling, no meaningful conclusion, mismatch with what the caption claims).

Finally, respond in the following format:

THOUGHT:
<THOUGHT>

REVIEW JSON:
```json
<JSON>
```
In <JSON>, provide the review in JSON format with the following fields in the order:
- "Img_description": "<Describe the figure's contents here>"
- "Img_review": "<Your analysis of the figure itself, including any suggestions for improvement>"

In <THOUGHT>, first, thoroughly reason through your observations, analysis of alignment, and any suggested improvements. It is okay to be very long.
Then provide your final structured output in <JSON>.
Make sure the JSON is valid and properly formatted, as it will be parsed automatically."""


img_description_prompt = """You will be given one scientific figure, chart, or result table image.

Use the image as the primary evidence. The optional caption/context below is only supporting context and must not be used to hallucinate details that are not visibly present.

Caption/context:
{caption}

Return valid JSON only, with no markdown fences and no chain-of-thought:
{{
  "Img_description": "<A concise 2-4 sentence literal description of the visible content. Mention chart/table type, visible axes or headers when present, legend/group structure when present, and the main visible trend or comparison without overclaiming.>"
}}"""


FIGURE_DESCRIPTION_CONNECT_TIMEOUT_SECONDS = float(
    os.environ.get("MULTIMODAL_VLM_FIGURE_DESCRIPTION_CONNECT_TIMEOUT", "15")
)
FIGURE_DESCRIPTION_READ_TIMEOUT_SECONDS = float(
    os.environ.get("MULTIMODAL_VLM_FIGURE_DESCRIPTION_READ_TIMEOUT", "90")
)
FIGURE_DESCRIPTION_MAX_TOKENS = int(
    os.environ.get("MULTIMODAL_VLM_FIGURE_DESCRIPTION_MAX_TOKENS", "256")
)


def _clean_vlm_description_fallback_text(content: str) -> str:
    text = str(content or "").strip()
    if not text:
        return ""
    text = re.sub(r"```(?:json)?", " ", text, flags=re.IGNORECASE)
    text = text.replace("```", " ")
    text = re.sub(r"\bTHOUGHT:\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bREVIEW JSON:\b", " ", text, flags=re.IGNORECASE)
    text = " ".join(text.split()).strip()
    return text[:800]


def extract_figure_screenshots(
    pdf_path,
    img_folder_path,
    num_pages=None,
    min_text_length=50,
    min_vertical_gap=30,
):
    """
    Extract screenshots for figure captions ("Figure X." or "Figure X:")
    and also gather text blocks (anywhere in the PDF) mentioning that
    exact figure with "Figure", "Fig.", or "Fig-ure" (including line breaks).
    Avoid partial matches, e.g. "Figure 11" doesn't match "Figure 1".
    """
    os.makedirs(img_folder_path, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    page_range = (
        range(len(doc)) if num_pages is None else range(min(num_pages, len(doc)))
    )

    # ---------- (A) EXTRACT ALL TEXT BLOCKS FROM THE DOCUMENT ----------
    text_blocks = []  # will hold dicts: { 'page': int, 'bbox': Rect, 'text': str }
    for page_num in page_range:
        page = doc[page_num]
        try:
            blocks = page.get_text("blocks")
            # blocks: [x0, y0, x1, y1, text, block_no, ...]
            for b in blocks:
                txt = b[4].strip()
                if txt:
                    bbox = pymupdf.Rect(b[0], b[1], b[2], b[3])
                    text_blocks.append({"page": page_num, "bbox": bbox, "text": txt})
        except Exception as e:
            print(f"Error extracting text from page {page_num}: {e}")

    # ---------- (B) REGEX FOR VISUAL CAPTIONS ----------
    label_pattern = (
        r"(?P<fig_label>"
        r"(?:\d+"  # "1", "11", ...
        r"|[A-Za-z]+\.\d+"  # "A.1", "S2.3"
        r"|\(\s*[A-Za-z]+\s*\)\.\d+"  # "(A).2"
        r")"
        r")"
    )
    figure_caption_pattern = re.compile(
        rf"^(?:Figure)\s+{label_pattern}(?:\.|:)",  # Must end with "." or ":"
        re.IGNORECASE,
    )
    table_caption_pattern = re.compile(
        rf"^(?:Table)\s+{label_pattern}(?:\.|:)",
        re.IGNORECASE,
    )

    # ---------- (C) DETECT SUB-FIGURE CAPTIONS (e.g. "(a)")  ----------
    subfigure_pattern = re.compile(r"\(\s*[a-zA-Z]\s*\)")

    def is_subfigure_caption(txt):
        return bool(subfigure_pattern.search(txt))

    def collect_table_body_blocks(
        blocks_on_page,
        caption_block,
        max_inter_block_gap=40,
    ):
        caption_y0 = caption_block["bbox"].y0
        candidates = [
            block
            for block in blocks_on_page
            if block is not caption_block
            and block["bbox"].y1 < caption_y0
            and not is_subfigure_caption(block["text"])
        ]
        candidates.sort(key=lambda block: block["bbox"].y1, reverse=True)
        cluster = []
        anchor_y = caption_y0
        for candidate in candidates:
            vertical_gap = anchor_y - candidate["bbox"].y1
            if vertical_gap <= max_inter_block_gap:
                cluster.append(candidate)
                anchor_y = min(anchor_y, candidate["bbox"].y0)
                continue
            if cluster:
                break
        cluster.reverse()
        return cluster

    def build_visual_clip_rect(
        *,
        page_rect_value,
        blocks_on_page,
        caption_block,
        visual_kind,
    ):
        caption_x0, caption_y0, caption_x1, _ = caption_block["bbox"]

        if visual_kind == "table":
            table_blocks = collect_table_body_blocks(blocks_on_page, caption_block)
            if table_blocks:
                padding = 4
                clip_left = max(
                    page_rect_value.x0,
                    min(block["bbox"].x0 for block in table_blocks) - padding,
                )
                clip_right = min(
                    page_rect_value.x1,
                    max(block["bbox"].x1 for block in table_blocks) + padding,
                )
                clip_top = max(
                    page_rect_value.y0,
                    min(block["bbox"].y0 for block in table_blocks) - padding,
                )
                clip_bottom = caption_y0
                if clip_bottom > clip_top and clip_right > clip_left:
                    return pymupdf.Rect(
                        clip_left,
                        clip_top,
                        clip_right,
                        clip_bottom,
                    )

        above_blocks = []
        for ab in blocks_on_page:
            if ab["bbox"].y1 < caption_y0:
                ab_height_gap = caption_y0 - ab["bbox"].y1
                overlap_x = min(caption_x1, ab["bbox"].x1) - max(caption_x0, ab["bbox"].x0)
                width_min = min((caption_x1 - caption_x0), (ab["bbox"].x1 - ab["bbox"].x0))
                horiz_overlap_ratio = (
                    overlap_x / float(width_min) if width_min > 0 else 0.0
                )

                if (
                    len(ab["text"]) >= min_text_length
                    and not is_subfigure_caption(ab["text"])
                    and ab_height_gap >= min_vertical_gap
                    and horiz_overlap_ratio > 0.3
                ):
                    above_blocks.append(ab)

        if above_blocks:
            above_block = max(above_blocks, key=lambda b: b["bbox"].y1)
            clip_top = above_block["bbox"].y1
        else:
            clip_top = page_rect_value.y0

        clip_left = caption_x0
        clip_right = caption_x1
        clip_bottom = caption_y0
        if (clip_bottom > clip_top) and (clip_right > clip_left):
            return pymupdf.Rect(clip_left, clip_top, clip_right, clip_bottom)
        return None

    # ---------- (D) MAIN ROUTINE: LOOP OVER PAGES AND CAPTIONS ----------
    result_pairs = []

    for page_num in page_range:
        page = doc[page_num]
        page_rect = page.rect

        # All text blocks for this page
        page_blocks = [b for b in text_blocks if b["page"] == page_num]
        # Sort top-to-bottom
        page_blocks.sort(key=lambda b: b["bbox"].y0)

        # ----- (D.1) Find figure/table captions -----
        for blk in page_blocks:
            caption_text = blk["text"]
            visual_kind = ""
            m = figure_caption_pattern.match(caption_text)
            if m:
                visual_kind = "figure"
            else:
                m = table_caption_pattern.match(caption_text)
                if m:
                    visual_kind = "table"
            if not m:
                continue  # not a figure/table caption

            fig_label = m.group("fig_label")  # e.g. "1", "A.1", "(A).2", etc.
            clip_rect = build_visual_clip_rect(
                page_rect_value=page_rect,
                blocks_on_page=page_blocks,
                caption_block=blk,
                visual_kind=visual_kind,
            )

            # (b) Create figure screenshot
            if clip_rect is not None:
                pix = page.get_pixmap(clip=clip_rect, dpi=150)

                fig_label_escaped = re.escape(fig_label)
                # unique filename
                fig_hash = hashlib.md5(
                    f"{visual_kind}_{fig_label_escaped}_{page_num}_{clip_rect}".encode()
                ).hexdigest()[:10]
                fig_filename = (
                    f"{visual_kind}_{fig_label_escaped}_Page_{page_num+1}_{fig_hash}.png"
                )
                fig_filepath = os.path.join(img_folder_path, fig_filename)
                pix.save(fig_filepath)

                # (c) Now find references across the ENTIRE DOCUMENT
                #     We'll build a pattern that matches:
                #         Figure/Fig./Fig-ure + possible line break + fig_label
                #     We also ensure we do NOT match if there's a digit/letter
                #     immediately after fig_label (so "Figure 11" won't match "Figure 1").
                fig_label_escaped = re.escape(fig_label)
                # negative lookahead (?![0-9A-Za-z]) ensures no letter/digit follows
                main_text_figure_pattern = re.compile(
                    (
                        rf"(?:Fig(?:\.|-\s*ure)?|Figure)\s*{fig_label_escaped}(?![0-9A-Za-z])"
                        if visual_kind == "figure"
                        else rf"(?:Table)\s*{fig_label_escaped}(?![0-9A-Za-z])"
                    ),
                    re.IGNORECASE,
                )

                references_in_doc = []
                for tb in text_blocks:
                    # exclude the caption block itself
                    if tb is blk:
                        continue
                    # see if it references this figure label
                    if main_text_figure_pattern.search(tb["text"]):
                        references_in_doc.append(tb["text"])

                # (d) Create the final result item
                result_pairs.append(
                    {
                        "img_name": f"{visual_kind}_{fig_label_escaped}",
                        "caption": caption_text,
                        "images": [fig_filepath],
                        "main_text_figrefs": references_in_doc,
                        "visual_type": visual_kind,
                        "page_number": page_num + 1,
                    }
                )

        page_x0 = min((b["bbox"].x0 for b in page_blocks), default=page_rect.x0)
        page_y0 = min((b["bbox"].y0 for b in page_blocks), default=page_rect.y0)
        page_x1 = max((b["bbox"].x1 for b in page_blocks), default=page_rect.x1)
        page_y1 = max((b["bbox"].y1 for b in page_blocks), default=page_rect.y1)
        content_height_ratio = (
            (page_y1 - page_y0) / float(page_rect.height)
            if page_rect.height > 0
            else 1.0
        )
        top_margin_ratio = (
            (page_y0 - page_rect.y0) / float(page_rect.height)
            if page_rect.height > 0
            else 0.0
        )
        bottom_margin_ratio = (
            (page_rect.y1 - page_y1) / float(page_rect.height)
            if page_rect.height > 0
            else 0.0
        )
        if page_blocks and (
            content_height_ratio < 0.58
            or top_margin_ratio > 0.2
            or bottom_margin_ratio > 0.2
        ):
            pix = page.get_pixmap(dpi=110)
            page_hash = hashlib.md5(
                f"page_layout_{page_num+1}_{page_rect}".encode()
            ).hexdigest()[:10]
            page_filename = f"page_layout_Page_{page_num+1}_{page_hash}.png"
            page_filepath = os.path.join(img_folder_path, page_filename)
            pix.save(page_filepath)
            result_pairs.append(
                {
                    "img_name": f"page_layout_{page_num+1}",
                    "caption": (
                        f"Page layout review for page {page_num + 1}. "
                        "Assess whitespace balance, float placement, and whether a figure or table is stranded on its own page."
                    ),
                    "images": [page_filepath],
                    "main_text_figrefs": [],
                    "visual_type": "page_layout",
                    "page_number": page_num + 1,
                }
            )

    return result_pairs


def extract_abstract(text):
    # Split text into lines
    lines = text.split("\n")

    # Regex to identify a heading line: starts with # after optional spaces
    # e.g. "### Some Heading"
    heading_pattern = re.compile(r"^\s*#+\s*(.*)$")

    # Find the line containing "abstract" in a heading
    abstract_start = None
    for i, line in enumerate(lines):
        # Check if this line is a heading
        match = heading_pattern.match(line)
        if match:
            # Extract the heading text after '#'
            heading_text = match.group(1)
            if "abstract" in heading_text.lower():
                abstract_start = i
                break

    if abstract_start is None:
        # No abstract heading found
        return ""

    # From abstract_start, collect lines until the next heading
    abstract_lines = []
    for j in range(abstract_start + 1, len(lines)):
        # Check if this line is another heading
        if heading_pattern.match(lines[j]):
            # We've hit the next section heading, stop extraction
            break
        # Otherwise, accumulate the line as part of the abstract
        abstract_lines.append(lines[j])

    # Join the abstract lines into a single string
    abstract_text = "\n".join(abstract_lines).strip()
    return abstract_text


def generate_vlm_img_cap_ref_review(img, abstract, model, client):
    if not model_supports_images(model):
        return {
            "Img_description": "Vision review skipped: configured temporary backend is text-only.",
            "Img_review": "Image-based review unavailable with the current temporary backend.",
            "Caption_review": "Not evaluated because no vision-capable model is configured.",
            "Figrefs_review": "Not evaluated because no vision-capable model is configured.",
        }

    prompt = img_cap_ref_review_prompt.format(
        abstract=abstract,
        caption=img["caption"],
        main_text_figrefs=img["main_text_figrefs"],
    )
    content, _ = get_response_from_vlm(
        prompt, img["images"], client, model, reviewer_system_prompt_base
    )
    img_cap_ref_review_json = extract_json_between_markers(content)
    return img_cap_ref_review_json


def generate_vlm_img_review(img, model, client):
    if not model_supports_images(model):
        return {
            "Img_description": "Vision review skipped: configured temporary backend is text-only.",
            "Img_review": "Image-based review unavailable with the current temporary backend.",
        }

    prompt = img_description_prompt.format(
        caption=str(img.get("caption", "") or "No direct caption").strip()
    )
    content, _ = get_response_from_vlm_once(
        prompt,
        img["images"],
        client,
        model,
        reviewer_system_prompt_base,
        temperature=0.2,
        max_tokens=FIGURE_DESCRIPTION_MAX_TOKENS,
        timeout=(
            FIGURE_DESCRIPTION_CONNECT_TIMEOUT_SECONDS,
            FIGURE_DESCRIPTION_READ_TIMEOUT_SECONDS,
        ),
    )
    img_review_json = extract_json_between_markers(content)
    if isinstance(img_review_json, dict) and str(
        img_review_json.get("Img_description", "") or ""
    ).strip():
        return img_review_json
    fallback_text = _clean_vlm_description_fallback_text(content)
    if fallback_text:
        return {
            "Img_description": fallback_text,
            "Img_review": "Raw fallback used because the VLM response could not be parsed as JSON.",
        }
    return {
        "Img_description": "",
        "Img_review": "VLM returned no parseable image description.",
    }


def perform_imgs_cap_ref_review(client, client_model, pdf_path):
    paper_txt = load_paper(pdf_path)
    img_folder_path = os.path.join(
        os.path.dirname(pdf_path),
        f"{os.path.splitext(os.path.basename(pdf_path))[0]}_imgs",
    )
    if not os.path.exists(img_folder_path):
        os.makedirs(img_folder_path)
    img_pairs = extract_figure_screenshots(pdf_path, img_folder_path)
    img_reviews = {}
    abstract = extract_abstract(paper_txt)
    for img in img_pairs:
        review = generate_vlm_img_cap_ref_review(img, abstract, client_model, client)
        img_reviews[img["img_name"]] = review
    return img_reviews


def detect_duplicate_figures(client, client_model, pdf_path):
    if not model_supports_images(client_model):
        return "Duplicate-figure review skipped because the configured temporary backend is text-only."

    paper_txt = load_paper(pdf_path)
    img_folder_path = os.path.join(
        os.path.dirname(pdf_path),
        f"{os.path.splitext(os.path.basename(pdf_path))[0]}_imgs",
    )
    if not os.path.exists(img_folder_path):
        os.makedirs(img_folder_path)
    img_pairs = extract_figure_screenshots(pdf_path, img_folder_path)

    messages = [
        {
            "role": "system",
            "content": (
                "You are an expert at identifying duplicate or highly similar images. "
                "Please analyze these images and determine if they are duplicates or variations of the same visualization. "
                "Response format: reasoning, followed by `Duplicate figures: <list of duplicate figure names>`."
                "Make sure you use the exact figure names (e.g. Figure 1, Figure 2b, etc.) as they appear in the paper."
                "If you find no duplicates, respond with `No duplicates found`."
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "Are any of these images duplicates or highly similar? If so, please identify which ones are similar and explain why. Focus on content similarity, not just visual style.",
                }
            ],
        },
    ]

    # Add images in the correct format
    for img_info in img_pairs:
        messages[1]["content"].append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{encode_image_to_base64(img_info['images'][0])}"
                },
            }
        )

    try:
        response = client.chat.completions.create(
            model=client_model,
            messages=messages,
            max_tokens=1000,
        )

        contents = _response_choice_contents(response)
        if not contents:
            raise ValueError(
                "Duplicate-figure VLM response contained no assistant text."
            )
        analysis = contents[0]

        return analysis

    except Exception as e:
        print(f"Error analyzing images: {e}")
        return {"error": str(e)}


def generate_vlm_img_selection_review(
    img, abstract, model, client, reflection_page_info
):
    if not model_supports_images(model):
        return {
            "Img_description": "Vision review skipped: configured temporary backend is text-only.",
            "Img_review": "Image-based review unavailable with the current temporary backend.",
            "Caption_review": "Not evaluated because no vision-capable model is configured.",
            "Figrefs_review": "Not evaluated because no vision-capable model is configured.",
            "Overall_comments": "Selection review skipped because no vision-capable model is configured.",
            "Containing_sub_figures": "Not evaluated.",
            "Informative_review": "Not evaluated.",
        }

    prompt = img_cap_selection_prompt.format(
        abstract=abstract,
        caption=img["caption"],
        main_text_figrefs=img["main_text_figrefs"],
        reflection_page_info=reflection_page_info,
    )
    content, _ = get_response_from_vlm(
        prompt, img["images"], client, model, reviewer_system_prompt_base
    )
    img_cap_ref_review_json = extract_json_between_markers(content)
    if isinstance(img_cap_ref_review_json, dict):
        return img_cap_ref_review_json
    fallback = str(content or "").strip()
    return {
        "Img_description": "VLM returned non-JSON output; using raw fallback text.",
        "Img_review": fallback[:1200],
        "Caption_review": "Raw fallback used because the JSON response could not be parsed.",
        "Figrefs_review": "",
        "Overall_comments": fallback[:1200],
        "Containing_sub_figures": "",
        "Informative_review": "",
    }


def _selection_review_priority(img: dict) -> tuple[int, int, int]:
    visual_type = str(img.get("visual_type", "") or "").strip().lower()
    try:
        page_number = int(img.get("page_number", 0) or 0)
    except (TypeError, ValueError):
        page_number = 0
    type_rank = {
        "page_layout": 0,
        "table": 1,
        "figure": 2,
    }.get(visual_type, 3)
    caption_length = len(str(img.get("caption", "") or "").strip())
    return (type_rank, -page_number, -caption_length)


def _selection_review_targets(
    img_pairs: list[dict],
    max_items: int | None = 6,
    preferred_visual_types: tuple[str, ...] | None = None,
    references_start_page: int | None = None,
) -> list[dict]:
    candidates = [img for img in img_pairs if isinstance(img, dict)]
    if preferred_visual_types:
        preferred = {
            str(visual_type or "").strip().lower()
            for visual_type in preferred_visual_types
            if str(visual_type or "").strip()
        }
        preferred_candidates = [
            img
            for img in candidates
            if str(img.get("visual_type", "") or "").strip().lower() in preferred
        ]
        if preferred_candidates:
            candidates = preferred_candidates
    def _priority(img: dict) -> tuple[int, int, int, int]:
        base_priority = _selection_review_priority(img)
        try:
            page_number = int(img.get("page_number", 0) or 0)
        except (TypeError, ValueError):
            page_number = 0
        backmatter_rank = 0
        if references_start_page and page_number >= int(references_start_page):
            backmatter_rank = 1
        return (backmatter_rank, *base_priority)

    candidates.sort(key=_priority)
    if max_items is None or max_items <= 0:
        return candidates
    return candidates[:max_items]


def _expand_selection_targets_with_page_companions(
    primary_targets: list[dict],
    img_pairs: list[dict],
    *,
    max_total_items: int | None = None,
    companions_per_page: int = 2,
) -> list[dict]:
    selected = [
        img
        for img in (primary_targets if isinstance(primary_targets, list) else [])
        if isinstance(img, dict)
    ]
    if not selected:
        return []
    if max_total_items is not None and max_total_items > 0 and len(selected) >= max_total_items:
        return selected[:max_total_items]

    candidates = [img for img in img_pairs if isinstance(img, dict)]
    selected_names = {
        str(img.get("img_name", "") or "").strip()
        for img in selected
        if str(img.get("img_name", "") or "").strip()
    }
    selected_pages = []
    for img in selected:
        try:
            page_number = int(img.get("page_number", 0) or 0)
        except (TypeError, ValueError):
            page_number = 0
        if page_number > 0 and page_number not in selected_pages:
            selected_pages.append(page_number)

    for page_number in selected_pages:
        def _page_number_of(img: dict) -> int:
            try:
                return int(img.get("page_number", 0) or 0)
            except (TypeError, ValueError):
                return 0

        same_page = [
            img
            for img in candidates
            if str(img.get("img_name", "") or "").strip() not in selected_names
            and str(img.get("visual_type", "") or "").strip().lower() != "page_layout"
            and _page_number_of(img) == page_number
        ]
        same_page.sort(key=_selection_review_priority)
        for companion in same_page[: max(0, int(companions_per_page))]:
            selected.append(companion)
            companion_name = str(companion.get("img_name", "") or "").strip()
            if companion_name:
                selected_names.add(companion_name)
            if (
                max_total_items is not None
                and max_total_items > 0
                and len(selected) >= max_total_items
            ):
                return selected[:max_total_items]
    return selected


def perform_imgs_cap_ref_review_selection(
    client,
    client_model,
    pdf_path,
    reflection_page_info,
    max_items: int | None = 6,
    references_start_page: int | None = None,
):
    paper_txt = load_paper(pdf_path)
    img_folder_path = os.path.join(
        os.path.dirname(pdf_path),
        f"{os.path.splitext(os.path.basename(pdf_path))[0]}_imgs",
    )
    if not os.path.exists(img_folder_path):
        os.makedirs(img_folder_path)
    img_pairs = extract_figure_screenshots(pdf_path, img_folder_path)
    primary_budget = max_items
    preferred_visual_types = ("page_layout",)
    if max_items is not None and max_items > 2:
        primary_budget = max(1, int(max_items) // 3)
    primary_pairs = _selection_review_targets(
        img_pairs,
        max_items=primary_budget,
        preferred_visual_types=preferred_visual_types,
        references_start_page=references_start_page,
    )
    selected_pairs = _expand_selection_targets_with_page_companions(
        primary_pairs,
        img_pairs,
        max_total_items=max_items,
        companions_per_page=2,
    )
    print(
        "Running VLM selection review on "
        f"{len(selected_pairs)} of {len(img_pairs)} extracted visuals."
    )
    img_reviews = {}
    abstract = extract_abstract(paper_txt)
    for img in selected_pairs:
        try:
            review = generate_vlm_img_selection_review(
                img, abstract, client_model, client, reflection_page_info
            )
        except Exception as exc:
            print(
                "VLM selection review failed for "
                f"{img.get('img_name', 'unknown')}: {exc}"
            )
            continue
        img_reviews[img["img_name"]] = review
    return img_reviews
