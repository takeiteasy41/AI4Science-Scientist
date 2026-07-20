import requests

from core.llm import LLMProvider
import core.multimodal_writeup.llm as multimodal_llm_module
from core.settings import Config


class _ResponseStub:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text

    def json(self):
        return {}


def _build_provider_stub():
    provider = object.__new__(LLMProvider)
    provider.model = "test-model"
    provider._resolve_target = lambda model=None: {
        "provider": "openai",
        "model": "test-model",
        "url": "https://example.invalid/v1/chat/completions",
    }
    provider._build_headers = lambda target: {}
    provider._extract_text_response = lambda target, payload: "ok"
    provider._compute_retry_wait_time = lambda attempt_idx: 0.0
    provider._impose_cooldown = lambda source="default", cooldown_seconds=0.0: None
    return provider


def test_brief_error_mode_hides_retryable_response_body(monkeypatch, capsys):
    provider = _build_provider_stub()
    response = _ResponseStub(504, "<html>Gateway time-out</html>")
    monkeypatch.setattr("core.llm.requests.post", lambda *args, **kwargs: response)

    result = provider._chat_direct_with_scheduler(
        "system",
        "user",
        max_retries=2,
        error_mode="brief",
        retry_notice="发生错误，正在重试",
        failure_notice="发生错误，本次文献请求失败",
    )

    captured = capsys.readouterr().out
    assert result is None
    assert "发生错误，正在重试" in captured
    assert "发生错误，本次文献请求失败" in captured
    assert "Gateway time-out" not in captured
    assert "<html>" not in captured


def test_brief_error_mode_treats_cloudflare_524_as_retryable(monkeypatch, capsys):
    provider = _build_provider_stub()
    response = _ResponseStub(524, "<html><title>524: A timeout occurred</title></html>")
    monkeypatch.setattr("core.llm.requests.post", lambda *args, **kwargs: response)

    result = provider._chat_direct_with_scheduler(
        "system",
        "user",
        max_retries=2,
        error_mode="brief",
        retry_notice="retrying request",
        failure_notice="request failed",
    )

    captured = capsys.readouterr().out
    assert result is None
    assert "retrying request" in captured
    assert "request failed" in captured
    assert "A timeout occurred" not in captured


def test_brief_error_mode_hides_non_retryable_response_body(monkeypatch, capsys):
    provider = _build_provider_stub()
    response = _ResponseStub(400, '{"error":"full upstream body"}')
    monkeypatch.setattr("core.llm.requests.post", lambda *args, **kwargs: response)

    result = provider._chat_direct_with_scheduler(
        "system",
        "user",
        max_retries=1,
        error_mode="brief",
        retry_notice="发生错误，正在重试",
        failure_notice="发生错误，本次文献请求失败",
    )

    captured = capsys.readouterr().out
    assert result is None
    assert "发生错误，本次文献请求失败" in captured
    assert "full upstream body" not in captured


def test_openai_reasoning_effort_only_added_when_configured(monkeypatch):
    provider = _build_provider_stub()

    monkeypatch.setattr(
        Config,
        "resolve_model_config",
        classmethod(
            lambda cls, model_name=None: {
                "provider": "openai",
                "model": "gpt-5.4",
                "reasoning_effort": "xhigh",
            }
        ),
    )
    payload = provider._build_request_payload(
        target={"provider": "openai", "model": "gpt-5.4", "alias": "gpt-5.4"},
        system_prompt="system",
        user_prompt="user",
        temperature=0.3,
    )

    assert payload["reasoning_effort"] == "xhigh"


def test_non_openai_models_do_not_receive_reasoning_effort(monkeypatch):
    provider = _build_provider_stub()

    monkeypatch.setattr(
        Config,
        "resolve_model_config",
        classmethod(
            lambda cls, model_name=None: {
                "provider": "openai",
                "model": str(model_name or ""),
                "reasoning_effort": "xhigh",
            }
        ),
    )
    anthropic_payload = provider._build_request_payload(
        target={"provider": "anthropic", "model": "kimi-k2.5", "alias": "kimi-k2.5"},
        system_prompt="system",
        user_prompt="user",
        temperature=0.3,
    )
    zhipu_payload = provider._build_request_payload(
        target={"provider": "zhipu", "model": "glm-5.1", "alias": "glm-5.1"},
        system_prompt="system",
        user_prompt="user",
        temperature=0.3,
    )

    assert "reasoning_effort" not in anthropic_payload
    assert "reasoning_effort" not in zhipu_payload


def test_openai_compat_retries_with_string_image_url_on_opaque_http_400(
    monkeypatch,
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload=None, text=""):
            self.status_code = status_code
            self._payload = payload
            self.text = text

        def json(self):
            if self._payload is None:
                raise ValueError("no json body")
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    (
                        f"{self.status_code} Client Error: Bad Request for url: "
                        "https://www.findcg.com/v1/chat/completions"
                    ),
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(status_code=400, text="")
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [{"message": {"content": "opaque retry succeeded"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(multimodal_llm_module.requests, "post", _fake_post)

    response = multimodal_llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.5",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this figure"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
    )

    assert response.choices[0].message.content == "opaque retry succeeded"
    assert len(calls) == 2
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == (
        "data:image/jpeg;base64,AAAA"
    )


def test_openai_compat_drops_rejected_seed_after_image_url_shape_retry(
    monkeypatch,
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload=None, text=""):
            self.status_code = status_code
            self._payload = payload
            self.text = text

        def json(self):
            if self._payload is None:
                raise ValueError("no json body")
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    (
                        f"{self.status_code} Client Error: Bad Request for url: "
                        "https://www.findcg.com/v1/chat/completions"
                    ),
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(status_code=400, text="")
        if "seed" in json:
            return _FakeResponse(
                status_code=400,
                payload={
                    "error": {
                        "message": "Bad request: unsupported parameter 'seed'."
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [{"message": {"content": "seedless retry succeeded"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(multimodal_llm_module.requests, "post", _fake_post)

    response = multimodal_llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.5",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this figure"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
        seed=0,
    )

    assert response.choices[0].message.content == "seedless retry succeeded"
    assert len(calls) == 3
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == (
        "data:image/jpeg;base64,AAAA"
    )
    assert "seed" in calls[1]
    assert calls[2]["messages"][0]["content"][1]["image_url"] == (
        "data:image/jpeg;base64,AAAA"
    )
    assert "seed" not in calls[2]


def test_response_choice_contents_accepts_dict_openai_compatible_choices():
    payload = {
        "choices": [
            {
                "message": {
                    "content": '{"approved": true, "problems": []}',
                }
            }
        ],
        "created": 1,
        "id": "chatcmpl-test",
        "model": "gpt-5.5",
        "object": "chat.completion",
        "usage": {},
    }

    assert multimodal_llm_module._response_choice_contents(payload) == [
        '{"approved": true, "problems": []}'
    ]
