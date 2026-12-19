"""Adapte le reranker sur le jeu de données (L2.4). GPU conseillé (Colab T4 : ~5 min).

Usage : python scripts/train_reranker.py [--base cross-encoder/mmarco-mMiniLMv2-L12-H384-v1]
                                         [--out models/rerankers/maintidoc-reranker-v1] [--epochs 3]
"""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.finetuning.train import TrainConfig, train  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    d = TrainConfig()
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=d.base_model)
    ap.add_argument("--dataset", default=d.dataset_dir)
    ap.add_argument("--out", default=d.output_dir)
    ap.add_argument("--epochs", type=int, default=d.epochs)
    ap.add_argument("--batch-size", type=int, default=d.batch_size)
    ap.add_argument("--lr", type=float, default=d.lr)
    ap.add_argument("--max-length", type=int, default=d.max_length)
    ap.add_argument("--max-steps", type=int, default=None)
    a = ap.parse_args()
    card = train(TrainConfig(base_model=a.base, dataset_dir=a.dataset, output_dir=a.out, epochs=a.epochs,
                             batch_size=a.batch_size, lr=a.lr, max_length=a.max_length, max_steps=a.max_steps))
    print(json.dumps({k: card[k] for k in ("name", "validation_before", "best", "duration_s")}, indent=2))
