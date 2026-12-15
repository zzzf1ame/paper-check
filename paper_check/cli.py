"""Command-line entry point: ``pcheck <refcheck|floatcheck|texcheck|audit> ...``"""

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .audit import print_report as print_audit_report
from .audit import run_audit
from .crossref import CrossrefClient
from .floatcheck import check_pdf, print_report as print_float_report
from .refcheck import check_references, collect_references, print_report as print_ref_report
from .texcheck import check_tex, print_report as print_tex_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pcheck",
        description=(
            "Pre-submission checks for research manuscripts: verify DOIs "
            "(refcheck), check PDF float searchability (floatcheck), audit "
            "LaTeX citation/float ordering (texcheck), or run the unified "
            "gate (audit)."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"pcheck {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ----------------------------- refcheck -----------------------------
    p_ref = sub.add_parser(
        "refcheck",
        help="verify DOIs exist (Crossref + doiRA/DataCite) and titles match",
    )
    p_ref.add_argument(
        "refs",
        nargs="*",
        help="DOIs ('10.1234/xxx') or '<DOI> | <claimed title>' pairs",
    )
    p_ref.add_argument(
        "-f", "--file",
        help="path to a .txt (one DOI per line) or .bib file",
    )
    p_ref.add_argument(
        "--title-threshold",
        type=float,
        default=0.60,
        help="minimum claimed-vs-returned title similarity to PASS (default 0.60)",
    )
    p_ref.add_argument(
        "--mailto",
        help="your e-mail for the Crossref politeness pool (recommended)",
    )
    p_ref.add_argument(
        "--delay", type=float, default=0.5, help="seconds between requests"
    )
    p_ref.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 on WARN (title mismatch / external registry) or NO_DOI as well as FAIL",
    )
    p_ref.add_argument("--json", action="store_true", help="emit JSON report")

    # ---------------------------- floatcheck ----------------------------
    p_float = sub.add_parser(
        "floatcheck",
        help="check Tables/Figures/Algorithms in a PDF: caption, callout, searchability",
    )
    p_float.add_argument("pdf", help="path to the compiled PDF")
    p_float.add_argument(
        "--kinds",
        default="Table,Figure,Algorithm",
        help="comma-separated float kinds to check (default: Table,Figure,Algorithm)",
    )
    p_float.add_argument("--json", action="store_true", help="emit JSON report")

    # ----------------------------- texcheck -----------------------------
    p_tex = sub.add_parser(
        "texcheck",
        help="audit LaTeX citation keys, literal [12] cites, and same-kind float order",
    )
    p_tex.add_argument("tex", nargs="+", help=".tex file(s) to audit")
    p_tex.add_argument(
        "--bib", action="append", default=[], help=".bib file(s) for defined/unused key check"
    )
    p_tex.add_argument(
        "--no-expand", action="store_true", help="do not expand \\input/\\include"
    )
    p_tex.add_argument(
        "--strict", action="store_true", help="exit 1 on WARN (unused .bib keys) as well as FAIL"
    )
    p_tex.add_argument("--json", action="store_true", help="emit JSON report")

    # ------------------------------ audit -------------------------------
    p_audit = sub.add_parser(
        "audit",
        help="run unified pre-submission gate (floatcheck + texcheck + refcheck)",
    )
    p_audit.add_argument("--pdf", help="path to the compiled manuscript PDF")
    p_audit.add_argument("--tex", action="append", default=[], help=".tex entry file(s)")
    p_audit.add_argument("--bib", action="append", default=[], help=".bib file(s)")
    p_audit.add_argument(
        "--kinds",
        default="Table,Figure,Algorithm",
        help="comma-separated float kinds for floatcheck",
    )
    p_audit.add_argument("--title-threshold", type=float, default=0.60)
    p_audit.add_argument("--mailto", help="e-mail for Crossref politeness pool")
    p_audit.add_argument("--delay", type=float, default=0.5)
    p_audit.add_argument(
        "--skip-network",
        action="store_true",
        help="skip online DOI verification (offline CI mode)",
    )
    p_audit.add_argument("--no-expand", action="store_true")
    p_audit.add_argument("--strict", action="store_true")
    p_audit.add_argument("--json", action="store_true")

    return parser


def run_refcheck(args: argparse.Namespace) -> int:
    refs = collect_references(args.refs, args.file)
    if not refs:
        print("refcheck: no DOIs supplied (positional args or -f FILE)", file=sys.stderr)
        return 2
    client = CrossrefClient(mailto=args.mailto, delay=args.delay)
    error = client.check_connectivity()
    if error:
        print("refcheck: NETWORK SELF-CHECK FAILED", file=sys.stderr)
        print(error, file=sys.stderr)
        return 2
    report = check_references(refs, client, title_threshold=args.title_threshold)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_ref_report(report)
    if report["fail"]:
        return 1
    if report.get("error"):
        return 2
    if args.strict and (report["warn"] or report.get("no_doi")):
        return 1
    return 0


def run_floatcheck(args: argparse.Namespace) -> int:
    kinds: List[str] = [k.strip().capitalize() for k in args.kinds.split(",") if k.strip()]
    for k in kinds:
        if k not in ("Table", "Figure", "Algorithm"):
            print(f"floatcheck: unknown kind {k!r}", file=sys.stderr)
            return 2
    report = check_pdf(args.pdf, kinds)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_float_report(report)
    if report["fail"]:
        return 1
    return 0


def run_texcheck(args: argparse.Namespace) -> int:
    report = check_tex(args.tex, args.bib, expand=not args.no_expand)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_tex_report(report)
    if report["fail"]:
        return 1
    if args.strict and report["warn"]:
        return 1
    return 0


def run_audit_cmd(args: argparse.Namespace) -> int:
    if not (args.pdf or args.tex or args.bib):
        print("audit: specify at least one of --pdf, --tex, or --bib", file=sys.stderr)
        return 2
    kinds = [k.strip().capitalize() for k in args.kinds.split(",") if k.strip()]
    for k in kinds:
        if k not in ("Table", "Figure", "Algorithm"):
            print(f"audit: unknown float kind {k!r}", file=sys.stderr)
            return 2
    report = run_audit(
        pdf_path=args.pdf,
        tex_files=args.tex,
        bib_files=args.bib,
        kinds=kinds,
        title_threshold=args.title_threshold,
        mailto=args.mailto,
        delay=args.delay,
        skip_network=args.skip_network,
        expand_inputs=not args.no_expand,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_audit_report(report)
    if report["fail"]:
        return 1
    if report["error"]:
        return 2
    if args.strict and (report["warn"] or report["no_doi"]):
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "refcheck":
        return run_refcheck(args)
    if args.command == "floatcheck":
        return run_floatcheck(args)
    if args.command == "texcheck":
        return run_texcheck(args)
    if args.command == "audit":
        return run_audit_cmd(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
