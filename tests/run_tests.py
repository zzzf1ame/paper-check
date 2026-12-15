"""Smoke tests for paper-check. Run: python tests/run_tests.py

Pure-logic tests run offline; the refcheck end-to-end test hits the live
Crossref API (skipped with --offline).
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from paper_check.floatcheck import analyze_text, stitch_hyphens  # noqa: E402
from paper_check.refcheck import (  # noqa: E402
    collect_from_bib,
    normalize_doi,
    title_similarity,
)

SAMPLE_PDF = os.path.join(ROOT, "examples", "sample.pdf")
SAMPLE_REFS = os.path.join(HERE, "sample_refs.txt")

failures = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" - {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(name)


# ----------------------------------------------------------------------
# pure logic (offline)
# ----------------------------------------------------------------------
check("normalize_doi strips doi.org URL",
      normalize_doi("https://doi.org/10.1038/nature14539") == "10.1038/nature14539")
check("normalize_doi strips doi: tag",
      normalize_doi("doi: 10.1038/nature14539") == "10.1038/nature14539")
check("stitch_hyphens joins Ta-\\nble",
      "Table" in stitch_hyphens("results in (Ta-\nble 2) below"))

sim_same = title_similarity("Deep Learning", "Deep learning")
sim_diff = title_similarity("Deep learning", "Spatial transformer networks")
check("title_similarity high for same title", sim_same > 0.9, f"{sim_same}")
check("title_similarity low for different titles", sim_diff < 0.5, f"{sim_diff}")

bib = """@article{good2020,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish},
  journal = {NeurIPS},
  year = {2017},
  doi = {10.55555/attention.123}
}
@article{nested,
  title = {Braces {in} titles are handled},
  doi = {https://doi.org/10.88888/nested.456}
}"""
pairs = collect_from_bib(bib)
check("collect_from_bib finds 2 entries", len(pairs) == 2, f"{pairs}")
check("collect_from_bib normalizes doi URL",
      pairs[1]["doi"] == "10.88888/nested.456" if len(pairs) > 1 else False)

# ----------------------------------------------------------------------
# floatcheck end-to-end (offline)
# ----------------------------------------------------------------------
from tests.make_sample_pdf import make_pdf, LINES  # noqa: E402

if not os.path.exists(SAMPLE_PDF):
    make_pdf(LINES, SAMPLE_PDF)

from pypdf import PdfReader  # noqa: E402

raw = "\n".join((p.extract_text() or "") for p in PdfReader(SAMPLE_PDF).pages)
report = analyze_text(raw, ["Table", "Figure", "Algorithm"])
by_key = {(i["kind"], i["number"]): i for i in report["items"]}

t1 = by_key.get(("Table", 1))
check("Table 1 PASS (caption+callout+searchable)",
      t1 and t1["status"] == "PASS", str(t1))
t2 = by_key.get(("Table", 2))
check("Table 2 FAIL (hyphenated body reference)",
      t2 and t2["status"] == "FAIL" and t2["hyphen_broken"], str(t2))
f1 = by_key.get(("Figure", 1))
check("Figure 1 FAIL (no caption)",
      f1 and f1["status"] == "FAIL" and not f1["caption"], str(f1))
f3 = by_key.get(("Figure", 3))
check("Figure 3 FAIL (no callout)",
      f3 and f3["status"] == "FAIL" and f3["callouts"] == 1, str(f3))
alg1 = by_key.get(("Algorithm", 1))
check("Algorithm 1 PASS", alg1 and alg1["status"] == "PASS", str(alg1))
gap = [i for i in report["items"] if i["number"] is None and i["kind"] == "Figure"]
check("Figure numbering gap flagged (missing 2)",
      gap and "2" in gap[0]["detail"], str(gap))

# ----------------------------------------------------------------------
# refcheck end-to-end (network, optional)
# ----------------------------------------------------------------------
if "--offline" not in sys.argv:
    print("\n-- refcheck e2e (live Crossref) --")
    proc = subprocess.run(
        [sys.executable, "-m", "paper_check", "refcheck", "-f", SAMPLE_REFS,
         "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    if proc.returncode == 1:
        import json
        report = json.loads(proc.stdout)
        statuses = [i["status"] for i in report["items"]]
        check("refcheck e2e statuses (PASS,WARN,FAIL,FAIL)",
              statuses == ["PASS", "WARN", "FAIL", "FAIL"], str(statuses))
    else:
        check("refcheck e2e ran", False, proc.stderr[:200])
else:
    print("\n(skipped refcheck e2e: --offline)")

# ----------------------------------------------------------------------
print()
if failures:
    print(f"{len(failures)} test(s) FAILED: {failures}")
    sys.exit(1)
print("all tests passed")
