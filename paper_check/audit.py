"""``pcheck audit`` — unified pre-submission mechanical gate.

Composes ``floatcheck`` (compiled PDF), ``texcheck`` (LaTeX source), and
``refcheck`` (DOI resolution & title matching) into a single machine-readable
report and deterministic exit code.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .crossref import CrossrefClient
from .floatcheck import check_pdf
from .refcheck import check_references, collect_references
from .texcheck import check_tex


def run_audit(
    *,
    pdf_path: Optional[str] = None,
    tex_files: Optional[List[str]] = None,
    bib_files: Optional[List[str]] = None,
    kinds: Optional[List[str]] = None,
    title_threshold: float = 0.60,
    mailto: Optional[str] = None,
    delay: float = 0.5,
    skip_network: bool = False,
    expand_inputs: bool = True,
) -> Dict[str, Any]:
    """Run all requested deterministic gates and aggregate verdicts."""
    gates: Dict[str, Any] = {}
    total_fail = 0
    total_warn = 0
    total_error = 0
    total_no_doi = 0

    if pdf_path:
        f_rep = check_pdf(pdf_path, kinds or ["Table", "Figure", "Algorithm"])
        gates["floatcheck"] = f_rep
        total_fail += f_rep["fail"]
        total_warn += f_rep["warn"]

    if tex_files:
        t_rep = check_tex(tex_files, bib_files or [], expand=expand_inputs)
        gates["texcheck"] = t_rep
        total_fail += t_rep["fail"]
        total_warn += t_rep["warn"]

    if bib_files and not skip_network:
        refs: List[Dict[str, str]] = []
        for bf in bib_files:
            refs.extend(collect_references([], bf))
        client = CrossrefClient(mailto=mailto, delay=delay)
        conn_err = client.check_connectivity()
        if conn_err:
            gates["refcheck"] = {
                "tool": "refcheck",
                "status": "NETWORK_ERROR",
                "error": conn_err,
                "fail": 0,
                "warn": 0,
                "error_count": 1,
                "no_doi": 0,
            }
            total_error += 1
        else:
            r_rep = check_references(refs, client, title_threshold=title_threshold)
            gates["refcheck"] = r_rep
            total_fail += r_rep["fail"]
            total_warn += r_rep["warn"]
            total_error += r_rep.get("error", 0)
            total_no_doi += r_rep.get("no_doi", 0)

    overall = "PASS"
    if total_fail > 0:
        overall = "FAIL"
    elif total_error > 0:
        overall = "ERROR"
    elif total_warn > 0 or total_no_doi > 0:
        overall = "WARN"

    return {
        "tool": "audit",
        "overall": overall,
        "fail": total_fail,
        "warn": total_warn,
        "error": total_error,
        "no_doi": total_no_doi,
        "gates": gates,
    }


def print_report(report: Dict[str, Any]) -> None:
    print("paper-check unified audit")
    print("=" * 72)
    for name, sub in report["gates"].items():
        if sub.get("status") == "NETWORK_ERROR":
            print(f"[ERROR] {name:<12} {sub['error']}")
            continue
        extra = []
        if sub.get("no_doi"):
            extra.append(f"{sub['no_doi']} NO_DOI")
        if sub.get("error"):
            extra.append(f"{sub['error']} ERROR")
        status = "FAIL" if sub.get("fail") else ("ERROR" if sub.get("error") else ("WARN" if (sub.get("warn") or sub.get("no_doi")) else "PASS"))
        tail = f", {', '.join(extra)}" if extra else ""
        print(f"[{status:>5}] {name:<12} {sub.get('fail', 0)} FAIL, {sub.get('warn', 0)} WARN{tail}")
    print("-" * 72)
    print(
        f"overall: {report['overall']} "
        f"({report['fail']} FAIL, {report['warn']} WARN, "
        f"{report['no_doi']} NO_DOI, {report['error']} ERROR)"
    )
