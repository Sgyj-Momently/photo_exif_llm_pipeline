from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from time import monotonic
from typing import Any, Callable

from analyze_image import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_TIMEOUT_SECONDS,
    analyze_image,
)
from build_bundle import build_bundle
from extract_exif import extract_exif
from extract_video_frames import (
    DEFAULT_FFMPEG_COMMAND,
    DEFAULT_VIDEO_FRAME_COUNT,
    DEFAULT_VIDEO_FRAME_INTERVAL_SECONDS,
    DEFAULT_VIDEO_FRAME_SECOND,
    extract_representative_frames,
)
from generate_blog import (
    DEFAULT_CLAUDE_COMMAND,
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_CLAUDE_TIMEOUT_SECONDS,
    generate_blog,
)
from pipeline_contract import (
    validate_blog_content,
    validate_bundle,
    validate_exif_payload,
    validate_photo_summary,
)
from scan_folder import scan_images, scan_videos
from summarize_bundle import DEFAULT_TEXT_MODEL, summarize_bundle

_DEFAULT_ANALYSIS_CONCURRENCY = 4


def _write_json(path: Path, payload: dict) -> None:
    """중간 산출물을 atomic write로 남겨 깨진 부분 파일이 남지 않게 한다."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)


def _write_text(path: Path, content: str) -> None:
    """텍스트 산출물을 atomic write로 저장한다."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(content, encoding="utf-8")
    temp_path.replace(path)


def _read_valid_json(
    path: Path,
    validator: Callable[[dict[str, Any]], list[str]],
) -> tuple[dict[str, Any] | None, list[str]]:
    """캐시 JSON을 읽고 계약 검증까지 통과하면 반환한다."""

    if not path.is_file():
        return None, ["cache missing"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, [f"cache JSON is invalid: {exc}"]
    if not isinstance(payload, dict):
        return None, ["cache JSON root must be an object"]
    errors = validator(payload)
    if errors:
        return None, errors
    return payload, []


def _append_report_step(report: dict[str, Any], name: str, status: str, **details: Any) -> None:
    report["steps"].append({"name": name, "status": status, **details})


def _raise_contract_error(label: str, errors: list[str]) -> None:
    if errors:
        raise ValueError(f"{label} contract violation: " + "; ".join(errors))


def _process_single_image(
    image_path: Path,
    args: argparse.Namespace,
    exif_output_dir: Path,
    summary_output_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, int]]:
    """단일 이미지에 대해 EXIF 추출과 사진 요약을 수행하고 결과를 반환한다.

    스레드 간 공유 상태 없이 독립적으로 동작하며, 결과를 호출자가 수집해 병합한다.
    각 이미지는 고유한 출력 경로를 사용하므로 파일 I/O 경합이 발생하지 않는다.
    """

    report_steps: list[dict[str, Any]] = []
    cache_updates = {"exif_hits": 0, "exif_misses": 0, "summary_hits": 0, "summary_misses": 0}

    exif_path = exif_output_dir / f"{image_path.stem}.json"
    summary_path = summary_output_dir / f"{image_path.stem}.json"

    # 1단계: EXIF 추출 (캐시 우선)
    exif_data = None
    if not args.force:
        exif_data, cache_errors = _read_valid_json(exif_path, validate_exif_payload)
        if exif_data is not None:
            cache_updates["exif_hits"] += 1
            report_steps.append({"name": "exif", "status": "cache_hit", "image": str(image_path), "path": str(exif_path)})
        else:
            cache_updates["exif_misses"] += 1
            report_steps.append({"name": "exif", "status": "cache_miss", "image": str(image_path), "path": str(exif_path), "reasons": cache_errors})
    if exif_data is None:
        exif_data = extract_exif(image_path)
        _raise_contract_error("EXIF", validate_exif_payload(exif_data))
        _write_json(exif_path, exif_data)
        report_steps.append({"name": "exif", "status": "generated", "image": str(image_path), "path": str(exif_path)})

    # 2단계: 사진 요약 (캐시 우선, Ollama 호출)
    summary_data = None
    if not args.force:
        summary_data, cache_errors = _read_valid_json(summary_path, validate_photo_summary)
        if summary_data is not None:
            cache_updates["summary_hits"] += 1
            report_steps.append({"name": "photo_summary", "status": "cache_hit", "image": str(image_path), "path": str(summary_path)})
        else:
            cache_updates["summary_misses"] += 1
            report_steps.append({"name": "photo_summary", "status": "cache_miss", "image": str(image_path), "path": str(summary_path), "reasons": cache_errors})
    if summary_data is None:
        summary_data = analyze_image(
            image_path,
            exif_data,
            model_name=args.vision_model,
            base_url=args.ollama_base_url,
            timeout_seconds=args.ollama_timeout_seconds,
        )
        _raise_contract_error("photo summary", validate_photo_summary(summary_data))
        _write_json(summary_path, summary_data)
        report_steps.append({
            "name": "photo_summary",
            "status": "generated",
            "image": str(image_path),
            "path": str(summary_path),
            "analysis_status": summary_data["analysis_status"],
            "excluded": summary_data["exclude_from_public_outputs"],
        })

    return exif_data, summary_data, report_steps, cache_updates


