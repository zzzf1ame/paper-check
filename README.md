# paper-check

Deterministic pre-submission checks for research manuscripts, distilled from
real submission incidents:

1. **Fabricated or mismatched references.** A review draft contained a
   plausible-looking hallucinated DOI (`Hepatol Commun. 2026;10(4):e70412`)
   that neither Crossref nor the DOI registry recognized. Catching it before
   submission prevented an integrity violation.
2. **Invisible figure callouts.** A compiled PDF contained `(Ta-ble 2)` in
   the body text because TeX hyphenated the word across a line break. The
   publisher's automated technical check searched the PDF for `Table 2`,
   found only the caption, and bounced the paper for an "undefined
   reference".
3. **Citation & float ordering drift.** Manual edits across multi-file LaTeX
   manuscripts introduced undefined keys (`[?]`), stray literal `[12]`
   citations, and figures placed out of first-mention order.

`paper-check` (`v0.2.0`) automates all three verifications from the command
line and exposes a single unified gate (`pcheck audit`).

```bash
pip install git+https://github.com/zzzf1ame/paper-check
```

Requires Python 3.9+, `requests`, `pypdf`.

> **Agent skills companion** — [paper-check-skills](https://github.com/zzzf1ame/paper-check-skills)
> teaches AI agents (Claude Code / Codex / Gemini CLI / Antigravity) *when*
> to run these checks and how to handle the judgment calls. CLI + skills =
> the full gate.

---

## Subcommands

### 1. `pcheck refcheck` — verify every cited DOI exists and matches its title

```bash
pcheck refcheck -f references.bib --mailto you@example.org
pcheck refcheck -f references.bib --strict --json
pcheck refcheck 10.1038/nature14539 "https://doi.org/10.48550/arXiv.1706.03762 | Attention Is All You Need"
```

- **Control-DOI network self-check first:** aborts cleanly (exit `2`) when
  Crossref is unreachable so network outages never masquerade as fabricated
  references.
- **Multi-registry resolution:** queries URL-encoded Crossref first; on 404,
  queries `doi.org/doiRA` and **DataCite** (`api.datacite.org/dois`) so real
  arXiv, Zenodo, and ISTIC/CNKI DOIs are not falsely flagged as fabricated.
- **Missing-DOI visibility:** BibTeX entries without a `doi` field (or
  `doi.org` URL) are flagged as `NO_DOI` instead of being silently skipped.
- **HTML/CJK-aware title fuzzy matching + metadata echo** (`container`,
  `year`, `volume`, `issue`, `page`).

### 2. `pcheck floatcheck` — verify every Table/Figure/Algorithm in a compiled PDF

```bash
pcheck floatcheck manuscript.pdf
pcheck floatcheck manuscript.pdf --kinds Table,Figure --json
```

Handles singular and abbreviated labels (`Table`/`Tab.`, `Figure`/`Fig.`,
`Algorithm`/`Alg.`), subfigures (`Figure 2a`), plural/range callouts
(`Tables 1–3`, including `pdflatex` T1-encoded `\x15` en-dashes), IEEE
Roman-numeral captions (`TABLE I`), and soft-hyphen (`U+00AD`) line breaks.
Grades intact same-line callouts (`PASS`), cross-line intact breaks (`WARN`),
and hyphen-split references (`Ta-\nble 2`, `FAIL`), plus numbering gaps.

### 3. `pcheck texcheck` — audit LaTeX citation keys and float ordering

```bash
pcheck texcheck main.tex --bib references.bib
pcheck texcheck main.tex --bib references.bib --strict --json
```

Automatically expands `\input` / `\include` across multi-file manuscripts,
strips `%` comments (correctly preserving `\%` while stripping `\\% ...`),
supports both `natbib` (`\cite`, `\citep`, `\citet`) and `biblatex`
(`\parencite`, `\textcite`, `\autocite`), handles `cleveref` (`\cref`,
`\Cref`) and `subfigure`, ignores `@string`/`@preamble`/`@comment` in `.bib`
files, flags literal hand-typed `[12]` citations in prose, and checks
placement vs. first-mention order independently per float kind.

### 4. `pcheck audit` — unified pre-submission gate

```bash
pcheck audit --pdf manuscript.pdf --tex main.tex --bib references.bib --strict
pcheck audit --pdf manuscript.pdf --tex main.tex --bib references.bib --skip-network --json
```

Exit codes across commands: `0` all clear, `1` at least one `FAIL` (or
`WARN`/`NO_DOI` under `--strict`), `2` network/self-check failure or runtime
`ERROR`.

---

## Tests

```bash
python tests/run_tests.py           # full suite including live Crossref + DataCite e2e
python tests/run_tests.py --offline # offline unit + PDF + texcheck + audit tests
```

## License

MIT
