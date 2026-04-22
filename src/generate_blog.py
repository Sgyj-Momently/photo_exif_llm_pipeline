from __future__ import annotations

import json
import os
from typing import Any

DEFAULT_CLAUDE_MODEL = "claude-sonnet-4-6"


def generate_blog(
    bundle: dict[str, Any],
    model: str = DEFAULT_CLAUDE_MODEL,
    api_key: str | None = None,
) -> str:
    """bundle JSON을 Claude API에 넘겨 블로그 포스트 마크다운을 생성한다."""

    resolved_api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not resolved_api_key:
        raise ValueError("ANTHROPIC_API_KEY is required to generate a blog post.")

    import anthropic

    client = anthropic.Anthropic(api_key=resolved_api_key)
    prompt = _build_prompt(bundle)

    message = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_text_content(message.content)


def _build_prompt(bundle: dict[str, Any]) -> str:
    bundle_summary = bundle.get("bundle_summary", {})
    photos_summary = []
    for photo in bundle.get("photos", []):
        s = photo.get("photo_summary", {})
        entry = {
            "file_name": photo["file_name"],
            "captured_at": photo.get("captured_at"),
            "summary": s.get("summary"),
            "scene_type": s.get("scene_type"),
            "subjects": s.get("subjects", []),
            "ocr_text": s.get("ocr_text", []),
            "location_hint": s.get("location_hint"),
            "time_of_day_estimate": s.get("time_of_day_estimate"),
        }
        photos_summary.append(entry)

    return f"""당신은 감성적인 한국어 블로그 포스트를 쓰는 작가입니다.
아래는 사진 묶음에서 추출한 구조화된 분석 데이터입니다.

bundle_summary:
{json.dumps(bundle_summary, ensure_ascii=False, indent=2)}

photos:
{json.dumps(photos_summary, ensure_ascii=False, indent=2)}

위 데이터를 바탕으로 자연스럽고 감성적인 한국어 블로그 포스트를 마크다운 형식으로 작성하세요.

요구사항:
- 사진의 스토리 흐름(captured_at 순서)에 따라 서사적으로 구성할 것
- 각 사진이 등장하는 자리에 ![사진설명](파일명) 형식으로 이미지 태그를 삽입할 것
- ocr_text에서 추출된 메뉴명, 가격 등은 자연스럽게 본문에 녹일 것
- 제목, 소제목, 본문 단락을 적절히 나눌 것
- 마지막에 총평이나 추천 한 줄로 마무리할 것
""".strip()


def _extract_text_content(content_blocks: list[Any]) -> str:
    """Claude 응답 블록 중 텍스트만 이어 붙여 최종 마크다운으로 만든다."""

    text_blocks = [
        block.text
        for block in content_blocks
        if getattr(block, "type", None) == "text" and getattr(block, "text", None)
    ]
    if not text_blocks:
        raise ValueError("Claude response did not contain any text content.")
    return "\n".join(text_blocks)