def _video_cache_stem(video_path: Path) -> str:
    """동영상 캐시 파일명이 같은 stem의 이미지와 충돌하지 않게 만든다."""

    return f"{video_path.stem}__video"


def _video_exif_payload(video_path: Path, frame_paths: list[Path]) -> dict[str, Any]:
    """동영상 원본을 bundle에 넣기 위한 최소 메타데이터를 만든다."""

    representative_frame_path = str(frame_paths[0]) if frame_paths else None
    return {
        "file_name": video_path.name,
        "file_path": str(video_path),
        "captured_at": None,
        "has_gps": False,
        "gps": None,
        "camera_make": None,
        "camera_model": None,
        "exif_status": "video_frame_extracted",
        "source_type": "video",
        "representative_frame_path": representative_frame_path,
        "representative_frame_paths": [str(path) for path in frame_paths],
    }


def _merge_video_frame_summaries(
    frame_summaries: list[dict[str, Any]],
    video_path: Path,
    frame_paths: list[Path],
) -> dict[str, Any]:
    """여러 대표 프레임 분석 결과를 동영상 원본 기준의 요약 계약으로 병합한다."""

    first = frame_summaries[0]
    summaries = [
        str(item.get("summary")).strip()
        for item in frame_summaries
        if item.get("summary") is not None and str(item.get("summary")).strip()
    ]
    subjects: list[str] = []
    ocr_text: list[str] = []
    for item in frame_summaries:
        for subject in item.get("subjects") or []:
            if subject not in subjects:
                subjects.append(subject)
        for text in item.get("ocr_text") or []:
            if text not in ocr_text:
                ocr_text.append(text)

    error_statuses = [
        str(item.get("analysis_status"))
        for item in frame_summaries
        if str(item.get("analysis_status", "")).startswith("error:")
    ]
    analysis_status = "ok" if not error_statuses else "; ".join(error_statuses)
    confidence_values = [
        item.get("confidence")
        for item in frame_summaries
        if isinstance(item.get("confidence"), int | float)
    ]
    confidence = round(sum(confidence_values) / len(confidence_values), 3) if confidence_values else first.get("confidence")

    adapted = dict(first)
    adapted["file_name"] = video_path.name
    adapted["file_path"] = str(video_path)
    adapted["summary"] = " / ".join(summaries) if summaries else first.get("summary")
    adapted["subjects"] = subjects
    adapted["ocr_text"] = ocr_text
    adapted["confidence"] = confidence
    adapted["analysis_status"] = analysis_status
    adapted["exclude_from_public_outputs"] = any(
        bool(item.get("exclude_from_public_outputs")) for item in frame_summaries
    )
    adapted["privacy"] = _merge_video_privacy(frame_summaries)
    meta = dict(adapted.get("meta") or {})
    meta["source_type"] = "video"
    meta["representative_frame_path"] = str(frame_paths[0]) if frame_paths else None
    meta["representative_frame_paths"] = [str(path) for path in frame_paths]
    meta["representative_frame_file_names"] = [path.name for path in frame_paths]
    meta["frame_summary_count"] = len(frame_summaries)
    adapted["meta"] = meta
    return adapted


