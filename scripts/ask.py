"""Pose une question en ligne de commande.

Usage : python scripts/ask.py "Combien de têtes d'attention utilise le modèle de base ?" [--simple]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.agent.agent import MaintiDocAgent  # noqa: E402
from maintidoc.rag.pipeline import RAGPipeline  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--simple", action="store_true", help="RAG simple au lieu de l'agent")
    args = ap.parse_args()
    ans = RAGPipeline().answer(args.question) if args.simple else MaintiDocAgent().run(args.question)
    print(ans.answer, "\n")
    for t in ans.trace:
        print("  outil :", t["tool"], t["args"])
    for i, h in enumerate(ans.sources, 1):
        print(f"  {'*' if i in ans.cited else ' '} [S{i}] {h.element_type:5s} {h.ref}")
