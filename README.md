# Photo EXIF LLM Pipeline

로컬 폴더의 사진들을 읽어 EXIF 메타데이터를 추출하고, 사진별 요약 JSON을 만든 뒤, 마지막에 전체 묶음을 다시 LLM에 넣어 스토리 형태로 요약하는 파이프라인 프로젝트입니다.

## 빠른 시작

### 요구 사항

- Python 3.10+ (권장)

### 설치

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 목표

1. 입력 폴더에서 이미지 파일 수집
2. EXIF에서 촬영 시간과 GPS 존재 여부 확인
3. 사진별 메타데이터 JSON 저장
4. 사진별 이미지 분석 결과 JSON 저장
5. 최종 bundle JSON 생성

## 폴더 구조

```text
photo_exif_llm_pipeline/
├── input_photos/
├── output/
│   ├── bundles/
│   ├── exif/
│   └── photo_summaries/
├── src/
│   ├── api_server.py
│   ├── analyze_image.py
│   ├── build_bundle.py
│   ├── extract_exif.py
│   ├── run_pipeline.py
│   └── scan_folder.py
└── requirements.txt
```

## 1차 개발 범위

- EXIF에서 촬영 시간 추출
- GPS 포함 여부 판정
- 사진별 기본 JSON 저장
- 이미지별 분석 단계는 우선 인터페이스만 정의

## 개발 규칙

- 이 프로젝트는 루트의 [Agent.md](../Agent.md)를 전역 개발 규칙으로 따른다.
- 새로운 기능과 버그 수정은 기본적으로 TDD 순서로 진행한다.
- 주석, docstring, README 설명은 한글 우선으로 작성한다.
- 식별자와 JSON 키, 외부 연동 명세는 영어를 유지한다.
- 구현은 단순함을 우선하되, 책임 분리와 변경 용이성을 해치지 않도록 설계한다.

## 실행

### 실행 예시

```bash
python3 src/run_pipeline.py --input ./input_photos --output ./output
```

```bash
python3 src/run_pipeline.py \
  --input ./input_photos \
  --output ./output \
  --ollama-base-url http://localhost:11434 \
  --vision-model llava \
  --writer-model qwen2.5:14b
```

### CLI 옵션

- `--input` (필수): 이미지가 들어있는 디렉터리 경로
- `--output` (필수): 결과 JSON을 저장할 디렉터리 경로
- `--ollama-base-url`: Ollama 로컬 서버 주소
- `--vision-model`: 사진 분석에 사용할 비전 모델 이름
- `--writer-model`: 최종 여행 게시글 작성에 사용할 텍스트 모델 이름
- `--ollama-timeout-seconds`: Ollama 요청 타임아웃(초)

### FastAPI 실행

Spring 오케스트레이터와 연동할 때는 FastAPI 서버로 실행할 수 있다.

```bash
export PHOTO_INFO_INPUT_ROOT=./input_projects
export PHOTO_INFO_OUTPUT_ROOT=./output_projects
export OLLAMA_BASE_URL=http://localhost:11434
export PHOTO_INFO_VISION_MODEL=llava
export PHOTO_INFO_WRITER_MODEL=qwen2.5:14b
export OLLAMA_TIMEOUT_SECONDS=60
uvicorn api_server:app --app-dir src --reload --port 8100
```

- Health: `http://127.0.0.1:8100/health`
- OpenAPI UI: `http://127.0.0.1:8100/docs`

`POST /api/v1/photo-info`는 `project_id`를 받아 내부적으로
`PHOTO_INFO_INPUT_ROOT/<project_id>`를 입력 폴더로,
`PHOTO_INFO_OUTPUT_ROOT/<project_id>`를 출력 폴더로 사용한다.

요청 예시:

```json
{
  "project_id": "trip-001"
}
```

응답 예시:

```json
{
  "project_id": "trip-001",
  "photo_count": 24,
  "bundle_path": "/absolute/path/to/output_projects/trip-001/bundles/bundle.json"
}
```

### 테스트 실행

```bash
PYTHONPYCACHEPREFIX=.pycache python3 -m unittest discover -s tests
```

### 결과물(output) 개요

