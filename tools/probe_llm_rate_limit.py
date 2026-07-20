# python tools/probe_llm_rate_limit.py ^
#   --base-url "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions" ^
#   --api-key "7834ed23b037409b84057fac257ae7ef.FcQmAHpnON16mEKv" ^
#   --model "glm-5.1" ^
#   --provider zhipu ^
#   --intervals "0.5,0.5,0.5,0.5" ^
#   --concurrencies "1,2,4,8"

import argparse
import concurrent.futures
import json
import statistics
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.test_llm_api import (
    DEFAULT_ANTHROPIC_VERSION,
    build_headers,
    build_payload,
    resolve_target,
)


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _build_prompt(target_chars: int) -> str:
    base = "Rate limit probe. Reply with exactly OK."
    if target_chars <= len(base):
        return base[:target_chars]
    filler = " token_probe"
    needed = target_chars - len(base)
    return base + filler * max(1, needed // len(filler) + 1)


@dataclass
class RequestResult:
    request_id: int
    status_code: int
    elapsed: float
    response_text: str
    error: str = ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe practical LLM API rate limits by ramping request load.")
    parser.add_argument("--base-url", required=True, help="Provider base URL or full endpoint URL")
    parser.add_argument("--api-key", required=True, help="API key")
    parser.add_argument("--model", required=True, help="Model name sent to the API")
    parser.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "openai", "anthropic", "zhipu"],
        help="Request format to use",
    )
    parser.add_argument("--system-prompt", default="You are a concise assistant.", help="System prompt")
    parser.add_argument("--prompt-chars", type=int, default=64, help="Approximate user prompt size")
    parser.add_argument("--max-tokens", type=int, default=64, help="Requested max_tokens")
    parser.add_argument("--temperature", type=float, default=0.0, help="Sampling temperature")
    parser.add_argument("--timeout", type=int, default=60, help="Per-request timeout in seconds")
    parser.add_argument(
        "--anthropic-version",
        default=DEFAULT_ANTHROPIC_VERSION,
        help="anthropic-version header for anthropic-compatible APIs",
    )
    parser.add_argument(
        "--intervals",
        default="2.0,1.0,0.5,0.25,0.1",
        help="Comma-separated launch intervals in seconds for each stage",
    )
    parser.add_argument(
        "--concurrencies",
        default="1,2,4,8",
        help="Comma-separated worker counts for each stage",
    )
    parser.add_argument(
        "--requests-per-stage",
        type=int,
        default=12,
        help="How many total requests to send in each stage",
    )
    parser.add_argument(
        "--stop-on-429",
        action="store_true",
        help="Stop immediately when a stage observes the first 429",
    )
    parser.add_argument(
        "--show-errors",
        action="store_true",
        help="Print truncated non-200 response bodies",
    )
    return parser.parse_args()


def _parse_float_list(value: str) -> list[float]:
    return [float(item.strip()) for item in str(value).split(",") if item.strip()]


def _parse_int_list(value: str) -> list[int]:
    return [int(item.strip()) for item in str(value).split(",") if item.strip()]


def _send_one(
    request_id: int,
    request_url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int,
) -> RequestResult:
    started = time.perf_counter()
    try:
        response = requests.post(request_url, headers=headers, json=payload, timeout=timeout)
        elapsed = time.perf_counter() - started
        return RequestResult(
            request_id=request_id,
            status_code=response.status_code,
            elapsed=elapsed,
            response_text=response.text[:800],
        )
    except Exception as exc:
        elapsed = time.perf_counter() - started
        return RequestResult(
            request_id=request_id,
            status_code=-1,
            elapsed=elapsed,
            response_text="",
            error=f"{type(exc).__name__}: {exc}",
        )


def run_stage(
    stage_id: int,
    *,
    request_url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int,
    concurrency: int,
    launch_interval: float,
    requests_per_stage: int,
) -> list[RequestResult]:
    print(f"\n=== Stage {stage_id} ===")
    print(f"concurrency={concurrency}, launch_interval={launch_interval}s, requests={requests_per_stage}")

    semaphore = threading.Semaphore(max(1, concurrency))
    futures: list[concurrent.futures.Future] = []
    results: list[RequestResult] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as executor:
        for request_id in range(requests_per_stage):
            semaphore.acquire()

            def _wrapped_send(req_id: int):
                try:
                    return _send_one(req_id, request_url, headers, payload, timeout)
                finally:
                    semaphore.release()

            futures.append(executor.submit(_wrapped_send, request_id))
            if request_id + 1 < requests_per_stage and launch_interval > 0:
                time.sleep(launch_interval)

        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())

    results.sort(key=lambda item: item.request_id)
    return results


