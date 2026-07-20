import base64
import json
import re
from typing import Any

import backoff
import requests
from PIL import Image
from dotenv import load_dotenv

from core.multimodal_writeup.anthropic_compat import (
    anthropic_messages_create,
    anthropic_model_supports_images,
    available_anthropic_models,
    create_anthropic_client,
    is_anthropic_model,
    normalize_anthropic_model,
)
from core.multimodal_writeup.llm import (
    _OpenAICompatClient,
    _response_choice_contents,
    is_openai_model,
    normalize_openai_model,
)
from core.multimodal_writeup.utils.token_tracker import track_token_usage
from core.multimodal_writeup.zhipu import (
    create_zhipu_client,
    is_zhipu_model,
    normalize_zhipu_model,
)


load_dotenv()

MAX_NUM_TOKENS = 4096
OPENAI_VISION_MODEL_PREFIXES = ("gpt-5", "gpt-4o")
ZHIPU_VISION_MODELS = {"glm-4.6v", "glm-5v-turbo"}
AVAILABLE_VLMS = [
    "glm-5v-turbo",
    "glm-4.6v",
    "gpt-5.4",
    "gpt-5",
    "gpt-4o",
    *available_anthropic_models(),
]
VLM_RETRY_EXCEPTIONS = (requests.exceptions.RequestException,)


def model_supports_images(model: str) -> bool:
    if is_zhipu_model(model):
        return normalize_zhipu_model(model).lower() in ZHIPU_VISION_MODELS
    if is_anthropic_model(model):
        return anthropic_model_supports_images(model)
    if is_openai_model(model):
        normalized = normalize_openai_model(model).lower()
        return normalized.startswith(OPENAI_VISION_MODEL_PREFIXES)
    return False


def _normalize_model_name(model: str) -> str:
    if is_zhipu_model(model):
        return normalize_zhipu_model(model)
    if is_anthropic_model(model):
        return normalize_anthropic_model(model)
    if is_openai_model(model):
        return normalize_openai_model(model)
    raise ValueError(
        f"Model {model} not supported. Supported multimodal backends are Zhipu VLM, OpenAI-compatible vision-capable chat models, or an explicitly configured Anthropic-compatible vision model."
    )


def encode_image_to_base64(image_path: str) -> str:
    with Image.open(image_path) as img:
        if img.mode == "RGBA":
            img = img.convert("RGB")

        import io

        buffer = io.BytesIO()
        img.save(buffer, format="JPEG")
        image_bytes = buffer.getvalue()

    return base64.b64encode(image_bytes).decode("utf-8")


def _prepend_system_message(
    system_message: str | None, messages: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not system_message:
        return messages
    return [{"role": "system", "content": system_message}, *messages]


@track_token_usage
def make_vlm_call(
    client,
    model,
    temperature,
    system_message,
    prompt,
    n=1,
    max_tokens: int | None = None,
    timeout: float | tuple[float, float] | None = None,
):
    if is_anthropic_model(model):
        return anthropic_messages_create(
            model=_normalize_model_name(model),
            messages=_prepend_system_message(system_message, prompt),
            temperature=temperature,
            max_tokens=max_tokens or MAX_NUM_TOKENS,
            n=n,
            stop=None,
        )

    return client.chat.completions.create(
        model=_normalize_model_name(model),
        messages=_prepend_system_message(system_message, prompt),
        temperature=temperature,
        max_tokens=max_tokens or MAX_NUM_TOKENS,
        timeout=timeout,
        n=n,
        stop=None,
        seed=0,
    )


def _get_response_from_vlm_impl(
    msg: str,
    image_paths: str | list[str],
    client: Any,
    model: str,
    system_message: str,
    print_debug: bool = False,
    msg_history: list[dict[str, Any]] | None = None,
    temperature: float = 0.7,
    max_images: int = 25,
    max_tokens: int | None = None,
    timeout: float | tuple[float, float] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    if msg_history is None:
        msg_history = []

    if model not in AVAILABLE_VLMS and not is_anthropic_model(model) and not is_openai_model(model):
        raise ValueError(f"Model {model} not supported.")
    if not model_supports_images(model):
        raise ValueError(
            f"Model {model} does not support image inputs. Configure a vision-capable model or skip VLM review."
        )

    if isinstance(image_paths, str):
        image_paths = [image_paths]

    content = [{"type": "text", "text": msg}]
    for image_path in image_paths[:max_images]:
        base64_image = encode_image_to_base64(image_path)
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{base64_image}",
                    "detail": "low",
                },
            }
        )

    new_msg_history = msg_history + [{"role": "user", "content": content}]
    response = make_vlm_call(
        client,
        model,
        temperature,
        system_message=system_message,
        prompt=new_msg_history,
        max_tokens=max_tokens,
        timeout=timeout,
    )

    contents = _response_choice_contents(response)
    if not contents:
        raise ValueError(
            "VLM response contained no assistant text after normalization."
        )
    content_text = contents[0]
    new_msg_history = new_msg_history + [
        {"role": "assistant", "content": content_text}
    ]

    if print_debug:
        print()
        print("*" * 20 + " VLM START " + "*" * 20)
        for index, msg_item in enumerate(new_msg_history):
            print(f'{index}, {msg_item["role"]}: {msg_item["content"]}')
        print(content_text)
        print("*" * 21 + " VLM END " + "*" * 21)
        print()

    return content_text, new_msg_history


