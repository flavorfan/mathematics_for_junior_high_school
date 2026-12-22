import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from markdown_to_pdf import PdfConversionError, convert, resolve_paths


class PathResolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.markdown = self.root / "question.md"
        self.markdown.write_text("Question $x^2$.", encoding="utf-8")

    def test_default_output_is_same_basename_and_directory(self):
        source, output = resolve_paths(self.markdown, None)
        self.assertEqual(source, self.markdown.resolve())
        self.assertEqual(output, self.markdown.resolve().with_suffix(".pdf"))

    def test_explicit_output_path(self):
        requested = self.root / "print" / "worksheet.pdf"
        requested.parent.mkdir()
        _, output = resolve_paths(self.markdown, requested)
        self.assertEqual(output, requested)

    def test_missing_or_non_markdown_source_is_rejected(self):
        with self.assertRaisesRegex(PdfConversionError, "无法读取"):
            resolve_paths(self.root / "missing.md", None)
        image = self.root / "question.png"
        image.write_bytes(b"not markdown")
        with self.assertRaisesRegex(PdfConversionError, "Markdown 文件"):
            resolve_paths(image, None)

    def test_existing_output_is_never_overwritten(self):
        output = self.root / "question.pdf"
        output.write_bytes(b"existing pdf")
        with self.assertRaisesRegex(PdfConversionError, "不会覆盖"):
            resolve_paths(self.markdown, output)
        self.assertEqual(output.read_bytes(), b"existing pdf")

    def test_invalid_or_unavailable_output_path_is_rejected(self):
        with self.assertRaisesRegex(PdfConversionError, "扩展名"):
            resolve_paths(self.markdown, self.root / "question.txt")
        with self.assertRaisesRegex(PdfConversionError, "目录不存在"):
            resolve_paths(self.markdown, self.root / "missing" / "question.pdf")


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.markdown = self.root / "question.md"
        self.markdown.write_text(
            "Question $x^2$.\n\n![figure](images/figure.png)\n",
            encoding="utf-8",
        )
        self.image_path = self.root / "images" / "figure.png"
        self.image_path.parent.mkdir()
        Image.new("RGB", (320, 180), "white").save(self.image_path)
        self.ast = {
            "pandoc-api-version": [1, 23, 1],
            "meta": {},
            "blocks": [
                {
                    "t": "Para",
                    "c": [
                        {
                            "t": "Image",
                            "c": [
                                ["", [], []],
                                [{"t": "Str", "c": "figure"}],
                                ["images/figure.png", ""],
                            ],
                        }
                    ],
                }
            ],
        }

    def test_missing_renderer_is_reported(self):
        with patch("markdown_to_pdf.shutil.which", side_effect=lambda name: None if name == "typst" else "/bin/pandoc"):
            with self.assertRaisesRegex(PdfConversionError, "typst"):
                convert(self.markdown)

    def test_missing_image_fails_before_pdf_rendering(self):
        self.ast["blocks"][0]["c"][0]["c"][2][0] = "images/missing.png"
        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", return_value=json.dumps(self.ast)) as run,
        ):
            with self.assertRaisesRegex(PdfConversionError, "缺失或无法读取"):
                convert(self.markdown)
        self.assertEqual(run.call_count, 1)
        self.assertFalse(self.markdown.with_suffix(".pdf").exists())

    def test_unreadable_image_is_rejected(self):
        self.image_path.write_bytes(b"not an image")
        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", return_value=json.dumps(self.ast)),
        ):
            with self.assertRaisesRegex(PdfConversionError, "缺失或无法读取"):
                convert(self.markdown)

    def test_remote_image_is_rejected(self):
        self.ast["blocks"][0]["c"][0]["c"][2][0] = "https://example.com/figure.png"
        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", return_value=json.dumps(self.ast)),
        ):
            with self.assertRaisesRegex(PdfConversionError, "相对本地图片"):
                convert(self.markdown)

    def test_large_image_is_scaled_to_fit_printable_area(self):
        Image.new("RGB", (3000, 1000), "white").save(self.image_path)

        def run_pandoc(arguments, cwd, input_text=None):
            if "--to=json" in arguments:
                return json.dumps(self.ast)
            rendered = json.loads(input_text)
            attributes = rendered["blocks"][0]["c"][0]["c"][0][2]
            self.assertEqual(attributes, [["width", "17.00cm"]])
            output = Path(arguments[arguments.index("--output") + 1])
            output.write_bytes(b"%PDF-1.7\n")
            return ""

        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", side_effect=run_pandoc),
        ):
            destination = convert(self.markdown)
        self.assertTrue(destination.read_bytes().startswith(b"%PDF-"))

    def test_renderer_failure_does_not_publish_pdf_or_leave_temporary_file(self):
        def run_pandoc(arguments, cwd, input_text=None):
            if "--to=json" in arguments:
                return json.dumps(self.ast)
            raise PdfConversionError("render failed")

        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", side_effect=run_pandoc),
        ):
            with self.assertRaisesRegex(PdfConversionError, "render failed"):
                convert(self.markdown)
        self.assertFalse(self.markdown.with_suffix(".pdf").exists())
        self.assertEqual(list(self.root.glob(".markdown-to-pdf-*.pdf")), [])

    def test_destination_created_during_render_is_not_overwritten(self):
        destination = self.markdown.with_suffix(".pdf")

        def run_pandoc(arguments, cwd, input_text=None):
            if "--to=json" in arguments:
                return json.dumps(self.ast)
            Path(cwd, "question.pdf").write_bytes(b"existing pdf")
            Path(arguments[arguments.index("--output") + 1]).write_bytes(b"%PDF-1.7\n")
            return ""

        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", side_effect=run_pandoc),
        ):
            with self.assertRaisesRegex(PdfConversionError, "不会覆盖"):
                convert(self.markdown)
        self.assertEqual(destination.read_bytes(), b"existing pdf")
        self.assertEqual(list(self.root.glob(".markdown-to-pdf-*.pdf")), [])

    def test_successful_render_sets_page_size_and_margins(self):
        def run_pandoc(arguments, cwd, input_text=None):
            if "--to=json" in arguments:
                return json.dumps(self.ast)
            self.assertEqual(cwd.resolve(), self.markdown.parent.resolve())
            rendered = json.loads(input_text)
            self.assertEqual(rendered["meta"]["papersize"], {"t": "MetaString", "c": "a4"})
            self.assertEqual(rendered["meta"]["margin"]["t"], "MetaMap")
            output = Path(arguments[arguments.index("--output") + 1])
            output.write_bytes(b"%PDF-1.7\n")
            return ""

        with (
            patch("markdown_to_pdf.shutil.which", return_value="/bin/tool"),
            patch("markdown_to_pdf._run_pandoc", side_effect=run_pandoc),
        ):
            destination = convert(self.markdown)
        self.assertTrue(destination.is_file())

    @unittest.skipUnless(
        shutil.which("pandoc") and shutil.which("typst"),
        "requires Pandoc and Typst",
    )
    def test_generated_worksheet_renders_to_a4_pdf_with_figure(self):
        source = Path(__file__).resolve().parents[1] / "output" / "A07.md"
        with tempfile.TemporaryDirectory() as directory:
            destination = convert(source, Path(directory) / "worksheet.pdf")
            data = destination.read_bytes()
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertRegex(data, rb"/Type\s*/Page\b")
        self.assertRegex(data, rb"/Subtype\s*/Image\b")


if __name__ == "__main__":
    unittest.main()
