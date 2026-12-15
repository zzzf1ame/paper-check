"""Generate examples/sample.pdf — a minimal PDF that exercises every
floatcheck state (PASS, hyphenated reference, missing caption, missing
callout, numbering gap). Built by hand so the test suite has no heavyweight
PDF-writing dependency.
"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "examples", "sample.pdf")

LINES = [
    "Table 1: Main results across five datasets.",
    "As shown in Table 1, our method improves accuracy on three of them.",
    "Table 2: Ablation study of each component.",
    "The ablation in (Ta-",
    "ble 2) removes one component at a time.",
    "Figure 3: Model architecture overview.",
    "Figure 1 shows the training curves for all baselines.",
    "Algorithm 1: Training loop with early stopping.",
    "Algorithm 1 terminates once the patience is exhausted.",
]


def make_pdf(lines, out_path):
    ops = []
    y = 760
    for line in lines:
        esc = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        ops.append(f"BT /F1 11 Tf 72 {y} Td ({esc}) Tj ET")
        y -= 22
    stream = "\n".join(ops).encode("latin-1", "replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode()
        + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    buf = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(buf)
    buf += f"xref\n0 {len(objects) + 1}\n".encode()
    buf += b"0000000000 65535 f \n"
    for off in offsets:
        buf += f"{off:010d} 00000 n \n".encode()
    buf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode()

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(buf)
    print(f"wrote {out_path} ({len(buf)} bytes)")


if __name__ == "__main__":
    make_pdf(LINES, OUT)
