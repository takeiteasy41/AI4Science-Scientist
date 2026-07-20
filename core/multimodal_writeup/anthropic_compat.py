import json
import os
import re
import time
from types import SimpleNamespace
from typing import Any

import backoff
import requests
from dotenv import load_dotenv


load_dotenv()

DEFAULT_ANTHROPIC_BASE_URL = os.environ.get(
    "ANTHROPIC_BASE_URL",
    "https://ark.cn-beijing.volces.com/api/coding",
)
DEFAULT_ANTHROPIC_VERSION = os.environ.get(
    "ANTHROPIC_VERSION",
    "2023-06-01",
)
DEFAULT_ANTHROPIC_MAX_TRIES = int(os.environ.get("ANTHROPIC_API_MAX_TRIES", "3"))
DEFAULT_ANTHROPIC_CONNECT_TIMEOUT = float(
    os.environ.get("ANTHROPIC_API_CONNECT_TIMEOUT", "15")
)
DEFAULT_ANTHROPIC_READ_TIMEOUT = float(
    os.environ.get("ANTHROPIC_API_READ_TIMEOUT", "120")
)

KNOWN_ANTHROPIC_TEXT_MODELS = [
    "kimi-k2.5",
    "minimax-m2.5",
    "doubao-seed-2.0-code",
    "doubao-seed-2.0-pro",
]
KNOWN_ANTHROPIC_VISION_MODELS: list[str] = ["doubao-seed-2.0-pro"]
NON_RETRYABLE_ANTHROPIC_STATUS_CODES = {400, 401, 403, 404}
DEFAULT_ANTHROPIC_TEXT_MODEL = os.environ.get("ANTHROPIC_TEXT_MODEL", "kimi-k2.5")
DEFAULT_ANTHROPIC_CODE_MODEL = os.environ.get(
    "ANTHROPIC_CODE_MODEL", "doubao-seed-2.0-code"
)
DEFAULT_ANTHROPIC_VISION_MODEL = os.environ.get(
    "ANTHROPIC_VISION_MODEL", "doubao-seed-2.0-pro"
)
ANTHROPIC_SEPARATE_SYSTEM_MESSAGE = (
    os.environ.get("ANTHROPIC_SEPARATE_SYSTEM_MESSAGE", "0").strip().lower()
    in {"1", "true", "yes"}
)


def _env_model_names() -> list[str]:
    env_models = os.environ.get("ANTHROPIC_MODEL", "")
    if not env_models:
        return []
    return [model.strip() for model in env_models.split(",") if model.strip()]


def available_anthropic_models() -> list[str]:
    return list(dict.fromkeys(KNOWN_ANTHROPIC_TEXT_MODELS + _env_model_names()))


def is_anthropic_model(model: str) -> bool:
    normalized_model = normalize_anthropic_model(model)
    if model.startswith("anthropic/"):
        return True
    return normalized_model in available_anthropic_models()


def normalize_anthropic_model(model: str) -> str:
    if model.startswith("anthropic/"):
        return model.split("/", 1)[1]
    return model


def anthropic_model_supports_images(model: str) -> bool:
    return normalize_anthropic_model(model) in KNOWN_ANTHROPIC_VISION_MODELS


def create_anthropic_client() -> Any:
    return _AnthropicCompatClient()


def should_give_up_anthropic(exc: Exception) -> bool:
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return exc.response.status_code in NON_RETRYABLE_ANTHROPIC_STATUS_CODES
    return False


def _anthropic_timeout() -> tuple[float, float]:
    return (DEFAULT_ANTHROPIC_CONNECT_TIMEOUT, DEFAULT_ANTHROPIC_READ_TIMEOUT)


def _messages_endpoint() -> str:
    base_url = DEFAULT_ANTHROPIC_BASE_URL.rstrip("/")
    if base_url.endswith("/v1/messages") or base_url.endswith("/messages"):
        return base_url
    return f"{base_url}/v1/messages"


def _text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def _convert_image_url_to_block(image_url: str) -> dict[str, Any]:
    match = re.match(r"data:(image/[^;]+);base64,(.+)", image_url, flags=re.DOTALL)
    if not match:
        raise ValueError(f"Unsupported image URL format for Anthropic-compatible API: {image_url[:64]}")

    media_type, image_data = match.groups()
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": image_data,
        },
    }


