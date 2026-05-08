import json
import subprocess
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from analyze_image import analyze_image
from build_bundle import build_bundle
from extract_exif import _convert_gps_coordinate, _normalize_datetime, extract_exif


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

    def test_pil_의존성이_없으면_오류_상태를_반환한다(self) -> None:
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "PIL" or name.startswith("PIL."):
                raise ModuleNotFoundError("No module named 'PIL'")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=fake_import):
            payload = extract_exif("missing.jpg")

        self.assertEqual(payload["file_name"], "missing.jpg")
        self.assertTrue(payload["exif_status"].startswith("error: missing dependency"))

    def test_exif와_gps_메타데이터를_추출한다(self) -> None:
        gps_tag = 34853
        datetime_original_tag = 36867
        make_tag = 271
        model_tag = 272

        fake_image_module = types.SimpleNamespace()
        fake_exif_tags_module = types.ModuleType("PIL.ExifTags")
        fake_exif_tags_module.TAGS = {
            gps_tag: "GPSInfo",
            datetime_original_tag: "DateTimeOriginal",
            make_tag: "Make",
            model_tag: "Model",
        }
        fake_exif_tags_module.GPSTAGS = {
            1: "GPSLatitudeRef",
            2: "GPSLatitude",
            3: "GPSLongitudeRef",
            4: "GPSLongitude",
        }

        class FakeImage:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def getexif(self):
                return {
                    datetime_original_tag: "2026:04:01 10:20:30",
                    make_tag: "Apple",
                    model_tag: "iPhone",
                    gps_tag: {
                        1: "N",
                        2: ((37, 1), (30, 1), (0, 1)),
                        3: "E",
                        4: ((127, 1), (0, 1), (0, 1)),
                    },
                }

        fake_image_module.open = lambda _path: FakeImage()
        fake_pil_module = types.ModuleType("PIL")
        fake_pil_module.Image = fake_image_module

        with patch.dict(
            sys.modules,
            {
                "PIL": fake_pil_module,
                "PIL.ExifTags": fake_exif_tags_module,
            },
        ):
            payload = extract_exif("IMG_0001.jpg")

        self.assertEqual(payload["captured_at"], "2026-04-01T10:20:30")
        self.assertTrue(payload["has_gps"])
        self.assertEqual(payload["gps"], {"lat": 37.5, "lon": 127.0})
        self.assertEqual(payload["camera_make"], "Apple")
        self.assertEqual(payload["camera_model"], "iPhone")

    def test_이미지를_열_수_없으면_오류_상태를_반환한다(self) -> None:
        fake_image_module = types.SimpleNamespace(open=lambda _path: (_ for _ in ()).throw(OSError("broken image")))
        fake_pil_module = types.ModuleType("PIL")
        fake_pil_module.Image = fake_image_module
        fake_exif_tags_module = types.ModuleType("PIL.ExifTags")
        fake_exif_tags_module.TAGS = {}
        fake_exif_tags_module.GPSTAGS = {}

        with patch.dict(
            sys.modules,
            {
                "PIL": fake_pil_module,
                "PIL.ExifTags": fake_exif_tags_module,
            },
        ):
            payload = extract_exif("broken.jpg")

        self.assertEqual(payload["exif_status"], "error: broken image")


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
        self.assertFalse(payload["exclude_from_public_outputs"])
        self.assertEqual(
            payload["meta"],
            {"captured_at": "2025-01-01T10:00:00", "has_gps": True},
        )

    def test_신분증_민감정보는_마스킹하고_공개_산출물에서_제외한다(self) -> None:
        payload = analyze_image(
            Path("input_photos/license.jpg"),
            {"captured_at": None, "has_gps": False},
            analyzer=lambda *_args, **_kwargs: """
            {
              "summary": "2종보통 자동차운전면허증",
              "subjects": ["홍길동"],
              "scene_type": "document",
              "activity": null,
              "time_of_day_estimate": null,
              "location_hint": "서울시 강남구 테헤란로 10",
              "ocr_text": [
                "자동차운전면허증",
                "881007-1067821",
                "서울시 강남구 테헤란로 10"
              ],
              "confidence": 0.99
            }
            """,
        )

        self.assertTrue(payload["exclude_from_public_outputs"])
        self.assertTrue(payload["privacy"]["sensitive"])
        self.assertIn("identity_document", payload["privacy"]["reasons"])
        self.assertEqual(payload["summary"], "[민감정보 이미지 제외]")
        self.assertEqual(payload["ocr_text"], ["[REDACTED]"])
        self.assertIsNone(payload["location_hint"])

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

    def test_민감정보_사진은_bundle의_공개_photos에서_제외한다(self) -> None:
        bundle = build_bundle(
            exif_items=[
                {
                    "file_name": "license.jpg",
                    "captured_at": "2025-01-01T09:00:00",
                    "has_gps": False,
                    "gps": None,
                    "camera_make": None,
                    "camera_model": None,
                },
                {
                    "file_name": "dessert.jpg",
                    "captured_at": "2025-01-01T10:00:00",
                    "has_gps": False,
                    "gps": None,
                    "camera_make": None,
                    "camera_model": None,
                },
            ],
            summary_items=[
                {
                    "file_name": "license.jpg",
                    "summary": "[민감정보 이미지 제외]",
                    "exclude_from_public_outputs": True,
                    "privacy": {
                        "sensitive": True,
                        "reasons": ["identity_document"],
                        "action": "exclude_from_public_outputs",
                    },
                },
                {
                    "file_name": "dessert.jpg",
                    "summary": "케이크 진열대",
                    "exclude_from_public_outputs": False,
                },
            ],
        )

        self.assertEqual(bundle["source_photo_count"], 2)
        self.assertEqual(bundle["photo_count"], 1)
        self.assertEqual(bundle["excluded_photo_count"], 1)
        self.assertEqual(bundle["photos"][0]["file_name"], "dessert.jpg")
        self.assertEqual(bundle["excluded_photos"][0]["file_name"], "license.jpg")
        self.assertNotIn("photo_summary", bundle["excluded_photos"][0])


