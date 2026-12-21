"""Builds the delivery PDF from TFI_entrega.html.

Requirements: Google Chrome (headless print, renders the Mermaid diagrams) and `pip install pypdf reportlab`.
    python docs/entrega/build.py
Output: docs/TFI_Agente_Soporte_Sin_Internet.pdf (with page numbers, from page 2 on).
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "TFI_entrega.html"
OUTPUT = HERE.parent / "TFI_Agente_Soporte_Sin_Internet.pdf"
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
]


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        path = candidate if Path(candidate).exists() else shutil.which(candidate)
        if path:
            return path
    sys.exit("No encontré Google Chrome o Chromium para imprimir el PDF.")


def print_to_pdf(chrome: str, target: Path) -> None:
    subprocess.run([
        chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
        "--virtual-time-budget=20000", "--run-all-compositor-stages-before-draw",
        f"--print-to-pdf={target}", SOURCE.as_uri(),
    ], check=True, capture_output=True)


def add_page_numbers(raw: Path, output: Path) -> int:
    writer = PdfWriter(clone_from=str(raw))
    total = len(writer.pages)
    for index, page in enumerate(writer.pages, start=1):
        if index > 1:  # no number on the cover
            buffer = io.BytesIO()
            width, _ = A4
            c = canvas.Canvas(buffer, pagesize=A4)
            c.setFont("Helvetica", 8)
            c.setFillGray(0.45)
            c.drawString(48, 28, "TFI · Agente de soporte «Sin internet» · Cristian Garcilazo")
            c.drawRightString(width - 48, 28, f"{index} / {total}")
            c.save()
            buffer.seek(0)
            page.merge_page(PdfReader(buffer).pages[0])
    writer.add_metadata({"/Title": "TFI · Agente de soporte «Sin internet»", "/Author": "Cristian Garcilazo"})
    with output.open("wb") as handle:
        writer.write(handle)
    return total


def main() -> None:
    chrome = find_chrome()
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "raw.pdf"
        print_to_pdf(chrome, raw)
        pages = add_page_numbers(raw, OUTPUT)
    print(f"{OUTPUT} ({pages} páginas)")


if __name__ == "__main__":
    main()
