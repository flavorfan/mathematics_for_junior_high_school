#!/usr/bin/env python3
"""Convert project-generated Markdown into a printable PDF."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image


CM_PER_PIXEL = 2.54 / 96
PAGE_WIDTH_CM = 21.0
PAGE_HEIGHT_CM = 29.7
PAGE_MARGIN_CM = 2.0
MAX_IMAGE_WIDTH_CM = PAGE_WIDTH_CM - 2 * PAGE_MARGIN_CM
MAX_IMAGE_HEIGHT_CM = PAGE_HEIGHT_CM - 2 * PAGE_MARGIN_CM


class PdfConversionError(Exception):
    pass


def resolve_paths(markdown: Path, output: Path | None) -> tuple[Path, Path]:
    source = markdown.expanduser()
    try:
        source = source.resolve(strict=True)
    except OSError as exc:
        raise PdfConversionError(f"无法读取 Markdown 文件：{markdown}") from exc
    if not source.is_file() or source.suffix.lower() != ".md":
        raise PdfConversionError(f"输入必须是 Markdown 文件：{markdown}")

    if output is None:
        destination = source.with_suffix(".pdf")
    else:
        destination = output.expanduser()
        if not destination.is_absolute():
            destination = Path.cwd() / destination
        destination = Path(os.path.abspath(destination))

    if destination.suffix.lower() != ".pdf":
        raise PdfConversionError(f"PDF 输出路径必须使用 .pdf 扩展名：{destination}")
    if os.path.lexists(destination):
        raise PdfConversionError(f"输出文件已存在，不会覆盖：{destination}")
    if destination == source:
        raise PdfConversionError("PDF 输出路径不能与 Markdown 输入路径相同")
    if not destination.parent.is_dir():
        raise PdfConversionError(f"输出目录不存在：{destination.parent}")
    return source, destination


def _run_pandoc(arguments: list[str], cwd: Path, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["pandoc", *arguments],
            cwd=cwd,
            input=input_text,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise PdfConversionError(f"无法运行 Pandoc：{exc}") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise PdfConversionError(f"Pandoc 转换失败：{detail or result.returncode}")
    return result.stdout


def _image_nodes(value: object):
    if isinstance(value, dict):
        if value.get("t") == "Image":
            content = value.get("c")
            if isinstance(content, list) and len(content) >= 3:
                target = content[2]
                if isinstance(target, list) and target and isinstance(target[0], str):
                    yield value, target[0]
        for child in value.values():
            yield from _image_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _image_nodes(child)


def _resolve_image(source: Path, url: str) -> tuple[Path, tuple[int, int]]:
    target = urlsplit(url)
    if target.scheme or target.netloc or not target.path:
        raise PdfConversionError(f"仅支持相对本地图片：{url}")
    relative_path = Path(unquote(target.path))
    if relative_path.is_absolute():
        raise PdfConversionError(f"图片路径必须是相对路径：{url}")

    path = source.parent / relative_path
    try:
        with Image.open(path) as image:
            size = image.size
            image.verify()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PdfConversionError(f"图片缺失或无法读取：{path}") from exc
    return path, size


def _set_image_width(node: dict, width_cm: float) -> None:
    content = node["c"]
    attributes = content[0]
    if not isinstance(attributes, list) or len(attributes) < 3:
        return
    key_values = attributes[2]
    if not isinstance(key_values, list):
        return
    key_values[:] = [pair for pair in key_values if not isinstance(pair, list) or not pair or pair[0] != "width"]
    key_values.append(["width", f"{width_cm:.2f}cm"])


def _prepare_document(source: Path) -> str:
    ast_text = _run_pandoc(
        ["--from=markdown+tex_math_dollars", "--to=json", source.name],
        source.parent,
    )
    try:
        document = json.loads(ast_text)
    except json.JSONDecodeError as exc:
        raise PdfConversionError("Pandoc 未返回有效的 Markdown 结构") from exc
    if not isinstance(document, dict) or not isinstance(document.get("meta"), dict):
        raise PdfConversionError("Pandoc 返回了无效的 Markdown 结构")

    for node, url in _image_nodes(document):
        _, (pixel_width, pixel_height) = _resolve_image(source, url)
        width_cm = pixel_width * CM_PER_PIXEL
        height_cm = pixel_height * CM_PER_PIXEL
        scale = min(1, MAX_IMAGE_WIDTH_CM / width_cm, MAX_IMAGE_HEIGHT_CM / height_cm)
        if scale < 1:
            _set_image_width(node, width_cm * scale)

    document["meta"]["papersize"] = {"t": "MetaString", "c": "a4"}
    document["meta"]["margin"] = {
        "t": "MetaMap",
        "c": {
            "x": {"t": "MetaString", "c": f"{PAGE_MARGIN_CM:g}cm"},
            "y": {"t": "MetaString", "c": f"{PAGE_MARGIN_CM:g}cm"},
        },
    }
    return json.dumps(document, ensure_ascii=False)


def _require_renderers() -> None:
    missing = [name for name in ("pandoc", "typst") if shutil.which(name) is None]
    if missing:
        names = "、".join(missing)
        raise PdfConversionError(f"缺少本地渲染工具：{names}。请先运行 brew install pandoc typst")


def convert(markdown: Path, output: Path | None = None) -> Path:
    source, destination = resolve_paths(markdown, output)
    _require_renderers()
    document = _prepare_document(source)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".markdown-to-pdf-",
            suffix=".pdf",
            dir=destination.parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)

        _run_pandoc(
            [
                "--from=json",
                "--to=pdf",
                "--pdf-engine=typst",
                "--output",
                str(temporary_path),
            ],
            source.parent,
            document,
        )
        if not temporary_path.is_file() or not temporary_path.read_bytes().startswith(b"%PDF-"):
            raise PdfConversionError("渲染器未生成有效的 PDF")
        try:
            os.link(temporary_path, destination)
        except FileExistsError as exc:
            raise PdfConversionError(f"输出文件已存在，不会覆盖：{destination}") from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return destination


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将本项目生成的 Markdown 离线转换为可打印 PDF"
    )
    parser.add_argument("markdown", type=Path, help="Markdown 文件路径")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="PDF 输出路径（默认与 Markdown 同目录、同名）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        destination = convert(args.markdown, args.output)
    except (PdfConversionError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(f"已生成：{destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
