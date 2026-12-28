"""Ajoute des équipements et un historique FICTIFS pour la démonstration (sans doublon).

Usage : python scripts/seed_demo.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maintidoc.evaluation.corpus import construire  # noqa: E402
from maintidoc.maintenance.repository import get_repository  # noqa: E402

LIEUX = ["Atelier A", "Atelier B", "Station de pompage", "Local compresseurs"]
HISTORIQUE = [
    (date(2026, 3, 4), "préventif", "Graissage des paliers et contrôle visuel, rien à signaler", "Technicien 1", 1.0),
    (date(2026, 6, 17), "correctif", "Alarme acquittée après nettoyage, cause : encrassement", "Technicien 2", 2.5),
    (date(2026, 10, 9), "préventif", "Relevé vibratoire en légère hausse, à surveiller", "Technicien 1", 0.5),
]

if __name__ == "__main__":
    repo = get_repository()
    equipements = {p.equipement: p.famille for p in construire()["passages"]}
    for i, (code, famille) in enumerate(equipements.items()):
        repo.ajouter_equipement(code, famille.capitalize(), LIEUX[i % len(LIEUX)])
        if not repo.historique(code):
            for ligne in HISTORIQUE[:1 + i % 3]:
                repo.ajouter_intervention(code, *ligne)
    print(len(equipements), "équipements fictifs prêts")
