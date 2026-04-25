from __future__ import annotations

import argparse
import re
from pathlib import Path

from pypdf import PdfReader

from src.paths import NORMALIZED_DATA_DIR, RAW_PDF_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert raw PDFs into normalized text files.")
    parser.add_argument(
        "--input-dir",
        default=str(RAW_PDF_DIR),
        help="Directory containing source PDF files",
    )
    parser.add_argument(
        "--output-dir",
        default=str(NORMALIZED_DATA_DIR),
        help="Directory where normalized .txt files will be written",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of PDFs to process",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing normalized .txt files",
    )
    return parser.parse_args()


def normalize_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    pages = [normalize_text(page.extract_text() or "") for page in reader.pages]
    return "\n\n".join(page for page in pages if page).strip()


def main() -> None:
    args = parse_args()
    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)

    pdf_paths = sorted(input_dir.glob("*.pdf"))
    if args.limit is not None:
        pdf_paths = pdf_paths[: args.limit]

    if not pdf_paths:
        raise SystemExit(f"No .pdf files found in {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    converted = 0
    skipped = 0
    empty = 0

    for idx, pdf_path in enumerate(pdf_paths, start=1):
        output_path = output_dir / f"{pdf_path.stem}.txt"
        print(f"[pdf {idx}/{len(pdf_paths)}] {pdf_path.name}")

        if output_path.exists() and not args.force:
            skipped += 1
            print(f"    [skip] {output_path.name} already exists")
            continue

        text = extract_pdf_text(pdf_path)
        if not text:
            empty += 1
            print("    [warn] no extractable text found")
            continue

        output_path.write_text(text + "\n", encoding="utf-8")
        converted += 1
        print(f"    [ok] wrote {output_path.name}")

    print(
        "[done] PDF normalization complete: "
        f"processed={len(pdf_paths)}, converted={converted}, skipped={skipped}, empty={empty}"
    )


if __name__ == "__main__":
    main()
