# Photo EXIF LLM Pipeline

로컬 폴더의 사진과 동영상을 읽어 EXIF/대표 프레임 메타데이터를 추출하고, 미디어별 요약 JSON을 만든 뒤, 마지막에 전체 묶음을 다시 LLM에 넣어 스토리 형태로 요약하는 파이프라인 프로젝트입니다.

## 빠른 시작

### 요구 사항

- Python 3.10+ (권장)
- 동영상 대표 프레임 추출용 `ffmpeg`

### 설치

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

블로그 초안까지 생성하려면 Claude Code CLI가 설치되어 있고 로그인되어 있어야 합니다.

## 목표

1. 입력 폴더에서 이미지/동영상 파일 수집
2. EXIF에서 촬영 시간과 GPS 존재 여부 확인
3. 동영상은 `ffmpeg`로 대표 프레임 추출
4. 미디어별 메타데이터 JSON 저장
5. 미디어별 이미지/대표 프레임 분석 결과 JSON 저장
6. 최종 bundle JSON 생성

## 폴더 구조

```text
photo_exif_llm_pipeline/
├── input_photos/
├── output/
│   ├── bundles/
│   ├── exif/
│   └── photo_summaries/
├── src/
│   ├── analyze_image.py
│   ├── build_bundle.py
│   ├── extract_exif.py
│   ├── generate_blog.py
│   ├── run_pipeline.py
│   ├── scan_folder.py
│   └── summarize_bundle.py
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

```bash
python3 src/run_pipeline.py \
  --input ./input_photos \
  --output ./output \
  --vision-model qwen2.5vl:7b \
  --writer-model qwen2.5:14b \
  --claude-model sonnet
