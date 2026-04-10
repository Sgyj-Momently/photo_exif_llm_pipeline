from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any


def _convert_gps_coordinate(value: Any, ref: str) -> float | None:
    """EXIF의 GPS 분수 좌표를 부호 있는 십진수 좌표로 변환한다."""

    try:
        degrees = float(value[0][0]) / float(value[0][1])
        minutes = float(value[1][0]) / float(value[1][1])
        seconds = float(value[2][0]) / float(value[2][1])
    except (IndexError, TypeError, ZeroDivisionError):
        return None

    coordinate = degrees + (minutes / 60.0) + (seconds / 3600.0)
    if ref in {"S", "W"}:
        coordinate *= -1
    return coordinate


def _normalize_datetime(raw_value: str | None) -> str | None:
    """자주 쓰이는 EXIF 날짜 형식을 ISO 8601 문자열로 정규화한다."""

    if not raw_value:
        return None

    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw_value, fmt).isoformat()
        except ValueError:
            continue
    return raw_value


def extract_exif(image_path: str | Path) -> dict[str, Any]:
    """이미지 분석 전에 필요한 최소 EXIF 메타데이터를 추출한다."""

    try:
        from PIL import Image
        from PIL.ExifTags import GPSTAGS, TAGS
    except ModuleNotFoundError as exc:
        path = Path(image_path)
        return {
            "file_name": path.name,
            "file_path": str(path),
            "captured_at": None,
            "has_gps": False,
            "gps": None,
            "camera_make": None,
            "camera_model": None,
            "exif_status": f"error: missing dependency ({exc})",
        }

    path = Path(image_path)
    result: dict[str, Any] = {
        "file_name": path.name,
        "file_path": str(path),
        "captured_at": None,
        "has_gps": False,
        "gps": None,
        "camera_make": None,
        "camera_model": None,
        "exif_status": "missing",
    }

    try:
        with Image.open(path) as image:
            raw_exif = image.getexif()
    except Exception as exc:
        result["exif_status"] = f"error: {exc}"
        return result

    if not raw_exif:
        # 스크린샷, 편집본, 메신저 저장본은 EXIF가 없는 경우가 많다.
        return result

    exif_data: dict[str, Any] = {}
    gps_data: dict[str, Any] = {}

    for tag_id, value in raw_exif.items():
        tag_name = TAGS.get(tag_id, tag_id)
        if tag_name == "GPSInfo":
            for gps_tag_id, gps_value in value.items():
                gps_name = GPSTAGS.get(gps_tag_id, gps_tag_id)
                gps_data[gps_name] = gps_value
        else:
            exif_data[tag_name] = value

    captured_at = _normalize_datetime(
        exif_data.get("DateTimeOriginal")
        or exif_data.get("DateTimeDigitized")
        or exif_data.get("DateTime")
    )

    gps_latitude = None
    gps_longitude = None
    if gps_data:
        # EXIF의 위도/경도는 도-분-초 형태의 분수값으로 들어오는 경우가 많다.
        gps_latitude = _convert_gps_coordinate(
            gps_data.get("GPSLatitude"), gps_data.get("GPSLatitudeRef", "N")
        )
        gps_longitude = _convert_gps_coordinate(
            gps_data.get("GPSLongitude"), gps_data.get("GPSLongitudeRef", "E")
        )

    has_gps = gps_latitude is not None and gps_longitude is not None

    result.update(
        {
            "captured_at": captured_at,
            "has_gps": has_gps,
            "gps": {"lat": gps_latitude, "lon": gps_longitude} if has_gps else None,
            "camera_make": exif_data.get("Make"),
            "camera_model": exif_data.get("Model"),
            "exif_status": "ok",
        }
    )
    return result