class PipelineContractTest(unittest.TestCase):
    def test_정상_계약은_오류가_없다(self) -> None:
        from pipeline_contract import validate_bundle, validate_exif_payload, validate_photo_summary

        self.assertEqual(
            validate_exif_payload(
                {
                    "file_name": "IMG_0001.jpg",
                    "captured_at": None,
                    "has_gps": False,
                    "gps": None,
                }
            ),
            [],
        )
        self.assertEqual(
            validate_photo_summary(
                {
                    "file_name": "IMG_0001.jpg",
                    "file_path": "/tmp/IMG_0001.jpg",
                    "summary": "공원",
                    "subjects": [],
                    "scene_type": "outdoor",
                    "activity": None,
                    "time_of_day_estimate": None,
                    "location_hint": None,
                    "ocr_text": [],
                    "confidence": 0.8,
                    "analysis_status": "ok",
                    "exclude_from_public_outputs": False,
                    "privacy": {"sensitive": False},
                    "meta": {},
                }
            ),
            [],
        )
        self.assertEqual(
            validate_bundle(
                {
                    "photo_count": 1,
                    "source_photo_count": 1,
                    "excluded_photo_count": 0,
                    "photos": [{"file_name": "IMG_0001.jpg", "photo_summary": {}}],
                    "excluded_photos": [],
                }
            ),
            [],
        )

    def test_사진_요약_계약은_타입_오류를_검출한다(self) -> None:
        from pipeline_contract import validate_photo_summary

        errors = validate_photo_summary(
            {
                "file_name": "",
                "file_path": "",
                "summary": None,
                "subjects": "cake",
                "scene_type": None,
                "activity": None,
                "time_of_day_estimate": None,
                "location_hint": None,
                "ocr_text": "menu",
                "confidence": None,
                "analysis_status": "",
                "exclude_from_public_outputs": "no",
                "privacy": [],
                "meta": [],
            }
        )

        self.assertIn("file_name must be a non-empty string", errors)
        self.assertIn("subjects must be a list", errors)
        self.assertIn("privacy must be an object", errors)

    def test_bundle_계약은_카운트_불일치와_민감사진_누출을_검출한다(self) -> None:
        from pipeline_contract import validate_bundle

        errors = validate_bundle(
            {
                "photo_count": 2,
                "source_photo_count": 1,
                "excluded_photo_count": 0,
                "photos": [
                    {
                        "file_name": "license.jpg",
                        "photo_summary": {
                            "exclude_from_public_outputs": True,
                        },
                    }
                ],
                "excluded_photos": [],
            }
        )

        self.assertIn("photo_count must match len(photos)", errors)
        self.assertIn("photos[0] is marked excluded but appears in public photos", errors)

    def test_blog_계약은_제외된_사진_참조를_검출한다(self) -> None:
        from pipeline_contract import validate_blog_content

        errors = validate_blog_content(
            "![민감 이미지](license.jpg)",
            {
                "excluded_photos": [
                    {
                        "file_name": "license.jpg",
                    }
                ]
            },
        )

        self.assertEqual(errors, ["blog content references excluded photo: license.jpg"])

    def test_blog_계약은_빈_본문을_검출한다(self) -> None:
        from pipeline_contract import validate_blog_content

        self.assertEqual(validate_blog_content("  ", {"excluded_photos": []}), ["blog content must not be blank"])


