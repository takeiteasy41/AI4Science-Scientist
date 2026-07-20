from copy import deepcopy
import json
import os
import re
import time
from types import SimpleNamespace
from typing import Any

import backoff
import requests
from dotenv import load_dotenv

from core.settings import LLMConfig

from core.multimodal_writeup.anthropic_compat import (
    anthropic_messages_create,
    available_anthropic_models,
    create_anthropic_client,
    is_anthropic_model,
    normalize_anthropic_model,
)
from core.multimodal_writeup.utils.token_tracker import track_token_usage
from core.multimodal_writeup.zhipu import (
    create_zhipu_client,
    is_zhipu_model,
    normalize_zhipu_model,
)


load_dotenv()

MAX_NUM_TOKENS = 4096
OPENAI_TEXT_MODEL_PREFIXES = ("gpt-", "o1", "o3", "o4")
OPENAI_CONNECT_TIMEOUT_SECONDS = float(
    os.environ.get("OPENAI_API_CONNECT_TIMEOUT", "15")
)
OPENAI_READ_TIMEOUT_SECONDS = float(
    os.environ.get("OPENAI_API_READ_TIMEOUT", str(LLMConfig.REQUEST_TIMEOUT))
)
OPENAI_MAX_TRIES = max(1, int(os.environ.get("OPENAI_API_MAX_TRIES", "3")))
AVAILABLE_LLMS = [
    "glm-5",
    "glm-4.6v",
    "gpt-5.4",
    "gpt-5",
    "gpt-4o",
    "o1",
    "o3",
    "o4",
    *available_anthropic_models(),
]
LLM_RETRY_EXCEPTIONS = (requests.exceptions.RequestException,)


def _normalize_model_name(model: str) -> str:
    if is_zhipu_model(model):
        return normalize_zhipu_model(model)
    if is_anthropic_model(model):
        return normalize_anthropic_model(model)
    if is_openai_model(model):
        return normalize_openai_model(model)
    raise ValueError(
        f"Model {model} not supported. Supported text backends are Zhipu/GLM, OpenAI-compatible chat models, and the configured Anthropic-compatible provider."
    )


