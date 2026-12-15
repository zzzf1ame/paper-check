"""``pcheck refcheck`` — verify that every cited DOI actually exists.

Design notes
------------
* Accepts DOIs from positional args, a plain-text file (one per line), or a
  BibTeX file (``doi``/``title`` fields are extracted per entry).
* A line may carry a claimed title after ``|`` (plain text) or rely on the
  ``title = {...}`` field (BibTeX). When a claimed title is present it is
  fuzzy-matched against the title returned for that DOI: a low score means
  the DOI and the citation text disagree — the classic signature of a
  fabricated or badly transcribed reference.
* BibTeX entries without a ``doi`` field are reported explicitly as ``NO_DOI``
  rather than silently skipped, so unverified references cannot slip through.
* Before checking anything, a control DOI is fetched. If even that fails,
  the network path is broken and the run aborts instead of emitting false
  "not found" failures.
"""

import difflib
import html
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from .crossref import CrossrefClient, is_doi_like, normalize_doi


# ----------------------------------------------------------------------
# Input collection
# ----------------------------------------------------------------------

def _clean_line(line: str) -> Optional[Dict[str, str]]:
    """Parse one reference line: ``<DOI>[ | <claimed title>]``."""
    line = line.strip()
    if not line or line.startswith("#") or line.startswith("%"):
        return None
    if "|" in line:
        doi_part, title_part = line.split("|", 1)
        return {"doi": normalize_doi(doi_part), "claimed_title": title_part.strip()}
    return {"doi": normalize_doi(line), "claimed_title": ""}


def _clean_latex_title(value: str) -> str:
    """Strip common LaTeX markup from a BibTeX title for fuzzy matching."""
    title = re.sub(r"\\[a-zA-Z]+\*?\s*\{?", " ", value)
    title = re.sub(r"[{}]", "", title)
    title = re.sub(r"\s+", " ", title).strip()
    return title


def _skip_ws(text: str, pos: int) -> int:
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    return pos


def _read_balanced(text: str, pos: int, open_ch: str, close_ch: str) -> Tuple[str, int]:
    """Read balanced ``{...}`` or ``(...)`` starting AT *open_ch*."""
    n = len(text)
    assert pos < n and text[pos] == open_ch
    depth = 1
    pos += 1
    start = pos
    while pos < n and depth > 0:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start:pos], pos + 1
        pos += 1
    return text[start:pos], pos


def _read_quoted(text: str, pos: int, quote: str) -> Tuple[str, int]:
    """Read ``"..."`` or ``'...'`` starting AT *quote*, respecting escapes and braces."""
    n = len(text)
    assert pos < n and text[pos] == quote
    pos += 1
    start = pos
    brace_depth = 0
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == "{":
            brace_depth += 1
        elif ch == "}" and brace_depth > 0:
            brace_depth -= 1
        elif ch == quote and brace_depth == 0:
            return text[start:pos], pos + 1
        pos += 1
    return text[start:pos], pos


def _parse_bib_fields(body: str) -> Dict[str, str]:
    """Parse top-level ``name = value`` fields inside a BibTeX entry body."""
    fields: Dict[str, str] = {}
    n = len(body)
    pos = 0
    while pos < n:
        pos = _skip_ws(body, pos)
        if pos >= n:
            break
        if body[pos] == ",":
            pos += 1
            continue
        name_start = pos
        while pos < n and (body[pos].isalnum() or body[pos] in "_-"):
            pos += 1
        name = body[name_start:pos].lower()
        pos = _skip_ws(body, pos)
        if not name or pos >= n or body[pos] != "=":
            # Skip to next comma or end of entry if malformed
            while pos < n and body[pos] != ",":
                pos += 1
            pos += 1
            continue
        pos += 1  # consume '='

        parts: List[str] = []
        while pos < n:
            pos = _skip_ws(body, pos)
            if pos >= n:
                break
            ch = body[pos]
            if ch == "{":
                val, pos = _read_balanced(body, pos, "{", "}")
                parts.append(val)
            elif ch in ('"', "'"):
                val, pos = _read_quoted(body, pos, ch)
                parts.append(val)
            else:
                tok_start = pos
                while pos < n and body[pos] not in ",#\r\n":
                    pos += 1
                parts.append(body[tok_start:pos].strip())
            pos = _skip_ws(body, pos)
            if pos < n and body[pos] == "#":
                pos += 1
                continue
            break

        if name not in fields:
            fields[name] = "".join(parts).strip()

        if pos < n and body[pos] == ",":
            pos += 1
    return fields


