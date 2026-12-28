"""Générer un jeu de factures fictives : images JPEG + JSON attendu.

Usage :
    python generer_factures.py                 # 300 factures (240 / 30 / 30)
    python generer_factures.py --n 50 --graine 7
"""
import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

import matplotlib
from PIL import Image, ImageDraw, ImageFilter, ImageFont

LARGEUR, HAUTEUR = 1200, 1697  # A4 à environ 145 dpi
POLICES = Path(matplotlib.get_data_path()) / "fonts" / "ttf"  # DejaVu, livrée avec matplotlib

NOMS = ["Atlasia", "Nourtech", "Zelligo", "Bahria", "Safranor", "Rifana", "Medinova", "Oasiris", "Arganova", "Tamouda"]
ACTIVITES = ["Services", "Distribution", "Conseil", "Industrie", "Négoce", "Solutions"]
FORMES = ["SARL", "SA", "SARL AU"]
VOIES = ["rue", "avenue", "boulevard"]
LIEUX = ["des Oliviers", "de la Liberté", "Ibn Sina", "des Palmiers", "de l'Océan", "Al Massira", "du Marché", "des Écoles"]
VILLES = ["Casablanca", "Rabat", "Fès", "Meknès", "Tanger", "Agadir", "Kénitra", "Tétouan", "El Jadida", "Béni Mellal"]
PAIEMENTS = ["Virement", "Chèque", "Espèces", "Carte bancaire"]
ARTICLES = {  # désignation -> prix de base HT
    "Clavier mécanique": 420, "Écran 24 pouces": 1450, "Câble HDMI 2 m": 65, "Ramette papier A4": 48,
    "Chaise de bureau": 890, "Lampe LED": 175, "Disque dur externe 2 To": 760, "Webcam HD": 340,
    "Casque audio": 510, "Station d'accueil USB-C": 980, "Classeur à levier": 22.5, "Agrafeuse": 55,
    "Onduleur 850 VA": 1120, "Switch 8 ports": 295, "Tableau blanc": 430, "Batterie portable": 260,
}
COULEURS = ["#1f4e79", "#7a2e3a", "#3d5a3c", "#4a3f73", "#a0522d"]


def tirer_societe(rng):
    return {
        "nom": f"{rng.choice(NOMS)} {rng.choice(ACTIVITES)} {rng.choice(FORMES)}",
        "adresse": f"{rng.randint(1, 250)}, {rng.choice(VOIES)} {rng.choice(LIEUX)}",
        "ville": rng.choice(VILLES),
    }


def tirer_facture(i, rng):
    """Contenu d'une facture ; les totaux sont calculés, donc toujours cohérents."""
    jour = date(2025, 1, 1) + timedelta(days=rng.randrange(700))
    fournisseur, client = tirer_societe(rng), tirer_societe(rng)
    while client["nom"] == fournisseur["nom"]:
        client = tirer_societe(rng)
    lignes = []
    for designation in rng.sample(list(ARTICLES), rng.randint(1, 7)):
        quantite = rng.randint(1, 15)
        prix = round(ARTICLES[designation] * rng.uniform(0.8, 1.25), 2)
        lignes.append({"designation": designation, "quantite": quantite,
                       "prix_unitaire_ht": prix, "montant_ht": round(quantite * prix, 2)})
    total_ht = round(sum(l["montant_ht"] for l in lignes), 2)
    taux = rng.choice([20, 20, 20, 14, 10, 7])
    tva = round(total_ht * taux / 100, 2)
    return {
        "numero": f"FAC-{jour.year}-{i:05d}",
        "date": jour.isoformat(),
        "date_echeance": (jour + timedelta(days=rng.choice([15, 30, 45, 60]))).isoformat(),
        "mode_paiement": rng.choice(PAIEMENTS),
        "devise": "MAD",
        "fournisseur": fournisseur,
        "client": client,
        "lignes": lignes,
        "total_ht": total_ht,
        "taux_tva": taux,
        "montant_tva": tva,
        "total_ttc": round(total_ht + tva, 2),
    }


def police(taille, gras=False):
    return ImageFont.truetype(str(POLICES / ("DejaVuSans-Bold.ttf" if gras else "DejaVuSans.ttf")), taille)