@backoff.on_exception(backoff.expo, VLM_RETRY_EXCEPTIONS)
def get_response_from_vlm(
    msg: str,
    image_paths: str | list[str],
    client: Any,
    model: str,
    system_message: str,
    print_debug: bool = False,
    msg_history: list[dict[str, Any]] | None = None,
    temperature: float = 0.7,
    max_images: int = 25,
    max_tokens: int | None = None,
    timeout: float | tuple[float, float] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    return _get_response_from_vlm_impl(
        msg,
        image_paths,
        client,
        model,
        system_message,
        print_debug=print_debug,
        msg_history=msg_history,
        temperature=temperature,
        max_images=max_images,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def get_response_from_vlm_once(
    msg: str,
    image_paths: str | list[str],
    client: Any,
    model: str,
    system_message: str,
    print_debug: bool = False,
    msg_history: list[dict[str, Any]] | None = None,
    temperature: float = 0.7,
    max_images: int = 25,
    max_tokens: int | None = None,
    timeout: float | tuple[float, float] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    return _get_response_from_vlm_impl(
        msg,
        image_paths,
        client,
        model,
        system_message,
        print_debug=print_debug,
        msg_history=msg_history,
        temperature=temperature,
        max_images=max_images,
        max_tokens=max_tokens,
        timeout=timeout,
    )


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


@backoff.on_exception(backoff.expo, VLM_RETRY_EXCEPTIONS)
def get_batch_responses_from_vlm(
    msg: str,
    image_paths: str | list[str],
    client: Any,
    model: str,
    system_message: str,
    print_debug: bool = False,
    msg_history: list[dict[str, Any]] | None = None,
    temperature: float = 0.7,
    n_responses: int = 1,
    max_images: int = 200,
) -> tuple[list[str], list[list[dict[str, Any]]]]:
    if msg_history is None:
        msg_history = []

    if model not in AVAILABLE_VLMS and not is_anthropic_model(model) and not is_openai_model(model):
        raise ValueError(f"Model {model} not supported.")
    if not model_supports_images(model):
        raise ValueError(
            f"Model {model} does not support image inputs. Configure a vision-capable model or skip VLM review."
        )

    if isinstance(image_paths, str):
        image_paths = [image_paths]

    content = [{"type": "text", "text": msg}]
    for image_path in image_paths[:max_images]:
        base64_image = encode_image_to_base64(image_path)
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{base64_image}",
                    "detail": "low",
                },
            }
        )

    new_msg_history = msg_history + [{"role": "user", "content": content}]
    response = make_vlm_call(
        client,
        model,
        temperature,
        system_message=system_message,
        prompt=new_msg_history,
        n=n_responses,
    )
    contents = _response_choice_contents(response)
    new_msg_histories = [
        new_msg_history + [{"role": "assistant", "content": content_text}]
        for content_text in contents
    ]

    if print_debug and new_msg_histories:
        print()
        print("*" * 20 + " VLM START " + "*" * 20)
        for index, msg_item in enumerate(new_msg_histories[0]):
            print(f'{index}, {msg_item["role"]}: {msg_item["content"]}')
        print(contents[0])
        print("*" * 21 + " VLM END " + "*" * 21)
        print()

    return contents, new_msg_histories


def create_client(model: str) -> tuple[Any, str]:
    if is_zhipu_model(model):
        client_model = normalize_zhipu_model(model)
        print(f"Using Zhipu API with model {client_model}.")
        return create_zhipu_client(), client_model

    if is_openai_model(model):
        client_model = normalize_openai_model(model)
        print(f"Using OpenAI-compatible vision API with model {client_model}.")
        return _OpenAICompatClient(), client_model

    if is_anthropic_model(model):
        client_model = normalize_anthropic_model(model)
        print(f"Using Anthropic-compatible API with model {client_model}.")
        return create_anthropic_client(), client_model

    raise ValueError(
        f"Model {model} not supported. Supported multimodal backends are Zhipu VLM, OpenAI-compatible vision-capable chat models, or an explicitly configured Anthropic-compatible vision model."
    )
