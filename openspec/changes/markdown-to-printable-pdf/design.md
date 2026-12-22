# Design

## Context

See proposal.md for motivation and specs/markdown-pdf-export/spec.md for user-visible behavior. The existing Python CLI writes Markdown with dollar-delimited LaTeX math and relative `images/` references. The supported conversion target is macOS, and the user accepts locally installed renderer tools.

## Goals / Non-Goals

**Goals:**
- Keep the converter as a small Python CLI that can be run independently of image recognition.
- Resolve figures relative to the input Markdown file and make all rendering happen locally.
- Surface missing tools and rendering errors without leaving a partial PDF at the requested destination.

**Non-Goals:**
- Bundle or automatically install system rendering tools.
- Support arbitrary Markdown extensions, remote assets, or non-macOS platforms.
- Change the image-to-Markdown workflow or add print-page decorations.

## Decisions

### Use Pandoc with its Typst PDF engine

The CLI will invoke Pandoc to parse the project's Markdown, enable its dollar-delimited TeX math syntax, and produce PDF through the Typst engine. Pandoc handles Markdown and math conversion; Typst handles page layout, math typesetting, and PDF output. Both tools are installed locally (documented with Homebrew) and are invoked without network resources.

This avoids implementing a Markdown parser or bundling a large rendering engine in the Python environment. A pure-Python renderer was considered, but it would require additional Markdown/math integration and could make formula fidelity harder to verify. A browser-backed renderer was also considered, but adds browser/runtime complexity for a command-line task that can be served by the local document toolchain.

### Keep the CLI as an input/output boundary

The CLI will validate the source and destination, invoke the renderer with argument-safe subprocess calls, and report renderer failures. Relative image references will resolve from the source Markdown directory, regardless of the caller's current working directory. The renderer output will be staged in a temporary file and published to the final path only after successful conversion; an existing destination will never be replaced.

### Treat offline operation as a hard constraint

The invocation will not enable remote math services or fetch remote images. The Markdown emitted by the project uses local relative image paths, so missing or unreadable resources must fail conversion rather than silently omit content.

### Use a restrained print stylesheet

Configure the PDF for A4 portrait with print-safe margins, monochrome-friendly styling, natural document flow, and proportional image fitting. Do not inject a title page, header, footer, or page numbers.

## Architecture

```text
[User]
   |
   | run one-file conversion
   v
[Python PDF CLI] ---------> [Markdown + relative images/]
   |                                  |
   | invoke locally                  | parse content/resources
   v                                  v
[Pandoc Markdown converter] ------> [Typst PDF engine]
                                            |
                                            v
                                 [PDF at requested path]
```

- The user invokes a standalone Python command; image recognition is not part of this flow.
- The CLI owns input/output validation, source-relative asset resolution, and actionable error reporting.
- Pandoc parses the existing Markdown and math syntax; Typst lays out pages and writes the PDF.
- Source, referenced images, binaries, and output remain local; network access is not part of conversion.
- The diagram assumes Pandoc and Typst are installed and discoverable in `PATH`; the command must report a clear installation error if either is unavailable.

## Risks / Trade-offs

- **[External tools must be installed and kept compatible]** → Document the macOS installation and verify the required binaries before conversion.
- **[Pandoc/Typst may not render every LaTeX command or image identically to a Markdown previewer]** → Add representative fixtures based on generated Markdown and verify formulas, figures, pagination, and offline operation before release.
- **[Tool failure could leave incomplete output]** → Render to a temporary file and only publish it after successful completion.

## Migration Plan

No existing command or Markdown output changes. Users install the documented macOS rendering tools and invoke the new converter when they need a PDF. Rollback consists of removing the converter and its usage documentation; the existing image-to-Markdown flow remains usable.
