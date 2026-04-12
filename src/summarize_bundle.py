from __future__ import annotations

import json
from typing import Any, Callable
from urllib import request

from analyze_image import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_TIMEOUT_SECONDS


DEFAULT_TEXT_MODEL = "qwen2.5:14b"


def summarize_bundle(
    bundle: dict[str, Any],
    summarizer: Callable[..., str] | None = None,
    model_name: str = DEFAULT_TEXT_MODEL,
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    timeout_seconds: int = DEFAULT_OLLAMA_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """사진 묶음 정보를 바탕으로 여행 게시글 초안을 생성한다."""

    payload = {
        "title": None,
        "summary": None,
        "travel_post": None,
        "mood": None,
        "summary_status": "pending",
    }

    summarizer_fn = summarizer or _call_ollama_text_model

    try:
        raw_response = summarizer_fn(
            bundle=bundle,
            model_name=model_name,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        payload["summary_status"] = f"error: ollama_request_failed ({exc})"
        return payload

    try:
        parsed = json.loads(raw_response)
    except json.JSONDecodeError:
        payload["summary_status"] = "error: invalid_model_json"
        payload["raw_response"] = raw_response
        return payload

    payload.update(
        {
            "title": parsed.get("title"),
            "summary": parsed.get("summary"),
            "travel_post": parsed.get("travel_post"),
            "mood": parsed.get("mood"),
            "summary_status": "ok",
        }
    )
    return payload


def _call_ollama_text_model(
    bundle: dict[str, Any],
    model_name: str,
    base_url: str,
    timeout_seconds: int,
) -> str:
    """Ollama 텍스트 모델에 bundle JSON을 보내고 원문 응답을 받는다."""

    prompt = _build_bundle_prompt(bundle)
    body = {
        "model": model_name,
        "prompt": prompt,
        "stream": False,
        "format": "json",
    }

    http_request = request.Request(
        url=f"{base_url.rstrip('/')}/api/generate",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with request.urlopen(http_request, timeout=timeout_seconds) as response:
        response_payload = json.loads(response.read().decode("utf-8"))
    return response_payload["response"]


def _build_bundle_prompt(bundle: dict[str, Any]) -> str:
    """사진 묶음을 여행 게시글 초안으로 바꾸기 위한 텍스트 프롬프트를 만든다."""

    bundle_json = json.dumps(bundle, ensure_ascii=False, indent=2)
    return f"""
당신은 여행 사진 묶음을 바탕으로 게시글 초안을 쓰는 모델이다.
아래 bundle JSON을 읽고 여행 게시글을 작성하라.

bundle:
{bundle_json}

반드시 아래 JSON 객체만 반환하라. 마크다운, 설명, 코드블록 없이 JSON만 출력하라.
키는 정확히 다음만 사용하라.
- title: string | null
- summary: string | null
- travel_post: string | null
- mood: string | null
""".strip()
