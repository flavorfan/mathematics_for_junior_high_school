# Markdown 转可打印 PDF：实现过程

本文总结代码侧实现，不展开 OpenSpec change 的提案与流转过程。转换器将本项目生成的 Markdown（包括 LaTeX 数学式和相对路径图片）离线排版为适合打印的 PDF。

## 1. 范围与选择

转换器是独立的单文件 Python CLI，不改动原有的图片转 Markdown 流程。每次处理一个 `.md` 文件，默认在源文件旁生成同名 PDF；也可指定输出路径。目标 PDF 使用 A4 纵向页面、2 cm 边距，不添加封面、页眉、页脚或页码；内容和图片均在本机处理。

排版采用本机安装的 **Pandoc + Typst**：Pandoc 解析 Markdown 和 LaTeX 数学语法，Typst 生成 PDF。这样复用现有 Markdown 语法，而不在 Python 项目中另行实现解析器或数学排版引擎。图片尺寸检查使用项目已有的 Pillow；没有增加 Python 运行时依赖。

## 2. 系统框图

```mermaid
flowchart LR
    User["使用者"] -->|"Markdown 路径、可选 --output"| Args

    subgraph Local["本机离线转换"]
        subgraph PythonCLI["Python CLI：markdown_to_pdf.py"]
            Args["参数与路径校验"]
            AssetCheck["图片路径、可读性与尺寸检查<br/>Pillow"]
            Prepare["更新 Pandoc AST<br/>A4、2 cm 边距、大图缩放"]
            Publish["校验临时 PDF<br/>无覆盖发布"]
            AssetCheck --> Prepare
        end
        Pandoc["Pandoc 命令行工具"]
        Typst["Typst PDF 引擎"]
        Temp["同目录临时 PDF"]
        Output["PDF 输出路径"]
    end

    Markdown["Markdown 文件"] --> Pandoc
    Images["相对路径本地图片<br/>例如 images/figure.png"] --> AssetCheck
    Args -->|"源文件路径"| Pandoc
    Pandoc -->|"Markdown → JSON AST"| AssetCheck
    Prepare -->|"修改后的 JSON AST"| Pandoc
    Pandoc -->|"生成 PDF"| Typst
    Typst --> Temp
    Temp --> Publish
    Publish --> Output
    Args -->|"输出路径"| Publish
```

- CLI 负责参数解析、输入输出路径、安全检查和错误提示；Pandoc 与 Typst 是本机启动的外部命令。Pandoc 分两次调用：先解析 Markdown，再将更新后的 JSON AST 渲染为 PDF。
- Markdown 先由 Pandoc 转成 JSON AST。Python 从 AST 中读取图片引用，验证本地资源，并调整超大图片的宽度。
- 修改后的 AST 再交给 Pandoc；Pandoc 使用 Typst 引擎完成分页和 PDF 输出。
- 渲染期间只读本地 Markdown 和图片，不使用在线公式服务，也不下载远程图片。

## 3. 核心实现

实现位于 [`markdown_to_pdf.py`](../markdown_to_pdf.py)，测试位于 [`tests/test_markdown_to_pdf.py`](../tests/test_markdown_to_pdf.py)。

### 3.1 命令行与路径安全

`build_parser()` 定义一个 Markdown 输入参数和可选的 `-o/--output` 参数。`resolve_paths()` 将输入路径规范化并确认它是 `.md` 文件；默认输出为源文件同目录、同名的 `.pdf`。指定的相对输出路径以运行命令时的工作目录为基准，输出目录必须已存在。

在启动渲染器前，程序检查 PDF 扩展名和目标是否已存在。已有目标会明确报错，不覆盖原文件；渲染完成后还会通过原子硬链接发布，避免渲染期间另一个进程创建了同名目标时发生覆盖。

### 3.2 解析 Markdown 并检查图片

`_prepare_document()` 通过 Pandoc 的 `markdown+tex_math_dollars` 输入格式解析 Markdown。这个扩展保留项目使用的 `$...$` 行内公式和 `$$...$$` 独立公式；JSON AST 作为 Python 与 Pandoc 后续排版步骤之间的数据接口。

`_image_nodes()` 递归找出 AST 中的图片节点。`_resolve_image()` 解析相对路径和 URL 编码文件名，并用 Pillow 打开、校验图片。绝对路径、远程图片、缺失文件或无法读取的图片都会报错，不会静默生成缺图的 PDF。

### 3.3 页面设置与大图缩放

页面尺寸和边距在 Pandoc AST metadata 中设置：A4 纵向，左右及上下各 2 cm。可打印区域据此为 `17 × 25.7 cm`。

程序按 `96 px/in` 将图片像素尺寸换算为厘米。图片超出可打印区域时，按宽度和高度两个约束计算缩放比例，并仅设置缩放后的宽度属性；Typst 保持图片长宽比。未超出页面的图片不被放大。

### 3.4 调用渲染器并安全发布

`_require_renderers()` 检查 `pandoc` 和 `typst` 是否在 `PATH` 中。`_run_pandoc()` 使用参数数组启动进程，不通过 shell 拼接命令；非零退出码会转成包含渲染器输出的错误信息。

`convert()` 在输出目录创建临时 PDF，让 Pandoc/Typst 渲染到该文件。程序检查结果具有 PDF 文件头后，通过 `os.link()` 以不覆盖的方式发布到目标位置，并在 `finally` 中删除临时文件。因此渲染失败不会留下看似成功的正式 PDF。

## 4. 使用方法

先安装 Python 项目依赖，并在 macOS 安装外部渲染工具：

```bash
uv sync
brew install pandoc typst
```

默认转换：

```bash
uv run python markdown_to_pdf.py output/A04.md
```

这会生成 `output/A04.pdf`。也可以显式指定输出路径：

```bash
uv run python markdown_to_pdf.py output/A04.md --output output/print-copy.pdf
```

PDF 转换不需要 Ollama；只要 Pandoc、Typst 和输入资源已安装/存在，转换过程可离线运行。Markdown 引用的 `images/` 目录需要与 Markdown 保持原有相对位置。目标 PDF 已存在时，命令会报错；指定的输出目录须预先创建。

## 5. 测试与限制

运行项目全部测试：

```bash
uv run python -m unittest discover -s tests
```

测试覆盖默认及显式输出路径、防覆盖、缺失或不可读图片、远程图片拒绝、渲染错误和临时文件清理、大图缩放 metadata，以及实际生成 PDF 的集成流程。集成测试使用仓库中的 `output/A07.md` 和本地图片，在 Pandoc、Typst 可用时验证 PDF 文件结构、页面对象和图片对象。

此转换器针对本项目生成的 Markdown；不支持批量输入或远程资源。不同 LaTeX 命令在 Typst 中的呈现可能与其他预览器略有差异，重要试卷仍应打开 PDF，逐页检查公式、图片、缩放和分页。
