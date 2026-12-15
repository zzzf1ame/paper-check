"""Smoke and regression tests for paper-check. Run: python tests/run_tests.py

Pure-logic tests run offline; the refcheck end-to-end tests hit the live
Crossref / doiRA / DataCite APIs (skipped with --offline).
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from paper_check.audit import run_audit  # noqa: E402
from paper_check.floatcheck import analyze_text, stitch_hyphens  # noqa: E402
from paper_check.texcheck import check_tex  # noqa: E402
from paper_check.refcheck import (  # noqa: E402
    check_references,
    collect_from_bib,
    collect_references,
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
check("normalize_doi strips doi: + URL combo",
      normalize_doi("doi: https://dx.doi.org/10.1038/nature14539.") == "10.1038/nature14539")
check("collect_references accepts URL and doi: prefixes",
      len(collect_references(
          ["https://doi.org/10.1038/nature14539", "doi:10.1038/nature14539 | Deep learning"],
          None,
      )) == 2)
check("stitch_hyphens joins Ta-\\nble",
      "Table" in stitch_hyphens("results in (Ta-\nble 2) below"))
check("stitch_hyphens joins soft hyphen U+00AD",
      "Table" in stitch_hyphens("results in (Ta\u00ad\nble 2) below"))

sim_same = title_similarity("Deep Learning", "Deep learning")
sim_diff = title_similarity("Deep learning", "Spatial transformer networks")
sim_html = title_similarity("In vivo CO2 imaging", "<i>In vivo</i> CO<sub>2</sub> imaging")
sim_cjk = title_similarity("基于深度学习的医学影像分割", "基于深度学习的医学影像分析")
check("title_similarity high for same title", sim_same > 0.9, f"{sim_same}")
check("title_similarity low for different titles", sim_diff < 0.5, f"{sim_diff}")
check("title_similarity ignores HTML tags", sim_html > 0.9, f"{sim_html}")
check("title_similarity handles CJK titles", sim_cjk > 0.7, f"{sim_cjk}")

bib = """@string{neurips = {NeurIPS}}
@preamble{"ignored"}
@article{good2020,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish},
  journal = neurips,
  year = 2017,
  doi = {10.55555/attention.123}
}
@article{nested,
  title = {Braces {in} titles are handled},
  doi = {https://doi.org/10.88888/nested.456}
}
@article{singleq,
  title = 'Single quoted title',
  doi = '10.1038/nature14539'
}
@article{nodoi,
  title = "Hallucinated entry without DOI",
  year = {2025}
}
@article{urlfallback,
  title = {DOI in URL field},
  url = {https://doi.org/10.1000/url.789}
}"""
pairs = collect_from_bib(bib)
check("collect_from_bib finds 5 non-meta entries", len(pairs) == 5, f"{pairs}")
check("collect_from_bib normalizes doi URL",
      pairs[1]["doi"] == "10.88888/nested.456" if len(pairs) > 1 else False)
check("collect_from_bib parses single-quoted fields cleanly",
      pairs[2]["doi"] == "10.1038/nature14539" and pairs[2]["claimed_title"] == "Single quoted title",
      str(pairs[2]))
check("collect_from_bib retains entries without DOI",
      pairs[3]["key"] == "nodoi" and pairs[3]["doi"] == "", str(pairs[3]))
check("collect_from_bib falls back to doi.org URL field",
      pairs[4]["doi"] == "10.1000/url.789", str(pairs[4]))


class _FakeClient:
    def get_work(self, doi):
        if doi == "10.1038/nature14539":
            return {"ok": True, "registry": "Crossref", "title": "Deep learning", "container": "Nature", "year": 2015}
        if doi == "10.48550/arXiv.1706.03762":
            return {"ok": True, "registry": "DataCite", "title": "Attention Is All You Need", "container": "arXiv", "year": 2017}
        if doi == "10.7507/1007-9424.202301":
            return {"ok": True, "registry": "ISTIC", "external_registry": True, "title": "", "container": "", "year": None}
        if doi == "10.5000/server-err":
            return {"ok": False, "error": "HTTP 500"}
        return {"ok": False, "not_found": True, "error": "not found in Crossref or DOI registry"}


fake_report = check_references(
    [
        {"key": "ok", "doi": "10.1038/nature14539", "claimed_title": "Deep learning"},
        {"key": "arxiv", "doi": "10.48550/arXiv.1706.03762", "claimed_title": "Attention Is All You Need"},
        {"key": "istic", "doi": "10.7507/1007-9424.202301", "claimed_title": "中文论文"},
        {"key": "nodoi", "doi": "", "claimed_title": "No DOI Paper"},
        {"key": "err", "doi": "10.5000/server-err", "claimed_title": "Server Error"},
    ],
    _FakeClient(),
)
fake_statuses = [i["status"] for i in fake_report["items"]]
check("check_references handles DataCite, external RA, NO_DOI, ERROR",
      fake_statuses == ["PASS", "PASS", "WARN", "NO_DOI", "ERROR"]
      and fake_report["no_doi"] == 1
      and fake_report["error"] == 1,
      f"{fake_statuses}, summary={fake_report['no_doi']}/{fake_report['error']}")

# ----------------------------------------------------------------------
# floatcheck edge cases (offline)
# ----------------------------------------------------------------------
edge_text = (
    "Fig. 1: Overview of system.\n"
    "As shown in Fig. 1 and Figure 2a, performance improves.\n"
    "Figure 2: Detailed breakdown.\n"
    "Table 1: First table.\n"
    "Table 2: Second table.\n"
    "Table 3: Third table.\n"
    "Results are summarized in Tables 1-3.\n"
    "Table 4\n"
    "Standalone caption header above; see Table\n"
    "4 for ablation.\n"
    "TABLE V\n"
    "Roman-numeral IEEE style caption; see Table V and Tables 1\x153.\n"
)
edge_rep = analyze_text(edge_text, ["Table", "Figure"])
edge_map = {(i["kind"], i["number"]): i for i in edge_rep["items"]}
check("Fig. 1 caption + callout PASS",
      edge_map[("Figure", 1)]["status"] == "PASS", str(edge_map[("Figure", 1)]))
check("Figure 2a subfigure callout PASS",
      edge_map[("Figure", 2)]["status"] == "PASS", str(edge_map[("Figure", 2)]))
check("Tables 1-3 range callout (including T1 \\x15 en-dash) PASS for all 3",
      all(edge_map[("Table", k)]["status"] == "PASS" for k in (1, 2, 3)),
      str([edge_map[("Table", k)] for k in (1, 2, 3)]))
check("Table 4 standalone caption + newline break -> WARN (not hyphen FAIL)",
      edge_map[("Table", 4)]["status"] == "WARN" and not edge_map[("Table", 4)]["hyphen_broken"],
      str(edge_map[("Table", 4)]))
check("TABLE V IEEE Roman numeral caption + callout PASS",
      edge_map[("Table", 5)]["status"] == "PASS", str(edge_map[("Table", 5)]))

# ----------------------------------------------------------------------
# floatcheck end-to-end (offline, requires pypdf)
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
# texcheck and unified audit (offline)
# ----------------------------------------------------------------------
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    sub_tex = os.path.join(td, "sec.tex")
    main_tex = os.path.join(td, "main.tex")
    refs_bib = os.path.join(td, "refs.bib")
    with open(sub_tex, "w", encoding="utf-8") as fh:
        fh.write(
            "See \\parencite{ok_key} and \\cite{missing_key} and literal [12].\n"
            "Refer to \\cref{fig:b,fig:a} and Table~\\ref{tab:1}.\n"
            "\\begin{figure}\\caption{A}\\label{fig:a}\\end{figure}\n"
            "\\begin{figure}\\caption{B}\\label{fig:b}\\end{figure}\n"
            "\\begin{table}\\caption{T1}\\label{tab:1}\\end{table}\n"
        )
    with open(main_tex, "w", encoding="utf-8") as fh:
        fh.write("\\begin{document}\n\\input{sec}\n\\end{document}\n")
    with open(refs_bib, "w", encoding="utf-8") as fh:
        fh.write("@string{conf={ICML}}\n@article{ok_key,title={OK}}\n@article{unused_key,title={U}}\n")

    t_rep = check_tex([main_tex], [refs_bib])
    check("texcheck finds undefined, unused, literal, and same-kind float conflict",
          t_rep["undefined_keys"] == ["missing_key"]
          and t_rep["unused_keys"] == ["unused_key"]
          and len(t_rep["literal_citations"]) == 1
          and len(t_rep["float_conflicts"]) == 1
          and t_rep["fail"] == 3 and t_rep["warn"] == 1,
          str(t_rep))

    a_rep = run_audit(pdf_path=SAMPLE_PDF, tex_files=[main_tex], bib_files=[refs_bib], skip_network=True)
    check("unified audit aggregates floatcheck + texcheck offline",
          a_rep["overall"] == "FAIL"
          and "floatcheck" in a_rep["gates"]
          and "texcheck" in a_rep["gates"]
          and a_rep["fail"] == a_rep["gates"]["floatcheck"]["fail"] + a_rep["gates"]["texcheck"]["fail"],
          str({k: a_rep[k] for k in ("overall", "fail", "warn")}))

    # Cross-page hyphenated word before a top float must NOT stitch into 'foTable 1:'
    cross_page_txt = (
        "Summary appears in Table 1 and spans five fo-\n\n"
        "Table 1: Code metadata.\n"
        "cused submodules."
    )
    cp_rep = analyze_text(cross_page_txt, ["Table"])
    check("cross-page hyphen does not stitch onto next-page float caption",
          cp_rep["fail"] == 0 and cp_rep["warn"] == 0 and cp_rep["items"][0]["caption"],
          str(cp_rep))

# ----------------------------------------------------------------------
# refcheck end-to-end (network, optional)
# ----------------------------------------------------------------------
if "--offline" not in sys.argv:
    print("\n-- refcheck e2e (live Crossref + DataCite) --")
    proc = subprocess.run(
        [sys.executable, "-m", "paper_check", "refcheck", "-f", SAMPLE_REFS,
         "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    if proc.returncode == 1:
        report = json.loads(proc.stdout)
        statuses = [i["status"] for i in report["items"]]
        check("refcheck e2e statuses (PASS,WARN,FAIL,FAIL)",
              statuses == ["PASS", "WARN", "FAIL", "FAIL"], str(statuses))
    else:
        check("refcheck e2e ran", False, proc.stderr[:200])

    proc_dc = subprocess.run(
        [sys.executable, "-m", "paper_check", "refcheck",
         "https://doi.org/10.48550/arXiv.1706.03762 | Attention Is All You Need",
         "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    if proc_dc.returncode == 0:
        dc_report = json.loads(proc_dc.stdout)
        item = dc_report["items"][0]
        check("refcheck e2e resolves arXiv DOI via DataCite",
              item["status"] == "PASS" and item.get("registry") == "DataCite",
              str(item))
    else:
        check("refcheck e2e DataCite ran", False, f"rc={proc_dc.returncode} {proc_dc.stderr[:200]}")
else:
    print("\n(skipped refcheck e2e: --offline)")

# ----------------------------------------------------------------------
print()
if failures:
    print(f"{len(failures)} test(s) FAILED: {failures}")
    sys.exit(1)
print("all tests passed")
