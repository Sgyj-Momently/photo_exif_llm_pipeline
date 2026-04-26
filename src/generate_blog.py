from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from typing import Any

DEFAULT_CLAUDE_COMMAND = "claude"
DEFAULT_CLAUDE_MODEL = "sonnet"
DEFAULT_CLAUDE_TIMEOUT_SECONDS = 300

ClaudeRunner = Callable[[list[str], str, int], str]


def generate_blog(
    bundle: dict[str, Any],
    model: str = DEFAULT_CLAUDE_MODEL,
    cli_command: str = DEFAULT_CLAUDE_COMMAND,
    timeout_seconds: int = DEFAULT_CLAUDE_TIMEOUT_SECONDS,
    runner: ClaudeRunner | None = None,
) -> str:
    """bundle JSON을 Claude Code CLI에 넘겨 블로그 포스트 마크다운을 생성한다."""

    prompt = _build_prompt(bundle)
    command = [cli_command, "--print", "--model", model]
    resolved_runner = runner or _run_claude_cli
    response = resolved_runner(command, prompt, timeout_seconds)
    if not response.strip():
        raise ValueError("Claude CLI response did not contain any text content.")
    return response.strip()


def _run_claude_cli(command: list[str], prompt: str, timeout_seconds: int) -> str:
    """Claude Code CLI를 비대화형 모드로 실행하고 stdout을 반환한다."""

    try:
        completed = subprocess.run(
            command,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exception:
        raise RuntimeError("Claude CLI command was not found. Install or log in to Claude Code CLI.") from exception
    except subprocess.TimeoutExpired as exception:
        raise RuntimeError(f"Claude CLI timed out after {timeout_seconds}s.") from exception

    if completed.returncode != 0:
        stderr = completed.stderr.strip()
        detail = f": {stderr}" if stderr else ""
        raise RuntimeError(f"Claude CLI failed with exit code {completed.returncode}{detail}")
    return completed.stdout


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
