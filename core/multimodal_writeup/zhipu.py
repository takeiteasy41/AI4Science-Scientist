import json
import os
import threading
import time
from types import SimpleNamespace
from typing import Any

import backoff
import requests
from dotenv import load_dotenv


load_dotenv()

DEFAULT_ZHIPU_BASE_URL = os.environ.get(
    "ZHIPU_BASE_URL",
    "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions",
)

NON_RETRYABLE_ZHIPU_STATUS_CODES = {400, 401, 403, 404}
DEFAULT_ZHIPU_MAX_TRIES = int(os.environ.get("ZHIPU_API_MAX_TRIES", "3"))
DEFAULT_ZHIPU_CONNECT_TIMEOUT = float(
    os.environ.get("ZHIPU_API_CONNECT_TIMEOUT", "15")
)
DEFAULT_ZHIPU_READ_TIMEOUT = float(os.environ.get("ZHIPU_API_READ_TIMEOUT", "75"))
DEFAULT_ZHIPU_MIN_REQUEST_INTERVAL = float(
    os.environ.get("ZHIPU_MIN_REQUEST_INTERVAL", "1.5")
)
DEFAULT_ZHIPU_RATE_LIMIT_COOLDOWN = float(
    os.environ.get("ZHIPU_RATE_LIMIT_COOLDOWN", "8")
)

_ZHIPU_REQUEST_LOCK = threading.Lock()
_LAST_ZHIPU_REQUEST_AT = 0.0


def is_zhipu_model(model: str) -> bool:
    return model.startswith("zhipu/") or model.startswith("glm-")


def normalize_zhipu_model(model: str) -> str:
    if model.startswith("zhipu/"):
        return model.split("/", 1)[1]
    return model


def normalize_zhipu_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(messages) == 1 and messages[0].get("role") == "system":
        return [{**messages[0], "role": "user"}]
    return messages


def _contains_required_keys(
    parsed: dict[str, Any] | None, required_keys: list[str] | None
) -> bool:
    if parsed is None:
        return False
    if not required_keys:
        return True
    return all(key in parsed for key in required_keys)


def _build_tool_prompt(function_name: str, schema: dict[str, Any]) -> str:
    properties = schema.get("properties", {})
    required_keys = schema.get("required", [])
    field_lines = []
    for name, spec in properties.items():
        field_type = spec.get("type", "any")
        description = spec.get("description", "")
        line = f'- "{name}": {field_type}'
        if description:
            line += f" - {description}"
        field_lines.append(line)

    required_text = ", ".join(required_keys) if required_keys else "none"
    field_text = "\n".join(field_lines) if field_lines else "- Follow the function requirements exactly"
    return (
        f"You must produce arguments for the function `{function_name}`.\n"
        "Return exactly one raw JSON object and nothing else.\n"
        "Do not return markdown fences, explanations, or JSON schema metadata like `type`, `properties`, `required`, or `additionalProperties`.\n"
        f"Required keys: {required_text}\n"
        "Field requirements:\n"
        f"{field_text}"
    )


def create_zhipu_client() -> Any:
    return _ZhipuClient()


def should_give_up_zhipu(exc: Exception) -> bool:
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return exc.response.status_code in NON_RETRYABLE_ZHIPU_STATUS_CODES
    return False


def _get_zhipu_timeout() -> tuple[float, float] | float:
    legacy_timeout = os.environ.get("ZHIPU_API_TIMEOUT")
    if legacy_timeout is not None:
        timeout_value = float(legacy_timeout)
        return (DEFAULT_ZHIPU_CONNECT_TIMEOUT, timeout_value)
    return (DEFAULT_ZHIPU_CONNECT_TIMEOUT, DEFAULT_ZHIPU_READ_TIMEOUT)


def _summarize_request_exception(exc: requests.exceptions.RequestException) -> str:
    parts = [exc.__class__.__name__]
    if exc.args:
        parts.append(str(exc.args[0]))
    cause = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
    if cause is not None:
        parts.append(str(cause))
    return " | ".join(parts)


def _apply_local_rate_limit() -> None:
    global _LAST_ZHIPU_REQUEST_AT

    if DEFAULT_ZHIPU_MIN_REQUEST_INTERVAL <= 0:
        return

    with _ZHIPU_REQUEST_LOCK:
        now = time.monotonic()
        wait_seconds = DEFAULT_ZHIPU_MIN_REQUEST_INTERVAL - (now - _LAST_ZHIPU_REQUEST_AT)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
            now = time.monotonic()
        _LAST_ZHIPU_REQUEST_AT = now


class _ZhipuClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_ZhipuChatCompletions())


