"""Command-line entry point: ``pcheck <refcheck|floatcheck> ...``"""

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .crossref import CrossrefClient
from .refcheck import check_references, collect_references, print_report as print_ref_report
from .floatcheck import check_pdf, print_report as print_float_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pcheck",
        description=(
            "Pre-submission checks for research manuscripts: verify DOIs "
            "against Crossref (refcheck) and ensure every Table/Figure in "
            "the compiled PDF is captioned, cited, and searchable "
            "(floatcheck)."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"pcheck {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ----------------------------- refcheck -----------------------------
    p_ref = sub.add_parser(
        "refcheck",
        help="verify DOIs exist in Crossref (and claimed titles match)",
        description=(
            "Verify DOIs before you submit. Reads DOIs from positional "
            "args and/or a file (.txt, one '<DOI> | <claimed title>' per "
            "line, or .bib). A control DOI is fetched first: if that "
            "fails, the network is down and nothing is reported as a "
            "failure."
        ),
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
        help="minimum claimed-vs-Crossref title similarity to PASS (default 0.60)",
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
        help="check Tables/Figures in a PDF: caption, in-text callout, searchability",
        description=(
            "Simulate what a publisher's technical check does: search the "
            "PDF text for 'Table N' / 'Figure N'. Flags floats without a "
            "caption, without an in-text callout, and references broken "
            "by line breaks or hyphenation (e.g. 'Ta-ble 2'), which are "
            "invisible to a full-text search."
        ),
    )
    p_float.add_argument("pdf", help="path to the compiled PDF")
    p_float.add_argument(
        "--kinds",
        default="Table,Figure,Algorithm",
        help="comma-separated float kinds to check (default: Table,Figure,Algorithm)",
    )
    p_float.add_argument("--json", action="store_true", help="emit JSON report")

    return parser


def run_refcheck(args: argparse.Namespace) -> int:
    refs = collect_references(args.refs, args.file)
    if not refs:
        print("refcheck: no DOIs supplied (positional args or -f FILE)",
              file=sys.stderr)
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


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "refcheck":
        return run_refcheck(args)
    if args.command == "floatcheck":
        return run_floatcheck(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
