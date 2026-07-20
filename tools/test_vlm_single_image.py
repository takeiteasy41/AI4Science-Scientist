import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.multimodal_writeup.llm import (  # noqa: E402
    _normalize_image_url_items_for_compatibility,
    _response_choice_contents,
    _wrap_openai_response,
    normalize_openai_model,
)
from core.multimodal_writeup.perform_vlm_review import img_cap_selection_prompt  # noqa: E402
from core.multimodal_writeup.vlm import encode_image_to_base64  # noqa: E402
from core.settings import Config  # noqa: E402


DEFAULT_SYSTEM_PROMPT = "You are a concise layout reviewer."
DEFAULT_REFLECTION_INFO = (
    "References begin near the end of the paper. "
    "Comment on whitespace balance, float placement, and whether a table is stranded."
)


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _resolve_openai_target(
    *,
    model_name: str,
    api_key: str,
    base_url: str,
) -> tuple[str, str, str]:
    resolved = Config.resolve_model_config(model_name)
    target_model = normalize_openai_model(model_name or resolved.get("model", "gpt-5.4"))
    target_api_key = _clean(api_key) or _clean(resolved.get("api_key")) or _clean(os.getenv("OPENAI_API_KEY"))
    if not target_api_key:
        raise ValueError("No OpenAI-compatible API key found. Set OPENAI_API_KEY or pass --api-key.")

    raw_base_url = _clean(base_url) or _clean(resolved.get("base_url")) or _clean(os.getenv("OPENAI_BASE_URL")) or "https://api.openai.com"
    normalized_base_url = raw_base_url.rstrip("/")
    if normalized_base_url.endswith("/chat/completions"):
        endpoint = normalized_base_url
    elif normalized_base_url.endswith("/v1"):
        endpoint = f"{normalized_base_url}/chat/completions"
    else:
        endpoint = f"{normalized_base_url}/v1/chat/completions"
    return endpoint, target_model, target_api_key


def _selection_prompt(
    *,
    caption: str,
    reflection_page_info: str,
    abstract: str,
) -> str:
    return img_cap_selection_prompt.format(
        abstract=_clean(abstract),
        caption=_clean(caption),
        main_text_figrefs=[],
        reflection_page_info=_clean(reflection_page_info),
    )


def _primary_messages(
    *,
    prompt_text: str,
    system_prompt: str,
    image_path: str,
) -> list[dict[str, Any]]:
    base64_image = encode_image_to_base64(image_path)
    messages: list[dict[str, Any]] = []
    if _clean(system_prompt):
        messages.append({"role": "system", "content": _clean(system_prompt)})
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt_text},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{base64_image}",
                        "detail": "low",
                    },
                },
            ],
        }
    )
    return messages


def _payload(model_name: str, messages: list[dict[str, Any]], max_tokens: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
    }
    if model_name.startswith(("gpt-5", "o1", "o3", "o4")):
        payload["max_completion_tokens"] = max_tokens
    else:
        payload["max_tokens"] = max_tokens
    return payload


def _post_payload(
    *,
    endpoint: str,
    api_key: str,
    payload: dict[str, Any],
    timeout_seconds: int,
) -> tuple[int, float, dict[str, Any] | None, str]:
    started = time.perf_counter()
    response = requests.post(
        endpoint,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout_seconds,
    )
    elapsed = time.perf_counter() - started
    try:
        response_json = response.json()
    except Exception:
        response_json = None
    return response.status_code, elapsed, response_json, str(response.text or "")


def _summarize_messages(label: str, messages: list[dict[str, Any]]) -> None:
    image_item = messages[-1]["content"][1]
    image_url = image_item.get("image_url")
    image_url_type = type(image_url).__name__
    image_url_preview = (
        image_url.get("url", "")
        if isinstance(image_url, dict)
        else str(image_url or "")
    )[:48]
    prompt_chars = len(str(messages[-1]["content"][0].get("text", "") or ""))
    print(f"\n=== {label} ===")
    print(f"image_url_type: {image_url_type}")
    print(f"image_url_preview: {image_url_preview}...")
    print(f"prompt_chars: {prompt_chars}")


