# paper-check

Pre-submission checks for research manuscripts, distilled from two real
submission incidents:

1. **Fabricated references.** A review draft contained a hallucinated DOI
   (`Hepatol Commun. 2026;10(4):e70412`) that looked perfectly plausible —
   Crossref returned *Resource not found*. Catching it before submission
   avoided what would have been classified as research misconduct.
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
# check a plain list (one DOI per line, optionally "<DOI> | <claimed title>")
pcheck refcheck -f refs.txt

# check a BibTeX file (doi and title fields are read per entry)
pcheck refcheck -f references.bib --mailto you@example.org

# quick one-off
pcheck refcheck 10.1038/nature14539 "10.1002/hep4.70412"
```

What it does:

- **Network self-check first.** A known-good control DOI is fetched before
  anything else. If that fails, the network path to Crossref is down and
  the run aborts — so a dead Wi-Fi never masquerades as "fabricated
  reference".
- **Existence check** against `api.crossref.org/works/{doi}` (404 → FAIL).
- **Title cross-check.** If you supply the title you *believe* the DOI
  points to (after `|` in a text list, or the `title` field in BibTeX), it
  is fuzzy-matched against the title Crossref returns. A low score means
  the DOI and your citation text disagree — the classic signature of a
  copy-pasted or hallucinated reference.
- **Metadata echo.** Container title and year from Crossref are printed so
  you can eyeball journal-name and publication-year transcription errors
  (two classic citation typos that pure existence checks miss).

Example output:

```
[ PASS] 10.1038/nature14539
        Crossref: Nature | 2015
        title: Deep learning
        exists; title matches

[ WARN] 10.1038/nature14539
        DOI exists but the claimed title does not match (similarity 0.13 < 0.60);
        the citation text may belong to another paper

[ FAIL] 10.1002/hep4.70412
        not found in Crossref - likely a fabricated or mistyped DOI

summary: 4 checked, 2 FAIL, 1 WARN
```

Exit codes: `0` all clear, `1` at least one FAIL, `2` network/self-check
failure.

---

## `pcheck floatcheck` — every Table/Figure must be cited *and* searchable

```bash
pcheck floatcheck manuscript.pdf
pcheck floatcheck manuscript.pdf --kinds Table,Figure
pcheck floatcheck manuscript.pdf --json > float_report.json
```

For each float number it checks three independent things:

| check | meaning |
|---|---|
| **caption** | a line starting with `Table 2:` / `Figure 2.` exists |
| **callout** | the number occurs at least twice (caption + in-text reference) |
| **searchable** | the exact string `Table 2` occurs within a single line of the extracted text — what a reviewer's Ctrl+F actually sees |

Searchability is graded: a reference broken only across a line break is a
`WARN` (some viewers still find it); a reference that survives only after
re-joining hyphenated words (`Ta-ble 2`) is a `FAIL`, because publishers'
scripts and most PDF searchers cannot see it at all. Numbering gaps
(Figures 1 and 3 but no 2) are flagged as well.

Example output:

```
[ PASS] Table 1   caption [ok]   callouts 2   searchable [ok]
[ FAIL] Table 2   caption [ok]   callouts 2   searchable [--]
        every 'Table 2' occurrence is broken across lines (hyphenated);
        a full-text search for 'Table 2' will miss it
[ FAIL] Figure 3  caption [ok]   callouts 1   searchable [--]
        only 1 occurrence(s) - no in-text callout
[ WARN] Figure: Figure numbering has gaps; missing: 2

summary: 2 FAIL, 1 WARN
```

---

## Scope & limitations

- `refcheck` relies on Crossref. Most journal DOIs (including many Chinese
  journals such as `10.7507/...` prefixes) are indexed, but some
  non-Crossref registries (DataCite-only, some preprint servers) are not
  covered.
- `floatcheck` depends on the text layer of your PDF. Scanned pages or
  exotic two-column layouts may extract imperfectly; treat its `WARN`s as
  prompts to look yourself. Its strongest signal — hyphenated references —
  is reliable and worth fixing unconditionally.
- Caption detection assumes the common `Table 2:` / `Table 2.` caption
  style.

## 中文说明

`paper-check` 是一个投稿前自查工具，包含两个子命令：

- `pcheck refcheck`：批量核验参考文献 DOI 是否真实存在（Crossref），
  并把你引用时写的标题与 Crossref 返回的标题做模糊比对——DOI 存在但
  标题对不上，多半是张冠李戴或幻觉引文。请求前会先访问一条已知真实
  DOI 做"对照组"，网络不通时直接中止，绝不把断网误报成"伪造文献"。
- `pcheck floatcheck`：模拟出版方技术检查的全文检索——检查编译后的
  PDF 里每个 Table/Figure 是否有图注、是否在正文中被引用、以及
  `Table 2` 这个字符串能否在一行内被检索到（TeX 把词断开成
  `Ta-ble 2` 时，审稿人和排版检查脚本都搜不到，会以"未定义引用"退稿）。

## Tests

```bash
python tests/run_tests.py           # includes a live Crossref e2e check
python tests/run_tests.py --offline # pure-logic tests only
```

## License

MIT
