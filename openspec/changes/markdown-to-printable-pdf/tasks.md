# Tasks

## 1. Add the standalone converter

- [ ] 1.1 Add a Python CLI for one Markdown input, default and explicit PDF paths, and no-overwrite behavior; verify source/destination handling with focused unit tests.
- [ ] 1.2 Invoke Pandoc and Typst using local subprocess calls, resolve image resources from the Markdown directory, and stage output before publishing; verify missing-tool, missing-image, renderer-failure, and temporary-output cleanup cases with tests.

## 2. Verify print rendering and document use

- [ ] 2.1 Configure Pandoc/Typst for dollar-delimited LaTeX math, A4 portrait, print-safe margins, monochrome-friendly output, pagination, and proportional image fitting; render representative generated Markdown offline and verify formulas and figures appear in a valid PDF.
- [ ] 2.2 Document macOS tool installation and single-file conversion in README; verify the documented CLI invocation and output-path behavior.