class ScanFolderTest(unittest.TestCase):
    def test_지원하는_이미지_확장자만_정렬해서_반환한다(self) -> None:
        from scan_folder import scan_images

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "b.txt").write_text("ignore", encoding="utf-8")
            (root / "a.JPG").write_bytes(b"image")
            (root / "c.webp").write_bytes(b"image")

            result = scan_images(str(root))

        self.assertEqual([path.name for path in result], ["a.JPG", "c.webp"])

    def test_지원하는_동영상_확장자만_정렬해서_반환한다(self) -> None:
        from scan_folder import scan_videos

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "b.txt").write_text("ignore", encoding="utf-8")
            (root / "a.MP4").write_bytes(b"video")
            (root / "c.mov").write_bytes(b"video")

            result = scan_videos(str(root))

        self.assertEqual([path.name for path in result], ["a.MP4", "c.mov"])

    def test_입력_폴더가_없으면_오류를_낸다(self) -> None:
        from scan_folder import scan_images

        with self.assertRaises(FileNotFoundError):
            scan_images("/path/that/does/not/exist")


class RunPipelineTest(unittest.TestCase):
    def test_analysis_concurrency는_안전한_범위로_보정한다(self) -> None:
        import run_pipeline as pipeline

        self.assertEqual(pipeline._analysis_concurrency(SimpleNamespace(analysis_concurrency=0)), 1)
        self.assertEqual(pipeline._analysis_concurrency(SimpleNamespace(analysis_concurrency=99)), 16)
        self.assertEqual(pipeline._analysis_concurrency(SimpleNamespace(analysis_concurrency="bad")), 4)
        self.assertEqual(pipeline._bounded_worker_count(SimpleNamespace(analysis_concurrency=8), 3), 3)

    def test_동영상_프레임_분석은_병렬_완료순서와_무관하게_원래_순서를_유지한다(self) -> None:
        import run_pipeline as pipeline

        args = SimpleNamespace(
            vision_model="vision",
            ollama_base_url="http://ollama.test",
            ollama_timeout_seconds=3,
            analysis_concurrency=2,
        )
        frame_paths = [Path("frame-0001.jpg"), Path("frame-0002.jpg")]

        def fake_analyze(frame_path, *_args, **_kwargs):
            return {"file_name": frame_path.name}

        with patch.object(pipeline, "analyze_image", side_effect=fake_analyze):
            summaries = pipeline._analyze_video_frames(frame_paths, {"has_gps": False}, args)

        self.assertEqual([summary["file_name"] for summary in summaries], ["frame-0001.jpg", "frame-0002.jpg"])

    def test_pipeline은_캐시를_재사용하고_report를_남긴다(self) -> None:
        import run_pipeline as pipeline

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_dir = root / "input"
            output_dir = root / "output"
            image_dir.mkdir()
            image_path = image_dir / "IMG_0001.jpg"
            image_path.write_bytes(b"fake")

            exif_path = output_dir / "exif" / "IMG_0001.json"
            summary_path = output_dir / "photo_summaries" / "IMG_0001.json"
            exif_path.parent.mkdir(parents=True)
            summary_path.parent.mkdir(parents=True)
            exif_path.write_text(
                json.dumps(
                    {
                        "file_name": "IMG_0001.jpg",
                        "file_path": str(image_path),
                        "captured_at": None,
                        "has_gps": False,
                        "gps": None,
                        "camera_make": None,
                        "camera_model": None,
                        "exif_status": "missing",
                    }
                ),
                encoding="utf-8",
            )
            summary_path.write_text(
                json.dumps(
                    {
                        "file_name": "IMG_0001.jpg",
                        "file_path": str(image_path),
                        "summary": "케이크 진열대",
                        "subjects": ["cake"],
                        "scene_type": "bakery",
                        "activity": None,
                        "time_of_day_estimate": None,
                        "location_hint": "ETOILE",
                        "ocr_text": [],
                        "confidence": 0.9,
                        "analysis_status": "ok",
                        "exclude_from_public_outputs": False,
                        "privacy": {"sensitive": False, "reasons": [], "action": "allow"},
                        "meta": {"captured_at": None, "has_gps": False},
                    }
                ),
                encoding="utf-8",
            )

            args = SimpleNamespace(
                input=str(image_dir),
                output=str(output_dir),
                ollama_base_url="http://ollama.test",
                vision_model="vision",
                writer_model="writer",
                ollama_timeout_seconds=3,
                claude_model="sonnet",
                claude_command="claude",
                claude_timeout_seconds=4,
                skip_blog=False,
                force=False,
            )

            with patch.object(pipeline, "summarize_bundle", return_value={"summary_status": "ok"}), \
                patch.object(pipeline, "generate_blog", return_value="# 블로그\n\n![케이크](IMG_0001.jpg)"):
                pipeline.run_pipeline(args)

            report = json.loads((output_dir / "run-report.json").read_text(encoding="utf-8"))
            bundle = json.loads((output_dir / "bundles" / "bundle.json").read_text(encoding="utf-8"))

        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["analysis_concurrency"], 4)
        self.assertEqual(report["cache"]["exif_hits"], 1)
        self.assertEqual(report["cache"]["summary_hits"], 1)
        self.assertEqual(report["public_photo_count"], 1)
        self.assertEqual(bundle["photo_count"], 1)

    def test_pipeline은_force일_때_캐시를_무시하고_다시_생성한다(self) -> None:
        import run_pipeline as pipeline

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_dir = root / "input"
            output_dir = root / "output"
            image_dir.mkdir()
            image_path = image_dir / "IMG_0001.jpg"
            image_path.write_bytes(b"fake")
            args = SimpleNamespace(
                input=str(image_dir),
                output=str(output_dir),
                ollama_base_url="http://ollama.test",
                vision_model="vision",
                writer_model="writer",
                ollama_timeout_seconds=3,
                claude_model="sonnet",
                claude_command="claude",
                claude_timeout_seconds=4,
                skip_blog=True,
                force=True,
            )

            with patch.object(
                pipeline,
                "extract_exif",
                return_value={
                    "file_name": "IMG_0001.jpg",
                    "file_path": str(image_path),
                    "captured_at": None,
                    "has_gps": False,
                    "gps": None,
                    "camera_make": None,
                    "camera_model": None,
                    "exif_status": "missing",
                },
            ) as extract_exif_mock, patch.object(
                pipeline,
                "analyze_image",
                return_value={
                    "file_name": "IMG_0001.jpg",
                    "file_path": str(image_path),
                    "summary": "케이크",
                    "subjects": ["cake"],
                    "scene_type": "bakery",
                    "activity": None,
                    "time_of_day_estimate": None,
                    "location_hint": "ETOILE",
                    "ocr_text": [],
                    "confidence": 0.9,
                    "analysis_status": "ok",
                    "exclude_from_public_outputs": False,
                    "privacy": {"sensitive": False, "reasons": [], "action": "allow"},
                    "meta": {"captured_at": None, "has_gps": False},
                },
            ) as analyze_image_mock, patch.object(
                pipeline,
                "summarize_bundle",
                return_value={"summary_status": "ok"},
            ):
                pipeline.run_pipeline(args)

            report = json.loads((output_dir / "run-report.json").read_text(encoding="utf-8"))

        extract_exif_mock.assert_called_once()
        analyze_image_mock.assert_called_once()
        self.assertEqual(report["cache"]["exif_hits"], 0)
        self.assertEqual(report["cache"]["summary_hits"], 0)

    def test_pipeline은_동영상_대표프레임을_분석해_bundle에_원본_동영상으로_남긴다(self) -> None:
        import run_pipeline as pipeline

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            video_path = input_dir / "clip.mp4"
            video_path.write_bytes(b"fake-video")
            frame_paths = [
                output_dir / "video_frames" / "clip__video" / "frame-0001.jpg",
                output_dir / "video_frames" / "clip__video" / "frame-0002.jpg",
            ]
            args = SimpleNamespace(
                input=str(input_dir),
                output=str(output_dir),
                ollama_base_url="http://ollama.test",
                vision_model="vision",
                writer_model="writer",
                ollama_timeout_seconds=3,
                claude_model="sonnet",
                claude_command="claude",
                claude_timeout_seconds=4,
                ffmpeg_command="ffmpeg",
                video_frame_second=1.0,
                video_frame_count=2,
                video_frame_interval_seconds=3.0,
                analysis_concurrency=2,
                skip_blog=True,
                force=True,
            )

            def fake_analyze(frame_path, *_args, **_kwargs):
                return {
                    "file_name": frame_path.name,
                    "file_path": str(frame_path),
                    "summary": f"{frame_path.name} 장면",
                    "subjects": ["dessert", frame_path.stem],
                    "scene_type": "bakery",
                    "activity": None,
                    "time_of_day_estimate": None,
                    "location_hint": "ETOILE",
                    "ocr_text": [],
                    "confidence": 0.8,
                    "analysis_status": "ok",
                    "exclude_from_public_outputs": False,
                    "privacy": {"sensitive": False, "reasons": [], "action": "allow"},
                    "meta": {"captured_at": None, "has_gps": False},
                }

            with patch.object(pipeline, "extract_representative_frames", return_value=frame_paths) as extract_frame_mock, \
                patch.object(
                    pipeline,
                    "analyze_image",
                    side_effect=fake_analyze,
                ) as analyze_image_mock, patch.object(
                    pipeline,
                    "summarize_bundle",
                    return_value={"summary_status": "ok"},
                ):
                pipeline.run_pipeline(args)

            report = json.loads((output_dir / "run-report.json").read_text(encoding="utf-8"))
            bundle = json.loads((output_dir / "bundles" / "bundle.json").read_text(encoding="utf-8"))

        extract_frame_mock.assert_called_once()
        self.assertEqual(analyze_image_mock.call_count, 2)
        self.assertEqual(report["source_video_count"], 1)
        self.assertEqual(report["analysis_concurrency"], 2)
        self.assertEqual(report["processed_video_count"], 1)
        self.assertEqual(report["processed_media_count"], 1)
        self.assertEqual(bundle["source_video_count"], 1)
        self.assertEqual(bundle["photos"][0]["file_name"], "clip.mp4")
        self.assertEqual(bundle["photos"][0]["source_type"], "video")
        self.assertEqual(bundle["photos"][0]["representative_frame_path"], str(frame_paths[0]))
        self.assertEqual(bundle["photos"][0]["representative_frame_paths"], [str(path) for path in frame_paths])
        self.assertEqual(bundle["photos"][0]["photo_summary"]["meta"]["source_type"], "video")
        self.assertEqual(bundle["photos"][0]["photo_summary"]["meta"]["frame_summary_count"], 2)
        self.assertIn("frame-0001.jpg 장면", bundle["photos"][0]["photo_summary"]["summary"])
        self.assertIn("frame-0002.jpg 장면", bundle["photos"][0]["photo_summary"]["summary"])

    def test_pipeline은_실패해도_report를_남긴다(self) -> None:
        import run_pipeline as pipeline

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_dir = root / "input"
            output_dir = root / "output"
            image_dir.mkdir()
            (image_dir / "IMG_0001.jpg").write_bytes(b"fake")
            args = SimpleNamespace(
                input=str(image_dir),
                output=str(output_dir),
                ollama_base_url="http://ollama.test",
                vision_model="vision",
                writer_model="writer",
                ollama_timeout_seconds=3,
                claude_model="sonnet",
                claude_command="claude",
                claude_timeout_seconds=4,
                skip_blog=True,
                force=True,
            )

            with patch.object(pipeline, "extract_exif", side_effect=RuntimeError("camera metadata failed")):
                with self.assertRaises(RuntimeError):
                    pipeline.run_pipeline(args)

            report = json.loads((output_dir / "run-report.json").read_text(encoding="utf-8"))

        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["error"]["type"], "RuntimeError")
        self.assertIn("camera metadata failed", report["error"]["message"])


