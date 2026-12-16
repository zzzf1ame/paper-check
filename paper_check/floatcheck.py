"""``pcheck floatcheck`` — verify every Table/Figure is cited *and* searchable.

The motivating failure mode: a manuscript whose body text contained
``(Ta-ble 2)`` because TeX broke the word across a line. Publishers run
automated technical checks that search the PDF for "Table 2"; such a search
finds only the caption, and the paper is bounced for "undefined reference".

So for each float number this tool checks three independent things:

1. **caption**    - a caption line (e.g. ``Table 2:``, ``Fig. 2.``, or a
                    standalone ``Table 2`` header) exists.
2. **callout**    - the float is cited at least once outside its caption
                    (supporting singular forms like ``Fig. 1``, subfigures
                    like ``Figure 2a``, and plural/range references like
                    ``Tables 1 and 2`` or ``Figures 1-3``).
3. **searchable** - the float callout occurs intact *within a single line*
                    of the raw extracted text. That is what a reviewer's
                    Ctrl+F actually sees.

Searchability is graded: same-line is fine, a complete word broken across a
line break is a warning (some PDF viewers still find it), and a hyphenated
break that only re-joins after stitching (``Ta-ble``) is a failure — that is
the case publishers' scripts cannot see at all.
"""

import re
import sys
from typing import Any, Dict, List, Set

try:
    from pypdf import PdfReader
except ImportError as exc:  # pragma: no cover
    print("pypdf is required: pip install pypdf", file=sys.stderr)
    raise SystemExit(2) from exc


KIND_SPEC: Dict[str, Dict[str, str]] = {
    "Table": {
        "singular": r"(?:Table|Tab\.)",
        "plural": r"(?:Tables|Tabs\.)",
    },
    "Figure": {
        "singular": r"(?:Figure|Fig\.?)",
        "plural": r"(?:Figures|Figs\.?)",
    },
    "Algorithm": {
        "singular": r"(?:Algorithm|Alg\.)",
        "plural": r"(?:Algorithms|Algs\.)",
    },
}

# Match ASCII hyphen, soft hyphen (U+00AD), and Unicode hyphen (U+2010)
# across a single line break only (never across blank lines / page boundaries).
_HYPHEN_LINEBREAK = re.compile(r"(\w)[-\u00ad\u2010][ \t]*\n[ \t]*(\w)")

# Include T1-fontenc pdflatex en-dash (\x15) and em-dash (\x16) control codes
# that pypdf emits when extracting Computer Modern / EC fonts.
_DASH_CLASS = r"[-–—\x15\x16]"

_ROMAN_MAP: Dict[str, int] = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
    "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
    "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20,
}
_ROMAN_PAT = r"(?:XX|XIX|XVIII|XVII|XVI|XV|XIV|XIII|XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)"
_NUM_TOKEN = rf"(?:\d+|{_ROMAN_PAT})"

_PLURAL_LIST_TAIL = (
    rf"((?:{_NUM_TOKEN}[a-zA-Z]?(?:\s*(?:{_DASH_CLASS}|to)\s*{_NUM_TOKEN}[a-zA-Z]?)?)"
    r"(?:\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)"
    rf"{_NUM_TOKEN}[a-zA-Z]?(?:\s*(?:{_DASH_CLASS}|to)\s*{_NUM_TOKEN}[a-zA-Z]?)?)*)"
)
_RANGE_ITEM_RE = re.compile(
    rf"({_NUM_TOKEN})(?:[a-z](?![a-z]))?(?:\s*(?:{_DASH_CLASS}|to)\s*({_NUM_TOKEN})(?:[a-z](?![a-z]))?)?"
)


def _parse_float_num(tok: str) -> int:
    if tok.isdigit():
        return int(tok)
    return _ROMAN_MAP[tok]


def stitch_hyphens(text: str) -> str:
    """Join words TeX hyphenated across a line break: ``Ta-\\nble`` -> ``Table``."""
    return _HYPHEN_LINEBREAK.sub(r"\1\2", text)


def _expand_number_list(expr: str) -> List[int]:
    """Expand a plural float list like ``'1, 2, and 4-6'`` or ``'I-III'``."""
    nums: List[int] = []
    for m in _RANGE_ITEM_RE.finditer(expr):
        start = _parse_float_num(m.group(1))
        end_s = m.group(2)
        if end_s is not None:
            end = _parse_float_num(end_s)
            if start <= end and (end - start) <= 20:
                nums.extend(range(start, end + 1))
            else:
                nums.extend([start, end])
        else:
            nums.append(start)
    return nums


