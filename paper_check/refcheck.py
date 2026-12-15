"""``pcheck refcheck`` — verify that every cited DOI actually exists.

Design notes
------------
* Accepts DOIs from positional args, a plain-text file (one per line), or a
  BibTeX file (``doi``/``title`` fields are extracted per entry).
* A line may carry a claimed title after ``|`` (plain text) or rely on the
  ``title = {...}`` field (BibTeX). When a claimed title is present it is
  fuzzy-matched against the title Crossref returns for that DOI: a low score
  means the DOI and the citation text disagree — the classic signature of a
  fabricated or badly transcribed reference.
* Before checking anything, a control DOI is fetched. If even that fails,
  the network path is broken and the run aborts instead of emitting false
  "not found" failures.
"""

import difflib
import json
import re
import sys
from typing import Any, Dict, List, Optional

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
        return {"doi": doi_part.strip(), "claimed_title": title_part.strip()}
    return {"doi": line, "claimed_title": ""}


def _parse_balanced_brace(text: str, start: int) -> str:
    """Read a ``{...}`` field body; *start* points just after the opening
    ``{`` (nested braces are kept, the matching closing brace is not)."""
    depth = 1
    out: List[str] = []
    for ch in text[start:]:
        if ch == "{":
            depth += 1
            out.append(ch)
        elif ch == "}":
            depth -= 1
            if depth == 0:
                break
            out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


_BIB_ENTRY_RE = re.compile(r"@\w+\s*\{", re.I)
_FIELD_RE = re.compile(r"(\w+)\s*=\s*([{\"'])", re.I)


def collect_from_bib(text: str) -> List[Dict[str, str]]:
    """Extract ``(doi, claimed_title)`` pairs from a BibTeX file."""
    entries: List[str] = []
    starts = [m.start() for m in _BIB_ENTRY_RE.finditer(text)]
    for idx, s in enumerate(starts):
        end = starts[idx + 1] if idx + 1 < len(starts) else len(text)
        entries.append(text[s:end])

    results: List[Dict[str, str]] = []
    for entry in entries:
        doi = ""
        title = ""
        for m in _FIELD_RE.finditer(entry):
            name = m.group(1).lower()
            quote = m.group(2)
            pos = m.end()
            if quote == "{":
                value = _parse_balanced_brace(entry, pos).strip()
            else:
                end_q = entry.find('"', pos)
                value = entry[pos:end_q] if end_q != -1 else entry[pos:]
            if name == "doi" and not doi:
                doi = normalize_doi(value)
            elif name == "title" and not title:
                # strip LaTeX remnants that would hurt fuzzy matching
                title = re.sub(r"\\[a-zA-Z]+\{?", " ", value)
                title = re.sub(r"[{}]", "", title)
                title = re.sub(r"\s+", " ", title).strip()
        if doi:
            results.append({"doi": doi, "claimed_title": title})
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

def title_similarity(a: str, b: str) -> float:
    """Blend token-Jaccard and character-sequence similarity in [0, 1]."""
    tokens_a = set(re.findall(r"[a-z0-9]+", a.lower()))
    tokens_b = set(re.findall(r"[a-z0-9]+", b.lower()))
    jaccard = (
        len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
        if tokens_a and tokens_b
        else 0.0
    )
    sequence = difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()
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

    for ref in refs:
        doi = normalize_doi(ref["doi"])
        claimed = ref.get("claimed_title", "")
        entry: Dict[str, Any] = {
            "doi": doi,
            "claimed_title": claimed or None,
            "status": None,
            "detail": "",
        }
        if not is_doi_like(doi):
            entry["status"] = "SKIP"
            entry["detail"] = "string does not look like a DOI"
            items.append(entry)
            continue

        result = client.get_work(doi)
        if result["ok"]:
            entry["crossref_title"] = result["title"]
            entry["container"] = result["container"]
            entry["year"] = result["year"]
            entry["type"] = result["type"]
            if claimed:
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
                    entry["detail"] = "exists; title matches"
            else:
                entry["status"] = "PASS"
                entry["detail"] = "exists in Crossref (no title to cross-check)"
        elif result.get("not_found"):
            entry["status"] = "FAIL"
            entry["detail"] = (
                "not found in Crossref - likely a fabricated or mistyped DOI"
            )
            n_fail += 1
        else:
            entry["status"] = "ERROR"
            entry["detail"] = result.get("error", "unknown error")
        items.append(entry)

    return {
        "tool": "refcheck",
        "total": len(items),
        "fail": n_fail,
        "warn": n_warn,
        "items": items,
    }


def print_report(report: Dict[str, Any]) -> None:
    print(f"refcheck: {report['total']} reference(s) checked")
    print("-" * 72)
    for item in report["items"]:
        line = f"[{item['status']:>5}] {item['doi']}"
        print(line)
        meta_bits = []
        if item.get("container"):
            meta_bits.append(str(item["container"]))
        if item.get("year"):
            meta_bits.append(str(item["year"]))
        if meta_bits:
            print(f"        Crossref: {' | '.join(meta_bits)}")
        if item.get("crossref_title"):
            print(f"        title: {item['crossref_title']}")
        if item.get("claimed_title"):
            print(f"        claimed: {item['claimed_title']}")
        if item.get("detail"):
            print(f"        {item['detail']}")
        print()
    summary = f"summary: {report['total']} checked, {report['fail']} FAIL, {report['warn']} WARN"
    print(summary)
