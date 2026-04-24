from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from analyze_image import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_TIMEOUT_SECONDS,
    analyze_image,
)
from build_bundle import build_bundle
from extract_exif import extract_exif
from scan_folder import scan_images
from summarize_bundle import DEFAULT_TEXT_MODEL, summarize_bundle


def _write_json(path: Path, payload: dict) -> None:
    """중간 산출물을 파일로 남겨 재실행과 디버깅을 쉽게 만든다."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_pipeline(
    input_dir: str | Path,
    output_dir: str | Path,
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL,
    vision_model: str = DEFAULT_OLLAMA_MODEL,
    writer_model: str = DEFAULT_TEXT_MODEL,
    ollama_timeout_seconds: int = DEFAULT_OLLAMA_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """사진 폴더 하나를 처리하고 핵심 산출물 위치를 반환한다."""

    output_dir = Path(output_dir)
    exif_output_dir = output_dir / "exif"
    summary_output_dir = output_dir / "photo_summaries"
    bundle_output_dir = output_dir / "bundles"

    images = scan_images(str(input_dir))
    exif_items = []
    summary_items = []

    for image_path in images:
        # 1단계에서는 모델 해석보다 먼저 카메라가 남긴 메타데이터를 확보한다.
        exif_data = extract_exif(image_path)
        exif_items.append(exif_data)
        _write_json(exif_output_dir / f"{image_path.stem}.json", exif_data)

        # 2단계 결과를 사진별로 분리 저장해두면 실패한 항목만 다시 돌리기 쉽다.
        summary_data = analyze_image(
            image_path,
            exif_data,
            model_name=vision_model,
            base_url=ollama_base_url,
            timeout_seconds=ollama_timeout_seconds,
        )
        summary_items.append(summary_data)
        _write_json(summary_output_dir / f"{image_path.stem}.json", summary_data)

    # 마지막 bundle은 사진 묶음 단위의 스토리 요약을 위해 LLM에 넣을 최종 입력이다.
    bundle = build_bundle(exif_items, summary_items)
    bundle_summary = summarize_bundle(
        bundle,
        model_name=writer_model,
        base_url=ollama_base_url,
        timeout_seconds=ollama_timeout_seconds,
    )
    bundle["bundle_summary"] = bundle_summary
    bundle_path = bundle_output_dir / "bundle.json"
    _write_json(bundle_path, bundle)

    return {
        "photo_count": len(images),
        "bundle_path": str(bundle_path.resolve()),
        "exif_output_dir": str(exif_output_dir.resolve()),
        "summary_output_dir": str(summary_output_dir.resolve()),
    }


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
    args = parser.parse_args()

    result = run_pipeline(
        input_dir=args.input,
        output_dir=args.output,
        ollama_base_url=args.ollama_base_url,
        vision_model=args.vision_model,
        writer_model=args.writer_model,
        ollama_timeout_seconds=args.ollama_timeout_seconds,
    )

    print(f"Processed {result['photo_count']} image(s)")
    print(f"EXIF JSON written to: {result['exif_output_dir']}")
    print(f"Summary JSON written to: {result['summary_output_dir']}")
    print(f"Bundle JSON written to: {result['bundle_path']}")


if __name__ == "__main__":
    main()
