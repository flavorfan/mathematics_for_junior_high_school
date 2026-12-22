import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from exam_to_markdown import ConversionError, convert, format_text, parse_box


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "exam.jpg"
        Image.new("RGB", (200, 100), "white").save(self.image)
        self.blocks = [
            {"type": "text", "text": "题目 $x^2$？", "box": []},
            {"type": "figure", "text": "统计图", "box": [100, 200, 500, 800]},
            {"type": "text", "text": "A. 是  \nB. 否", "box": []},
        ]

    def test_preserves_order_and_crops_figure(self):
        with patch("exam_to_markdown.recognize", return_value=self.blocks):
            path = convert(self.image, self.root / "out", "model", "host", [])
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text, "题目 $x^2$？\n\n![统计图](images/exam-figure-1.png)\n\nA. 是  \nB. 否\n")
        with Image.open(self.root / "out/images/exam-figure-1.png") as cropped:
            self.assertEqual(cropped.size, (108, 76))

    def test_options_render_as_separate_lines(self):
        self.assertEqual(
            format_text("【选项】\nA. 白色\nB. 黄色\nC. 红球"),
            "【选项】\n\nA. 白色  \nB. 黄色  \nC. 红球",
        )

    def test_manual_box_and_existing_output(self):
        out = self.root / "out"
        with patch("exam_to_markdown.recognize", return_value=self.blocks):
            convert(self.image, out, "model", "host", [parse_box("10,20,60,70")])
            with self.assertRaisesRegex(ConversionError, "已存在"):
                convert(self.image, out, "model", "host", [])
        with Image.open(out / "images/exam-figure-1.png") as cropped:
            self.assertEqual(cropped.size, (50, 50))

    def test_rejects_bad_boxes_and_override_count(self):
        with patch("exam_to_markdown.recognize", return_value=self.blocks):
            with self.assertRaisesRegex(ConversionError, "超出"):
                convert(self.image, self.root / "out", "model", "host", [(0, 0, 201, 50)])
            with self.assertRaisesRegex(ConversionError, "全部"):
                convert(self.image, self.root / "out", "model", "host", [(0, 0, 5, 5)] * 2)
        self.blocks[1]["box"] = [5, 5, 1001, 900]
        with patch("exam_to_markdown.recognize", return_value=self.blocks):
            with self.assertRaisesRegex(ConversionError, "无效的图形坐标"):
                convert(self.image, self.root / "out", "model", "host", [])

    def test_question_without_figure(self):
        with patch("exam_to_markdown.recognize", return_value=[self.blocks[0]]):
            path = convert(self.image, self.root / "out", "model", "host", [])
        self.assertEqual(path.read_text(encoding="utf-8"), "题目 $x^2$？\n")
        self.assertFalse((path.parent / "images").exists())


if __name__ == "__main__":
    unittest.main()
