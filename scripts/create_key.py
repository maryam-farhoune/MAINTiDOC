"""Crée une clé d'API.

Usage : python scripts/create_key.py amina responsable
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.security import ROLES, creer_cle  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("nom")
    ap.add_argument("role", choices=ROLES)
    a = ap.parse_args()
    cle, entree = creer_cle(a.nom, a.role)
    print(f"Clé de {a.nom} (affichée une seule fois) :\n  {cle}\n\nÀ ajouter dans API_KEYS du fichier .env (séparer par des virgules) :\n  {entree}")
