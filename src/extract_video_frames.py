from __future__ import annotations

import subprocess
from pathlib import Path


DEFAULT_FFMPEG_COMMAND = "ffmpeg"
DEFAULT_VIDEO_FRAME_SECOND = 1.0
DEFAULT_VIDEO_FRAME_COUNT = 3
DEFAULT_VIDEO_FRAME_INTERVAL_SECONDS = 4.0


def extract_representative_frame(
    video_path: Path,
    output_dir: Path,
    *,
    ffmpeg_command: str = DEFAULT_FFMPEG_COMMAND,
    frame_second: float = DEFAULT_VIDEO_FRAME_SECOND,
    force: bool = False,
) -> Path:
    """동영상에서 대표 프레임 한 장을 JPEG로 추출한다.

    현재 파이프라인은 이미지 vision model을 중심으로 동작하므로, 동영상은 우선 대표 프레임을
    생성한 뒤 기존 이미지 분석 단계에 태운다. 나중에 장면 전환·오디오 분석이 필요해지면 이 경계를
    별도 video agent로 분리할 수 있다.
    """

    return extract_representative_frames(
        video_path,
        output_dir,
        ffmpeg_command=ffmpeg_command,
        first_frame_second=frame_second,
        frame_count=1,
        frame_interval_seconds=0.0,
        force=force,
    )[0]


def extract_representative_frames(
    video_path: Path,
    output_dir: Path,
    *,
    ffmpeg_command: str = DEFAULT_FFMPEG_COMMAND,
    first_frame_second: float = DEFAULT_VIDEO_FRAME_SECOND,
    frame_count: int = DEFAULT_VIDEO_FRAME_COUNT,
    frame_interval_seconds: float = DEFAULT_VIDEO_FRAME_INTERVAL_SECONDS,
    force: bool = False,
) -> list[Path]:
    """동영상에서 여러 대표 프레임을 JPEG로 추출한다.

    지정한 시작 초부터 일정 간격으로 프레임 추출을 시도한다. 짧은 영상에서 뒤쪽 오프셋이 비어도
    앞쪽 프레임이 하나 이상 생성되면 성공으로 본다.
    """

    output_dir.mkdir(parents=True, exist_ok=True)
    requested_count = max(1, frame_count)
    offsets = [
        max(0.0, first_frame_second + (index * max(0.0, frame_interval_seconds)))
        for index in range(requested_count)
    ]

    existing = [output_dir / f"frame-{index + 1:04d}.jpg" for index in range(requested_count)]
    if not force:
        cached = [path for path in existing if path.is_file()]
        if cached:
            return cached

    extracted: list[Path] = []
    errors: list[str] = []
    for index, offset in enumerate(offsets):
        frame_path = output_dir / f"frame-{index + 1:04d}.jpg"
        if frame_path.exists() and force:
            frame_path.unlink()
        command = [
            ffmpeg_command,
            "-y",
            "-ss",
            str(offset),
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(frame_path),
        ]

        try:
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"ffmpeg command was not found: {ffmpeg_command}. Install ffmpeg or set --ffmpeg-command."
            ) from exc

        if completed.returncode != 0:
            stderr = completed.stderr.strip() or completed.stdout.strip() or "no ffmpeg output"
            errors.append(f"{offset}s: {stderr}")
            continue

        if frame_path.is_file():
            extracted.append(frame_path)
        else:
            errors.append(f"{offset}s: ffmpeg completed but no frame was created")

    if not extracted:
        detail = "; ".join(errors) if errors else "no frame offsets were attempted"
        raise RuntimeError(f"ffmpeg failed to extract any representative video frame from {video_path}: {detail}")

    return extracted
