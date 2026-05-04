from __future__ import annotations

from typing import Any

from sensitive_photo_policy import build_excluded_photo_record


def build_bundle(exif_items: list[dict[str, Any]], summary_items: list[dict[str, Any]]) -> dict[str, Any]:
    """사진별 메타데이터를 최종 LLM 입력용 bundle 하나로 합친다."""

    # 파일명을 기준으로 요약 결과를 매핑해두면 EXIF 결과와 빠르게 합칠 수 있다.
    summary_by_name = {item["file_name"]: item for item in summary_items}

    photos: list[dict[str, Any]] = []
    excluded_photos: list[dict[str, Any]] = []
    # 촬영 시각은 사진 묶음을 시간순으로 재구성할 때 가장 중요한 기준이다.
    for exif_item in sorted(exif_items, key=lambda item: item.get("captured_at") or ""):
        merged = {
            "file_name": exif_item["file_name"],
            "source_type": exif_item.get("source_type", "image"),
            "captured_at": exif_item.get("captured_at"),
            "has_gps": exif_item.get("has_gps"),
            "gps": exif_item.get("gps"),
            "camera_make": exif_item.get("camera_make"),
            "camera_model": exif_item.get("camera_model"),
            "representative_frame_path": exif_item.get("representative_frame_path"),
            "representative_frame_paths": exif_item.get("representative_frame_paths"),
            "photo_summary": summary_by_name.get(exif_item["file_name"], {}),
        }
        if merged["photo_summary"].get("exclude_from_public_outputs"):
            excluded_photos.append(build_excluded_photo_record(merged))
        else:
            photos.append(merged)

    return {
        "photo_count": len(photos),
        "source_photo_count": len(exif_items),
        "source_media_count": len(exif_items),
        "source_video_count": sum(1 for item in exif_items if item.get("source_type") == "video"),
        "excluded_photo_count": len(excluded_photos),
        "photos": photos,
        "excluded_photos": excluded_photos,
        "bundle_status": "ready_for_final_llm_summary",
    }
