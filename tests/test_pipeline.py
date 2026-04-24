import sys
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from analyze_image import analyze_image
from build_bundle import build_bundle
from extract_exif import _convert_gps_coordinate, _normalize_datetime
from run_pipeline import run_pipeline


class ExtractExifHelpersTest(unittest.TestCase):
    def test_exif_날짜_형식을_iso_형식으로_정규화한다(self) -> None:
        self.assertEqual(_normalize_datetime("2025:03:11 14:22:31"), "2025-03-11T14:22:31")

    def test_알_수_없는_날짜_형식이면_원본을_유지한다(self) -> None:
        self.assertEqual(_normalize_datetime("March 11, 2025"), "March 11, 2025")

    def test_gps_좌표는_서경_기준이면_음수로_변환한다(self) -> None:
        value = ((127, 1), (30, 1), (0, 1))
        self.assertEqual(_convert_gps_coordinate(value, "W"), -127.5)

    def test_gps_좌표_형식이_잘못되면_none을_반환한다(self) -> None:
        self.assertIsNone(_convert_gps_coordinate(None, "E"))


class AnalyzeImageTest(unittest.TestCase):
    def test_ollama_응답_json을_분석_결과로_반영한다(self) -> None:
        payload = analyze_image(
            Path("input_photos/sample.jpg"),
            {"captured_at": "2025-01-01T10:00:00", "has_gps": True},
            analyzer=lambda *_args, **_kwargs: """
            {
              "summary": "공원에서 두 사람이 산책하는 장면",
              "subjects": ["2 people", "park"],
              "scene_type": "outdoor",
              "activity": "walking",
              "time_of_day_estimate": "afternoon",
              "location_hint": "park",
              "ocr_text": [],
              "confidence": 0.91
            }
            """,
        )

        self.assertEqual(payload["file_name"], "sample.jpg")
        self.assertEqual(payload["summary"], "공원에서 두 사람이 산책하는 장면")
        self.assertEqual(payload["analysis_status"], "ok")
        self.assertEqual(
            payload["meta"],
            {"captured_at": "2025-01-01T10:00:00", "has_gps": True},
        )

    def test_ollama_응답이_json이_아니면_파싱_오류로_기록한다(self) -> None:
        payload = analyze_image(
            Path("input_photos/sample.jpg"),
            {"captured_at": "2025-01-01T10:00:00", "has_gps": True},
            analyzer=lambda *_args, **_kwargs: "분석 결과는 좋지만 JSON은 아닙니다.",
        )

        self.assertEqual(payload["analysis_status"], "error: invalid_model_json")
        self.assertIsNone(payload["summary"])
        self.assertEqual(payload["raw_response"], "분석 결과는 좋지만 JSON은 아닙니다.")

    def test_ollama_호출_실패는_오류_상태로_기록한다(self) -> None:
        payload = analyze_image(
            Path("input_photos/sample.jpg"),
            {"captured_at": "2025-01-01T10:00:00", "has_gps": True},
            analyzer=self._raise_runtime_error,
        )

        self.assertTrue(payload["analysis_status"].startswith("error: ollama_request_failed"))
        self.assertIsNone(payload["summary"])

    @staticmethod
    def _raise_runtime_error(*_args, **_kwargs) -> str:
        raise RuntimeError("connection refused")


class OllamaClientTest(unittest.TestCase):
    def test_ollama_요청은_이미지를_base64로_인코딩해_보낸다(self) -> None:
        from analyze_image import _call_ollama_vision_model

        image_path = ROOT / "tests" / "fixtures_sample.jpg"
        image_path.write_bytes(b"fake-image-bytes")

        captured = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return b'{"response": "{\\"summary\\": \\"ok\\"}"}'

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["timeout"] = timeout
            captured["body"] = request.data.decode("utf-8")
            return FakeResponse()

        try:
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                response = _call_ollama_vision_model(
                    image_path=image_path,
                    exif_data={"captured_at": "2025-01-01T10:00:00", "has_gps": True},
                    model_name="llava",
                    base_url="http://localhost:11434",
                    timeout_seconds=42,
                )
        finally:
            image_path.unlink(missing_ok=True)

        self.assertEqual(response, '{"summary": "ok"}')
        self.assertEqual(captured["url"], "http://localhost:11434/api/generate")
        self.assertEqual(captured["timeout"], 42)
        self.assertIn('"model": "llava"', captured["body"])
        self.assertIn('"prompt":', captured["body"])
        self.assertIn('"images": ["ZmFrZS1pbWFnZS1ieXRlcw=="]', captured["body"])


