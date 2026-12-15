"""``pcheck floatcheck`` — verify every Table/Figure is cited *and* searchable.

The motivating failure mode: a manuscript whose body text contained
``(Ta-ble 2)`` because TeX broke the word across a line. Publishers run
automated technical checks that search the PDF for "Table 2"; such a search
finds only the caption, and the paper is bounced for "undefined reference".

So for each float number this tool checks three independent things:

1. **caption**  - a line starting with e.g. ``Table 2:`` exists.
2. **callout**  - the number appears at least twice in the stitched text
                  (once for the caption + at least one in-text reference).
3. **searchable** - the exact string ``Table 2`` (one token, one whitespace
                    run) occurs *within a single line* of the raw extracted
                    text. That is what a reviewer's Ctrl+F actually sees.

Searchability is graded: same-line is fine, a complete word broken across a
line break is a warning (some PDF viewers still find it), and a hyphenated
break that only exists after stitching (``Ta-ble``) is a failure — that is
the case publishers' scripts cannot see at all.
"""

import json
import re
import sys
from typing import Any, Dict, List

try:
    from pypdf import PdfReader
except ImportError as exc:  # pragma: no cover
    print("pypdf is required: pip install pypdf", file=sys.stderr)
    raise SystemExit(2) from exc


FLOAT_PATTERNS = {
    "Table": re.compile(r"\bTable\s*(\d+)", re.I),
    "Figure": re.compile(r"\bFig(?:ure|\.)?\s*(\d+)", re.I),
    "Algorithm": re.compile(r"\bAlgorithm\s*(\d+)", re.I),
}

_HYPHEN_LINEBREAK = re.compile(r"(\w)-\s*\n\s*(\w)")


def stitch_hyphens(text: str) -> str:
    """Join words TeX hyphenated across a line break: ``Ta-\\nble`` -> ``Table``."""
    return _HYPHEN_LINEBREAK.sub(r"\1\2", text)


def _kind_regex(kind: str) -> re.Pattern:
    return FLOAT_PATTERNS[kind]


def analyze_text(raw_text: str, kinds: List[str]) -> Dict[str, Any]:
    stitched = stitch_hyphens(raw_text)
    stitched_lines = [ln.strip() for ln in stitched.splitlines() if ln.strip()]
    raw_lines = [ln.strip() for ln in raw_text.splitlines()]

    items: List[Dict[str, Any]] = []
    numbering: Dict[str, List[int]] = {}
    n_fail = 0
    n_warn = 0

    for kind in kinds:
        pat = _kind_regex(kind)
        # A caption is a line *starting* with e.g. "Table 2:" or "Table 2."
        # (delimiter required so body sentences like "Figure 1 shows ..." are
        # not mistaken for captions).
        caption_line_re = re.compile(rf"^{kind}\s*(\d+)\s*[:.](\s|$)", re.I)
        caption_numbers = set()
        for ln in stitched_lines:
            m = caption_line_re.match(ln)
            if m:
                caption_numbers.add(int(m.group(1)))

        hits: Dict[int, List[int]] = {}
        for m in pat.finditer(stitched):
            hits.setdefault(int(m.group(1)), []).append(m.start())
        numbering[kind] = sorted(hits)

        for n in sorted(hits):
            caption_ok = n in caption_numbers
            occurrences = len(hits[n])
            callout_ok = occurrences >= 2

            same_line_re = re.compile(rf"\b{kind}[ \t]*{n}\b", re.I)
            # Body searchability: the exact "kind n" token must occur
            # within a single raw line, OUTSIDE the caption itself (the
            # caption is trivially searchable; what matters is the callout).
            raw_caption_re = re.compile(rf"^{kind}\s*{n}\s*[:.](\s|$)", re.I)
            searchable = any(
                same_line_re.search(ln)
                for ln in raw_lines
                if not raw_caption_re.match(ln)
            )
            cross_line_re = re.compile(rf"\b{kind}\s*\n\s*{n}\b", re.I)
            # "Hyphen-broken" only makes sense when a body callout actually
            # exists in the stitched text but no intact word survives in the
            # raw text. Without the callout_ok guard, a float with *no*
            # in-text reference at all would also be labelled as broken.
            hyphen_broken = (
                callout_ok
                and not searchable
                and not cross_line_re.search(raw_text)
            )

            status = "PASS"
            detail_parts: List[str] = []
            if hyphen_broken:
                status = "FAIL"
                detail_parts.append(
                    f"every '{kind} {n}' occurrence is broken across lines "
                    "(hyphenated); a full-text search for "
                    f"'{kind} {n}' will miss it"
                )
            if not caption_ok:
                status = "FAIL"
                detail_parts.append(
                    "no caption line found (expected a line starting with "
                    f"'{kind} {n}:' or '{kind} {n}.')"
                )
            if not callout_ok:
                status = "FAIL"
                detail_parts.append(
                    f"only {occurrences} occurrence(s) - no in-text callout"
                )
            if status == "PASS" and not searchable:
                # complete word broken only across a line break
                status = "WARN"
            if status == "PASS":
                detail_parts.append(f"{occurrences} occurrence(s), searchable")
            elif status == "WARN":
                detail_parts.append(
                    f"'{kind} {n}' appears only across line breaks; "
                    "many PDF searchers will not find it"
                )

            if status == "FAIL":
                n_fail += 1
            elif status == "WARN":
                n_warn += 1

            items.append(
                {
                    "kind": kind,
                    "number": n,
                    "caption": caption_ok,
                    "callouts": occurrences,
                    "searchable": searchable,
                    "hyphen_broken": hyphen_broken,
                    "status": status,
                    "detail": "; ".join(detail_parts),
                }
            )

        # numbering gaps (e.g. Figures 1, 3 -> where is 2?)
        nums = numbering[kind]
        if nums:
            missing = sorted(set(range(1, max(nums) + 1)) - set(nums))
            if missing:
                n_warn += 1
                items.append(
                    {
                        "kind": kind,
                        "number": None,
                        "caption": None,
                        "callouts": None,
                        "searchable": None,
                        "hyphen_broken": None,
                        "status": "WARN",
                        "detail": f"{kind} numbering has gaps; missing: "
                        + ", ".join(map(str, missing)),
                    }
                )

    return {
        "tool": "floatcheck",
        "fail": n_fail,
        "warn": n_warn,
        "items": items,
    }


def check_pdf(path: str, kinds: List[str]) -> Dict[str, Any]:
    reader = PdfReader(path)
    raw_text = "\n".join(
        (page.extract_text() or "") for page in reader.pages
    )
    report = analyze_text(raw_text, kinds)
    report["file"] = path
    report["pages"] = len(reader.pages)
    return report


def print_report(report: Dict[str, Any]) -> None:
    print(
        f"floatcheck: {report['file']} ({report['pages']} page(s))"
    )
    print("-" * 72)
    for item in report["items"]:
        if item["number"] is None:
            print(f"[{item['status']:>5}] {item['kind']}: {item['detail']}")
            continue
        bits = []
        bits.append("caption [ok]" if item["caption"] else "caption [--]")
        bits.append(f"callouts {item['callouts']}")
        bits.append(
            "searchable [ok]" if item["searchable"] else "searchable [--]"
        )
        print(
            f"[{item['status']:>5}] {item['kind']} {item['number']}   "
            + "   ".join(bits)
        )
        if item["detail"]:
            print(f"        {item['detail']}")
    print()
    print(
        f"summary: {report['fail']} FAIL, {report['warn']} WARN"
    )