class ExtractVideoFramesTest(unittest.TestCase):
    def test_ffmpeg_명령으로_대표프레임을_추출한다(self) -> None:
        from extract_video_frames import extract_representative_frame

        captured = {}

        def fake_run(command, capture_output, text, check):
            captured["command"] = command
            captured["capture_output"] = capture_output
            captured["text"] = text
            captured["check"] = check
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"jpeg")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "clip.mp4"
            video.write_bytes(b"video")
            output = root / "frames"
            with patch("subprocess.run", side_effect=fake_run):
                frame = extract_representative_frame(video, output, ffmpeg_command="ffmpeg-test", frame_second=2.5)

        self.assertEqual(frame.name, "frame-0001.jpg")
        self.assertEqual(captured["command"][0], "ffmpeg-test")
        self.assertIn("-ss", captured["command"])
        self.assertIn("2.5", captured["command"])

    def test_ffmpeg_명령으로_여러_대표프레임을_추출한다(self) -> None:
        from extract_video_frames import extract_representative_frames

        commands = []

        def fake_run(command, capture_output, text, check):
            commands.append(command)
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"jpeg")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "clip.mp4"
            video.write_bytes(b"video")
            output = root / "frames"
            with patch("subprocess.run", side_effect=fake_run):
                frames = extract_representative_frames(
                    video,
                    output,
                    ffmpeg_command="ffmpeg-test",
                    first_frame_second=1.0,
                    frame_count=3,
                    frame_interval_seconds=4.0,
                )

        self.assertEqual([frame.name for frame in frames], ["frame-0001.jpg", "frame-0002.jpg", "frame-0003.jpg"])
        self.assertEqual([command[command.index("-ss") + 1] for command in commands], ["1.0", "5.0", "9.0"])

    def test_짧은_동영상은_일부_프레임만_성공해도_진행한다(self) -> None:
        from extract_video_frames import extract_representative_frames

        def fake_run(command, capture_output, text, check):
            if command[-1].endswith("frame-0001.jpg"):
                Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
                Path(command[-1]).write_bytes(b"jpeg")
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="past duration")

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "clip.mp4"
            video.write_bytes(b"video")
            with patch("subprocess.run", side_effect=fake_run):
                frames = extract_representative_frames(video, root / "frames", frame_count=3)

        self.assertEqual([frame.name for frame in frames], ["frame-0001.jpg"])

    def test_ffmpeg_실패는_명확한_오류를_낸다(self) -> None:
        from extract_video_frames import extract_representative_frame

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "clip.mp4"
            video.write_bytes(b"video")
            completed = SimpleNamespace(returncode=1, stdout="", stderr="invalid data")
            with patch("subprocess.run", return_value=completed):
                with self.assertRaisesRegex(RuntimeError, "ffmpeg failed"):
                    extract_representative_frame(video, root / "frames")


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