def _normalize_message_content(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [_text_block(content)]

    normalized_content: list[dict[str, Any]] = []
    for item in content:
        item_type = item.get("type")
        if item_type == "text":
            normalized_content.append(_text_block(item.get("text", "")))
        elif item_type == "image_url":
            normalized_content.append(
                _convert_image_url_to_block(item["image_url"]["url"])
            )
        else:
            normalized_content.append(_text_block(json.dumps(item, ensure_ascii=False)))
    return normalized_content


def _convert_messages(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    converted_messages: list[dict[str, Any]] = []

    for message in messages:
        role = message.get("role")
        if role == "system":
            system_parts.append(str(message.get("content", "")))
            continue

        converted_messages.append(
            {
                "role": role,
                "content": _normalize_message_content(message.get("content", "")),
            }
        )

    system_message = "\n\n".join(part for part in system_parts if part) or None

    if system_message and not ANTHROPIC_SEPARATE_SYSTEM_MESSAGE:
        system_prefix = [
            _text_block(
                "System instruction:\n" + system_message + "\n\nPlease follow it strictly."
            )
        ]
        if converted_messages:
            converted_messages[0]["content"] = system_prefix + converted_messages[0]["content"]
        else:
            converted_messages.append({"role": "user", "content": system_prefix})
        system_message = None

    return system_message, converted_messages


def _convert_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None

    converted_tools = []
    for tool in tools:
        function_spec = tool["function"]
        converted_tools.append(
            {
                "name": function_spec["name"],
                "description": function_spec.get("description", ""),
                "input_schema": function_spec["parameters"],
            }
        )
    return converted_tools


def _convert_tool_choice(tool_choice: dict[str, Any] | None) -> dict[str, Any] | None:
    if not tool_choice:
        return None

    if tool_choice.get("type") == "function":
        return {"type": "tool", "name": tool_choice["function"]["name"]}
    return None


def _response_to_choice(response_json: dict[str, Any]) -> Any:
    content_blocks = response_json.get("content", [])
    text_parts: list[str] = []
    tool_calls = []

    for block in content_blocks:
        block_type = block.get("type")
        if block_type == "text":
            text_parts.append(block.get("text", ""))
        elif block_type == "tool_use":
            tool_calls.append(
                SimpleNamespace(
                    id=block.get("id", "tool_use_0"),
                    type="function",
                    function=SimpleNamespace(
                        name=block.get("name", "tool"),
                        arguments=json.dumps(block.get("input", {}), ensure_ascii=False),
                    ),
                )
            )

    return SimpleNamespace(
        message=SimpleNamespace(
            content="\n".join(part for part in text_parts if part),
            tool_calls=tool_calls or None,
        )
    )


def anthropic_messages_create(
    model: str,
    messages: list[dict[str, Any]],
    temperature: float | None = None,
    max_tokens: int | None = None,
    n: int = 1,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: dict[str, Any] | None = None,
    stop: Any = None,
) -> Any:
    normalized_model = normalize_anthropic_model(model)
    system_message, converted_messages = _convert_messages(messages)
    converted_tools = _convert_tools(tools)
    converted_tool_choice = _convert_tool_choice(tool_choice)

    choices = []
    prompt_tokens = 0
    completion_tokens = 0
    created = int(time.time())

    for _ in range(max(1, n)):
        payload: dict[str, Any] = {
            "model": normalized_model,
            "messages": converted_messages,
            "max_tokens": max_tokens or 4096,
        }
        if system_message:
            payload["system"] = system_message
        if temperature is not None:
            payload["temperature"] = temperature
        if stop is not None:
            payload["stop_sequences"] = stop if isinstance(stop, list) else [stop]
        if converted_tools:
            payload["tools"] = converted_tools
        if converted_tool_choice:
            payload["tool_choice"] = converted_tool_choice

        response_json = _post_to_anthropic(payload)
        usage = response_json.get("usage", {})
        prompt_tokens += usage.get("input_tokens", 0)
        completion_tokens += usage.get("output_tokens", 0)
        choices.append(_response_to_choice(response_json))

    return SimpleNamespace(
        choices=choices,
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=0),
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
        system_fingerprint="anthropic-compatible",
        model=normalized_model,
        created=created,
    )


class _AnthropicCompatClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_AnthropicCompatChatCompletions())


class _AnthropicCompatChatCompletions:
    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return _post_to_anthropic(payload)
        except requests.exceptions.RequestException as exc:
            model = payload.get("model", "<unknown>")
            raise requests.exceptions.ConnectionError(
                f"Anthropic-compatible request failed for model {model}: {exc}"
            ) from exc

    def create(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float | None = None,
        max_tokens: int | None = None,
        n: int = 1,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: dict[str, Any] | None = None,
        stop: Any = None,
        seed: int | None = None,
        **kwargs,
    ) -> Any:
        del seed, kwargs
        return anthropic_messages_create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            n=n,
            tools=tools,
            tool_choice=tool_choice,
            stop=stop,
        )


@backoff.on_exception(
    backoff.expo,
    requests.exceptions.RequestException,
    max_tries=DEFAULT_ANTHROPIC_MAX_TRIES,
    giveup=should_give_up_anthropic,
)
def _post_to_anthropic(
    payload: dict[str, Any]
) -> dict[str, Any]:
    api_key = os.environ.get("ANTHROPIC_AUTH_TOKEN")
    if not api_key:
        raise ValueError("ANTHROPIC_AUTH_TOKEN environment variable not set")

    response = requests.post(
        _messages_endpoint(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "x-api-key": api_key,
            "anthropic-version": DEFAULT_ANTHROPIC_VERSION,
            "Content-Type": "application/json",
            "Connection": "close",
        },
        json=payload,
        timeout=_anthropic_timeout(),
    )
    try:
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        response_preview = response.text[:1000]
        raise requests.exceptions.HTTPError(
            f"{exc}. Response body: {response_preview}",
            response=response,
            request=exc.request,
        ) from exc
    return response.json()