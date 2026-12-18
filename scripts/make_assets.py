"""Generates the demo PDFs (dependency-free minimal PDF writer).

Each PDF's document properties carry only the approved title: no author, company or producer
fields that could reveal the client (PRD §8 scrubbing rule). `evals/run_evals.py` re-checks the bytes.
"""
from __future__ import annotations

import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from otto.config import ASSET_DIR  # noqa: E402
from otto.content import load_content  # noqa: E402


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, title: str, paragraphs: list[str]) -> None:
    lines: list[tuple[int, str]] = [(20, title), (11, "")]
    for p in paragraphs:
        for l in textwrap.wrap(p, 88) or [""]:
            lines.append((11, l))
        lines.append((11, ""))
    lines.append((9, "/prompt - demo asset with fictional data"))
    ops = ["BT", "/F1 11 Tf", "56 780 Td"]
    for size, text in lines:
        ops += [f"/F1 {size} Tf", f"({_esc(text)}) Tj", f"0 -{size + 6} Td"]
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        f"<< /Title ({_esc(title)}) >>".encode("latin-1", "replace"),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def main() -> None:
    c = load_content()
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    for cs in c.case_studies.values():
        for aid in cs.assets:
            a = c.assets[aid]
            if a.type != "pdf" or not a.file:
                continue
            if a.named:
                body = [cs.challenge, cs.approach, cs.outcome]
            else:
                b = cs.blinded
                body = [b.challenge, b.approach, b.outcome]
            write_pdf(ASSET_DIR / a.file, a.title, body)
            print("wrote", a.file)


if __name__ == "__main__":
    main()
