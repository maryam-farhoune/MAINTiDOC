"""Tire un échantillon d'exemples pour une relecture humaine (feuille CSV à annoter).

Usage : python scripts/review_dataset.py --n 60   ->  data/finetuning/dataset_v1/review_sample.csv
Colonnes à remplir : ok_positif (o/n), ok_negatif (o/n), commentaire.
"""
import argparse
import csv
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.finetuning.dataset import load_split  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/finetuning/dataset_v1"))
    ap.add_argument("--n", type=int, default=60)
    a = ap.parse_args()
    rows = [e for s in ("train", "val", "test") for e in load_split(a.dataset, s)]
    sample = random.Random(0).sample(rows, min(a.n, len(rows)))
    out = a.dataset / "review_sample.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["id", "question", "reponse_attendue", "positif", "negatif", "ok_positif", "ok_negatif", "commentaire"])
        for e in sample:
            w.writerow([e["id"], e["question"], e["answer"], e["positive"][:1500], e["negative"][:1500], "", "", ""])
    print("écrit :", out)