def _merge_video_privacy(frame_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """프레임별 민감정보 판단을 동영상 단위 민감정보 판단으로 합친다."""

    sensitive = any(bool((item.get("privacy") or {}).get("sensitive")) for item in frame_summaries)
    reasons: list[str] = []
    for item in frame_summaries:
        for reason in (item.get("privacy") or {}).get("reasons") or []:
            if reason not in reasons:
                reasons.append(reason)
    return {
        "sensitive": sensitive,
        "reasons": reasons,
        "action": "exclude_from_public_outputs" if sensitive else "allow",
    }


def _process_single_video(
    video_path: Path,
    args: argparse.Namespace,
    exif_output_dir: Path,
    summary_output_dir: Path,
    video_frame_output_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, int]]:
    """동영상 대표 프레임을 추출하고 기존 이미지 분석기를 이용해 요약한다."""

    report_steps: list[dict[str, Any]] = []
    cache_updates = {"exif_hits": 0, "exif_misses": 0, "summary_hits": 0, "summary_misses": 0}
    cache_stem = _video_cache_stem(video_path)
    frame_dir = video_frame_output_dir / cache_stem
    frame_paths = extract_representative_frames(
        video_path,
        frame_dir,
        ffmpeg_command=args.ffmpeg_command,
        first_frame_second=args.video_frame_second,
        frame_count=args.video_frame_count,
        frame_interval_seconds=args.video_frame_interval_seconds,
        force=args.force,
    )
    report_steps.append({
        "name": "video_frames",
        "status": "generated",
        "video": str(video_path),
        "paths": [str(path) for path in frame_paths],
    })

    exif_path = exif_output_dir / f"{cache_stem}.json"
    summary_path = summary_output_dir / f"{cache_stem}.json"

    exif_data = None
    if not args.force:
        exif_data, cache_errors = _read_valid_json(exif_path, validate_exif_payload)
        if exif_data is not None:
            cache_updates["exif_hits"] += 1
            report_steps.append({"name": "video_metadata", "status": "cache_hit", "video": str(video_path), "path": str(exif_path)})
        else:
            cache_updates["exif_misses"] += 1
            report_steps.append({"name": "video_metadata", "status": "cache_miss", "video": str(video_path), "path": str(exif_path), "reasons": cache_errors})
    if exif_data is None:
        exif_data = _video_exif_payload(video_path, frame_paths)
        _raise_contract_error("video metadata", validate_exif_payload(exif_data))
        _write_json(exif_path, exif_data)
        report_steps.append({"name": "video_metadata", "status": "generated", "video": str(video_path), "path": str(exif_path)})

    summary_data = None
    if not args.force:
        summary_data, cache_errors = _read_valid_json(summary_path, validate_photo_summary)
        if summary_data is not None:
            cache_updates["summary_hits"] += 1
            report_steps.append({"name": "video_summary", "status": "cache_hit", "video": str(video_path), "path": str(summary_path)})
        else:
            cache_updates["summary_misses"] += 1
            report_steps.append({"name": "video_summary", "status": "cache_miss", "video": str(video_path), "path": str(summary_path), "reasons": cache_errors})
    if summary_data is None:
        frame_summaries = _analyze_video_frames(frame_paths, exif_data, args)
        summary_data = _merge_video_frame_summaries(frame_summaries, video_path, frame_paths)
        _raise_contract_error("video summary", validate_photo_summary(summary_data))
        _write_json(summary_path, summary_data)
        report_steps.append({
            "name": "video_summary",
            "status": "generated",
            "video": str(video_path),
            "path": str(summary_path),
            "analysis_status": summary_data["analysis_status"],
            "excluded": summary_data["exclude_from_public_outputs"],
        })

    return exif_data, summary_data, report_steps, cache_updates


def _analysis_concurrency(args: argparse.Namespace) -> int:
    """이미지/프레임 분석 동시 실행 개수를 안전한 범위로 보정한다."""

    raw = getattr(args, "analysis_concurrency", _DEFAULT_ANALYSIS_CONCURRENCY)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = _DEFAULT_ANALYSIS_CONCURRENCY
    return max(1, min(value, 16))


def _bounded_worker_count(args: argparse.Namespace, item_count: int) -> int:
    """작업 수와 설정값을 함께 고려한 ThreadPool worker 수를 계산한다."""

    return max(1, min(_analysis_concurrency(args), item_count))


