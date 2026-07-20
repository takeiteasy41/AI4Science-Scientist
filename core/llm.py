import random
import threading
import time
from queue import Empty, Queue

import requests

from core.settings import Config, LLMConfig


class LLMProvider:
    ZHIPU_URL = "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions"

    def __init__(self):
        self.model = Config.MODEL_NAME

        self.batch_queue = Queue()
        self.batch_results = {}
        self.batch_lock = threading.Lock()
        self.batch_thread = None
        self.running = True
        self.last_request_time = {}
        self.request_schedule_lock = threading.Lock()
        self.next_request_time = {}

        if LLMConfig.USE_BATCH_MODE:
            self._start_batch_processor()

    def _get_delay(self, source="default"):
        delay = max(0.0, float(LLMConfig.REQUEST_DELAY))
        source_key = str(source or "default")

        with self.request_schedule_lock:
            current_time = time.time()
            scheduled_time = max(current_time, self.next_request_time.get(source_key, 0.0))
            self.next_request_time[source_key] = scheduled_time + delay
            self.last_request_time[source_key] = scheduled_time

        wait_time = scheduled_time - current_time
        if wait_time > 0:
            time.sleep(wait_time)

    def _impose_cooldown(self, source="default", cooldown_seconds=0.0):
        cooldown = max(0.0, float(cooldown_seconds or 0.0))
        if cooldown <= 0:
            return

        source_key = str(source or "default")
        with self.request_schedule_lock:
            next_allowed_time = time.time() + cooldown
            self.next_request_time[source_key] = max(
                self.next_request_time.get(source_key, 0.0),
                next_allowed_time,
            )

    def _build_rate_limit_source(self, model=None):
        requested_model = self._normalize_model_name(model)
        resolved = Config.resolve_model_config(requested_model)
        provider = str(resolved.get("provider", "default") or "default").strip().lower()
        api_key_env = str(resolved.get("api_key_env", "") or "").strip().lower()
        base_url = str(resolved.get("base_url", "") or "").strip().lower()
        return f"{provider}|{api_key_env}|{base_url}"

    def _normalize_model_name(self, model):
        normalized = str(model or self.model or "").strip()
        return normalized or self.model

    def _normalize_zhipu_base_url(self, base_url):
        normalized = str(base_url or "").strip().rstrip("/")
        if normalized.endswith("/chat/completions"):
            normalized = normalized[: -len("/chat/completions")]
        return normalized or "https://open.bigmodel.cn/api/coding/paas/v4"

    def _normalize_openai_base_url(self, base_url):
        normalized = str(base_url or "").strip().rstrip("/")
        if normalized.endswith("/chat/completions"):
            normalized = normalized[: -len("/chat/completions")]
        return normalized or "https://api.openai.com"

    def _normalize_anthropic_base_url(self, base_url):
        normalized = str(base_url or "").strip().rstrip("/")
        if normalized.endswith("/v1/messages"):
            normalized = normalized[: -len("/v1/messages")]
        elif normalized.endswith("/messages"):
            normalized = normalized[: -len("/messages")]
        return normalized

    def _build_request_url(self, provider, base_url):
        if provider == "zhipu":
            return f"{self._normalize_zhipu_base_url(base_url)}/chat/completions"

        if provider == "anthropic":
            normalized = self._normalize_anthropic_base_url(base_url)
            if normalized.endswith("/v1"):
                return f"{normalized}/messages"
            return f"{normalized}/v1/messages"

        normalized = self._normalize_openai_base_url(base_url)
        if normalized.endswith("/v1"):
            return f"{normalized}/chat/completions"
        return f"{normalized}/v1/chat/completions"

    def _resolve_target(self, model=None):
        model_name = self._normalize_model_name(model)
        resolved = Config.resolve_model_config(model_name)
        provider = str(resolved.get("provider", "zhipu") or "zhipu").strip().lower()
        base_url = str(resolved.get("base_url", "") or "").strip().rstrip("/")
        url = self._build_request_url(provider, base_url)
        api_key = str(resolved.get("api_key", "") or "").strip()
        api_model = str(resolved.get("model", model_name) or model_name).strip()

        if not api_key:
            raise ValueError(
                f"No API key configured for model '{model_name}'. "
                f"Check config.yaml models.{model_name} and the referenced env vars."
            )
        if not base_url:
            raise ValueError(
                f"No base URL configured for model '{model_name}'. "
                f"Check config.yaml models.{model_name} and the referenced env vars."
            )

        return {
            "provider": provider,
            "alias": str(resolved.get("alias", model_name) or model_name).strip(),
            "model": api_model,
            "url": url,
            "base_url": base_url,
            "batch_url": f"{self._normalize_zhipu_base_url(base_url)}/batch" if provider == "zhipu" else "",
            "api_key": api_key,
            "anthropic_version": str(resolved.get("anthropic_version", "") or "").strip(),
        }

    def _build_headers(self, target):
        provider = str(target.get("provider", "zhipu") or "zhipu").strip().lower()
        api_key = str(target.get("api_key", "") or "").strip()

        if provider == "anthropic":
            auth_value = api_key if api_key.lower().startswith("bearer ") else f"Bearer {api_key}"
            return {
                "Authorization": auth_value,
                "x-api-key": api_key,
                "anthropic-version": str(
                    target.get("anthropic_version") or Config.ANTHROPIC_VERSION or Config.VOLC_ANTHROPIC_VERSION
                ).strip(),
                "Content-Type": "application/json",
            }

        if provider == "openai":
            auth_value = api_key if api_key.lower().startswith("bearer ") else f"Bearer {api_key}"
            return {
                "Authorization": auth_value,
                "Content-Type": "application/json",
            }

        return {
            "Authorization": api_key,
            "Content-Type": "application/json",
        }

    def _normalize_messages_for_volcengine(self, system_prompt, user_prompt):
        system_message = str(system_prompt or "").strip()
        normalized_messages = []
        for role, content in (
            ("user", user_prompt),
        ):
            text = str(content or "")
            normalized_messages.append(
                {
                    "role": role,
                    "content": [{"type": "text", "text": text}],
                }
            )
        return system_message, normalized_messages

    def _get_reasoning_effort(self, target):
        provider = str(target.get("provider", "") or "").strip().lower()
        if provider != "openai":
            return ""
        model_name = str(target.get("alias") or target.get("model") or "").strip()
        return LLMConfig.reasoning_effort_for_model(model_name)

    def _build_request_payload(
        self,
        *,
        target,
        system_prompt,
        user_prompt,
        temperature=None,
    ):
        if target["provider"] == "anthropic":
            system_message, normalized_messages = self._normalize_messages_for_volcengine(
                system_prompt,
                user_prompt,
            )
            data = {
                "model": target["model"],
                "messages": normalized_messages,
                "temperature": temperature or Config.TEMPERATURE,
                "max_tokens": 4096,
            }
            if system_message:
                data["system"] = system_message
            return data

        data = {
            "model": target["model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature or Config.TEMPERATURE,
        }
        reasoning_effort = self._get_reasoning_effort(target)
        if reasoning_effort:
            data["reasoning_effort"] = reasoning_effort
        return data

    def _extract_text_response(self, target, response_json):
        provider = str(target.get("provider", "zhipu") or "zhipu").strip().lower()
        if provider == "anthropic":
            for block in response_json.get("content", []):
                if block.get("type") == "text":
                    return block.get("text", "")
            raise KeyError("Anthropic-compatible response does not contain a text block")
        return response_json["choices"][0]["message"]["content"]

    def _start_batch_processor(self):
        def batch_processor():
            last_request_time = {}

            while self.running:
                batch = []
                collected = 0

                while collected < LLMConfig.BATCH_SIZE:
                    try:
                        item = self.batch_queue.get(timeout=LLMConfig.BATCH_TIMEOUT)

                        source = item.get("source", "default")
                        current_time = time.time()
                        last_time = last_request_time.get(source, 0)

                        if LLMConfig.REQUEST_DELAY > 0 and current_time - last_time < LLMConfig.REQUEST_DELAY:
                            time.sleep(LLMConfig.REQUEST_DELAY - (current_time - last_time))

                        last_request_time[source] = time.time()
                        batch.append(item)
                        collected += 1
                    except Empty:
                        break

                if batch:
                    self._process_batch(batch)

        self.batch_thread = threading.Thread(target=batch_processor, daemon=True)
        self.batch_thread.start()

    def _resolve_batch_timeout(self, timeout=None):
        if timeout is None:
            return LLMConfig.REQUEST_TIMEOUT
        try:
            resolved = int(timeout)
        except (TypeError, ValueError):
            return LLMConfig.REQUEST_TIMEOUT
        return max(resolved, LLMConfig.BATCH_REQUEST_TIMEOUT_FLOOR)

    def _resolve_batch_wait_timeout(self, timeout=None):
        return max(
            self._resolve_batch_timeout(timeout),
            LLMConfig.BATCH_RESULT_WAIT_TIMEOUT_FLOOR,
        )

    def _compute_retry_wait_time(self, attempt_idx: int) -> float:
        safe_attempt = max(0, int(attempt_idx or 0))
        base_delay = max(0.0, float(LLMConfig.RETRY_BASE_DELAY))
        backoff = max(1.0, float(LLMConfig.RETRY_BACKOFF_MULTIPLIER))
        jitter_max = max(0.0, float(LLMConfig.RETRY_JITTER_MAX))
        wait_time = base_delay * (backoff ** safe_attempt)
        if jitter_max > 0:
            wait_time += random.uniform(0.0, jitter_max)
        return wait_time

    def _is_brief_error_mode(self, error_mode=None) -> bool:
        return str(error_mode or "").strip().lower() == "brief"

    def _print_retry_message(
        self,
        *,
        error_mode="verbose",
        retry_notice=None,
        status_code=None,
        wait_time=0.0,
        attempt_number=1,
    ):
        if self._is_brief_error_mode(error_mode):
            print(str(retry_notice or "发生错误，正在重试"))
            return
        print(
            f"\n[LLM Warning] Encountered error {status_code}, sleeping for {wait_time:.2f} seconds "
            f"before retrying (attempt {attempt_number})..."
        )

    def _print_failure_message(
        self,
        *,
        error_mode="verbose",
        failure_notice=None,
        fallback_message="LLM call failed: maximum retry count reached",
    ):
        if self._is_brief_error_mode(error_mode):
            if failure_notice:
                print(str(failure_notice))
            return
        print(fallback_message)

    def _process_batch(self, batch):
        if not batch:
            return

        grouped_batches = {}
        for item in batch:
            target = item.get("target") or self._resolve_target(item.get("model"))
            item["target"] = target
            group_key = (target["provider"], target["url"], target["api_key"], target["model"])
            grouped_batches.setdefault(group_key, []).append(item)

        for _, items in grouped_batches.items():
            target = items[0]["target"]
            if target["provider"] != "zhipu":
                for item in items:
                    try:
                        system_prompt = item["messages"][0]["content"] if item["messages"] else ""
                        user_prompt = item["messages"][1]["content"] if len(item["messages"]) > 1 else ""
                        result = self._chat_direct_with_scheduler(
                            system_prompt,
                            user_prompt,
                            temperature=item.get("temperature"),
                            max_retries=5,
                            model=target["model"],
                            timeout=self._resolve_batch_timeout(item.get("timeout")),
                            request_source=self._build_rate_limit_source(target["model"]),
                        )
                    except Exception:
                        result = None
                    item["future"].set_result(result)
                continue

            headers = self._build_headers(target)
            requests_data = []
            for item in items:
                body = self._build_request_payload(
                    target=target,
                    system_prompt=item["messages"][0]["content"] if item["messages"] else "",
                    user_prompt=item["messages"][1]["content"] if len(item["messages"]) > 1 else "",
                    temperature=item.get("temperature"),
                )
                requests_data.append(
                    {
                        "custom_id": item["id"],
                        "method": "POST",
                        "url": "/chat/completions",
                        "body": body,
                    }
                )

            batch_url = target.get("batch_url") or f"{target['base_url']}/batch"
            try:
                request_timeout = max(
                    [self._resolve_batch_timeout(item.get("timeout")) for item in items]
                    + [LLMConfig.BATCH_REQUEST_TIMEOUT_FLOOR]
                )
                response = requests.post(
                    batch_url,
                    headers=headers,
                    json={"batch_requests": requests_data},
                    timeout=request_timeout,
                )

                if response.status_code == 200:
                    results = response.json()
                    task_results = {
                        r["custom_id"]: r["response"]["body"]["choices"][0]["message"]["content"]
                        for r in results.get("results", [])
                    }

                    with self.batch_lock:
                        for item in items:
                            item_id = item["id"]
                            item["future"].set_result(task_results.get(item_id))
                else:
                    for item in items:
                        item["future"].set_result(None)
            except Exception:
                for item in items:
                    item["future"].set_result(None)

    def chat(
        self,
        system_prompt,
        user_prompt,
        temperature=None,
        max_retries=5,
        model=None,
        timeout=None,
        error_mode="verbose",
        retry_notice=None,
        failure_notice=None,
    ):
        request_source = self._build_rate_limit_source(model)
        self._get_delay(request_source)
        return self._chat_direct_with_scheduler(
            system_prompt,
            user_prompt,
            temperature,
            max_retries,
            model,
            timeout,
            request_source=request_source,
            error_mode=error_mode,
            retry_notice=retry_notice,
            failure_notice=failure_notice,
        )

    def _chat_direct_with_scheduler(
        self,
        system_prompt,
        user_prompt,
        temperature=None,
        max_retries=5,
        model=None,
        timeout=None,
        request_source="default",
        error_mode="verbose",
        retry_notice=None,
        failure_notice=None,
    ):
        retries = 0
        target = self._resolve_target(model)
        headers = self._build_headers(target)
        default_timeout = timeout if timeout else LLMConfig.REQUEST_TIMEOUT

        while retries < max_retries:
            try:
                data = self._build_request_payload(
                    target=target,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                )

                response = requests.post(target["url"], headers=headers, json=data, timeout=default_timeout)

                if response.status_code == 200:
                    result = response.json()
                    return self._extract_text_response(target, result)

                response_text = str(response.text or "")
                lower_error_text = response_text.lower()
                if not self._is_brief_error_mode(error_mode):
                    print(f"API call failed: {response.status_code}, {response_text}")

                is_retryable = response.status_code in [429, 500, 502, 503, 504, 524] or any(
                    token in lower_error_text
                    for token in [
                        "rate limit",
                        "1302",
                        "500",
                        "server error",
                        "temporarily unavailable",
                        "timeout occurred",
                        "error code 524",
                    ]
                )
                if not is_retryable:
                    self._print_failure_message(
                        error_mode=error_mode,
                        failure_notice=failure_notice,
                        fallback_message=f"LLM call failed with non-retryable status {response.status_code}",
                    )
                    return None

                wait_time = self._compute_retry_wait_time(retries)
                if response.status_code == 429 or "1302" in lower_error_text:
                    wait_time = max(wait_time, float(LLMConfig.RATE_LIMIT_COOLDOWN))
                    self._impose_cooldown(request_source, wait_time)

                if retries + 1 < max_retries:
                    self._print_retry_message(
                        error_mode=error_mode,
                        retry_notice=retry_notice,
                        status_code=response.status_code,
                        wait_time=wait_time,
                        attempt_number=retries + 1,
                    )
                    time.sleep(wait_time)
                retries += 1

            except Exception as e:
                wait_time = self._compute_retry_wait_time(retries)
                if retries + 1 < max_retries:
                    if not self._is_brief_error_mode(error_mode):
                        print(f"LLM call raised an exception: {e}")
                    self._print_retry_message(
                        error_mode=error_mode,
                        retry_notice=retry_notice,
                        status_code="exception",
                        wait_time=wait_time,
                        attempt_number=retries + 1,
                    )
                    time.sleep(wait_time)
                elif not self._is_brief_error_mode(error_mode):
                    print(f"LLM call raised an exception: {e}")
                retries += 1

        self._print_failure_message(
            error_mode=error_mode,
            failure_notice=failure_notice,
        )
        return None

    def _chat_batch(self, system_prompt, user_prompt, temperature=None, model=None, timeout=None):
        from concurrent.futures import Future

        target = self._resolve_target(model)
        future = Future()
        item = {
            "id": f"{time.time()}_{random.randint(1000, 9999)}",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature or Config.TEMPERATURE,
            "model": target["model"],
            "target": target,
            "timeout": timeout,
            "future": future,
        }

        self.batch_queue.put(item)

        try:
            wait_timeout = self._resolve_batch_wait_timeout(timeout)
            return future.result(timeout=wait_timeout)
        except Exception:
            return None

    def _chat_direct(
        self,
        system_prompt,
        user_prompt,
        temperature=None,
        max_retries=5,
        model=None,
        timeout=None,
        request_source="default",
        error_mode="verbose",
        retry_notice=None,
        failure_notice=None,
    ):
        retries = 0
        target = self._resolve_target(model)
        headers = self._build_headers(target)
        default_timeout = timeout if timeout else LLMConfig.REQUEST_TIMEOUT

        while retries < max_retries:
            try:
                data = self._build_request_payload(
                    target=target,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                )

                response = requests.post(target["url"], headers=headers, json=data, timeout=default_timeout)

                if response.status_code == 200:
                    result = response.json()
                    return self._extract_text_response(target, result)

                response_text = str(response.text or "")
                lower_error_text = response_text.lower()
                if not self._is_brief_error_mode(error_mode):
                    print(f"API call failed: {response.status_code}, {response_text}")

                if response.status_code in [429, 500, 502, 503, 504, 524] or any(
                    token in lower_error_text
                    for token in [
                        "rate limit",
                        "1302",
                        "500",
                        "server error",
                        "temporarily unavailable",
                        "timeout occurred",
                        "error code 524",
                    ]
                ):
                    wait_time = self._compute_retry_wait_time(retries)
                    self._print_retry_message(
                        error_mode=error_mode,
                        retry_notice=retry_notice,
                        status_code=response.status_code,
                        wait_time=wait_time,
                        attempt_number=retries + 1,
                    )
                    time.sleep(wait_time)
                    retries += 1
                else:
                    self._print_failure_message(
                        error_mode=error_mode,
                        failure_notice=failure_notice,
                        fallback_message=f"LLM call failed with non-retryable status {response.status_code}",
                    )
                    return None

            except Exception as e:
                wait_time = self._compute_retry_wait_time(retries)
                if not self._is_brief_error_mode(error_mode):
                    print(f"LLM call raised an exception: {e}")
                elif retries + 1 < max_retries:
                    self._print_retry_message(
                        error_mode=error_mode,
                        retry_notice=retry_notice,
                        status_code="exception",
                        wait_time=wait_time,
                        attempt_number=retries + 1,
                    )
                time.sleep(wait_time)
                retries += 1

        self._print_failure_message(
            error_mode=error_mode,
            failure_notice=failure_notice,
        )
        return None

    def chat_batch(self, requests_list):
        """
        Batch-process multiple chat requests.
        requests_list: [{"system": ..., "user": ..., "temperature": ...}, ...]
        """
        if not LLMConfig.USE_BATCH_MODE:
            return [
                self._chat_direct_with_scheduler(
                    req.get("system", ""),
                    req.get("user", ""),
                    req.get("temperature"),
                    req.get("max_retries", 5),
                    req.get("model"),
                    req.get("timeout"),
                    request_source=self._build_rate_limit_source(req.get("model")),
                )
                for req in requests_list
            ]

        results = [None] * len(requests_list)

        def fetch_result(req_id, system, user, temperature, model, timeout):
            return self._chat_batch(system, user, temperature, model, timeout)

        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=min(len(requests_list), 10)) as executor:
            futures = {
                executor.submit(
                    fetch_result,
                    i,
                    req.get("system", ""),
                    req.get("user", ""),
                    req.get("temperature"),
                    req.get("model"),
                    req.get("timeout"),
                ): i
                for i, req in enumerate(requests_list)
            }

            for future in as_completed(futures):
                idx = futures[future]
                try:
                    request_timeout = self._resolve_batch_wait_timeout(
                        requests_list[idx].get("timeout")
                    )
                    results[idx] = future.result(timeout=request_timeout)
                except Exception:
                    results[idx] = None

        return results

    def shutdown(self):
        self.running = False
        if self.batch_thread:
            self.batch_thread.join(timeout=5)
