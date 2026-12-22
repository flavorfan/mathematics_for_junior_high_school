# 试题图片转 Markdown

使用本机 Ollama 视觉模型识别题目文字和数学公式，将图形从原图裁剪为独立图片，再按原顺序组合成 Markdown。识别结果必须人工校对。

## 准备

需要 uv、Python 3.12–3.14 和 Ollama。安装依赖：

```bash
uv sync
```

启动 Ollama 服务（如果尚未启动），并下载默认视觉模型（约 6.2 GB）：

```bash
ollama serve
# 在另一个终端执行：
ollama pull qwen3-vl:8b-instruct
```

已有其他 Ollama 视觉模型时，也可以通过 `--model` 指定；纯文本模型不能处理图片。默认仅连接本机 Ollama，图片不发送到云端；如修改 `--host`，图片将发送到指定服务。

## 使用

```bash
uv run python exam_to_markdown.py A04.jpg
```

默认生成 `output/A04.md` 和 `output/images/A04-figure-1.png` 等文件。不覆盖已有输出；重新生成时使用不同的 `-o` 目录，或先自行处理旧文件。

自动裁图会在模型预测的范围外保留余量，仍可能不准确，必须检查坐标轴文字是否完整，以及是否包含无关内容。程序会打印每张图的实际像素坐标，坐标以图片经 EXIF 方向校正后的左上角为原点，格式为左、上、右、下。可用以下方式重新生成并手动指定范围：

```bash
uv run python exam_to_markdown.py A04.jpg -o corrected --box 40,300,410,530
```

若有多张图，按图形出现顺序为每张图各指定一次 `--box`。若模型漏掉整张图，需要人工添加裁图及 Markdown 引用，或尝试其他视觉模型。

## 导出可打印 PDF

PDF 转换需要本机安装 Pandoc 和 Typst（macOS 可用 Homebrew 安装），不需要联网：

```bash
brew install pandoc typst
```

转换一个本项目生成的 Markdown 文件：

```bash
uv run python markdown_to_pdf.py output/A04.md
```

默认在 Markdown 同目录生成同名 PDF（例如 `output/A04.pdf`）。也可以指定输出路径；相对路径以当前工作目录为准：

```bash
uv run python markdown_to_pdf.py output/A04.md --output output/print-copy.pdf
```

每次只转换一个 `.md` 文件。PDF 为 A4 纵向，公式由本机 Typst 排版；Markdown 引用的相对本地图片会一并输出，请保持 `images/` 目录与 Markdown 一起移动。图片缺失、无法读取或引用远程图片时，转换会报错。已有 PDF 不会被覆盖；指定输出目录必须预先存在。

## 打印与校对

打印或分享 PDF 前，请打开生成的 PDF，检查题干、选项、公式、图片边缘、缩放和分页是否与原图一致。也可以继续使用支持 `$...$` 和 `$$...$$` 的 Markdown 预览器查看原始 Markdown。请将 Markdown 和 `images` 目录一起移动。

运行测试：

```bash
uv run python -m unittest discover -s tests
```