class BuildBundleTest(unittest.TestCase):
    def test_bundle은_촬영시각순으로_정렬되고_요약과_합쳐진다(self) -> None:
        exif_items = [
            {
                "file_name": "later.jpg",
                "captured_at": "2025-01-02T10:00:00",
                "has_gps": False,
                "gps": None,
                "camera_make": "Apple",
                "camera_model": "iPhone",
            },
            {
                "file_name": "earlier.jpg",
                "captured_at": "2025-01-01T09:00:00",
                "has_gps": True,
                "gps": {"lat": 37.5, "lon": 127.0},
                "camera_make": "Canon",
                "camera_model": "R6",
            },
        ]
        summary_items = [
            {"file_name": "later.jpg", "summary": "late photo"},
            {"file_name": "earlier.jpg", "summary": "early photo"},
        ]

        bundle = build_bundle(exif_items, summary_items)

        self.assertEqual(bundle["photo_count"], 2)
        self.assertEqual(
            [photo["file_name"] for photo in bundle["photos"]],
            ["earlier.jpg", "later.jpg"],
        )
        self.assertEqual(bundle["photos"][0]["photo_summary"]["summary"], "early photo")

    def test_요약이_없으면_빈_객체를_유지한다(self) -> None:
        bundle = build_bundle(
            exif_items=[
                {
                    "file_name": "solo.jpg",
                    "captured_at": None,
                    "has_gps": False,
                    "gps": None,
                    "camera_make": None,
                    "camera_model": None,
                }
            ],
            summary_items=[],
        )

        self.assertEqual(bundle["photos"][0]["photo_summary"], {})


