"""``pcheck texcheck`` — audit LaTeX citation ordering, keys, and float order.

Checks a LaTeX manuscript (automatically expanding ``\\input`` / ``\\include``
directives unless ``--no-expand`` is given) for:

* citation keys used in text (``\\cite*``, ``\\parencite``, ``\\textcite``,
  ``\\autocite``, ...) that are missing from the ``.bib`` file
* keys defined in ``.bib`` (ignoring ``@string``/``@preamble``/``@comment``)
  but never cited (respecting ``\\nocite``)
* literal hand-typed numeric citations such as ``[12]`` or ``[1-3]`` in prose
* same-kind float ordering conflicts (``table``, ``figure``, ``algorithm``
  checked independently) where an environment is placed after another of the
  same kind even though the text first cites it earlier
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

CITE_RE = re.compile(
    r"\\(?:(?:paren|text|auto|foot|full|super|smart)?cite[a-zA-Z]*)\*?"
    r"(?:\[[^\]]*\]){0,2}\{([^{}]*)\}"
)
NOCITE_RE = re.compile(r"\\nocite\{([^{}]*)\}")
LABEL_RE = re.compile(r"\\label\{([^{}]*)\}")
REF_RE = re.compile(
    r"\\(?:[aA]uto|[pP]age|[eE]q|[nN]ame|[cCvV]|[fF]ig|[tT]ab)?[rR]ef\*?\{([^{}]*)\}"
)
BIBKEY_RE = re.compile(r"@([a-zA-Z]+)\s*[{(]\s*([^,\s{}()]+)")
META_BIB_TYPES = frozenset({"comment", "preamble", "string"})
FLOAT_BEGIN_RE = re.compile(r"\\begin\{(table|figure|algorithm)\*?\}")
SUBFLOAT_RE = re.compile(
    r"\\begin\{(sub(?:figure|table))\*?\}.*?\\end\{\1\*?\}", re.S
)
INPUT_RE = re.compile(r"\\(?:input|include)\{([^{}]+)\}")

_DISPLAY_MATH_RE = re.compile(r"\$\$.*?\$\$|\\\[.*?\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"(?<!\\)\$[^$\n]+\$|\\\(.*?\\\)", re.S)
_CMD_OPT_ARG_RE = re.compile(
    r"(\\[a-zA-Z@]+\*?(?:\{[^{}]*\})*(?:\[[^\]]*\])*)\[[^\]]*\]"
)
_LINEBREAK_OPT_RE = re.compile(r"\\\\\[[^\]]*\]")
_LITERAL_CITE_RE = re.compile(
    r"(?<![\\A-Za-z0-9_}\]])\[\s*([1-9]\d*(?:\s*(?:[-–—,]\s*[1-9]\d*))*)\s*\]"
)


def strip_comments(text: str) -> str:
    """Strip LaTeX comments (``%`` preceded by an even number of backslashes)."""
    return re.sub(r"(?m)((?:^|[^\\])(?:\\\\)*)%.*", r"\1", text)


def _blank_preserving_newlines(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def expand_inputs(
    tex_path: Path,
    root_dir: Path,
    visited: Optional[Set[Path]] = None,
    warnings: Optional[List[str]] = None,
) -> List[Tuple[str, int, str]]:
    """Read *tex_path* and recursively expand ``\\input`` / ``\\include``."""
    if visited is None:
        visited = set()
    if warnings is None:
        warnings = []

    resolved = tex_path.resolve()
    if resolved in visited:
        return []
    visited.add(resolved)

    raw = tex_path.read_text(encoding="utf-8", errors="replace")
    cleaned = strip_comments(raw)
    lines: List[Tuple[str, int, str]] = []

    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        m = INPUT_RE.search(line)
        if not m:
            lines.append((str(tex_path), lineno, line))
            continue

        before = line[: m.start()]
        after = line[m.end() :]
        if before.strip():
            lines.append((str(tex_path), lineno, before))

        target = m.group(1).strip()
        candidates = [
            root_dir / target,
            root_dir / (target + ".tex"),
            tex_path.parent / target,
            tex_path.parent / (target + ".tex"),
        ]
        found = next((c for c in candidates if c.is_file()), None)
        if found is not None:
            lines.extend(expand_inputs(found, root_dir, visited, warnings))
        else:
            warnings.append(
                f"could not resolve \\input{{{target}}} referenced at {tex_path}:{lineno}"
            )

        if after.strip():
            lines.append((str(tex_path), lineno, after))

    return lines


def find_line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def citation_order(text: str) -> Tuple[List[str], Dict[str, int]]:
    order: List[str] = []
    first_line: Dict[str, int] = {}
    for m in CITE_RE.finditer(text):
        for raw in m.group(1).split(","):
            key = raw.strip()
            if not key:
                continue
            if key not in first_line:
                first_line[key] = find_line(text, m.start())
                order.append(key)
    return order, first_line


def nocite_keys(text: str) -> Set[str]:
    keys: Set[str] = set()
    for m in NOCITE_RE.finditer(text):
        for raw in m.group(1).split(","):
            key = raw.strip()
            if key:
                keys.add(key)
    return keys


def bib_keys(bib_path: Path) -> List[str]:
    text = bib_path.read_text(encoding="utf-8", errors="replace")
    return [
        m.group(2).strip()
        for m in BIBKEY_RE.finditer(text)
        if m.group(1).lower() not in META_BIB_TYPES
    ]


def literal_numeric_citations(text: str) -> List[Tuple[str, int]]:
    masked = _DISPLAY_MATH_RE.sub(_blank_preserving_newlines, text)
    masked = _INLINE_MATH_RE.sub(_blank_preserving_newlines, masked)
    masked = _LINEBREAK_OPT_RE.sub(_blank_preserving_newlines, masked)
    prev = None
    while prev != masked:
        prev = masked
        masked = _CMD_OPT_ARG_RE.sub(
            lambda m: m.group(1) + re.sub(r"[^\n]", " ", m.group(0)[len(m.group(1)):]),
            masked,
        )
    return [(f"[{m.group(1)}]", find_line(masked, m.start())) for m in _LITERAL_CITE_RE.finditer(masked)]


def float_conflicts(text: str) -> List[Dict[str, str]]:
    placed_by_kind: Dict[str, List[Tuple[str, int]]] = {}
    all_float_labels: Set[str] = set()

    for env in FLOAT_BEGIN_RE.finditer(text):
        kind = env.group(1)
        end_m = re.search(r"\\end\{" + kind + r"\*?\}", text[env.end() :])
        end = env.end() + (end_m.end() if end_m else 0)
        body = text[env.end() : end]

        outer_body = SUBFLOAT_RE.sub("", body)
        labels = LABEL_RE.findall(outer_body) or LABEL_RE.findall(body)
        if labels:
            main_label = labels[0].strip()
            placed_by_kind.setdefault(kind, []).append((main_label, env.start()))
            all_float_labels.add(main_label)

    ref_pos: Dict[str, Tuple[int, int]] = {}
    for m in REF_RE.finditer(text):
        for idx, raw in enumerate(m.group(1).split(",")):
            key = raw.strip()
            if key in all_float_labels and key not in ref_pos:
                ref_pos[key] = (m.start(), idx)

    conflicts: List[Dict[str, str]] = []
    for kind, placed in placed_by_kind.items():
        placed.sort(key=lambda t: t[1])
        placed_keys = [p[0] for p in placed]
        for j, b in enumerate(placed_keys):
            if b not in ref_pos:
                continue
            for a in placed_keys[:j]:
                if a in ref_pos and ref_pos[b] < ref_pos[a]:
                    conflicts.append(
                        {
                            "kind": kind,
                            "late_label": b,
                            "earlier_label": a,
                            "message": (
                                f"{b} is cited before {a} in the text, but its {kind} "
                                f"environment is placed after {a}'s"
                            ),
                        }
                    )
                    break
    return conflicts


def _format_loc(line_no: int, origins: Optional[List[Tuple[str, int]]]) -> str:
    if origins and 1 <= line_no <= len(origins):
        fname, orig_line = origins[line_no - 1]
        return f"{fname}:{orig_line}"
    return f"line {line_no}"


def check_tex(
    tex_files: List[str],
    bib_files: Optional[List[str]] = None,
    expand: bool = True,
) -> Dict[str, Any]:
    """Run full LaTeX source citation and float-ordering audit."""
    bib_files = bib_files or []
    origins: List[Tuple[str, int]] = []
    raw_lines: List[str] = []
    notes: List[str] = []

    for f in tex_files:
        p = Path(f)
        if not expand:
            cleaned = strip_comments(p.read_text(encoding="utf-8", errors="replace"))
            for lineno, line in enumerate(cleaned.splitlines(), start=1):
                origins.append((str(p), lineno))
                raw_lines.append(line)
        else:
            for src, lineno, line in expand_inputs(p, p.parent, set(), notes):
                origins.append((src, lineno))
                raw_lines.append(line)

    text = "\n".join(raw_lines)
    multi_file = len({src for src, _ in origins}) > 1

    order, first_line = citation_order(text)
    ordered_citations = [
        {
            "index": i,
            "key": k,
            "location": _format_loc(first_line[k], origins) if multi_file else f"line {first_line[k]}",
        }
        for i, k in enumerate(order, 1)
    ]

    undefined: List[str] = []
    unused: List[str] = []
    bib_set: Set[str] = set()
    for b in bib_files:
        bib_set.update(bib_keys(Path(b)))
    if bib_set:
        nc = nocite_keys(text)
        undefined = [k for k in order if k not in bib_set]
        unused = [] if "*" in nc else sorted(bib_set - set(order) - nc)
    else:
        notes.append("no --bib given; undefined/unused key check skipped")

    literals = [
        {
            "token": tok,
            "location": _format_loc(lineno, origins) if multi_file else f"line {lineno}",
        }
        for tok, lineno in literal_numeric_citations(text)
    ]
    conflicts = float_conflicts(text)

    n_fail = len(undefined) + len(conflicts) + len(literals)
    n_warn = len(unused)

    return {
        "tool": "texcheck",
        "files": tex_files,
        "bib_files": bib_files,
        "citation_count": len(order),
        "citations": ordered_citations,
        "undefined_keys": undefined,
        "unused_keys": unused,
        "literal_citations": literals,
        "float_conflicts": conflicts,
        "notes": notes,
        "fail": n_fail,
        "warn": n_warn,
    }


def print_report(report: Dict[str, Any]) -> None:
    print(f"texcheck: {report['citation_count']} citation key(s) in first-mention order")
    print("-" * 72)
    for item in report["citations"]:
        print(f"  [{item['index']:>3}] {item['key']:<40} {item['location']}")
    print()
    for note in report["notes"]:
        print(f"[ NOTE] {note}")
    if report["undefined_keys"]:
        print("[ FAIL] UNDEFINED (cited but not in .bib): " + ", ".join(report["undefined_keys"]))
    if report["unused_keys"]:
        print("[ WARN] UNUSED (in .bib but never cited): " + ", ".join(report["unused_keys"]))
    for lit in report["literal_citations"]:
        print(f"[ FAIL] LITERAL NUMERIC CITATION: {lit['token']} at {lit['location']}")
    for conf in report["float_conflicts"]:
        print(f"[ FAIL] FLOAT ORDER: {conf['message']}")
    print()
    print(f"summary: {report['fail']} FAIL, {report['warn']} WARN")