def _count_callouts(text: str, singular_pat: re.Pattern, plural_pat: re.Pattern) -> Dict[int, int]:
    """Count singular and plural/range float mentions per float number."""
    counts: Dict[int, int] = {}
    for m in singular_pat.finditer(text):
        n = _parse_float_num(m.group(1))
        counts[n] = counts.get(n, 0) + 1
    for m in plural_pat.finditer(text):
        for n in _expand_number_list(m.group(1)):
            counts[n] = counts.get(n, 0) + 1
    return counts


def _same_line_numbers(line: str, singular_line_pat: re.Pattern, plural_line_pat: re.Pattern) -> Set[int]:
    """Return float numbers appearing intact within a single raw line."""
    found: Set[int] = set()
    for m in singular_line_pat.finditer(line):
        found.add(_parse_float_num(m.group(1)))
    for m in plural_line_pat.finditer(line):
        found.update(_expand_number_list(m.group(1)))
    return found


def analyze_text(raw_text: str, kinds: List[str]) -> Dict[str, Any]:
    stitched = stitch_hyphens(raw_text)
    stitched_lines = [ln.strip() for ln in stitched.splitlines() if ln.strip()]
    raw_lines = [ln.strip() for ln in raw_text.splitlines()]

    items: List[Dict[str, Any]] = []
    numbering: Dict[str, List[int]] = {}
    n_fail = 0
    n_warn = 0

    for kind in kinds:
        spec = KIND_SPEC[kind]
        singular = spec["singular"]
        plural = spec["plural"]

        # A caption is a line starting with e.g. "Table 2:", "Fig. 2.",
        # "Table 2 —", "TABLE I", or a standalone "Table 2" header line.
        # Roman numerals are matched case-sensitively (uppercase only) so words
        # like "Table in" are never mistaken for "Table I".
        num_pat = rf"(\d+|(?-i:{_ROMAN_PAT})\b)"
        caption_line_re = re.compile(
            rf"^{singular}\s*{num_pat}\s*(?:[:.\u2014\u2013\-|](?:\s|$)|$)", re.I
        )
        singular_any_re = re.compile(rf"\b{singular}\s*{num_pat}(?!\d)", re.I)
        plural_any_re = re.compile(rf"\b{plural}\s+{_PLURAL_LIST_TAIL}", re.I)
        singular_same_line_re = re.compile(rf"\b{singular}[ \t]*{num_pat}(?!\d)", re.I)
        plural_tail_same_line = (
            _PLURAL_LIST_TAIL.replace(r"\s*", r"[ \t]*").replace(r"\s+", r"[ \t]+")
        )
        plural_same_line_re = re.compile(
            rf"\b{plural}[ \t]+{plural_tail_same_line}",
            re.I,
        )

        caption_counts: Dict[int, int] = {}
        stitched_body_lines: List[str] = []
        for ln in stitched_lines:
            m = caption_line_re.match(ln)
            if m:
                num = _parse_float_num(m.group(1))
                caption_counts[num] = caption_counts.get(num, 0) + 1
            else:
                stitched_body_lines.append(ln)

        raw_body_lines: List[str] = [
            ln for ln in raw_lines if not caption_line_re.match(ln)
        ]
        stitched_body_text = "\n".join(stitched_body_lines)
        raw_body_text = "\n".join(raw_body_lines)

        stitched_body_counts = _count_callouts(
            stitched_body_text, singular_any_re, plural_any_re
        )
        raw_body_counts = _count_callouts(
            raw_body_text, singular_any_re, plural_any_re
        )

        searchable_nums: Set[int] = set()
        for ln in raw_body_lines:
            searchable_nums.update(
                _same_line_numbers(ln, singular_same_line_re, plural_same_line_re)
            )

        all_nums = sorted(set(caption_counts) | set(stitched_body_counts))
        numbering[kind] = all_nums

        for n in all_nums:
            caption_ok = n in caption_counts
            body_count = stitched_body_counts.get(n, 0)
            occurrences = caption_counts.get(n, 0) + body_count
            callout_ok = body_count >= 1
            searchable = n in searchable_nums
            raw_intact_body = raw_body_counts.get(n, 0) > 0

            # Hyphen-broken ONLY when body callouts exist in the stitched text
            # but ZERO intact body callouts exist in the raw text (neither on
            # a single line nor merely split across a newline).
            hyphen_broken = callout_ok and not searchable and not raw_intact_body

            status = "PASS"
            detail_parts: List[str] = []
            if hyphen_broken:
                status = "FAIL"
                detail_parts.append(
                    f"every '{kind} {n}' body reference is broken across lines "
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
                # complete word broken only across a line break (e.g. Table\n2)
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
                    "body_callouts": body_count,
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
    raw_text = "\n\n".join(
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
