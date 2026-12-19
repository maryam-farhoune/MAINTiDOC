"""Génère le corpus synthétique (32 PDF) puis le jeu de données d'adaptation (L2.3).

Usage : python scripts/generate_corpus.py [--corpus data/corpus] [--dataset data/finetuning/dataset_v1]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.finetuning.corpus import generate_corpus  # noqa: E402
from maintidoc.finetuning.dataset import build_dataset, write_dataset  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    ap.add_argument("--dataset", type=Path, default=Path("data/finetuning/dataset_v1"))
    args = ap.parse_args()
    print(json.dumps(generate_corpus(args.corpus), ensure_ascii=False))
    splits, passages, stats = build_dataset(args.corpus)
    stats = write_dataset(splits, passages, stats, args.dataset)
    print(json.dumps({k: stats[k] for k in ("examples", "total", "rejected")}, ensure_ascii=False))
