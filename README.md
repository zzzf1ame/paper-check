# paper-check

Pre-submission checks for research manuscripts, distilled from two real
submission incidents:

1. **Fabricated references.** A review draft contained a hallucinated DOI
   (`Hepatol Commun. 2026;10(4):e70412`) that looked perfectly plausible —
   Crossref and the DOI registry confirmed it did not exist. Catching it
   before submission avoided what would have been classified as research
   misconduct.
2. **Invisible figure callouts.** A compiled PDF contained `(Ta-ble 2)` in
   the body text because TeX hyphenated the word across a line break. The
   publisher's automated technical check searched the PDF for `Table 2`,
   found only the caption, and bounced the paper for an "undefined
   reference".

`paper-check` automates both verifications from the command line.

```bash
pip install git+https://github.com/zzzf1ame/paper-check
```

Requires Python 3.9+, `requests`, `pypdf`.

> **Agent skills companion** — [paper-check-skills](https://github.com/zzzf1ame/paper-check-skills)
> teaches AI agents (Claude Code / Codex / Gemini CLI) *when* to run these
> checks and how to handle the judgment calls. CLI + skills = the full gate.

---

## `pcheck refcheck` — verify every cited DOI exists

```bash
# check a plain list (one DOI or doi.org URL per line, optionally "<DOI> | <claimed title>")
pcheck refcheck -f refs.txt

# check a BibTeX file (doi/url and title fields are read per entry; missing DOIs are flagged as NO_DOI)
pcheck refcheck -f references.bib --mailto you@example.org

# strict gate (also exit 1 on WARN or NO_DOI)
pcheck refcheck -f references.bib --strict --json

# quick one-off (bare DOI, doi: prefix, or https://doi.org/ URL)
pcheck refcheck 10.1038/nature14539 "https://doi.org/10.48550/arXiv.1706.03762 | Attention Is All You Need"
```

What it does:

- **Network self-check first.** A known-good control DOI is fetched before
  anything else. If that fails, the network path to Crossref is down and
  the run aborts — so a dead Wi-Fi never masquerades as "fabricated
  reference".
- **Existence check with non-Crossref fallback.** Queries
  `api.crossref.org/works/{doi}` (URL-encoded) first. On 404, checks the
  official DOI Foundation Registration Agency API (`doi.org/doiRA`) and
  queries **DataCite** (`api.datacite.org/dois`) for DataCite DOIs (such as
  arXiv and Zenodo). Valid DOIs in other registries (e.g. ISTIC/CNKI/JaLC)
  are recognized as existing rather than falsely marked fabricated; only
  DOIs absent from both Crossref and `doiRA` become `FAIL`.
- **Missing-DOI visibility.** BibTeX entries without a `doi` field (and
  without a `doi.org` URL fallback) are reported as `NO_DOI` instead of
  being silently skipped.
- **Title cross-check.** If you supply the title you *believe* the DOI
  points to (after `|` in a text list, or the `title` field in BibTeX), it
  is fuzzy-matched against the returned title (ignoring HTML markup and
  handling CJK characters). A low score triggers `WARN`.
- **Metadata echo.** Registry, container title, year, volume/issue, and
  page numbers are printed (and emitted in `--json`) so you can catch
  journal-name and publication-year transcription errors.

Exit codes: `0` all clear, `1` at least one `FAIL` (or `WARN`/`NO_DOI` with
`--strict`), `2` network self-check failure or runtime `ERROR`.

---

## `pcheck floatcheck` — every Table/Figure must be cited *and* searchable

```bash
pcheck floatcheck manuscript.pdf
pcheck floatcheck manuscript.pdf --kinds Table,Figure
pcheck floatcheck manuscript.pdf --json > float_report.json
```

For each float number (`Table`/`Tab.`, `Figure`/`Fig.`, `Algorithm`/`Alg.`,
including subfigures like `Figure 2a` and plural/range citations like
`Tables 1–3`) it checks three independent things:

| check | meaning |
|---|---|
| **caption** | a caption line exists (`Table 2:`, `Fig. 2.`, `Table 2 —`, or standalone `Table 2`) |
| **callout** | at least one body-text reference exists outside the caption |
| **searchable** | an intact body callout occurs within a single line of the raw extracted text — what a reviewer's Ctrl+F actually sees |

Searchability is graded: a reference broken only across a line break
(`Table\n2`) is a `WARN` (some viewers still find it); a reference that
survives only after re-joining hyphenated words (`Ta-\nble 2`, including
soft hyphens) is a `FAIL`, because publishers' scripts and most PDF
searchers cannot see it at all. Numbering gaps (Figures 1 and 3 but no 2)
are flagged as well.

---

## Scope & limitations

- `refcheck` verifies Crossref and DataCite DOIs with title matching, and
  confirms existence for other DOI registration agencies (e.g. ISTIC, CNKI,
  JaLC, mEDRA) via `doi.org/doiRA`. For non-Crossref/DataCite DOIs where
  title metadata is not returned, verify the title and fields manually on
  the journal landing page.
- `floatcheck` depends on the text layer of your PDF. Scanned pages, Roman
  numerals (`TABLE I`), supplementary prefixes (`Table S1`), non-English
  labels (`表 1`, `图 1`), or tightly packed two-column layouts may extract
  imperfectly; treat `WARN`s as prompts to spot-check directly.

## 中文说明

`paper-check` 是一个投稿前自查工具，包含两个子命令：

- `pcheck refcheck`：批量核验参考文献 DOI 是否真实存在——先查 Crossref，404 时再通过官方 `doi.org/doiRA` 与 DataCite 兜底（避免把 arXiv、Zenodo、ISTIC/中文期刊等非 Crossref DOI 误判为伪造），并把标题与返回元数据做模糊比对；BibTeX 中缺少 `doi` 字段的条目会显式标为 `NO_DOI` 而不再静默跳过。请求前先测一条已知真实 DOI 做对照组，断网时直接中止。加 `--strict` 可将标题不匹配（`WARN`）和缺失 DOI（`NO_DOI`）也纳入非零退出门禁。
- `pcheck floatcheck`：模拟出版方技术检查的全文检索——检查编译后的 PDF 里每个 Table/Figure/Algorithm（兼容 `Fig. 1`、`Figure 2a`、`Tables 1–3` 等常见写法）是否有图注、是否在正文被引用、以及能否在原始单行文本中被检索到（仅在连字符拼接后才出现的 `Ta-ble 2` 判 `FAIL`）。

## Tests

```bash
python tests/run_tests.py           # includes live Crossref + DataCite e2e checks
python tests/run_tests.py --offline # pure-logic + PDF tests only
```

## License

MIT
