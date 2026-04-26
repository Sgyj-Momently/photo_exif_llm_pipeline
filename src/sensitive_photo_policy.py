from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


SENSITIVE_REPLACEMENT = "[REDACTED]"
PUBLIC_EXCLUSION_SUMMARY = "[민감정보 이미지 제외]"

_KEYWORD_PATTERNS = {
    "identity_document": re.compile(
        r"운전면허|면허증|주민등록|여권|passport|driver'?s?\s+license|id\s*card",
        re.IGNORECASE,
    ),
    "resident_registration_number": re.compile(r"\b\d{6}\s*-\s*[1-4]\d{6}\b"),
    "license_number": re.compile(r"\b\d{2}\s*-\s*\d{2}\s*-\s*\d{6}\s*-\s*\d{2}\b"),
    "korean_address": re.compile(r"(시|군|구).{0,12}(로|길)\s*\d"),
}


def apply_sensitive_photo_policy(summary: dict[str, Any]) -> dict[str, Any]:
    """사진 요약에서 민감정보를 감지하면 공개 산출물에서 제외되도록 마스킹한다."""

    protected = deepcopy(summary)
    reasons = detect_sensitive_reasons(protected)
    if not reasons:
        protected["privacy"] = {
            "sensitive": False,
            "reasons": [],
            "action": "allow",
        }
        protected["exclude_from_public_outputs"] = False
        return protected

    protected["summary"] = PUBLIC_EXCLUSION_SUMMARY
    protected["subjects"] = []
    protected["scene_type"] = "sensitive"
    protected["activity"] = None
    protected["time_of_day_estimate"] = None
    protected["location_hint"] = None
    protected["ocr_text"] = [SENSITIVE_REPLACEMENT]
    protected["privacy"] = {
        "sensitive": True,
        "reasons": reasons,
        "action": "exclude_from_public_outputs",
    }
    protected["exclude_from_public_outputs"] = True
    return protected


def detect_sensitive_reasons(payload: dict[str, Any]) -> list[str]:
    """요약 텍스트와 OCR 결과에서 공개 산출물 제외가 필요한 사유를 찾는다."""

    haystack = "\n".join(_iter_text(payload))
    return [reason for reason, pattern in _KEYWORD_PATTERNS.items() if pattern.search(haystack)]


def build_excluded_photo_record(photo: dict[str, Any]) -> dict[str, Any]:
    """bundle에 남길 최소한의 민감 이미지 제외 기록을 만든다."""

    summary = photo.get("photo_summary", {})
    privacy = summary.get("privacy", {})
    return {
        "file_name": photo.get("file_name"),
        "captured_at": photo.get("captured_at"),
        "exclude_from_public_outputs": True,
        "privacy": {
            "sensitive": True,
            "reasons": privacy.get("reasons", []),
            "action": "exclude_from_public_outputs",
        },
    }


def _iter_text(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _iter_text(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_text(child)