_BIB_START_RE = re.compile(r"@([a-zA-Z]+)\s*([{(])")
_META_ENTRY_TYPES = frozenset({"comment", "preamble", "string"})
_DOI_URL_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/(.+)$", re.I)


def collect_from_bib(text: str) -> List[Dict[str, str]]:
    """Extract ``(key, doi, claimed_title)`` dicts from a BibTeX file.

    Entries without a ``doi`` field are still returned (with ``doi == ""``)
    so callers can flag them instead of silently ignoring them.
    """
    results: List[Dict[str, str]] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _BIB_START_RE.search(text, pos)
        if not m:
            break
        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        raw_entry, next_pos = _read_balanced(text, m.start(2), open_ch, close_ch)
        pos = next_pos

        if entry_type in _META_ENTRY_TYPES:
            continue

        comma = raw_entry.find(",")
        if comma == -1:
            continue
        cite_key = raw_entry[:comma].strip()
        fields = _parse_bib_fields(raw_entry[comma + 1:])

        raw_doi = fields.get("doi", "")
        if not raw_doi and fields.get("url"):
            url_m = _DOI_URL_RE.match(fields["url"].strip())
            if url_m:
                raw_doi = url_m.group(1)

        doi = normalize_doi(raw_doi) if raw_doi else ""
        title = _clean_latex_title(fields.get("title", "")) if fields.get("title") else ""
        results.append({"key": cite_key, "doi": doi, "claimed_title": title})
    return results


def collect_references(
    args: List[str], file_path: Optional[str]
) -> List[Dict[str, str]]:
    """Gather references from CLI args and/or a file (txt or bib)."""
    refs: List[Dict[str, str]] = []
    for a in args:
        cleaned = _clean_line(a)
        if cleaned and is_doi_like(cleaned["doi"]):
            refs.append(cleaned)
        elif cleaned:
            print(
                f"[skip] not a DOI: {cleaned['doi']!r} "
                "(expected 10.xxxx/suffix form)",
                file=sys.stderr,
            )
    if file_path:
        with open(file_path, "r", encoding="utf-8") as fh:
            text = fh.read()
        if file_path.lower().endswith(".bib"):
            refs.extend(collect_from_bib(text))
        else:
            for line in text.splitlines():
                cleaned = _clean_line(line)
                if cleaned and is_doi_like(cleaned["doi"]):
                    refs.append(cleaned)
                elif cleaned:
                    print(
                        f"[skip] not a DOI: {cleaned['doi']!r}", file=sys.stderr
                    )
    return refs