def summarize_stage(
    results: list[RequestResult],
    *,
    prompt_chars: int,
    max_tokens: int,
    show_errors: bool,
) -> dict[str, Any]:
    total = len(results)
    success = sum(1 for item in results if item.status_code == 200)
    rate_limited = sum(1 for item in results if item.status_code == 429)
    network_errors = sum(1 for item in results if item.status_code == -1)
    other_errors = total - success - rate_limited - network_errors
    elapsed_values = [item.elapsed for item in results]
    avg_elapsed = statistics.mean(elapsed_values) if elapsed_values else 0.0
    p95_elapsed = sorted(elapsed_values)[max(0, int(len(elapsed_values) * 0.95) - 1)] if elapsed_values else 0.0

    approx_tokens_per_request = max(1, int(prompt_chars / 4) + max_tokens)
    rpm = total * 60.0 / max(sum(elapsed_values), 1e-6)
    tpm = rpm * approx_tokens_per_request

    first_429 = next((item for item in results if item.status_code == 429), None)
    if first_429:
        print(f"first_429_request={first_429.request_id}, first_429_elapsed={first_429.elapsed:.2f}s")

    print(
        f"success={success}/{total}, rate_limited={rate_limited}, network_errors={network_errors}, "
        f"other_errors={other_errors}"
    )
    print(f"avg_elapsed={avg_elapsed:.2f}s, p95_elapsed={p95_elapsed:.2f}s")
    print(f"approx_safe_rpm_sample={rpm:.1f}, approx_sample_tpm={tpm:.0f}")

    if show_errors:
        for item in results:
            if item.status_code not in (200,) and (item.error or item.response_text):
                detail = item.error or item.response_text
                print(f"  request#{item.request_id} status={item.status_code}: {detail[:300]}")

    return {
        "total": total,
        "success": success,
        "rate_limited": rate_limited,
        "network_errors": network_errors,
        "other_errors": other_errors,
        "avg_elapsed": avg_elapsed,
        "p95_elapsed": p95_elapsed,
        "approx_sample_rpm": rpm,
        "approx_sample_tpm": tpm,
        "saw_429": rate_limited > 0,
    }


def main() -> int:
    args = parse_args()

    try:
        target = resolve_target(args.provider, args.base_url, args.api_key, args.model)
    except Exception as exc:
        print(f"[Config Error] {exc}")
        return 2

    prompt = _build_prompt(args.prompt_chars)
    headers = build_headers(target, args.anthropic_version)
    payload = build_payload(
        target=target,
        system_prompt=args.system_prompt,
        user_prompt=prompt,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
    )

    intervals = _parse_float_list(args.intervals)
    concurrencies = _parse_int_list(args.concurrencies)
    total_stages = max(len(intervals), len(concurrencies))

    if len(intervals) == 1:
        intervals = intervals * total_stages
    if len(concurrencies) == 1:
        concurrencies = concurrencies * total_stages
    if len(intervals) != len(concurrencies):
        print("[Config Error] intervals and concurrencies must have the same length, or one of them must have length 1.")
        return 2

    print("=== Probe Target ===")
    print(f"provider: {target.provider}")
    print(f"url: {target.request_url}")
    print(f"model: {target.model}")
    print(f"prompt_chars: {args.prompt_chars}")
    print(f"max_tokens: {args.max_tokens}")

    stage_reports = []
    for idx, (interval, concurrency) in enumerate(zip(intervals, concurrencies), start=1):
        results = run_stage(
            idx,
            request_url=target.request_url,
            headers=headers,
            payload=payload,
            timeout=args.timeout,
            concurrency=concurrency,
            launch_interval=interval,
            requests_per_stage=args.requests_per_stage,
        )
        report = summarize_stage(
            results,
            prompt_chars=args.prompt_chars,
            max_tokens=args.max_tokens,
            show_errors=args.show_errors,
        )
        report["stage"] = idx
        report["interval"] = interval
        report["concurrency"] = concurrency
        stage_reports.append(report)

        if args.stop_on_429 and report["saw_429"]:
            print("Stopping early because this stage already observed 429.")
            break

    print("\n=== Summary ===")
    print(json.dumps(stage_reports, ensure_ascii=False, indent=2))
    print(
        "\nInterpretation: the first stage that starts showing 429 is near or above your current practical limit. "
        "Use the previous clean stage as your safer operating point."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