def _analyze_video_frames(
    frame_paths: list[Path],
    exif_data: dict[str, Any],
    args: argparse.Namespace,
) -> list[dict[str, Any]]:
    """동영상 대표 프레임을 제한된 worker pool로 분석하고 원래 순서로 반환한다."""

    if not frame_paths:
        return []

    results_by_index: dict[int, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=_bounded_worker_count(args, len(frame_paths))) as executor:
        future_to_index = {
            executor.submit(
                analyze_image,
                frame_path,
                exif_data,
                model_name=args.vision_model,
                base_url=args.ollama_base_url,
                timeout_seconds=args.ollama_timeout_seconds,
            ): i
            for i, frame_path in enumerate(frame_paths)
        }
        for future in as_completed(future_to_index):
            results_by_index[future_to_index[future]] = future.result()

    return [results_by_index[i] for i in range(len(frame_paths))]


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract photo EXIF data and build summary bundle.")
    parser.add_argument("--input", required=True, help="Directory containing images")
    parser.add_argument("--output", required=True, help="Directory where JSON outputs will be written")
    parser.add_argument(
        "--ollama-base-url",
        default=DEFAULT_OLLAMA_BASE_URL,
        help="Ollama server base URL",
    )
    parser.add_argument(
        "--vision-model",
        default=DEFAULT_OLLAMA_MODEL,
        help="Ollama vision model name",
    )
    parser.add_argument(
        "--writer-model",
        default=DEFAULT_TEXT_MODEL,
        help="Ollama text model name for final travel post writing",
    )
    parser.add_argument(
        "--ollama-timeout-seconds",
        type=int,
        default=DEFAULT_OLLAMA_TIMEOUT_SECONDS,
        help="Ollama request timeout in seconds",
    )
    parser.add_argument(
        "--claude-model",
        default=DEFAULT_CLAUDE_MODEL,
        help="Claude Code CLI model for blog generation",
    )
    parser.add_argument(
        "--claude-command",
        default=DEFAULT_CLAUDE_COMMAND,
        help="Claude Code CLI command or absolute path",
    )
    parser.add_argument(
        "--claude-timeout-seconds",
        type=int,
        default=DEFAULT_CLAUDE_TIMEOUT_SECONDS,
        help="Claude Code CLI timeout in seconds for blog generation",
    )
    parser.add_argument(
        "--ffmpeg-command",
        default=DEFAULT_FFMPEG_COMMAND,
        help="ffmpeg command or absolute path for extracting representative video frames",
    )
    parser.add_argument(
        "--video-frame-second",
        type=float,
        default=DEFAULT_VIDEO_FRAME_SECOND,
        help="First second offset used when extracting representative frames from each video",
    )
    parser.add_argument(
        "--video-frame-count",
        type=int,
        default=DEFAULT_VIDEO_FRAME_COUNT,
        help="Maximum representative frame count to extract from each video",
    )
    parser.add_argument(
        "--video-frame-interval-seconds",
        type=float,
        default=DEFAULT_VIDEO_FRAME_INTERVAL_SECONDS,
        help="Interval between representative video frame extraction offsets",
    )
    parser.add_argument(
        "--analysis-concurrency",
        type=int,
        default=_DEFAULT_ANALYSIS_CONCURRENCY,
        help="Maximum concurrent image/frame analysis requests",
    )
    parser.add_argument(
        "--skip-blog",
        action="store_true",
        help="Skip blog generation step",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore cached EXIF and photo summary JSON files and regenerate every step",
    )
    args = parser.parse_args()
    run_pipeline(args)


def run_pipeline(args: argparse.Namespace) -> None:
    """파싱된 실행 옵션으로 사진 정보 파이프라인을 끝까지 실행한다."""

    started_at = monotonic()

    output_dir = Path(args.output)
    exif_output_dir = output_dir / "exif"
    summary_output_dir = output_dir / "photo_summaries"
    bundle_output_dir = output_dir / "bundles"
    video_frame_output_dir = output_dir / "video_frames"
    report_path = output_dir / "run-report.json"

    images = scan_images(args.input)
    videos = scan_videos(args.input)
    report: dict[str, Any] = {
        "status": "running",
        "input": str(Path(args.input)),
        "output": str(output_dir),
        "force": args.force,
        "skip_blog": args.skip_blog,
        "analysis_concurrency": _analysis_concurrency(args),
        "source_photo_count": len(images),
        "source_video_count": len(videos),
        "source_media_count": len(images) + len(videos),
        "processed_photo_count": 0,
        "processed_video_count": 0,
        "processed_media_count": 0,
        "public_photo_count": 0,
        "excluded_photo_count": 0,
        "error_photo_count": 0,
        "cache": {
            "exif_hits": 0,
            "summary_hits": 0,
            "exif_misses": 0,
            "summary_misses": 0,
        },
        "artifacts": {
            "exif_dir": str(exif_output_dir),
            "summary_dir": str(summary_output_dir),
            "video_frame_dir": str(video_frame_output_dir),
            "bundle_path": str(bundle_output_dir / "bundle.json"),
            "blog_path": None,
            "report_path": str(report_path),
        },
        "steps": [],
    }

    try:
        _run_pipeline_steps(
            args=args,
            report=report,
            images=images,
            videos=videos,
            exif_output_dir=exif_output_dir,
            summary_output_dir=summary_output_dir,
            video_frame_output_dir=video_frame_output_dir,
            bundle_output_dir=bundle_output_dir,
            output_dir=output_dir,
        )
    except Exception as exc:
        report["status"] = "failed"
        report["duration_seconds"] = round(monotonic() - started_at, 3)
        report["error"] = {
            "type": exc.__class__.__name__,
            "message": str(exc),
        }
        _write_json(report_path, report)
        print(f"Run failed; report written to: {report_path}")
        raise

    report["status"] = "completed"
    report["duration_seconds"] = round(monotonic() - started_at, 3)
    _write_json(report_path, report)
    print(f"Run report written to: {report_path}")


