# paper-check

[![CI](https://github.com/zzzf1ame/paper-check/actions/workflows/ci.yml/badge.svg)](https://github.com/zzzf1ame/paper-check/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/zzzf1ame/paper-check)](https://github.com/zzzf1ame/paper-check/releases/latest)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)

Deterministic pre-submission verification for scholarly manuscripts — catching the mechanical and bibliographic defects that cause publisher technical-check bounces or integrity issues **before you submit**:

1. **Fabricated, missing, or mismatched DOIs.** Catches hallucinated DOIs, missing `doi` fields (`NO_DOI`), and valid DOIs attached to the wrong title — with `doi.org/doiRA` + **DataCite** fallback so real arXiv/Zenodo DOIs are never falsely flagged.
2. **Unsearchable PDF float callouts.** Catches hyphenated breaks like `(Ta-ble 2)` and cross-line label splits that make automated publisher checks bounce papers for "undefined references", while cleanly supporting `Fig.`, subfigures (`Fig. 1a`), `pdflatex` T1 en-dash ranges (`Tables 1--3`), and IEEE Roman numerals (`TABLE I`).
3. **Multi-file LaTeX & BibTeX drift.** Recursively traverses `\input`/`\include` trees to catch undefined keys, unused entries, literal hand-typed `[12]` citations, and same-kind float-order inversions across `natbib`, `biblatex`, `cleveref`, and `subfigure`.

> **Agent skills companion** — [paper-check-skills](https://github.com/zzzf1ame/paper-check-skills)
> provides 8 operational `SKILL.md` checklists for AI coding agents (Claude Code, Codex, Gemini CLI, Cursor, Antigravity). `paper-check` executes the deterministic checks; `paper-check-skills` guides semantic review and judgment calls.

---

## Quickstart

```bash
pip install git+https://github.com/zzzf1ame/paper-check
```

Run the full pre-submission gate in one command:

```bash
pcheck audit --pdf main.pdf --tex main.tex --bib references.bib --strict
```

Example output:

```text
paper-check unified audit
========================================================================
[ PASS] floatcheck   0 FAIL, 0 WARN
[ PASS] texcheck     0 FAIL, 0 WARN
[ PASS] refcheck     0 FAIL, 0 WARN, 0 NO_DOI, 0 ERROR
------------------------------------------------------------------------
overall: PASS (0 FAIL, 0 WARN, 0 NO_DOI, 0 ERROR)
```

Add `--skip-network` for sub-20 ms offline CI checks on pull requests, or `--json` for machine-readable reports. Requires Python 3.9+, `pypdf`, `requests`.

---

## Empirical Benchmarks

Evaluated across three reproducible benchmarks (100 live Crossref/DataCite BibTeX entries, 40 `pdflatex`-compiled PDFs across `article` / `twocolumn` / `IEEEtran` / `elsarticle`, and 40 multi-file LaTeX packages):

| Benchmark | Baseline ($F_1$ / FPR) | `paper-check v0.2.0` ($F_1$ / FPR) | Median Latency |
| :--- | :--- | :--- | :--- |
| **1. Multi-Registry DOI** (100 live BibTeX entries) | Crossref-Only: `0.353` / `40.0%`<br>Crossref + Title: `0.667` / `40.0%` | **`1.000` / `0.00%`** | `682 ms/entry` |
| **2. Compiled PDF Floats** (40 PDFs, 160 floats) | Naive Regex: `0.648` / `44.64%` | **`0.979` / `0.89%`** | `9.03 ms/PDF` |
| **3. Multi-File LaTeX** (40 packages, 160 checks) | Single-File Regex: `0.182` / `12.0%` | **`1.000` / `0.00%`** | `16.62 ms/pkg` |

![Empirical benchmark comparison of paper-check v0.2.0 against baselines](docs/benchmarks.png)

---

## Subcommands

### 1. `pcheck refcheck` — verify every cited DOI exists and matches its title

```bash
pcheck refcheck -f references.bib --mailto you@example.org
pcheck refcheck -f references.bib --strict --json
pcheck refcheck 10.1038/nature14539 "https://doi.org/10.48550/arXiv.1706.03762 | Attention Is All You Need"
```

- **Control-DOI network self-check first:** aborts cleanly (exit `2`) when Crossref is unreachable so network outages never masquerade as fabricated references.
- **Multi-registry resolution:** queries URL-encoded Crossref first; on HTTP 404, queries `doi.org/doiRA` and **DataCite** (`api.datacite.org/dois`) so valid arXiv, Zenodo, OSF, and Figshare DOIs pass cleanly.
- **Missing-DOI visibility:** BibTeX entries lacking a `doi` (or `doi.org` URL) are explicitly reported as `NO_DOI`.
- **HTML/MathML & CJK-aware title matching** with venue/year/volume metadata echo.

### 2. `pcheck floatcheck` — verify every Table/Figure/Algorithm in a compiled PDF

```bash
pcheck floatcheck manuscript.pdf
pcheck floatcheck manuscript.pdf --kinds Table,Figure --json
```

Handles abbreviated labels (`Tab.`, `Fig.`, `Alg.`), subfigures (`Fig. 1a`), plural/range callouts (`Tables 1–3`, including `pdflatex` T1-encoded `\x15` en-dashes), IEEE uppercase Roman numerals (`TABLE I`–`XX`), standalone multi-line captions, cross-page hyphen boundaries before top floats, and soft-hyphen (`U+00AD`) line breaks.

### 3. `pcheck texcheck` — audit multi-file LaTeX citations and float ordering

```bash
pcheck texcheck main.tex --bib references.bib
pcheck texcheck main.tex --bib references.bib --strict --json
```

Recursively expands `\input` / `\include` with cycle guards, strips `%` comments (preserving `\%` while stripping `\\% ...`), supports `natbib` and `biblatex`, handles `cleveref` multi-key lists and `subfigure` labels, ignores `@string`/`@preamble`/`@comment`, flags literal hand-typed numeric citations in prose, and checks placement vs. first-mention order independently per float kind.

### 4. `pcheck audit` — unified pre-submission gate

```bash
pcheck audit --pdf manuscript.pdf --tex main.tex --bib references.bib --strict
pcheck audit --pdf manuscript.pdf --tex main.tex --bib references.bib --skip-network --json
```

Exit codes across commands: `0` all clear, `1` at least one `FAIL` (or `WARN`/`NO_DOI` under `--strict`), `2` network/self-check outage or runtime `ERROR`.

---

## 中文简介

`paper-check` 是一款轻量、零黑盒的**学术论文投稿前自动核验工具**（Python CLI + 可导入库），用一条 `pcheck audit --strict` 同步检查三类最容易导致技术退修或学术不端风险的问题：

- **文献 DOI 真实性与标题核验（`refcheck`）**：联网自检防误报，支持 Crossref + `doiRA`/DataCite 双通道（arXiv、Zenodo 零误报），显式标出缺失 DOI 与标题张冠李戴的条目；
- **编译后 PDF 浮动体全文可检索性（`floatcheck`）**：精准识别断字 `(Ta-ble 2)`、漏引孤儿图表、缺表题与编号跳号，兼容 `Fig.`、`Tables 1–3` 范围及 IEEE 罗马数字 `TABLE I`；
- **多文件 LaTeX/BibTeX 静态审计（`texcheck`）**：递归展开 `\input`/`\include`，排查未定义/未使用引文、手写数字引用与同类型图表顺序倒置。

配合 [paper-check-skills](https://github.com/zzzf1ame/paper-check-skills) 可直接接入 Claude Code / Codex / Cursor / Antigravity 等 AI 编程代理，实现“生成与确定性核验解耦”。

---

## Tests

```bash
python tests/run_tests.py --offline # 30 offline unit, PDF, texcheck & audit tests
python tests/run_tests.py           # full suite including live Crossref + DataCite e2e
```

## License

MIT
