# 试题图片转 Markdown：实现过程

## 1. 目标与范围

将一道数学题的照片转换为便于编辑和打印的 Markdown：

- 将题干和选项识别为文字；数学表达式使用 Markdown 中的 LaTeX 数学语法。
- 将题目中的图形从原图裁剪为独立图片，并在对应位置引用。
- 按原图的阅读顺序组合内容，不解题、不添加答案。
- 使用本地 Ollama 视觉模型，生成后由人对照原图校对。

当前实现是**单张图片的命令行工具**。它生成 Markdown 和图片，不直接生成 PDF，也不提供图形界面或批量处理。

## 2. 方案对比与选择

| 方案 | 实现方式 | 优点 | 局限 |
| --- | --- | --- | --- |
| 人工辅助 OCR | OCR 提取文字，人工处理公式、裁图和排版 | 可控，少量题目容易校正 | 操作量随题量增长 |
| 多模态 AI | 一个视觉模型识别文字、公式、图形位置和顺序；程序负责裁图与组装 | 实现链路相对集中，能处理文字和图形混合内容 | 可能漏字、改写、漏图或定位不准，必须校对 |
| 传统 OCR 与版面分析 | 分别使用文字识别、公式识别和版面检测组件 | 各环节可以分别优化，也可本地部署 | 组件较多，跨组件的阅读顺序和公式拼接较复杂 |
| 混合方案 | 结合 OCR、多模态模型、版面检测和人工复核 | 可按不同题型组合能力 | 系统复杂度、维护和调试成本更高 |

最终选择**本地多模态 AI + 程序裁图 + 人工校对**：视觉模型一次输出有顺序的文字和图形信息，程序复用原始图像裁剪，避免重新绘图；Ollama 本地运行符合本地处理的需求。选择该方案并不意味着模型输出一定正确，尤其是坐标与公式仍需人工核验。

## 3. 系统原理图

```mermaid
flowchart LR
    A["试题原图"] --> B["方向校正和图像编码"]
    B --> C["本地多模态模型<br/>识别文字、公式和图形位置"]
    C --> D["有序内容块<br/>文字块 / 图形块"]
    D --> E["文字格式化"]
    D --> F["相对坐标转像素坐标"]
    B --> G["从原图裁剪图形"]
    F --> G
    E --> H["按内容块顺序生成 Markdown"]
    G --> I["独立 PNG 图形"]
    I --> H
    H --> J["人工校对"]
    J --> K["支持数学公式的预览器"]
    K --> L["打印或导出 PDF"]
```

图形来自原图裁剪，模型负责预测位置，不负责重新绘制。打印或导出 PDF 是用户在预览器中执行的后续步骤。

## 4. 系统框图

```mermaid
flowchart TB
    User["使用者"]
    subgraph Local["本机"]
        UV["uv<br/>项目环境与依赖"]
        CLI["exam_to_markdown.py<br/>命令行入口和转换流程"]
        Pillow["Pillow<br/>方向校正、图像编码和裁剪"]
        Files["文件系统<br/>输入图片、Markdown、PNG"]
        Ollama["Ollama 本地服务<br/>/api/chat"]
        Model["qwen3-vl:8b-instruct<br/>视觉模型"]
        Preview["支持数学公式的 Markdown 预览器"]
    end
    User -->|"uv run / 参数"| UV
    UV --> CLI
    CLI -->|"读取图片、写入结果"| Files
    CLI --> Pillow
    CLI -->|"图像和结构化输出请求"| Ollama
    Ollama --> Model
    Model --> Ollama
    Ollama -->|"JSON 内容块"| CLI
    User -->|"检查和打印"| Preview
    Files -->|"Markdown 和图片"| Preview
```

默认服务地址为 `http://127.0.0.1:11434`。若通过 `--host` 指定其他服务，图片会发送至该地址，不再保证仅在本机处理。

## 5. 最终实现路径

### 5.1 建立本地环境

项目通过 [`pyproject.toml`](../pyproject.toml) 声明 Python 3.12 至 3.14 和 Pillow 依赖，使用 uv 创建和同步本地环境：

```bash
uv sync
```

准备 Ollama 服务及视觉模型：

```bash
ollama serve
# 在另一个终端执行
ollama pull qwen3-vl:8b-instruct
```

默认模型约 6.2 GB。程序使用 Python 标准库的 HTTP 客户端访问 Ollama，Pillow 负责图像处理。

### 5.2 定义模型输出

在 [`exam_to_markdown.py`](../exam_to_markdown.py) 中，通过 `PROMPT` 和 `SCHEMA` 要求模型按阅读顺序返回 `blocks`。示意结构如下，文字和坐标仅用于说明：

```json
{
  "blocks": [
    {"type": "text", "text": "题干及公式 $x^2$。", "box": []},
    {"type": "figure", "text": "题目图形", "box": [100, 200, 500, 800]},
    {"type": "text", "text": "A. 选项一\nB. 选项二", "box": []}
  ]
}
```

- `text` 块中的 `text` 是 Markdown 内容，提示词要求不解题、不修正原文。
- `figure` 块中的 `text` 是图片说明，`box` 为 `[左, 上, 右, 下]`。
- 图形坐标相对于完整图片，左上角为 `[0, 0]`、右下角为 `[1000, 1000]`；这不是像素坐标。
- 提示词要求图形框包含坐标轴、刻度和标注，文字与图形按原图顺序分块。模型实际是否遵守仍需检查。

### 5.3 实现识别与数据校验

