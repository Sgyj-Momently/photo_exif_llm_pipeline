from __future__ import annotations

import argparse
import json
from pathlib import Path

from analyze_image import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_TIMEOUT_SECONDS,
    analyze_image,
)
from build_bundle import build_bundle
from extract_exif import extract_exif
from generate_blog import DEFAULT_CLAUDE_MODEL, generate_blog
from scan_folder import scan_images
from summarize_bundle import DEFAULT_TEXT_MODEL, summarize_bundle


def _write_json(path: Path, payload: dict) -> None:
    """중간 산출물을 파일로 남겨 재실행과 디버깅을 쉽게 만든다."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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
        help="Claude model for blog generation",
    )
    parser.add_argument(
        "--skip-blog",
        action="store_true",
        help="Skip blog generation step",
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    exif_output_dir = output_dir / "exif"
    summary_output_dir = output_dir / "photo_summaries"
    bundle_output_dir = output_dir / "bundles"

    images = scan_images(args.input)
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
            model_name=args.vision_model,
            base_url=args.ollama_base_url,
            timeout_seconds=args.ollama_timeout_seconds,
        )
        summary_items.append(summary_data)
        _write_json(summary_output_dir / f"{image_path.stem}.json", summary_data)

    # 마지막 bundle은 사진 묶음 단위의 스토리 요약을 위해 LLM에 넣을 최종 입력이다.
    bundle = build_bundle(exif_items, summary_items)
    bundle_summary = summarize_bundle(
        bundle,
        model_name=args.writer_model,
        base_url=args.ollama_base_url,
        timeout_seconds=args.ollama_timeout_seconds,
    )
    bundle["bundle_summary"] = bundle_summary
    _write_json(bundle_output_dir / "bundle.json", bundle)

    print(f"Processed {len(images)} image(s)")
    print(f"EXIF JSON written to: {exif_output_dir}")
    print(f"Summary JSON written to: {summary_output_dir}")
    print(f"Bundle JSON written to: {bundle_output_dir / 'bundle.json'}")

    if not args.skip_blog:
        blog_content = generate_blog(bundle, model=args.claude_model)
        blog_path = output_dir / "blog.md"
        blog_path.write_text(blog_content, encoding="utf-8")
        print(f"Blog written to: {blog_path}")


if __name__ == "__main__":
    main()
