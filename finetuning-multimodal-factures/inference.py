"""Extraire le JSON d'une ou plusieurs factures avec le modèle fine-tuné.

Usage :
    python inference.py ma_facture.jpg
"""
import argparse
import json

from peft import PeftModel

from src.evaluation import parser as lire_json
from src.modele import BASE, charger_base, predire


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="+", help="image(s) de facture")
    ap.add_argument("--base", default=BASE, help="modèle de base")
    ap.add_argument("--adaptateur", default="resultats/adaptateur", help="dossier de l'adaptateur LoRA")
    args = ap.parse_args()

    model, processor = charger_base(args.base)
    model = PeftModel.from_pretrained(model, args.adaptateur).eval()
    for chemin in args.images:
        brut = predire(model, processor, chemin)
        pred, _ = lire_json(brut)
        print(json.dumps({"image": chemin, "facture": pred if pred is not None else brut}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
