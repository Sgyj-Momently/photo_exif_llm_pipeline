from __future__ import annotations

from pathlib import Path


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v"}


def scan_images(input_dir: str) -> list[Path]:
    """입력 폴더에서 지원하는 이미지 파일 목록만 반환한다."""

    root = Path(input_dir)
    if not root.exists():
        raise FileNotFoundError(f"Input directory does not exist: {root}")

    # 1차 구현은 단순함과 예측 가능성을 우선해 한 단계만 스캔하고 결과를 정렬한다.
    return sorted(
        path for path in root.iterdir() if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def scan_videos(input_dir: str) -> list[Path]:
    """입력 폴더에서 지원하는 동영상 파일 목록만 반환한다."""

    root = Path(input_dir)
    if not root.exists():
        raise FileNotFoundError(f"Input directory does not exist: {root}")

    return sorted(
        path for path in root.iterdir() if path.is_file() and path.suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS
    )
