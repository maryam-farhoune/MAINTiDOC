"""Lecture de la sortie JSON, normalisation et métriques d'extraction."""
import json
import re
from datetime import datetime
from pathlib import Path

METRIQUES = ["json_strict", "json_valide", "champs", "numero", "total_ttc", "lignes", "facture_exacte", "totaux_coherents"]
DATES = {"date", "date_echeance"}
NOMBRES = {"quantite", "prix_unitaire_ht", "montant_ht", "total_ht", "taux_tva", "montant_tva", "total_ttc"}


def parser(brut):
    """Retourne (dict ou None, strict) ; strict = la sortie brute est déjà un objet JSON."""
    try:
        p = json.loads(brut)
        return (p, True) if isinstance(p, dict) else (None, False)
    except ValueError:
        pass
    trouve = re.search(r"\{.*\}", brut, re.DOTALL)
    try:
        p = json.loads(trouve.group(0)) if trouve else None
        return (p, False) if isinstance(p, dict) else (None, False)
    except ValueError:
        return None, False


def normaliser(cle, v):
    """Tolère JJ/MM/AAAA et les nombres écrits à la française ; le reste est inchangé."""
    if cle in DATES and isinstance(v, str):
        try:
            return datetime.strptime(v.strip(), "%d/%m/%Y").date().isoformat()
        except ValueError:
            return v
    if cle in NOMBRES:
        if isinstance(v, str):
            v = re.sub(r"\s|%", "", v).replace(",", ".")
        try:
            return v if isinstance(v, bool) else round(float(v), 2)
        except (TypeError, ValueError):
            return v
    return v


def aplatir(x, chemin=()):
    """{"client": {"ville": "Fès"}} -> {("client", "ville"): "Fès"}"""
    if isinstance(x, dict) and x:
        return {k: v for c, y in x.items() for k, v in aplatir(y, chemin + (c,)).items()}
    if isinstance(x, list) and x:
        return {k: v for i, y in enumerate(x) for k, v in aplatir(y, chemin + (i,)).items()}
    return {chemin: normaliser(chemin[-1] if chemin else None, x)}


def totaux_coherents(plat):
    """Contrôle sans la cible : somme des lignes = HT et HT + TVA = TTC."""
    try:
        somme = sum(v for k, v in plat.items() if k and k[0] == "lignes" and k[-1] == "montant_ht")
        ht, tva, ttc = plat[("total_ht",)], plat[("montant_tva",)], plat[("total_ttc",)]
        return abs(somme - ht) < 0.02 and abs(ht + tva - ttc) < 0.02
    except (KeyError, TypeError):
        return False


def noter(brut, attendu):
    """Scores (0 à 1) d'une facture. Une sortie illisible vaut 0 partout."""
    pred, strict = parser(brut)
    if pred is None:
        return dict.fromkeys(METRIQUES, 0.0)
    a, p = aplatir(attendu), aplatir(pred)
    justes = {k for k in a.keys() & p.keys() if a[k] == p[k]}
    lignes = lambda plat: {k: v for k, v in plat.items() if k and k[0] == "lignes"}
    return {
        "json_strict": float(strict),
        "json_valide": 1.0,
        "champs": len(justes) / len(a.keys() | p.keys()),  # les champs inventés pénalisent
        "numero": float(("numero",) in justes),
        "total_ttc": float(("total_ttc",) in justes),
        "lignes": float(lignes(a) == lignes(p)),
        "facture_exacte": float(a == p),
        "totaux_coherents": float(totaux_coherents(p)),
    }


def erreurs(brut, attendu):
    """Liste (champ, attendu, obtenu) des différences."""
    pred, _ = parser(brut)
    a, p = aplatir(attendu), aplatir(pred or {})
    cles = [k for k in [*a, *(k for k in p if k not in a)] if k]
    return [(".".join(map(str, k)), a.get(k), p.get(k)) for k in cles if k not in a or k not in p or a[k] != p[k]]


def evaluer(model, processor, exemples, racine, nom=""):
    """Moyenne des métriques sur toutes les factures + détail par facture."""
    from tqdm.auto import tqdm

    from src.modele import predire

    details = []
    for ex in tqdm(exemples, desc=nom):
        brut = predire(model, processor, Path(racine) / ex["image"])
        details.append({"image": ex["image"], "attendu": ex["label"], "obtenu": brut, "scores": noter(brut, ex["label"])})
    res = {m: sum(d["scores"][m] for d in details) / len(details) for m in METRIQUES}
    print(f"=== {nom} ({len(details)} factures) ===")
    for m in METRIQUES:
        print(f"  {m:<17}: {res[m]:.1%}")
    return res, details
