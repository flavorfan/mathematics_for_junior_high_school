#!/usr/bin/env python3
"""Convert an exam image into Markdown and cropped figures using Ollama."""

import argparse
import base64
import io
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError


MODEL = "qwen3-vl:8b-instruct"
SCHEMA = {
    "type": "object",
    "properties": {
        "blocks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["text", "figure"]},
                    "text": {"type": "string"},
                    "box": {
                        "type": "array",
                        "items": {"type": "integer"},
                    },
                },
                "required": ["type", "text", "box"],
            },
        }
    },
    "required": ["blocks"],
}
PROMPT = """你是试题转录助手。将图片中一道题按阅读顺序分成文字和图形块，返回 JSON。
文字块的 type 为 text，text 包含原文的 Markdown，box 为空数组。
图形块的 type 为 figure，text 为简短中文图片说明，box 为 [左, 上, 右, 下]。
坐标使用整个图片的相对坐标：左上角为 [0,0]，右下角为 [1000,1000]。
图形范围须包含图本身及其坐标轴、刻度、标注，但不包含题干和选项。
图形只输出 figure 块，不要将图形内容写入文字块。
按图形在原图的位置拆分文字块：例如图形在题干和选项之间时，
必须依次输出题干 text 块、figure 块、选项 text 块，不能将题干和选项合并。
选项每一项单独成行。
忠实抄录题干和全部选项，不解题、不添加答案、不纠正原文，不输出网页按钮。
数学公式用 LaTeX：行内 $...$，独立公式 $$...$$。没有图形时不输出 figure 块。
只返回 JSON，不要使用 Markdown 代码围栏。"""


class ConversionError(Exception):
    pass


def format_text(text: str) -> str:
    lines = text.strip().splitlines()
    result = []
    for line in lines:
        if re.match(r"^[A-H][.．、]\s*\S", line):
            if result and result[-1].strip() and not re.match(r"^[A-H][.．、]\s*\S", result[-1]):
                result.append("")
            line = line.rstrip() + "  "
        result.append(line)
    return "\n".join(result).strip()


def parse_box(value: str) -> tuple[int, int, int, int]:
    try:
        coords = tuple(int(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("坐标必须是四个整数：左,上,右,下") from exc
    if len(coords) != 4 or coords[0] < 0 or coords[1] < 0 or coords[2] <= coords[0] or coords[3] <= coords[1]:
        raise argparse.ArgumentTypeError("坐标必须是有效的 左,上,右,下 像素坐标")
    return coords


def recognize(image: Image.Image, model: str, host: str) -> list[dict]:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    body = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": PROMPT,
            "images": [base64.b64encode(buffer.getvalue()).decode("ascii")],
        }],
        "stream": False,
        "format": SCHEMA,
        "options": {"temperature": 0},
    }
    request = urllib.request.Request(
        f"{host.rstrip('/')}/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ConversionError(f"Ollama 返回 HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ConversionError(f"无法连接 Ollama：{exc}；请确认 ollama serve 已运行") from exc
    except json.JSONDecodeError as exc:
        raise ConversionError("Ollama 返回的响应不是有效的 JSON") from exc
    try:
        content = result["message"]["content"]
        blocks = json.loads(content)["blocks"]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ConversionError("模型未返回有效的结构化内容") from exc
    if not isinstance(blocks, list) or not blocks:
        raise ConversionError("模型没有识别出内容，请换用视觉模型或检查图片")
    return blocks


def validate_blocks(blocks: list[dict]) -> None:
    has_text = False
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") not in ("text", "figure"):
            raise ConversionError("模型返回了无效的内容块")
        if not isinstance(block.get("text"), str) or not isinstance(block.get("box"), list):
            raise ConversionError("模型返回的文字或坐标格式无效")
        if block["type"] == "text":
            has_text |= bool(block["text"].strip())
        else:
            box = block["box"]
            if (len(box) != 4 or any(type(n) is not int or n < 0 or n > 1000 for n in box)
                    or box[0] >= box[2] or box[1] >= box[3]):
                raise ConversionError(f"模型返回了无效的图形坐标：{box}")
    if not has_text:
        raise ConversionError("模型没有识别出题目文字")


def convert(image_path: Path, output_dir: Path, model: str, host: str,
            overrides: list[tuple[int, int, int, int]]) -> Path:
    md_path = output_dir / f"{image_path.stem}.md"
    if md_path.exists():
        raise ConversionError(f"输出文件已存在，不会覆盖：{md_path}")
    try:
        with Image.open(image_path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, UnidentifiedImageError) as exc:
        raise ConversionError(f"无法读取图片 {image_path}: {exc}") from exc

    blocks = recognize(image, model, host)
    validate_blocks(blocks)
    figures = [block for block in blocks if block["type"] == "figure"]
    if overrides and len(overrides) != len(figures):
        raise ConversionError(f"需要为全部 {len(figures)} 张图依次提供 --box；当前提供了 {len(overrides)} 个")
    if any(box[2] > image.width or box[3] > image.height for box in overrides):
        raise ConversionError(f"手动坐标超出图片尺寸 {image.width}×{image.height}")

    figure_dir = output_dir / "images"
    paths = [figure_dir / f"{image_path.stem}-figure-{i}.png" for i in range(1, len(figures) + 1)]
    for path in [md_path, *paths]:
        if path.exists():
            raise ConversionError(f"输出文件已存在，不会覆盖：{path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    if figures:
        figure_dir.mkdir(parents=True, exist_ok=True)
    parts = []
    figure_index = 0
    for block in blocks:
        if block["type"] == "text":
            if block["text"].strip():
                parts.append(format_text(block["text"]))
            continue
        if overrides:
            box = overrides[figure_index]
        else:
            left, top, right, bottom = block["box"]
            if (right - left) * (bottom - top) >= 800_000:
                print("警告：模型框选的图形占据图片的大部分，请检查是否需要使用 --box 校正。", file=sys.stderr)
            box = (
                max(0, left * image.width // 1000 - 8),
                max(0, top * image.height // 1000 - 8),
                min(image.width, (right * image.width + 999) // 1000 + max(8, image.width // 10)),
                min(image.height, (bottom * image.height + 999) // 1000 + 8),
            )
        path = paths[figure_index]
        image.crop(box).save(path)
        alt = block["text"].strip().replace("[", "（").replace("]", "）").replace("\n", " ") or "题目图形"
        parts.append(f"![{alt}](images/{urllib.parse.quote(path.name)})")
        print(f"图 {figure_index + 1}：{box} -> {path}")
        figure_index += 1
    md_path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    return md_path


def main() -> int:
    parser = argparse.ArgumentParser(description="用本地 Ollama 视觉模型将试题图片转为 Markdown")
    parser.add_argument("image", type=Path, help="题目图片路径")
    parser.add_argument("-o", "--output-dir", type=Path, default=Path("output"), help="输出目录（默认 output）")
    parser.add_argument("--model", default=MODEL, help=f"Ollama 视觉模型（默认 {MODEL}）")
    parser.add_argument("--host", default="http://127.0.0.1:11434", help="Ollama 服务地址")
    parser.add_argument("--box", action="append", type=parse_box, default=[], metavar="L,T,R,B",
                        help="人工指定图形像素坐标；多图时按顺序为每张图指定一次")
    args = parser.parse_args()
    try:
        path = convert(args.image, args.output_dir, args.model, args.host, args.box)
    except (ConversionError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(f"已生成：{path}\n请对照原图校对文字、公式、图片和分页。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