# ----------------------------------------------------------------------
# Title matching
# ----------------------------------------------------------------------

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def _normalize_title_text(s: str) -> str:
    s = html.unescape(_HTML_TAG_RE.sub(" ", s))
    s = re.sub(r"[\u2010-\u2015]", "-", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def title_similarity(a: str, b: str) -> float:
    """Blend token-Jaccard and character-sequence similarity in [0, 1]."""
    na = _normalize_title_text(a)
    nb = _normalize_title_text(b)
    tokens_a = set(_TOKEN_RE.findall(na))
    tokens_b = set(_TOKEN_RE.findall(nb))
    jaccard = (
        len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
        if tokens_a and tokens_b
        else 0.0
    )
    sequence = difflib.SequenceMatcher(None, na, nb).ratio()
    return max(jaccard, sequence)


# ----------------------------------------------------------------------
# Checking
# ----------------------------------------------------------------------

def check_references(
    refs: List[Dict[str, str]],
    client: CrossrefClient,
    title_threshold: float = 0.60,
) -> Dict[str, Any]:
    """Verify every reference. Returns a report dict (also JSON-friendly)."""
    items: List[Dict[str, Any]] = []
    n_fail = 0
    n_warn = 0
    n_error = 0
    n_no_doi = 0

    for ref in refs:
        raw_doi = ref.get("doi", "")
        doi = normalize_doi(raw_doi) if raw_doi else ""
        claimed = ref.get("claimed_title", "")
        cite_key = ref.get("key")
        entry: Dict[str, Any] = {
            "doi": doi or None,
            "claimed_title": claimed or None,
            "status": None,
            "detail": "",
        }
        if cite_key:
            entry["key"] = cite_key

        if not doi:
            entry["status"] = "NO_DOI"
            entry["detail"] = (
                "no DOI field in entry; verify existence and metadata manually"
            )
            n_no_doi += 1
            items.append(entry)
            continue

        if not is_doi_like(doi):
            entry["status"] = "FAIL"
            entry["detail"] = "string does not look like a valid DOI"
            n_fail += 1
            items.append(entry)
            continue

        result = client.get_work(doi)
        if result["ok"]:
            registry = result.get("registry", "Crossref")
            entry["registry"] = registry
            if result.get("title"):
                entry["crossref_title"] = result["title"]
            if result.get("container"):
                entry["container"] = result["container"]
            if result.get("year") is not None:
                entry["year"] = result["year"]
            if result.get("volume"):
                entry["volume"] = result["volume"]
            if result.get("issue"):
                entry["issue"] = result["issue"]
            if result.get("page"):
                entry["page"] = result["page"]
            if result.get("type"):
                entry["type"] = result["type"]

            if result.get("external_registry"):
                if claimed:
                    entry["status"] = "WARN"
                    entry["detail"] = (
                        f"DOI exists (registered with {registry}), but metadata "
                        "is unavailable via Crossref/DataCite; verify title manually"
                    )
                    n_warn += 1
                else:
                    entry["status"] = "PASS"
                    entry["detail"] = (
                        f"DOI exists (registered with {registry}; metadata not in "
                        "Crossref/DataCite)"
                    )
            elif claimed and result.get("title"):
                score = title_similarity(claimed, result["title"])
                entry["title_similarity"] = round(score, 3)
                if score < title_threshold:
                    entry["status"] = "WARN"
                    entry["detail"] = (
                        "DOI exists but the claimed title does not match "
                        f"(similarity {score:.2f} < {title_threshold:.2f}); "
                        "the citation text may belong to another paper"
                    )
                    n_warn += 1
                else:
                    entry["status"] = "PASS"
                    entry["detail"] = f"exists ({registry}); title matches"
            else:
                entry["status"] = "PASS"
                entry["detail"] = f"exists in {registry} (no title to cross-check)"
        elif result.get("not_found"):
            entry["status"] = "FAIL"
            entry["detail"] = (
                result.get("error")
                or "not found in Crossref or DOI registry - likely a fabricated or mistyped DOI"
            )
            n_fail += 1
        else:
            entry["status"] = "ERROR"
            entry["detail"] = result.get("error", "unknown error")
            n_error += 1
        items.append(entry)

    return {
        "tool": "refcheck",
        "total": len(items),
        "fail": n_fail,
        "warn": n_warn,
        "error": n_error,
        "no_doi": n_no_doi,
        "items": items,
    }


def print_report(report: Dict[str, Any]) -> None:
    print(f"refcheck: {report['total']} reference(s) checked")
    print("-" * 72)
    for item in report["items"]:
        ident = item["doi"] or (f"@{item['key']}" if item.get("key") else "(missing DOI)")
        key_suffix = f"  (@{item['key']})" if item.get("key") and item.get("doi") else ""
        print(f"[{item['status']:>6}] {ident}{key_suffix}")
        meta_bits = []
        if item.get("container"):
            meta_bits.append(str(item["container"]))
        if item.get("year"):
            meta_bits.append(str(item["year"]))
        vol_issue = ""
        if item.get("volume"):
            vol_issue = str(item["volume"])
            if item.get("issue"):
                vol_issue += f"({item['issue']})"
        if vol_issue:
            meta_bits.append(vol_issue)
        if item.get("page"):
            meta_bits.append(str(item["page"]))
        if meta_bits:
            reg = item.get("registry", "Crossref")
            print(f"         {reg}: {' | '.join(meta_bits)}")
        if item.get("crossref_title"):
            print(f"         title: {item['crossref_title']}")
        if item.get("claimed_title"):
            print(f"         claimed: {item['claimed_title']}")
        if item.get("detail"):
            print(f"         {item['detail']}")
        print()
    parts = [
        f"{report['total']} checked",
        f"{report['fail']} FAIL",
        f"{report['warn']} WARN",
    ]
    if report.get("no_doi"):
        parts.append(f"{report['no_doi']} NO_DOI")
    if report.get("error"):
        parts.append(f"{report['error']} ERROR")
    print("summary: " + ", ".join(parts))