`main()` 使用 `argparse` 读取图片路径、输出目录、模型、服务地址和可重复的 `--box`，再调用 `convert()`：

1. 检查目标 Markdown 是否已存在，避免直接覆盖。
2. 使用 Pillow 打开图片，按 EXIF 信息校正方向并转为 RGB。
3. `recognize()` 将图片编码为 PNG、再进行 Base64 编码，与提示词和 JSON Schema 一起发送到 Ollama 的 `/api/chat`。请求设置非流式返回和 `temperature: 0`。
4. 解析模型响应中的 `message.content` 为 JSON。`validate_blocks()` 检查内容块类型、字段类型、非空文字和图形坐标范围与顺序。
5. HTTP 错误、连接失败、JSON 解析失败及数据校验失败会报告错误，不会作为成功结果输出。

结构校验只能验证格式与范围，**不能证明文字、公式、阅读顺序和图形范围与原图一致**。

### 5.4 计算坐标并裁图

`convert()` 遍历模型返回的图形块，以校正方向后的图片尺寸 `width × height` 转换坐标：

```text
左 = max(0, floor(left × width / 1000) - 8)
上 = max(0, floor(top × height / 1000) - 8)
右 = min(width, ceil(right × width / 1000) + max(8, floor(width / 10)))
下 = min(height, ceil(bottom × height / 1000) + 8)
```

程序使用 Pillow 的 `crop()` 从原图裁剪并保存为 PNG。上下和左侧保留 8 像素余量；右侧保留至少 8 像素或图像宽度的十分之一，以减少右侧标注被截断的情况。最终坐标限制在图片边界内；余量也可能引入无关内容，仍须人工检查。

如果模型预测的框面积达到整图的 80% 或以上，程序会输出警告，但仍会继续生成结果。每张图的实际像素裁剪坐标会打印到终端。

### 5.5 组装和打印

- `format_text()` 将识别到的 A–H 选项格式化为适合 Markdown 的独立行。
- 图形使用相对路径插入，例如 `![题目图形](images/A04-figure-1.png)`；含特殊字符的图片文件名进行 URL 编码。
- 各文字块与图形块按模型给出的顺序写入 Markdown；图片及 Markdown 目标文件存在时不会覆盖。
- 打开结果后，使用支持 `$...$` 和 `$$...$$` 的 Markdown 预览器，人工校对后打印或导出 PDF。

## 6. 泳道交互图

以下用 Mermaid 时序图的参与者列表示泳道，展示系统间调用与反馈：

```mermaid
sequenceDiagram
    actor U as 使用者
    participant C as 命令行程序
    participant P as Pillow
    participant O as Ollama 服务
    participant M as 视觉模型
    participant F as 文件系统
    participant V as Markdown 预览器

    U->>C: uv run python exam_to_markdown.py 图片路径
    C->>F: 检查目标 Markdown、读取原图
    C->>P: 按 EXIF 校正方向并转为 RGB
    P-->>C: 校正后的图片
    C->>O: POST /api/chat（PNG Base64、提示词、Schema）
    O->>M: 执行多模态识别
    M-->>O: 有序文字块、图形块及坐标
    O-->>C: 结构化响应
    C->>C: 解析和校验内容块
    alt 检测到图形
        loop 每张图
            C->>C: 相对坐标转像素坐标，或采用 --box
            C->>P: 按像素坐标裁剪原图
            P-->>C: 裁剪后的图形
            C->>F: 保存 PNG
        end
    end
    C->>C: 格式化文字并按顺序组装
    C->>F: 保存 Markdown
    C-->>U: 显示输出路径及裁图坐标
    U->>V: 打开并对照原图校对
    V->>F: 读取 Markdown 和图片
    U->>V: 检查分页，打印或导出 PDF
```

## 7. 使用与人工修正

在项目目录下执行：

```bash
uv run python exam_to_markdown.py A04.jpg
```

默认输出：

```text
output/
├── A04.md
└── images/
    └── A04-figure-1.png
```

如果裁剪范围不正确，可在新的输出目录重新运行，并指定校正方向后的**像素坐标**：

```bash
uv run python exam_to_markdown.py A04.jpg -o corrected --box 74,434,604,775
```

`--box` 会替代本次识别出的图形坐标，但命令仍会重新调用模型；多图时须按模型返回的图形顺序为每张图各提供一个 `--box`。如果模型完全漏掉图形，不能仅依靠 `--box` 添加图形，需要人工添加裁图与引用，或尝试其他视觉模型。重新运行可能得到不同结果，仍须校对。

## 8. 验证结果与限制

### 已验证

- 使用默认模型对 [`A04.jpg`](../A04.jpg) 实际执行过完整流程，生成了 [Markdown](../output/A04.md) 和[裁剪图形](../output/images/A04-figure-1.png)。检查过样例中题干、选项、图形顺序及裁图坐标轴文字。
- 执行 `uv run python -m unittest discover -s tests -v`，5 项测试通过。测试覆盖内容块顺序和裁图、选项换行、手动坐标与防覆盖、非法坐标和无图形题目。测试通过模拟识别结果验证程序逻辑，并不测试模型识别准确率。

### 使用限制

- 当前模型输出可能漏字、误识公式、改变原文、漏图或误判坐标；校验格式不等于验证识别正确。
- 提示词要求公式使用 LaTeX，但没有对复杂公式的识别准确率或打印效果做全面验证。
- 程序不自动校正倾斜、修复低清晰度图片、人工框选图形或直接生成 PDF。
- 复制或移动结果时需同时保留 Markdown 与 `images` 目录的相对位置。
