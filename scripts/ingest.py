"""Indexe un ou plusieurs PDF dans PGVector.

Usage : python scripts/ingest.py data/pdfs/attention_is_all_you_need.pdf [--no-images]
"""
import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.indexing.indexer import ingest_pdf  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("pdfs", nargs="+", type=Path)
    ap.add_argument("--no-images", action="store_true", help="ignore CLIP / VLM")
    args = ap.parse_args()
    for pdf in args.pdfs:
        print(ingest_pdf(pdf, with_images=not args.no_images))