def _run_pipeline_steps(
    args: argparse.Namespace,
    report: dict[str, Any],
    images: list[Path],
    videos: list[Path],
    exif_output_dir: Path,
    summary_output_dir: Path,
    video_frame_output_dir: Path,
    bundle_output_dir: Path,
    output_dir: Path,
) -> None:
    # 이미지별 EXIF 추출과 Ollama 분석을 병렬로 실행한다.
    # 각 이미지는 독립된 출력 경로를 사용하므로 파일 I/O 충돌 없이 병렬 처리가 안전하다.
    exif_items: list[dict[str, Any]] = []
    summary_items: list[dict[str, Any]] = []

    if images:
        max_workers = _bounded_worker_count(args, len(images))
        results_by_index: dict[int, tuple] = {}

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_index = {
                executor.submit(
                    _process_single_image, img, args, exif_output_dir, summary_output_dir
                ): i
                for i, img in enumerate(images)
            }
            for future in as_completed(future_to_index):
                idx = future_to_index[future]
                results_by_index[idx] = future.result()  # 실패 시 예외 재발생

        # 원본 이미지 순서를 유지해 bundle 결과가 결정적이 되게 한다.
        for i in range(len(images)):
            exif_data, summary_data, steps, cache_updates = results_by_index[i]
            exif_items.append(exif_data)
            summary_items.append(summary_data)
            report["steps"].extend(steps)
            for key, val in cache_updates.items():
                report["cache"][key] += val

    for video in videos:
        exif_data, summary_data, steps, cache_updates = _process_single_video(
            video,
            args,
            exif_output_dir,
            summary_output_dir,
            video_frame_output_dir,
        )
        exif_items.append(exif_data)
        summary_items.append(summary_data)
        report["steps"].extend(steps)
        for key, val in cache_updates.items():
            report["cache"][key] += val

    # 마지막 bundle은 사진 묶음 단위의 스토리 요약을 위해 LLM에 넣을 최종 입력이다.
    bundle = build_bundle(exif_items, summary_items)
    _raise_contract_error("bundle", validate_bundle(bundle))
    bundle_summary = summarize_bundle(
        bundle,
        model_name=args.writer_model,
        base_url=args.ollama_base_url,
        timeout_seconds=args.ollama_timeout_seconds,
    )
    bundle["bundle_summary"] = bundle_summary
    _raise_contract_error("bundle", validate_bundle(bundle))
    _write_json(bundle_output_dir / "bundle.json", bundle)
    report["processed_photo_count"] = len(images)
    report["processed_video_count"] = len(videos)
    report["processed_media_count"] = len(summary_items)
    report["public_photo_count"] = bundle["photo_count"]
    report["excluded_photo_count"] = bundle["excluded_photo_count"]
    report["error_photo_count"] = sum(
        1 for item in summary_items if str(item.get("analysis_status", "")).startswith("error:")
    )
    _append_report_step(
        report,
        "bundle",
        "generated",
        path=str(bundle_output_dir / "bundle.json"),
        summary_status=bundle_summary["summary_status"],
    )

    print(f"Processed {len(images)} image(s), {len(videos)} video(s)")
    print(f"EXIF JSON written to: {exif_output_dir}")
    print(f"Summary JSON written to: {summary_output_dir}")
    print(f"Bundle JSON written to: {bundle_output_dir / 'bundle.json'}")

    if not args.skip_blog:
        blog_content = generate_blog(
            bundle,
            model=args.claude_model,
            cli_command=args.claude_command,
            timeout_seconds=args.claude_timeout_seconds,
        )
        _raise_contract_error("blog", validate_blog_content(blog_content, bundle))
        blog_path = output_dir / "blog.md"
        _write_text(blog_path, blog_content)
        report["artifacts"]["blog_path"] = str(blog_path)
        _append_report_step(report, "blog", "generated", path=str(blog_path))
        print(f"Blog written to: {blog_path}")


if __name__ == "__main__":
    main()