def _prepend_system_message(
    system_message: str | None, messages: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not system_message:
        return messages
    return [{"role": "system", "content": system_message}, *messages]


def is_openai_model(model: str) -> bool:
    normalized = str(model or "").strip().lower()
    return normalized.startswith("openai/") or normalized.startswith(
        OPENAI_TEXT_MODEL_PREFIXES
    )


def normalize_openai_model(model: str) -> str:
    normalized = str(model or "").strip()
    if normalized.lower().startswith("openai/"):
        return normalized.split("/", 1)[1]
    return normalized


def _openai_endpoint() -> str:
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com").rstrip("/")
    if base_url.endswith("/chat/completions"):
        return base_url
    if base_url.endswith("/v1"):
        return f"{base_url}/chat/completions"
    return f"{base_url}/v1/chat/completions"


def _coerce_openai_content_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [
            _coerce_openai_content_text(item)
            for item in value
        ]
        return "\n".join(part for part in parts if part).strip()
    if isinstance(value, dict):
        for key in ("output_text", "text", "content", "message"):
            text = _coerce_openai_content_text(value.get(key))
            if text:
                return text
        return ""
    return str(value).strip()


def _extract_openai_response_texts(response_json: dict[str, Any]) -> list[str]:
    texts: list[str] = []

    choices = response_json.get("choices", [])
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            choice_text = _coerce_openai_content_text(
                choice.get("message", {}).get("content")
                if isinstance(choice.get("message", {}), dict)
                else None
            ) or _coerce_openai_content_text(choice.get("text"))
            if choice_text:
                texts.append(choice_text)
    if texts:
        return texts

    output_text = _coerce_openai_content_text(response_json.get("output_text"))
    if output_text:
        return [output_text]

    output_items = response_json.get("output", [])
    if isinstance(output_items, list):
        for item in output_items:
            if not isinstance(item, dict):
                continue
            output_item_text = _coerce_openai_content_text(item)
            if output_item_text:
                texts.append(output_item_text)
    if texts:
        return texts

    top_level_text = _coerce_openai_content_text(
        response_json.get("message")
    ) or _coerce_openai_content_text(response_json.get("content"))
    if top_level_text:
        return [top_level_text]

    return []


def _response_choice_contents(response: Any) -> list[str]:
    if isinstance(response, dict):
        return _extract_openai_response_texts(response)

    for method_name in ("model_dump", "to_dict"):
        method = getattr(response, method_name, None)
        if not callable(method):
            continue
        try:
            response_json = method()
        except TypeError:
            continue
        if isinstance(response_json, dict):
            contents = _extract_openai_response_texts(response_json)
            if contents:
                return contents

    choices = getattr(response, "choices", [])
    contents: list[str] = []
    if not isinstance(choices, list):
        return contents
    for choice in choices:
        if isinstance(choice, dict):
            message = choice.get("message", {})
            content = _coerce_openai_content_text(
                message.get("content")
                if isinstance(message, dict)
                else getattr(message, "content", None)
            ) or _coerce_openai_content_text(choice.get("text"))
            if content:
                contents.append(content)
            continue
        message = getattr(choice, "message", None)
        content = _coerce_openai_content_text(
            getattr(message, "content", None)
        )
        if content:
            contents.append(content)
    return contents


def _normalize_image_url_items_for_compatibility(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    normalized_messages = deepcopy(messages)
    for message in normalized_messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            if str(item.get("type", "") or "").strip() != "image_url":
                continue
            image_url = item.get("image_url")
            if isinstance(image_url, dict):
                item["image_url"] = str(image_url.get("url", "") or "").strip()
    return normalized_messages


def _normalize_multimodal_items_for_responses_compatibility(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    normalized_messages = deepcopy(messages)
    for message in normalized_messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type", "") or "").strip()
            if item_type == "text":
                item["type"] = "input_text"
                continue
            if item_type != "image_url":
                continue
            image_url = item.get("image_url")
            if isinstance(image_url, dict):
                image_url = str(image_url.get("url", "") or "").strip()
            else:
                image_url = str(image_url or "").strip()
            item["type"] = "input_image"
            item["image_url"] = image_url
    return normalized_messages


def _openai_error_text(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if response is None:
        return str(exc)
    try:
        payload = response.json()
    except Exception:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            return str(
                error.get("message")
                or error.get("type")
                or error
            ).strip()
        return json.dumps(payload, ensure_ascii=False)
    text = str(getattr(response, "text", "") or "").strip()
    return text or str(exc)


def _openai_compat_status_code(exc: Exception) -> int | None:
    for source in (getattr(exc, "response", None), exc):
        if source is None:
            continue
        value = getattr(source, "status_code", None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    match = re.search(r"\b(4\d{2}|5\d{2})\b", str(exc))
    if match:
        return int(match.group(1))
    return None


def _openai_compat_is_bad_request(exc: Exception) -> bool:
    status_code = _openai_compat_status_code(exc)
    if status_code == 400:
        return True
    error_text = _openai_error_text(exc).lower()
    return "bad request" in error_text or "400 client error" in error_text


def _should_retry_openai_with_string_image_urls(
    exc: Exception,
    payload: dict[str, Any],
) -> bool:
    messages = payload.get("messages", [])
    if not isinstance(messages, list):
        return False
    if not any(
        isinstance(message.get("content"), list)
        and any(
            isinstance(item, dict)
            and str(item.get("type", "") or "").strip() == "image_url"
            and isinstance(item.get("image_url"), dict)
            for item in message.get("content", [])
            if isinstance(message, dict)
        )
        for message in messages
        if isinstance(message, dict)
    ):
        return False
    error_text = _openai_error_text(exc).lower()
    if "image_url" not in error_text:
        return _openai_compat_is_bad_request(exc)
    return any(
        token in error_text
        for token in (
            "invalid format",
            "expected a valid url",
            "invalid url",
            "bad request",
            "invalid request",
            "invalid type",
            "content",
            "messages",
        )
    )


def _should_retry_openai_with_input_image_items(
    exc: Exception,
    payload: dict[str, Any],
) -> bool:
    messages = payload.get("messages", [])
    if not isinstance(messages, list):
        return False
    if not any(
        isinstance(message, dict)
        and isinstance(message.get("content"), list)
        and any(
            isinstance(item, dict)
            and str(item.get("type", "") or "").strip() in {"image_url", "input_image"}
            for item in message.get("content", [])
        )
        for message in messages
    ):
        return False
    error_text = _openai_error_text(exc).lower()
    return (
        "file_id" in error_text
        and "image_url" in error_text
        and (
            "exactly one of" in error_text
            or "mutually exclusive" in error_text
            or "missing mutually exclusive parameters" in error_text
        )
    )


_OPENAI_COMPAT_PARAMETER_ERROR_TOKENS = {
    "seed": ("seed",),
    "temperature": ("temperature",),
    "max_completion_tokens": ("max_completion_tokens",),
    "max_tokens": ("max_tokens",),
}


def _openai_compat_rejected_parameter_names(
    exc: Exception,
    payload: dict[str, Any],
) -> list[str]:
    error_text = _openai_error_text(exc).lower()
    if not error_text:
        return []
    if not any(
        token in error_text
        for token in (
            "unsupported",
            "unrecognized",
            "unknown",
            "invalid",
            "not allowed",
            "not supported",
            "extra inputs are not permitted",
            "bad request",
        )
    ):
        return []
    rejected: list[str] = []
    for param_name, tokens in _OPENAI_COMPAT_PARAMETER_ERROR_TOKENS.items():
        if param_name not in payload:
            continue
        if any(token in error_text for token in tokens):
            rejected.append(param_name)
    return rejected


def _drop_openai_compat_rejected_parameters(
    payload: dict[str, Any],
    rejected_parameter_names: list[str],
) -> dict[str, Any]:
    retry_payload = deepcopy(payload)
    for param_name in rejected_parameter_names:
        retry_payload.pop(param_name, None)
    return retry_payload


def _wrap_openai_response(model: str, response_json: dict[str, Any]) -> Any:
    usage = response_json.get("usage", {})
    response_texts = _extract_openai_response_texts(response_json)
    if not response_texts:
        error_payload = response_json.get("error")
        if isinstance(error_payload, dict):
            error_message = str(
                error_payload.get("message")
                or error_payload.get("type")
                or error_payload
            ).strip()
            raise ValueError(
                "OpenAI-compatible response reported an error payload: "
                + (error_message or "<empty error payload>")
            )
        raise ValueError(
            "OpenAI-compatible response contained no assistant text. "
            f"Top-level keys: {sorted(response_json.keys())}"
        )

    wrapped_choices = []
    for content in response_texts:
        wrapped_choices.append(
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=None)
            )
        )
    return SimpleNamespace(
        choices=wrapped_choices,
        usage=SimpleNamespace(
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=0),
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
        system_fingerprint="openai-compatible",
        model=model,
        created=int(time.time()),
        raw_response_json=response_json,
    )


class _OpenAICompatClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_OpenAICompatChatCompletions())


class _OpenAICompatChatCompletions:
    def _post_payload(
        self,
        payload: dict[str, Any],
        *,
        api_key: str,
        timeout: float | tuple[float, float] | None = None,
    ) -> Any:
        response = requests.post(
            _openai_endpoint(),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout
            if timeout is not None
            else (OPENAI_CONNECT_TIMEOUT_SECONDS, OPENAI_READ_TIMEOUT_SECONDS),
        )
        response.raise_for_status()
        return _wrap_openai_response(payload.get("model", ""), response.json())

    def create(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | tuple[float, float] | None = None,
        n: int = 1,
        stop: Any = None,
        seed: int | None = None,
        **kwargs,
    ) -> Any:
        del kwargs
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")

        normalized_model = normalize_openai_model(model)
        payload: dict[str, Any] = {
            "model": normalized_model,
            "messages": messages,
            "n": n,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if stop is not None:
            payload["stop"] = stop
        if seed is not None:
            payload["seed"] = seed
        if max_tokens is not None:
            if normalized_model.startswith(("gpt-5", "o1", "o3", "o4")):
                payload["max_completion_tokens"] = max_tokens
            else:
                payload["max_tokens"] = max_tokens

        try:
            return self._post_payload(
                payload,
                api_key=api_key,
                timeout=timeout,
            )
        except (requests.exceptions.HTTPError, ValueError) as exc:
            if _should_retry_openai_with_string_image_urls(exc, payload):
                retry_payload = deepcopy(payload)
                retry_payload["messages"] = _normalize_image_url_items_for_compatibility(
                    payload.get("messages", [])
                )
                try:
                    return self._post_payload(
                        retry_payload,
                        api_key=api_key,
                        timeout=timeout,
                    )
                except (requests.exceptions.HTTPError, ValueError) as retry_exc:
                    if _should_retry_openai_with_input_image_items(
                        retry_exc, retry_payload
                    ):
                        responses_payload = deepcopy(retry_payload)
                        responses_payload["messages"] = (
                            _normalize_multimodal_items_for_responses_compatibility(
                                retry_payload.get("messages", [])
                            )
                        )
                        return self._post_payload(
                            responses_payload,
                            api_key=api_key,
                            timeout=timeout,
                        )
                    rejected_parameter_names = _openai_compat_rejected_parameter_names(
                        retry_exc,
                        retry_payload,
                    )
                    if rejected_parameter_names:
                        return self._post_payload(
                            _drop_openai_compat_rejected_parameters(
                                retry_payload,
                                rejected_parameter_names,
                            ),
                            api_key=api_key,
                            timeout=timeout,
                        )
                    raise
            if _should_retry_openai_with_input_image_items(exc, payload):
                responses_payload = deepcopy(payload)
                responses_payload["messages"] = (
                    _normalize_multimodal_items_for_responses_compatibility(
                        payload.get("messages", [])
                    )
                )
                return self._post_payload(
                    responses_payload,
                    api_key=api_key,
                    timeout=timeout,
                )
            rejected_parameter_names = _openai_compat_rejected_parameter_names(
                exc, payload
            )
            if rejected_parameter_names:
                return self._post_payload(
                    _drop_openai_compat_rejected_parameters(
                        payload,
                        rejected_parameter_names,
                    ),
                    api_key=api_key,
                    timeout=timeout,
                )
            raise


@track_token_usage
def make_llm_call(
    client: Any,
    model: str,
    temperature: float,
    system_message: str | None,
    prompt: list[dict[str, Any]],
    n: int = 1,
    timeout: float | tuple[float, float] | None = None,
):
    if is_anthropic_model(model):
        return anthropic_messages_create(
            model=_normalize_model_name(model),
            messages=_prepend_system_message(system_message, prompt),
            temperature=temperature,
            max_tokens=MAX_NUM_TOKENS,
            n=n,
            stop=None,
        )

    return client.chat.completions.create(
        model=_normalize_model_name(model),
        messages=_prepend_system_message(system_message, prompt),
        temperature=temperature,
        max_tokens=MAX_NUM_TOKENS,
        timeout=timeout,
        n=n,
        stop=None,
        seed=0,
    )


@backoff.on_exception(
    backoff.expo,
    LLM_RETRY_EXCEPTIONS,
    max_tries=OPENAI_MAX_TRIES,
)
def get_batch_responses_from_llm(
    prompt,
    client,
    model,
    system_message,
    print_debug=False,
    msg_history=None,
    temperature=0.7,
    n_responses=1,
    timeout: float | tuple[float, float] | None = None,
) -> tuple[list[str], list[list[dict[str, Any]]]]:
    msg = prompt
    if msg_history is None:
        msg_history = []

    new_msg_history = msg_history + [{"role": "user", "content": msg}]
    response = make_llm_call(
        client,
        model,
        temperature,
        system_message=system_message,
        prompt=new_msg_history,
        n=n_responses,
        timeout=timeout,
    )
    contents = _response_choice_contents(response)
    new_msg_histories = [
        new_msg_history + [{"role": "assistant", "content": content}]
        for content in contents
    ]

    if print_debug and new_msg_histories:
        print()
        print("*" * 20 + " LLM START " + "*" * 20)
        for index, msg_item in enumerate(new_msg_histories[0]):
            print(f'{index}, {msg_item["role"]}: {msg_item["content"]}')
        print(contents)
        print("*" * 21 + " LLM END " + "*" * 21)
        print()

    return contents, new_msg_histories


@backoff.on_exception(
    backoff.expo,
    LLM_RETRY_EXCEPTIONS,
    max_tries=OPENAI_MAX_TRIES,
)
def get_response_from_llm(
    prompt,
    client,
    model,
    system_message,
    print_debug=False,
    msg_history=None,
    temperature=0.7,
    timeout: float | tuple[float, float] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    msg = prompt
    if msg_history is None:
        msg_history = []

    new_msg_history = msg_history + [{"role": "user", "content": msg}]
    response = make_llm_call(
        client,
        model,
        temperature,
        system_message=system_message,
        prompt=new_msg_history,
        timeout=timeout,
    )
    contents = _response_choice_contents(response)
    if not contents:
        raise ValueError(
            "LLM response contained no assistant text after normalization."
        )
    content = contents[0]
    new_msg_history = new_msg_history + [{"role": "assistant", "content": content}]

    if print_debug:
        print()
        print("*" * 20 + " LLM START " + "*" * 20)
        for index, msg_item in enumerate(new_msg_history):
            print(f'{index}, {msg_item["role"]}: {msg_item["content"]}')
        print(content)
        print("*" * 21 + " LLM END " + "*" * 21)
        print()

    return content, new_msg_history


def extract_json_between_markers(llm_output: str) -> dict | None:
    json_pattern = r"```json(.*?)```"
    matches = re.findall(json_pattern, llm_output, re.DOTALL)

    if not matches:
        json_pattern = r"\{.*?\}"
        matches = re.findall(json_pattern, llm_output, re.DOTALL)

    for json_string in matches:
        json_string = json_string.strip()
        try:
            parsed_json = json.loads(json_string)
            return parsed_json
        except json.JSONDecodeError:
            try:
                json_string_clean = re.sub(r"[\x00-\x1F\x7F]", "", json_string)
                parsed_json = json.loads(json_string_clean)
                return parsed_json
            except json.JSONDecodeError:
                continue

    return None


def create_client(model) -> tuple[Any, str]:
    if is_zhipu_model(model):
        client_model = normalize_zhipu_model(model)
        print(f"Using Zhipu API with model {client_model}.")
        return create_zhipu_client(), client_model

    if is_openai_model(model):
        client_model = normalize_openai_model(model)
        print(f"Using OpenAI-compatible API with model {client_model}.")
        return _OpenAICompatClient(), client_model

    if is_anthropic_model(model):
        client_model = normalize_anthropic_model(model)
        print(
            f"Using Anthropic-compatible API with model {client_model}."
        )
        return create_anthropic_client(), client_model

    raise ValueError(
        f"Model {model} not supported. Supported text backends are Zhipu/GLM, OpenAI-compatible chat models, and the configured Anthropic-compatible provider."
    )
