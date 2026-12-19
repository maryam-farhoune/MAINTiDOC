"""Compare sans reranker / reranker initial / reranker adapté (L2.5).

Usage :
  python scripts/evaluate_reranking.py                       # premier étage dense (BGE-M3)
  python scripts/evaluate_reranking.py --first-stage bm25    # premier étage lexical
  python scripts/evaluate_reranking.py --extra "bge-reranker-v2-m3=BAAI/bge-reranker-v2-m3"
Écrit reports/etape2_reranking.md et .json
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.finetuning.evaluate import evaluate, save_report  # noqa: E402
from maintidoc.finetuning.train import DEFAULT_BASE  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=Path("data/finetuning/dataset_v1"))
    ap.add_argument("--initial", default=DEFAULT_BASE)
    ap.add_argument("--adapted", default="models/rerankers/maintidoc-reranker-v1")
    ap.add_argument("--extra", action="append", default=[], help="nom=modèle (référence supplémentaire)")
    ap.add_argument("--first-stage", choices=["dense", "bm25"], default="dense")
    ap.add_argument("--candidates", type=int, default=20)
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", type=Path, default=Path("reports"))
    a = ap.parse_args()
    rerankers = {"Reranker initial": a.initial, "Reranker adapté (v1)": a.adapted}
    rerankers.update(dict(e.split("=", 1) for e in a.extra))
    stem = "etape2_reranking" if a.first_stage == "dense" else f"etape2_reranking_{a.first_stage}"
    report = evaluate(a.dataset, rerankers, a.first_stage, a.candidates, a.split,
                      cache_dir=Path("data/finetuning/cache"))
    for p in save_report(report, a.out, stem):
        print("écrit :", p)
    print(Path(a.out, f"{stem}.md").read_text(encoding="utf-8"))
