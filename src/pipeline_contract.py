from __future__ import annotations

from typing import Any


PHOTO_SUMMARY_REQUIRED_KEYS = {
    "file_name",
    "file_path",
    "summary",
    "subjects",
    "scene_type",
    "activity",
    "time_of_day_estimate",
    "location_hint",
    "ocr_text",
    "confidence",
    "analysis_status",
    "exclude_from_public_outputs",
    "privacy",
    "meta",
}


def validate_exif_payload(payload: dict[str, Any]) -> list[str]:
    """EXIF 산출물이 후속 단계에서 기대하는 최소 계약을 만족하는지 검증한다."""

    errors: list[str] = []
    _require_string(payload, "file_name", errors)
    if "captured_at" not in payload:
        errors.append("captured_at is required")
    if not isinstance(payload.get("has_gps"), bool):
        errors.append("has_gps must be a boolean")
    if "gps" not in payload:
        errors.append("gps is required")
    return errors


def validate_photo_summary(payload: dict[str, Any]) -> list[str]:
    """사진별 요약 JSON의 구조가 bundle 생성에 안전한지 검증한다."""

    errors: list[str] = []
    missing = sorted(PHOTO_SUMMARY_REQUIRED_KEYS - set(payload))
    if missing:
        errors.append("missing required keys: " + ", ".join(missing))

    _require_string(payload, "file_name", errors)
    _require_string(payload, "file_path", errors)
    _require_string(payload, "analysis_status", errors)
    _require_list(payload, "subjects", errors)
    _require_list(payload, "ocr_text", errors)
    if not isinstance(payload.get("exclude_from_public_outputs"), bool):
        errors.append("exclude_from_public_outputs must be a boolean")
    if not isinstance(payload.get("privacy"), dict):
        errors.append("privacy must be an object")
    if not isinstance(payload.get("meta"), dict):
        errors.append("meta must be an object")
    return errors


def validate_bundle(bundle: dict[str, Any]) -> list[str]:
    """최종 bundle JSON이 공개 후속 단계에 넘겨도 되는 형태인지 검증한다."""

    errors: list[str] = []
    photos = bundle.get("photos")
    excluded_photos = bundle.get("excluded_photos")
    if not isinstance(photos, list):
        errors.append("photos must be a list")
        photos = []
    if not isinstance(excluded_photos, list):
        errors.append("excluded_photos must be a list")
        excluded_photos = []

    if bundle.get("photo_count") != len(photos):
        errors.append("photo_count must match len(photos)")
    if bundle.get("excluded_photo_count") != len(excluded_photos):
        errors.append("excluded_photo_count must match len(excluded_photos)")
    if bundle.get("source_photo_count") != len(photos) + len(excluded_photos):
        errors.append("source_photo_count must match photos + excluded_photos")

    for index, photo in enumerate(photos):
        if not isinstance(photo, dict):
            errors.append(f"photos[{index}] must be an object")
            continue
        _require_string(photo, "file_name", errors, prefix=f"photos[{index}].")
        summary = photo.get("photo_summary")
        if not isinstance(summary, dict):
            errors.append(f"photos[{index}].photo_summary must be an object")
        elif summary.get("exclude_from_public_outputs") is True:
            errors.append(f"photos[{index}] is marked excluded but appears in public photos")

    for index, photo in enumerate(excluded_photos):
        if not isinstance(photo, dict):
            errors.append(f"excluded_photos[{index}] must be an object")
            continue
        _require_string(photo, "file_name", errors, prefix=f"excluded_photos[{index}].")
        if photo.get("exclude_from_public_outputs") is not True:
            errors.append(f"excluded_photos[{index}].exclude_from_public_outputs must be true")
    return errors


def validate_blog_content(content: str, bundle: dict[str, Any]) -> list[str]:
    """블로그 Markdown이 공개 가능한 최소 조건을 만족하는지 검증한다."""

    errors: list[str] = []
    if not content.strip():
        errors.append("blog content must not be blank")
    for excluded in bundle.get("excluded_photos", []):
        file_name = excluded.get("file_name")
        if file_name and file_name in content:
            errors.append(f"blog content references excluded photo: {file_name}")
    return errors


def _require_string(payload: dict[str, Any], key: str, errors: list[str], prefix: str = "") -> None:
    if not isinstance(payload.get(key), str) or not payload.get(key):
        errors.append(f"{prefix}{key} must be a non-empty string")


def _require_list(payload: dict[str, Any], key: str, errors: list[str]) -> None:
    if not isinstance(payload.get(key), list):
        errors.append(f"{key} must be a list")