```

### CLI 옵션

- `--input` (필수): 이미지가 들어있는 디렉터리 경로
- `--output` (필수): 결과 JSON을 저장할 디렉터리 경로
- `--ollama-base-url`: Ollama 로컬 서버 주소
- `--vision-model`: 사진 분석에 사용할 비전 모델 이름
- `--writer-model`: 최종 여행 게시글 작성에 사용할 텍스트 모델 이름
- `--claude-model`: 선택적 블로그 마크다운 생성에 사용할 Claude Code CLI 모델 이름
- `--claude-command`: Claude Code CLI 명령 또는 절대 경로
- `--claude-timeout-seconds`: 블로그 생성 단계의 Claude Code CLI 실행 제한 시간(초)
- `--ffmpeg-command`: 동영상 대표 프레임 추출에 사용할 ffmpeg 명령 또는 절대 경로
- `--video-frame-second`: 동영상에서 첫 대표 프레임을 추출할 초 단위 오프셋
- `--video-frame-count`: 동영상마다 추출을 시도할 최대 대표 프레임 수
- `--video-frame-interval-seconds`: 대표 프레임 추출 시점 간격(초)
- `--analysis-concurrency`: 사진/동영상 대표 프레임 분석을 동시에 실행할 최대 개수(기본 4, 최대 16)
- `--skip-blog`: `blog.md` 생성 단계를 건너뜀
- `--force`: 기존 EXIF/photo summary 캐시를 무시하고 다시 생성
- `--ollama-timeout-seconds`: Ollama 요청 타임아웃(초)

### 테스트 실행

```bash
PYTHONPYCACHEPREFIX=.pycache python3 -m unittest discover -s tests
```

운영 전 표준 검증은 coverage gate까지 포함한 아래 명령을 사용한다.

```bash
scripts/verify.sh
```

수동으로 커버리지를 확인하려면:

```bash
python3 -m coverage run --source=src -m unittest discover -s tests
python3 -m coverage report -m --fail-under=85
```

### 결과물(output) 개요

- `output/exif/`: 사진별 EXIF 추출 결과(JSON)
- `output/video_frames/`: 동영상별 대표 프레임(JPEG)
- `output/photo_summaries/`: 사진 또는 동영상 대표 프레임 분석/요약 결과(JSON)
- `output/bundles/`: 최종 bundle(JSON) *(사진 묶음 단위)*
- `output/blog.md`: Claude 기반 최종 블로그 마크다운 *(선택 생성)*
- `output/run-report.json`: 실행 설정, 캐시 사용 여부, 산출물 경로, 처리/제외/오류 개수

### 민감정보 이미지 정책

사진 요약의 OCR/summary/location_hint에서 신분증, 주민등록번호, 면허번호, 상세 주소 패턴이 감지되면
해당 사진은 공개 산출물에서 제외합니다.

- 사진별 summary JSON에는 `privacy.sensitive=true`, `exclude_from_public_outputs=true`를 기록합니다.
- 민감 OCR과 위치 힌트는 bundle/블로그/그룹화 입력으로 넘어가지 않도록 마스킹합니다.
- `bundle.json`의 `photos`에는 공개 가능한 사진만 넣고, 제외된 사진은 최소 메타데이터만 `excluded_photos`에 남깁니다.
- `photo_count`는 공개 산출물 대상 미디어 수이며, 원본 개수는 `source_photo_count`/`source_media_count`, 동영상 원본 수는 `source_video_count`, 제외 개수는 `excluded_photo_count`로 확인합니다.

### 신뢰성 정책

파이프라인은 재실행 가능한 로컬 작업을 목표로 아래 규칙을 따른다.

- JSON/Markdown 산출물은 임시 파일에 먼저 쓰고 마지막에 교체해 깨진 부분 파일을 줄인다.
- 기존 EXIF/photo summary JSON이 계약 검증을 통과하면 캐시로 재사용한다. 동영상은 대표 프레임도 캐시로 재사용한다.
- `--force`를 주면 캐시를 무시하고 사진별 EXIF/summary를 다시 생성한다.
- EXIF, photo summary, bundle, blog는 코드에서 최소 계약을 검증하고 위반 시 실패시킨다.
- 실행이 끝나면 `run-report.json`에 캐시 hit/miss, 공개 사진 수, 제외 사진 수, 오류 사진 수, 산출물 경로를 기록한다.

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

`output/photo_summaries/<파일명>.json` *(현재는 placeholder)*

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
  "analysis_status": "pending_local_vlm_integration",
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
      "source_type": "image",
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
- **지원 확장자만 처리**: 입력 폴더의 파일 중 `.jpg`, `.jpeg`, `.png`, `.heic`, `.webp`, `.mp4`, `.mov`, `.m4v`만 대상으로 삼고 나머지는 무시합니다.
- **하위 폴더는 미스캔**: 현재는 입력 폴더 바로 아래(1-depth) 파일만 스캔합니다. (recursive 아님)
- **동영상 분석 방식**: 현재는 동영상 전체를 직접 이해하지 않고, `ffmpeg`로 여러 대표 프레임을 추출해 기존 비전 모델로 각각 분석한 뒤 동영상 단위 요약으로 병합합니다.
- **ffmpeg가 없거나 프레임 추출에 실패하면**: 해당 실행은 실패하고 `run-report.json`에 오류 원인을 남깁니다.
- **EXIF 읽기 실패 시**: 해당 사진의 `output/exif/<파일명>.json`에 `exif_status: "error: ..."`로 기록하고 파이프라인은 계속 진행합니다.
- **EXIF가 없으면**: `captured_at: null`, `has_gps: false`, `gps: null`, `exif_status: "missing"`으로 기록합니다.
- **분석 단계**: 현재 `output/photo_summaries/*`는 로컬 VLM 연동 전이라 `analysis_status: "pending_local_vlm_integration"`으로 저장됩니다.
- **분석 단계**: 현재는 Ollama 로컬 서버의 `/api/generate`를 호출해 사진별 JSON 요약을 생성합니다.
- **모델 분리**: 사진 분석은 `--vision-model`, 최종 여행 글 작성은 `--writer-model`로 따로 선택할 수 있습니다.
- **블로그 생성 단계**: `bundle_summary`와 사진별 요약을 바탕으로 Claude Code CLI를 `--print` 모드로 호출해 `blog.md`를 생성합니다.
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