class GenerateBlogTest(unittest.TestCase):
    def test_프롬프트는_bundle_summary와_photos를_함께_담는다(self) -> None:
        from generate_blog import _build_prompt

        prompt = _build_prompt(
            {
                "bundle_summary": {
                    "title": "서울 봄 산책 기록",
                    "summary": "도심과 공원을 오간 하루",
                },
                "photos": [
                    {
                        "file_name": "IMG_0001.jpg",
                        "captured_at": "2026-04-01T10:00:00",
                        "photo_summary": {
                            "summary": "한강공원 산책",
                            "subjects": ["river"],
                            "scene_type": "outdoor",
                            "ocr_text": ["아메리카노"],
                        },
                    }
                ],
            }
        )

        self.assertIn("bundle_summary", prompt)
        self.assertIn("서울 봄 산책 기록", prompt)
        self.assertIn("IMG_0001.jpg", prompt)
        self.assertIn("아메리카노", prompt)

    def test_블로그_생성은_claude_cli_print_모드로_호출한다(self) -> None:
        from generate_blog import generate_blog

        captured = {}

        def fake_runner(command: list[str], prompt: str, timeout_seconds: int) -> str:
            captured["command"] = command
            captured["prompt"] = prompt
            captured["timeout_seconds"] = timeout_seconds
            return "# 서울 산책\n\n좋은 하루였다."

        result = generate_blog(
            {
                "bundle_summary": {"title": "서울 봄 산책 기록"},
                "photos": [{"file_name": "IMG_0001.jpg", "photo_summary": {"summary": "한강"}}],
            },
            model="sonnet",
            cli_command="claude",
            timeout_seconds=123,
            runner=fake_runner,
        )

        self.assertEqual(result, "# 서울 산책\n\n좋은 하루였다.")
        self.assertEqual(captured["command"], ["claude", "--print", "--model", "sonnet"])
        self.assertEqual(captured["timeout_seconds"], 123)
        self.assertIn("서울 봄 산책 기록", captured["prompt"])

    def test_claude_cli_응답이_비어있으면_오류를_낸다(self) -> None:
        from generate_blog import generate_blog

        with self.assertRaises(ValueError):
            generate_blog(
                {"bundle_summary": {}, "photos": []},
                runner=lambda *_args, **_kwargs: "   ",
            )

    def test_claude_cli_명령이_없으면_명확한_오류를_낸다(self) -> None:
        from generate_blog import _run_claude_cli

        with patch("subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaisesRegex(RuntimeError, "Claude CLI command was not found"):
                _run_claude_cli(["claude"], "prompt", 1)

    def test_claude_cli_timeout은_명확한_오류를_낸다(self) -> None:
        from generate_blog import _run_claude_cli

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["claude"], 7)):
            with self.assertRaisesRegex(RuntimeError, "timed out after 7s"):
                _run_claude_cli(["claude"], "prompt", 7)

    def test_claude_cli_비정상_종료는_stderr를_포함한다(self) -> None:
        from generate_blog import _run_claude_cli

        completed = SimpleNamespace(returncode=2, stderr="not logged in", stdout="")
        with patch("subprocess.run", return_value=completed):
            with self.assertRaisesRegex(RuntimeError, "not logged in"):
                _run_claude_cli(["claude"], "prompt", 1)
if __name__ == "__main__":
    unittest.main()