- `output/exif/`: 사진별 EXIF 추출 결과(JSON)
- `output/photo_summaries/`: 사진별 분석/요약 결과(JSON) *(현재는 인터페이스 중심)*
- `output/bundles/`: 최종 bundle(JSON) *(사진 묶음 단위)*

### JSON 스키마(예시)

`output/exif/<파일명>.json`

```json
{
  "file_name": "IMG_0001.jpg",
  "file_path": "input_photos/IMG_0001.jpg",
  "captured_at": "2024-01-02T13:04:05",
  "has_gps": true,
  "gps": { "lat": 37.123, "lon": 127.456 },
  "camera_make": "Apple",
  "camera_model": "iPhone 15 Pro",
  "exif_status": "ok"
}
```

`output/photo_summaries/<파일명>.json`

```json
{
  "file_name": "IMG_0001.jpg",
  "file_path": "input_photos/IMG_0001.jpg",
  "summary": null,
  "subjects": [],
  "scene_type": null,
  "activity": null,
  "time_of_day_estimate": null,
  "location_hint": null,
  "ocr_text": [],
  "confidence": null,
  "analysis_status": "ok",
  "meta": { "captured_at": "2024-01-02T13:04:05", "has_gps": true }
}
```

`output/bundles/bundle.json`

```json
{
  "photo_count": 1,
  "photos": [
    {
      "file_name": "IMG_0001.jpg",
      "captured_at": "2024-01-02T13:04:05",
      "has_gps": true,
      "gps": { "lat": 37.123, "lon": 127.456 },
      "camera_make": "Apple",
      "camera_model": "iPhone 15 Pro",
      "photo_summary": {}
    }
  ],
  "bundle_status": "ready_for_final_llm_summary",
  "bundle_summary": {
    "title": "서울 봄 산책 기록",
    "summary": "도심과 공원을 오가며 보낸 하루 여행",
    "travel_post": "햇살이 좋은 오후, 공원과 골목을 천천히 걸으며 사진을 남겼다.",
    "mood": "calm",
    "summary_status": "ok"
  }
}
```

## 동작 규칙(에러/스킵 정책)

- **입력 폴더가 없으면**: 즉시 `FileNotFoundError`로 종료합니다. (`scan_folder.py`)
- **지원 확장자만 처리**: 입력 폴더의 파일 중 `.jpg`, `.jpeg`, `.png`, `.heic`, `.webp`만 대상으로 삼고 나머지는 무시합니다.
- **하위 폴더는 미스캔**: 현재는 입력 폴더 바로 아래(1-depth) 파일만 스캔합니다. (recursive 아님)
- **EXIF 읽기 실패 시**: 해당 사진의 `output/exif/<파일명>.json`에 `exif_status: "error: ..."`로 기록하고 파이프라인은 계속 진행합니다.
- **EXIF가 없으면**: `captured_at: null`, `has_gps: false`, `gps: null`, `exif_status: "missing"`으로 기록합니다.
- **분석 단계**: 현재는 Ollama 로컬 서버의 `/api/generate`를 호출해 사진별 JSON 요약을 생성합니다.
- **모델 분리**: 사진 분석은 `--vision-model`, 최종 여행 글 작성은 `--writer-model`로 따로 선택할 수 있습니다.
- **모델 응답 형식**: 모델이 JSON이 아닌 일반 텍스트를 반환하면 `analysis_status: "error: invalid_model_json"`으로 기록합니다.
- **서버 호출 실패 시**: `analysis_status: "error: ollama_request_failed (...)"`로 기록하고 파이프라인은 계속 진행합니다.

## 주의 사항

- **개인정보/위치정보**: EXIF에 GPS가 포함된 사진을 다루므로 공유/업로드 전에 반드시 마스킹 정책을 정하세요.
- **지원 포맷**: 현재 스캔 대상 확장자는 `.jpg`, `.jpeg`, `.png`, `.heic`, `.webp` 입니다.
- **정렬/시간**: `bundle.json`은 `captured_at` 기준 오름차순으로 정렬합니다. `captured_at`이 없으면 빈 문자열로 취급되어 앞쪽에 올 수 있습니다.

## 다음 단계

- 로컬 VLM API 연동
- OCR 추가
- 시간순 정렬 및 이벤트 묶기
- GPS 좌표를 주소나 장소명으로 보강