def _print_response(label: str, status_code: int, elapsed: float, response_json: dict[str, Any] | None, response_text: str) -> None:
    print(f"\n=== {label} response ===")
    print(f"status_code: {status_code}")
    print(f"elapsed: {elapsed:.2f}s")
    if response_json is None:
        print(response_text[:2000] or "[empty body]")
        return
    try:
        wrapped = _wrap_openai_response("gpt-5.4", response_json)
        contents = _response_choice_contents(wrapped)
        if contents:
            print(contents[0][:4000])
            return
    except Exception as exc:
        print(f"normalized_parse_error: {type(exc).__name__}: {exc}")
    print(json.dumps(response_json, ensure_ascii=False, indent=2)[:4000])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Isolate a single-image VLM selection-review request."
    )
    parser.add_argument("--image", required=True, help="Path to one screenshot image.")
    parser.add_argument("--model", default="gpt-5.4", help="OpenAI-compatible VLM model alias.")
    parser.add_argument("--api-key", default="", help="Optional API key override.")
    parser.add_argument("--base-url", default="", help="Optional base URL override.")
    parser.add_argument("--caption", default="Single-image VLM probe.", help="Caption or layout label.")
    parser.add_argument("--abstract", default="", help="Optional abstract text.")
    parser.add_argument("--reflection-page-info", default=DEFAULT_REFLECTION_INFO, help="Reflection page-limit context.")
    parser.add_argument("--system-prompt", default=DEFAULT_SYSTEM_PROMPT, help="System prompt.")
    parser.add_argument("--max-tokens", type=int, default=768, help="Requested max completion tokens.")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout in seconds.")
    parser.add_argument(
        "--send-variant",
        choices=["none", "primary", "fallback", "both"],
        default="none",
        help="Whether to send the primary payload, fallback payload, both, or neither.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    image_path = str(Path(args.image).expanduser().resolve())
    if not os.path.exists(image_path):
        print(f"[Config Error] Image not found: {image_path}")
        return 2

    prompt_text = _selection_prompt(
        caption=args.caption,
        reflection_page_info=args.reflection_page_info,
        abstract=args.abstract,
    )
    primary_messages = _primary_messages(
        prompt_text=prompt_text,
        system_prompt=args.system_prompt,
        image_path=image_path,
    )
    fallback_messages = _normalize_image_url_items_for_compatibility(primary_messages)

    print("=== Probe Target ===")
    print(f"image: {image_path}")
    print(f"model: {args.model}")
    print(f"send_variant: {args.send_variant}")
    _summarize_messages("primary payload", primary_messages)
    _summarize_messages("fallback payload", fallback_messages)

    if args.send_variant == "none":
        return 0

    try:
        endpoint, target_model, api_key = _resolve_openai_target(
            model_name=args.model,
            api_key=args.api_key,
            base_url=args.base_url,
        )
    except Exception as exc:
        print(f"[Config Error] {exc}")
        return 2

    print(f"\nendpoint: {endpoint}")
    send_variants = (
        ["primary", "fallback"]
        if args.send_variant == "both"
        else [args.send_variant]
    )
    for variant in send_variants:
        messages = primary_messages if variant == "primary" else fallback_messages
        payload = _payload(target_model, messages, args.max_tokens)
        try:
            status_code, elapsed, response_json, response_text = _post_payload(
                endpoint=endpoint,
                api_key=api_key,
                payload=payload,
                timeout_seconds=args.timeout,
            )
        except Exception as exc:
            print(f"\n=== {variant} response ===")
            print(f"request_error: {type(exc).__name__}: {exc}")
            continue
        _print_response(variant, status_code, elapsed, response_json, response_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