class _ZhipuChatCompletions:
    def __init__(self):
        self.session = requests.Session()

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return _post_to_zhipu(self.session, payload)
        except requests.exceptions.RequestException as exc:
            self.session.close()
            self.session = requests.Session()
            model = payload.get("model", "<unknown>")
            raise requests.exceptions.ConnectionError(
                f"Zhipu request failed for model {model}: {_summarize_request_exception(exc)}"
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
        normalized_model = normalize_zhipu_model(model)
        if tools:
            return self._create_tool_completion(
                model=normalized_model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                tool_choice=tool_choice,
            )

        choices = []
        prompt_tokens = 0
        completion_tokens = 0
        created = int(time.time())

        for _ in range(max(1, n)):
            payload = {
                "model": normalized_model,
                "messages": normalize_zhipu_messages(messages),
            }
            if temperature is not None:
                payload["temperature"] = temperature
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
            if stop is not None:
                payload["stop"] = stop
            if seed is not None:
                payload["seed"] = seed

            response_json = self._post(payload)
            choice = response_json["choices"][0]
            content = choice.get("message", {}).get("content", "")
            usage = response_json.get("usage", {})
            prompt_tokens += usage.get("prompt_tokens", 0)
            completion_tokens += usage.get("completion_tokens", 0)
            choices.append(
                SimpleNamespace(
                    message=SimpleNamespace(content=content, tool_calls=None)
                )
            )

        return _build_completion_response(
            model=normalized_model,
            choices=choices,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            created=created,
        )

    def _create_tool_completion(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float | None,
        max_tokens: int | None,
        tools: list[dict[str, Any]],
        tool_choice: dict[str, Any] | None,
    ) -> Any:
        tool = tools[0]["function"]
        function_name = tool["name"]
        schema = tool["parameters"]
        required_keys = schema.get("required", [])

        tool_prompt = _build_tool_prompt(function_name, schema)

        augmented_messages = list(messages) + [{"role": "user", "content": tool_prompt}]

        payload = {
            "model": model,
            "messages": normalize_zhipu_messages(augmented_messages),
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        response_json = self._post(payload)
        raw_content = response_json["choices"][0].get("message", {}).get("content", "")
        parsed_arguments = _extract_json_object(
            raw_content, required_keys=required_keys
        )

        if not _contains_required_keys(parsed_arguments, required_keys):
            raise ValueError(
                f"Failed to parse tool arguments from Zhipu response: {raw_content}"
            )

        tool_call = SimpleNamespace(
            id="call_zhipu_0",
            type="function",
            function=SimpleNamespace(
                name=function_name,
                arguments=json.dumps(parsed_arguments, ensure_ascii=False),
            ),
        )

        usage = response_json.get("usage", {})
        choice = SimpleNamespace(
            message=SimpleNamespace(content=raw_content, tool_calls=[tool_call])
        )
        return _build_completion_response(
            model=model,
            choices=[choice],
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            created=int(time.time()),
        )


@backoff.on_exception(
    backoff.expo,
    requests.exceptions.RequestException,
    max_tries=DEFAULT_ZHIPU_MAX_TRIES,
    giveup=should_give_up_zhipu,
)
def _post_to_zhipu(session: requests.Session, payload: dict[str, Any]) -> dict[str, Any]:
    api_key = os.environ.get("ZHIPU_API_KEY")
    if not api_key:
        raise ValueError("ZHIPU_API_KEY environment variable not set")

    auth_scheme = os.environ.get("ZHIPU_AUTH_SCHEME", "raw").lower()
    auth_value = api_key if auth_scheme == "raw" else f"Bearer {api_key}"

    _apply_local_rate_limit()

    response = session.post(
        DEFAULT_ZHIPU_BASE_URL,
        headers={
            "Authorization": auth_value,
            "Content-Type": "application/json",
            "Connection": "close",
        },
        json=payload,
        timeout=_get_zhipu_timeout(),
    )
    try:
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        if response.status_code == 429 and DEFAULT_ZHIPU_RATE_LIMIT_COOLDOWN > 0:
            time.sleep(DEFAULT_ZHIPU_RATE_LIMIT_COOLDOWN)
        response_preview = response.text[:1000]
        raise requests.exceptions.HTTPError(
            f"{exc}. Response body: {response_preview}",
            response=response,
            request=exc.request,
        ) from exc
    return response.json()


def _build_completion_response(
    model: str,
    choices: list[Any],
    prompt_tokens: int,
    completion_tokens: int,
    created: int,
) -> Any:
    return SimpleNamespace(
        choices=choices,
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=0),
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
        system_fingerprint="zhipu",
        model=model,
        created=created,
    )


def _extract_required_key_object(
    text: str, required_keys: list[str]
) -> dict[str, Any] | None:
    if not required_keys:
        return None

    positions = [text.rfind(f'"{key}"') for key in required_keys]
    if any(position == -1 for position in positions):
        return None

    start_index = min(positions)
    suffix = text[start_index:].lstrip(" \n\r\t,")
    candidate = "{" + suffix

    chars = []
    brace_depth = 0
    in_string = False
    escaping = False

    for char in candidate:
        chars.append(char)
        if escaping:
            escaping = False
            continue
        if char == "\\" and in_string:
            escaping = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth -= 1
            if brace_depth == 0:
                break

    try:
        parsed = json.loads("".join(chars))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _extract_json_object(
    text: str, required_keys: list[str] | None = None
) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    elif text.startswith("```") and text.endswith("```"):
        text = text[3:-3].strip()

    candidates: list[dict[str, Any]] = []

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            candidates.append(parsed)
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[index:])
            if isinstance(parsed, dict):
                candidates.append(parsed)
        except json.JSONDecodeError:
            continue

    if required_keys:
        keyed_candidate = _extract_required_key_object(text, required_keys)
        if keyed_candidate is not None:
            candidates.append(keyed_candidate)

        for candidate in sorted(
            candidates,
            key=lambda item: len(json.dumps(item, ensure_ascii=False)),
            reverse=True,
        ):
            if _contains_required_keys(candidate, required_keys):
                return candidate

    return candidates[0] if candidates else None