def montant(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def date_fr(iso):
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def dessiner(f, modele, couleur):
    """Dessine la facture selon une des 3 mises en page (0, 1 ou 2)."""
    im = Image.new("RGB", (LARGEUR, HAUTEUR), "white")
    d = ImageDraw.Draw(im)
    noir, gris = "#222222", "#666666"

    def texte(x, y, t, taille=24, gras=False, fill=noir, ancre="la"):
        d.text((x, y), str(t), font=police(taille, gras), fill=fill, anchor=ancre)

    def bloc(x, y, titre, s):
        texte(x, y, titre, 20, True, couleur)
        texte(x, y + 38, s["nom"], 27, True)
        texte(x, y + 80, s["adresse"])
        texte(x, y + 116, s["ville"])

    infos = [("Date", date_fr(f["date"])), ("Échéance", date_fr(f["date_echeance"])), ("Règlement", f["mode_paiement"])]

    if modele == 0:  # bandeau plein, sociétés côte à côte
        d.rectangle((0, 0, LARGEUR, 170), fill=couleur)
        texte(80, 85, "FACTURE", 52, True, "white", "lm")
        texte(1120, 85, f["numero"], 32, True, "white", "rm")
        for x, (nom, val) in zip((80, 450, 820), infos):
            texte(x, 220, nom, 20, fill=gris)
            texte(x, 252, val, 26, True)
        bloc(80, 360, "FOURNISSEUR", f["fournisseur"])
        bloc(640, 360, "CLIENT", f["client"])
        y = 590
    elif modele == 1:  # style lettre : fournisseur en en-tête, client à droite
        bloc(80, 80, "FOURNISSEUR", f["fournisseur"])
        d.line((80, 270, 1120, 270), fill=couleur, width=4)
        bloc(640, 310, "FACTURÉ À", f["client"])
        texte(80, 310, "Facture n°", 24, fill=gris)
        texte(80, 344, f["numero"], 32, True, couleur)
        for k, (nom, val) in enumerate(infos):
            texte(80, 400 + 38 * k, f"{nom} : {val}")
        y = 590
    else:  # titre centré, informations dans un cadre
        texte(600, 90, "Facture", 56, True, couleur, "mm")
        texte(600, 155, f["numero"], 30, False, noir, "mm")
        bloc(80, 220, "ÉMETTEUR", f["fournisseur"])
        bloc(80, 410, "DESTINATAIRE", f["client"])
        d.rectangle((720, 220, 1120, 480), outline=couleur, width=3)
        for k, (nom, val) in enumerate(infos):
            texte(745, 240 + 78 * k, nom, 20, fill=gris)
            texte(745, 268 + 78 * k, val, 26, True)
        y = 620

    # Tableau des articles
    colonnes = [(100, "la"), (690, "ra"), (900, "ra"), (1100, "ra")]
    if modele == 1:
        d.line((80, y + 54, 1120, y + 54), fill=couleur, width=3)
    else:
        d.rectangle((80, y, 1120, y + 54), fill=couleur)
    for (x, a), t in zip(colonnes, ("Désignation", "Qté", "Prix unit. HT", "Montant HT")):
        texte(x, y + 14, t, 21, True, couleur if modele == 1 else "white", a)
    y += 54
    for k, l in enumerate(f["lignes"]):
        if modele == 0 and k % 2:
            d.rectangle((80, y, 1120, y + 62), fill="#f2f2f2")
        if modele == 2:
            d.line((80, y + 62, 1120, y + 62), fill="#bbbbbb", width=2)
        valeurs = (l["designation"], l["quantite"], montant(l["prix_unitaire_ht"]), montant(l["montant_ht"]))
        for (x, a), v in zip(colonnes, valeurs):
            texte(x, y + 17, v, 24, ancre=a)
        y += 62
    d.line((80, y, 1120, y), fill=couleur, width=3)

    # Totaux
    texte(100, y + 45, f"Devise : {f['devise']}", 24, True, couleur)
    y += 40
    for nom, val, gras in (("Total HT", f["total_ht"], False), (f"TVA ({f['taux_tva']} %)", f["montant_tva"], False),
                           ("Total TTC", f["total_ttc"], True)):
        texte(700, y, nom, 30 if gras else 24, gras, couleur if gras else noir)
        texte(1100, y, montant(val), 30 if gras else 24, gras, couleur if gras else noir, "ra")
        y += 54
    texte(600, 1640, "Document fictif, sans valeur commerciale", 18, fill=gris, ancre="mm")
    return im


def effet_scan(im, rng):
    """Légère rotation et léger flou, comme une facture scannée."""
    im = im.rotate(rng.uniform(-1.2, 1.2), resample=Image.BICUBIC, fillcolor="white")
    return im.filter(ImageFilter.GaussianBlur(rng.uniform(0, 0.8)))


def generer(dossier="factures", n=300, graine=42):
    """Écrit les images et train / validation / test.jsonl (80 / 10 / 10 %)."""
    if n < 10:
        raise ValueError("il faut au moins 10 factures")
    rng = random.Random(graine)
    dossier = Path(dossier)
    (dossier / "images").mkdir(parents=True, exist_ok=True)
    exemples = []
    for i in range(1, n + 1):
        f = tirer_facture(i, rng)
        im = effet_scan(dessiner(f, rng.randrange(3), rng.choice(COULEURS)), rng)
        chemin = f"images/facture_{i:05d}.jpg"
        im.save(dossier / chemin, quality=rng.randint(70, 95))
        exemples.append({"image": chemin, "label": f})
    rng.shuffle(exemples)
    k = n // 10
    parts = {"test": exemples[:k], "validation": exemples[k:2 * k], "train": exemples[2 * k:]}
    for nom, lignes in parts.items():
        with open(dossier / f"{nom}.jsonl", "w", encoding="utf-8") as fic:
            fic.writelines(json.dumps(l, ensure_ascii=False) + "\n" for l in lignes)
    return {nom: len(l) for nom, l in parts.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dossier", default="factures")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--graine", type=int, default=42)
    a = ap.parse_args()
    print(generer(a.dossier, a.n, a.graine))