class RunPipelineTest(unittest.TestCase):
    def test_run_pipeline은_핵심_산출물_경로와_사진_수를_반환한다(self) -> None:
        image_a = Path("input_photos/a.jpg")
        image_b = Path("input_photos/b.jpg")
        exif_by_name = {
            "a.jpg": {
                "file_name": "a.jpg",
                "captured_at": "2025-01-01T09:00:00",
                "has_gps": False,
                "gps": None,
                "camera_make": "Apple",
                "camera_model": "iPhone",
            },
            "b.jpg": {
                "file_name": "b.jpg",
                "captured_at": "2025-01-02T09:00:00",
                "has_gps": True,
                "gps": {"lat": 37.5, "lon": 127.0},
                "camera_make": "Canon",
                "camera_model": "R6",
            },
        }
        summary_by_name = {
            "a.jpg": {"file_name": "a.jpg", "summary": "a summary"},
            "b.jpg": {"file_name": "b.jpg", "summary": "b summary"},
        }

        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "output"

            with patch("run_pipeline.scan_images", return_value=[image_a, image_b]), \
                patch("run_pipeline.extract_exif", side_effect=lambda path: exif_by_name[path.name]), \
                patch("run_pipeline.analyze_image", side_effect=lambda path, *_args, **_kwargs: summary_by_name[path.name]), \
                patch("run_pipeline.summarize_bundle", return_value={"summary_status": "ok", "title": "trip"}):
                result = run_pipeline("input", output_dir)

            self.assertEqual(result["photo_count"], 2)
            self.assertTrue(Path(result["bundle_path"]).is_absolute())
            self.assertTrue(result["bundle_path"].endswith("bundles/bundle.json"))
            self.assertTrue((output_dir / "exif" / "a.json").exists())
            self.assertTrue((output_dir / "photo_summaries" / "b.json").exists())
            bundle = json.loads((output_dir / "bundles" / "bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["photo_count"], 2)
            self.assertEqual(bundle["bundle_summary"]["title"], "trip")


class SummarizeBundleTest(unittest.TestCase):
    def test_bundle_요약_응답_json을_결과에_반영한다(self) -> None:
        from summarize_bundle import summarize_bundle

        payload = summarize_bundle(
            {
                "photo_count": 2,
                "photos": [{"file_name": "a.jpg"}, {"file_name": "b.jpg"}],
            },
            summarizer=lambda *_args, **_kwargs: """
            {
              "title": "봄날의 도쿄 산책",
              "travel_post": "도쿄 골목과 공원을 천천히 걸으며 보낸 하루였다.",
              "summary": "도시 산책 중심의 여행 기록",
              "mood": "calm"
            }
            """,
        )

        self.assertEqual(payload["summary_status"], "ok")
        self.assertEqual(payload["title"], "봄날의 도쿄 산책")
        self.assertIn("도쿄", payload["travel_post"])

    def test_bundle_요약_응답이_json이_아니면_오류로_기록한다(self) -> None:
        from summarize_bundle import summarize_bundle

        payload = summarize_bundle(
            {"photo_count": 1, "photos": []},
            summarizer=lambda *_args, **_kwargs: "일반 텍스트 응답",
        )

        self.assertEqual(payload["summary_status"], "error: invalid_model_json")
        self.assertEqual(payload["raw_response"], "일반 텍스트 응답")

    def test_bundle_요약은_선택한_텍스트_모델로_호출한다(self) -> None:
        from summarize_bundle import _call_ollama_text_model

        captured = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return b'{"response": "{\\"title\\": \\"trip\\"}"}'

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["timeout"] = timeout
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            response = _call_ollama_text_model(
                bundle={"photo_count": 1, "photos": [{"file_name": "a.jpg"}]},
                model_name="qwen2.5:14b",
                base_url="http://localhost:11434",
                timeout_seconds=33,
            )

        self.assertEqual(response, '{"title": "trip"}')
        self.assertEqual(captured["url"], "http://localhost:11434/api/generate")
        self.assertEqual(captured["timeout"], 33)
        self.assertEqual(captured["body"]["model"], "qwen2.5:14b")
        self.assertIn("photo_count", captured["body"]["prompt"])


class PhotoInfoApiServerTest(unittest.TestCase):
    def test_health는_ok를_반환한다(self) -> None:
        from api_server import health

        self.assertEqual(health(), {"status": "ok"})

    def test_project_id로_pipeline을_호출하고_응답을_반환한다(self) -> None:
        from api_server import PhotoInfoRequest, create_photo_info

        with patch("api_server.PROJECT_INPUT_ROOT", Path("/tmp/in")), \
            patch("api_server.PROJECT_OUTPUT_ROOT", Path("/tmp/out")), \
            patch(
                "api_server.run_pipeline",
                return_value={
                    "photo_count": 7,
                    "bundle_path": "/tmp/out/project-001/bundles/bundle.json",
                },
            ) as mocked_run_pipeline:
            response = create_photo_info(PhotoInfoRequest(project_id="project-001"))

        self.assertEqual(response.project_id, "project-001")
        self.assertEqual(response.photo_count, 7)
        self.assertEqual(response.bundle_path, "/tmp/out/project-001/bundles/bundle.json")
        mocked_run_pipeline.assert_called_once()
        self.assertEqual(mocked_run_pipeline.call_args.kwargs["input_dir"], Path("/tmp/in/project-001"))
        self.assertEqual(mocked_run_pipeline.call_args.kwargs["output_dir"], Path("/tmp/out/project-001"))

    def test_입력_폴더가_없으면_400_예외로_바꾼다(self) -> None:
        from api_server import PhotoInfoRequest, create_photo_info
        from fastapi import HTTPException

        with patch("api_server.run_pipeline", side_effect=FileNotFoundError("Input directory does not exist")):
            with self.assertRaises(HTTPException) as context:
                create_photo_info(PhotoInfoRequest(project_id="missing-project"))

        self.assertEqual(context.exception.status_code, 400)
        self.assertIn("Input directory does not exist", context.exception.detail)


if __name__ == "__main__":
    unittest.main()
