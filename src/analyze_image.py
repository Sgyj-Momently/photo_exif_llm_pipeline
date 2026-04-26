from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Callable
from urllib import request

from sensitive_photo_policy import apply_sensitive_photo_policy


DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5vl:7b"
DEFAULT_OLLAMA_TIMEOUT_SECONDS = 60


def analyze_image(
    image_path: str | Path,
    exif_data: dict[str, Any],
    analyzer: Callable[..., str] | None = None,
    model_name: str = DEFAULT_OLLAMA_MODEL,
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    timeout_seconds: int = DEFAULT_OLLAMA_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Ollama 분석 결과를 표준화된 사진 요약 JSON으로 변환한다."""

    path = Path(image_path)
    payload = _build_default_payload(path, exif_data)

    analyzer_fn = analyzer or _call_ollama_vision_model

    try:
        raw_response = analyzer_fn(
            image_path=path,
            exif_data=exif_data,
            model_name=model_name,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        payload["analysis_status"] = f"error: ollama_request_failed ({exc})"
        return payload

    try:
        parsed = json.loads(raw_response)
    except json.JSONDecodeError:
        payload["analysis_status"] = "error: invalid_model_json"
        payload["raw_response"] = raw_response
        return payload

    # 모델 출력이 일부 필드만 채워도 결과 형식을 안정적으로 유지한다.
    payload.update(
        {
            "summary": parsed.get("summary"),
            "subjects": parsed.get("subjects", []),
            "scene_type": parsed.get("scene_type"),
            "activity": parsed.get("activity"),
            "time_of_day_estimate": parsed.get("time_of_day_estimate"),
            "location_hint": parsed.get("location_hint"),
            "ocr_text": parsed.get("ocr_text", []),
            "confidence": parsed.get("confidence"),
            "analysis_status": "ok",
        }
    )
    return apply_sensitive_photo_policy(payload)


def _build_default_payload(path: Path, exif_data: dict[str, Any]) -> dict[str, Any]:
    """분석 성공 여부와 무관하게 유지할 기본 출력 형식을 만든다."""

    return {
        "file_name": path.name,
        "file_path": str(path),
        "summary": None,
        "subjects": [],
        "scene_type": None,
        "activity": None,
        "time_of_day_estimate": None,
        "location_hint": None,
        "ocr_text": [],
        "confidence": None,
        "analysis_status": "pending",
        "exclude_from_public_outputs": False,
        "privacy": {
            "sensitive": False,
            "reasons": [],
            "action": "allow",
        },
        # 후속 프롬프트 단계에서 카메라 메타데이터와 이미지 분석 결과를 함께 쓰기 쉽도록
        # 최소한의 EXIF 정보를 분석 결과 옆에 붙여둔다.
        "meta": {
            "captured_at": exif_data.get("captured_at"),
            "has_gps": exif_data.get("has_gps"),
        },
    }


def _call_ollama_vision_model(
    image_path: str | Path,
    exif_data: dict[str, Any],
    model_name: str,
    base_url: str,
    timeout_seconds: int,
) -> str:
    """Ollama 로컬 서버에 이미지를 보내고 모델의 원문 응답을 가져온다."""

    path = Path(image_path)
    encoded_image = base64.b64encode(path.read_bytes()).decode("ascii")
    prompt = _build_ollama_prompt(path, exif_data)
    body = {
        "model": model_name,
        "prompt": prompt,
        "images": [encoded_image],
        "stream": False,
        "format": "json",
    }

    http_request = request.Request(
        url=f"{base_url.rstrip('/')}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with request.urlopen(http_request, timeout=timeout_seconds) as response:
        response_payload = json.loads(response.read().decode("utf-8"))
    return response_payload["response"]


def _build_ollama_prompt(image_path: Path, exif_data: dict[str, Any]) -> str:
    """모델이 항상 같은 JSON 스키마를 반환하도록 프롬프트를 고정한다."""

    return f"""
당신은 사진을 구조화된 JSON으로 요약하는 모델이다.
이미지 파일명은 {image_path.name} 이다.

메타데이터:
- captured_at: {exif_data.get("captured_at")}
- has_gps: {exif_data.get("has_gps")}

반드시 아래 JSON 객체만 반환하라. 마크다운, 설명, 코드블록 없이 JSON만 출력하라.
키는 정확히 다음만 사용하라.
- summary: string | null
- subjects: string[]
- scene_type: string | null
- activity: string | null
- time_of_day_estimate: string | null
- location_hint: string | null
- ocr_text: string[]
- confidence: number | null
""".strip()
