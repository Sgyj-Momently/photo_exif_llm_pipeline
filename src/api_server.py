from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from analyze_image import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_TIMEOUT_SECONDS,
)
from run_pipeline import run_pipeline
from summarize_bundle import DEFAULT_TEXT_MODEL


app = FastAPI(
    title="Photo Info Agent API",
    version="1.0.0",
    description="프로젝트별 사진 폴더를 읽어 photo-info bundle을 생성하는 에이전트 API",
)


PROJECT_INPUT_ROOT = Path(os.getenv("PHOTO_INFO_INPUT_ROOT", "./input_projects"))
PROJECT_OUTPUT_ROOT = Path(os.getenv("PHOTO_INFO_OUTPUT_ROOT", "./output_projects"))
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
VISION_MODEL = os.getenv("PHOTO_INFO_VISION_MODEL", DEFAULT_OLLAMA_MODEL)
WRITER_MODEL = os.getenv("PHOTO_INFO_WRITER_MODEL", DEFAULT_TEXT_MODEL)
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", str(DEFAULT_OLLAMA_TIMEOUT_SECONDS)))


class PhotoInfoRequest(BaseModel):
    project_id: str


class PhotoInfoResponse(BaseModel):
    project_id: str
    photo_count: int
    bundle_path: str


@app.get("/health")
def health() -> dict[str, str]:
    """오케스트레이터에서 살아있는지 확인하는 단순 헬스 체크."""

    return {"status": "ok"}


@app.post("/api/v1/photo-info")
def create_photo_info(request: PhotoInfoRequest) -> PhotoInfoResponse:
    """project_id 기준으로 사진 폴더를 처리하고 bundle 경로를 반환한다."""

    input_dir = PROJECT_INPUT_ROOT / request.project_id
    output_dir = PROJECT_OUTPUT_ROOT / request.project_id

    try:
        result = run_pipeline(
            input_dir=input_dir,
            output_dir=output_dir,
            ollama_base_url=OLLAMA_BASE_URL,
            vision_model=VISION_MODEL,
            writer_model=WRITER_MODEL,
            ollama_timeout_seconds=OLLAMA_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return PhotoInfoResponse(
        project_id=request.project_id,
        photo_count=result["photo_count"],
        bundle_path=result["bundle_path"],
    )
