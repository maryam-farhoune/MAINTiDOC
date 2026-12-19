"""Corpus documentaire SYNTHÉTIQUE de maintenance (étape 2).

Le cahier des charges prévoit 30 à 50 documents couvrant deux familles d'équipements,
synthétiques ou réutilisés avec autorisation. Ce module génère, de façon déterministe
(graine fixe), 8 modèles × 4 documents = 32 PDF :

  famille « pompe »        : pompes centrifuges PCN-40, PCN-65, PCN-80, PCN-100
  famille « compresseur »  : compresseurs à vis CVS-15, CVS-22, CVS-37, CVS-55

  - Manuel d'utilisation           (caractéristiques, panneau de commande, voyants)
  - Fiche alarmes et dépannage     (codes A01-A10 : seuil, cause probable, action)
  - Plan de maintenance préventive (tâches et intervalles)
  - Procédures d'intervention      (consignation, redémarrage, remplacement)

Les modèles d'une même famille partagent la structure, les codes d'alarme et le
vocabulaire, mais PAS les valeurs (seuils, intervalles, actions) : c'est volontaire,
pour produire des « négatifs difficiles » (même alarme, autre équipement).

Chaque valeur citée est aussi enregistrée comme « fait » (vérité terrain) dans
`facts.jsonl` ; le jeu de données d'adaptation en est dérivé (voir dataset.py).
Toutes les données sont fictives.
"""
from __future__ import annotations

import io
import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

SEED = 2026

FAMILIES = {
    "pompe": ["PCN-40", "PCN-65", "PCN-80", "PCN-100"],
    "compresseur": ["CVS-15", "CVS-22", "CVS-37", "CVS-55"],
}
FAMILY_LABEL = {"pompe": "Pompe centrifuge", "compresseur": "Compresseur à vis"}
ARTICLE = {"pompe": "La", "compresseur": "Le"}

# Répartition par DOCUMENT (via le modèle) : aucun document de test n'est vu à l'entraînement.
SPLITS = {
    "train": ["PCN-40", "PCN-100", "CVS-15", "CVS-55"],
    "val": ["PCN-80", "CVS-37"],
    "test": ["PCN-65", "CVS-22"],
}

DOC_TYPES = {
    "manuel": "Manuel d'utilisation",
    "alarmes": "Fiche alarmes et dépannage",
    "maintenance": "Plan de maintenance préventive",
    "procedures": "Procédures d'intervention",
}


def fmt(x: float, decimals: int = 0) -> str:
    """Nombre à la française : 2 000 ; 7,1. Espace simple (pas d'insécable) pour la recherche."""
    s = f"{x:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s


@dataclass
class Fact:
    """Une information vérifiable : où elle est écrite et comment la reconnaître."""
    fact_id: str
    model: str
    family: str
    doc_type: str
    kind: str                     # spec | alarm_threshold | alarm_cause | alarm_action | lamp | interval | procedure
    subject: str                  # ex. « débit nominal », « A04 », « orange clignotant »
    value: str                    # réponse attendue, telle qu'écrite dans le document
    anchors: list[str]            # chaînes TOUTES présentes dans un passage pertinent
    slots: dict = field(default_factory=dict)   # variables pour les gabarits de questions


@dataclass
class Model:
    name: str
    family: str
    specs: dict[str, str]
    alarms: list[dict]
    lamps: list[dict]
    tasks: list[dict]
    procedures: list[dict]
    facts: list[Fact] = field(default_factory=list)


# ----------------------------------------------------------------- familles
PUMP_SPECS = [  # (clé, libellé, unité, fonction(index de taille, rng) -> valeur, décimales)
    ("debit", "Débit nominal", "m³/h", lambda s, r: [40, 65, 80, 100][s] * r.uniform(0.95, 1.05), 0),
    ("hmt", "Hauteur manométrique totale", "m", lambda s, r: r.choice([32, 36, 44, 50, 55, 62]) + 4 * s, 0),
    ("puissance", "Puissance moteur", "kW", lambda s, r: [7.5, 11, 15, 22][s], 1),
    ("vitesse", "Vitesse de rotation", "tr/min", lambda s, r: r.choice([1450, 1475, 2900, 2950]), 0),
    ("pmax", "Pression maximale au refoulement", "bar", lambda s, r: r.choice([10, 12, 16]) + 0.0, 0),
    ("tpalier", "Température maximale des paliers", "°C", lambda s, r: r.choice([80, 85, 90, 95]), 0),
    ("huile", "Volume d'huile du palier", "L", lambda s, r: [0.4, 0.6, 0.8, 1.2][s] + r.choice([0, 0.1]), 1),
    ("couple", "Couple de serrage des boulons d'accouplement", "N·m", lambda s, r: r.choice([45, 60, 75, 90, 110]), 0),
    ("vib", "Niveau vibratoire admissible", "mm/s", lambda s, r: r.choice([4.5, 5.6, 7.1]), 1),
]
COMP_SPECS = [
    ("debit", "Débit d'air délivré", "m³/min", lambda s, r: [2.4, 3.6, 6.1, 9.2][s] * r.uniform(0.95, 1.05), 1),
    ("pservice", "Pression de service", "bar", lambda s, r: r.choice([7.5, 8, 10, 13]), 1),
    ("puissance", "Puissance moteur", "kW", lambda s, r: [15, 22, 37, 55][s], 0),
    ("thuile", "Température maximale d'huile", "°C", lambda s, r: r.choice([100, 105, 110]), 0),
    ("huile", "Volume d'huile", "L", lambda s, r: [8, 12, 18, 26][s] + r.choice([0, 1, 2]), 0),
    ("soupape", "Pression d'ouverture de la soupape de sûreté", "bar", lambda s, r: r.choice([11, 12, 14, 15]), 0),
    ("bruit", "Niveau sonore", "dB(A)", lambda s, r: r.choice([64, 66, 68, 70, 72]), 0),
    ("courroie", "Flèche de tension de la courroie", "mm", lambda s, r: r.choice([6, 8, 10, 12]), 0),
]

PUMP_ALARMS = [  # code, libellé, unité du seuil, générateur de seuil, causes possibles, actions possibles
    ("A01", "Température palier élevée", "°C", lambda r: r.choice([80, 85, 90, 95]),
     ["graissage insuffisant du palier", "roulement usé", "désalignement de l'accouplement"],
     ["contrôler le niveau d'huile du palier et compléter", "regraisser le roulement côté accouplement",
      "vérifier l'alignement au comparateur"]),
    ("A02", "Vibrations excessives", "mm/s", lambda r: r.choice([4.5, 5.6, 7.1, 9.0]),
     ["balourd de la roue", "désalignement", "roulement endommagé", "cavitation"],
     ["mesurer les vibrations sur les trois axes", "contrôler le serrage des boulons de pied",
      "équilibrer la roue en atelier"]),
    ("A03", "Pression de refoulement haute", "bar", lambda r: r.choice([9, 11, 14, 15]),
     ["vanne de refoulement partiellement fermée", "colmatage de la conduite", "erreur de capteur"],
     ["vérifier l'ouverture de la vanne de refoulement", "inspecter le filtre en ligne",
      "comparer avec le manomètre local"]),
    ("A04", "Pression d'aspiration basse (risque de cavitation)", "bar", lambda r: r.choice([0.3, 0.5, 0.8]),
     ["crépine d'aspiration colmatée", "niveau bas dans la bâche", "entrée d'air à l'aspiration"],
     ["nettoyer la crépine d'aspiration", "vérifier le niveau de la bâche", "contrôler l'étanchéité des brides"]),
    ("A05", "Surcharge moteur", "A", lambda r: r.choice([16, 22, 30, 41]),
     ["débit supérieur au point nominal", "frottement mécanique", "tension d'alimentation déséquilibrée"],
     ["réduire le débit par la vanne de refoulement", "tourner l'arbre à la main moteur consigné",
      "mesurer les trois tensions d'alimentation"]),
    ("A06", "Fuite à la garniture mécanique", "gouttes/min", lambda r: r.choice([5, 10, 20]),
     ["faces de la garniture usées", "joint torique durci", "fonctionnement à sec"],
     ["planifier le remplacement de la garniture", "contrôler la pression du fluide de barrage",
      "vérifier l'absence de cristallisation"]),
    ("A07", "Niveau d'huile bas", "%", lambda r: r.choice([20, 25, 30]),
     ["fuite au joint de palier", "vidange incomplète", "consommation anormale"],
     ["compléter avec l'huile préconisée", "rechercher la fuite au joint de palier", "noter la consommation au carnet"]),
    ("A08", "Marche à sec", "s", lambda r: r.choice([5, 10, 15]),
     ["bâche vide", "vanne d'aspiration fermée", "désamorçage"],
     ["arrêter et réamorcer la pompe", "ouvrir la vanne d'aspiration", "vérifier le clapet de pied"]),
    ("A09", "Défaut variateur", "code", lambda r: r.choice([12, 21, 33]),
     ["surtension du bus continu", "surchauffe du variateur", "défaut de communication"],
     ["lire le code détaillé sur l'afficheur du variateur", "nettoyer le filtre d'armoire",
      "réarmer après 5 minutes d'attente"]),
    ("A10", "Température moteur élevée", "°C", lambda r: r.choice([120, 130, 140]),
     ["ventilation du moteur obstruée", "démarrages trop fréquents", "surcharge prolongée"],
     ["dégager le capot de ventilation", "limiter le nombre de démarrages par heure",
      "contrôler l'intensité absorbée"]),
]
COMP_ALARMS = [
    ("A01", "Température d'huile élevée", "°C", lambda r: r.choice([100, 105, 110]),
     ["refroidisseur encrassé", "niveau d'huile bas", "ventilateur à l'arrêt"],
     ["souffler le refroidisseur à l'air comprimé", "contrôler le niveau d'huile", "vérifier le ventilateur"]),
    ("A02", "Pression de refoulement haute", "bar", lambda r: r.choice([10.5, 11, 13.5, 14]),
     ["vanne de sortie fermée", "régulation défaillante", "capteur de pression dérivé"],
     ["ouvrir la vanne de sortie", "contrôler l'électrovanne de régulation", "étalonner le capteur"]),
    ("A03", "Filtre à air colmaté", "mbar", lambda r: r.choice([50, 65, 80]),
     ["environnement poussiéreux", "intervalle de remplacement dépassé"],
     ["remplacer la cartouche du filtre à air", "nettoyer le préfiltre"]),
    ("A04", "Séparateur d'huile colmaté", "bar", lambda r: r.choice([0.8, 1.0, 1.2]),
     ["séparateur en fin de vie", "huile dégradée"],
     ["remplacer l'élément séparateur", "contrôler la qualité de l'huile"]),
    ("A05", "Surcharge moteur", "A", lambda r: r.choice([32, 45, 72, 105]),
     ["pression de service trop élevée", "tension d'alimentation basse", "élément vis grippé"],
     ["réduire la consigne de pression", "mesurer la tension d'alimentation", "faire tourner la vis à la main consigné"]),
    ("A06", "Sens de rotation incorrect", "s", lambda r: r.choice([2, 3, 5]),
     ["inversion de deux phases après intervention"],
     ["inverser deux phases à l'alimentation, compresseur consigné"]),
    ("A07", "Niveau d'huile bas", "%", lambda r: r.choice([20, 25, 30]),
     ["fuite sur le circuit d'huile", "entraînement d'huile par le séparateur"],
     ["compléter avec l'huile préconisée", "contrôler la conduite de retour du séparateur"]),
    ("A08", "Défaut ventilateur", "°C", lambda r: r.choice([45, 50, 55]),
     ["moteur du ventilateur hors service", "protection thermique déclenchée"],
     ["réarmer la protection thermique du ventilateur", "vérifier le bobinage du ventilateur"]),
    ("A09", "Température ambiante élevée", "°C", lambda r: r.choice([40, 45, 46]),
     ["ventilation du local insuffisante", "recyclage de l'air chaud"],
     ["améliorer la ventilation du local", "gainer l'évacuation de l'air chaud"]),
    ("A10", "Défaut capteur de pression", "mA", lambda r: r.choice([3.6, 3.8, 21]),
     ["câble du capteur coupé", "capteur hors service"],
     ["contrôler le câblage du capteur", "remplacer le transmetteur de pression"]),
]

LAMPS = [  # couleur, signification de base ; le détail varie selon le modèle
    ("vert fixe", "Équipement en marche, aucun défaut"),
    ("vert clignotant", "Temporisation de démarrage en cours"),
    ("orange fixe", "Avertissement actif : l'équipement continue de fonctionner"),
    ("orange clignotant", "Maintenance préventive à prévoir"),
    ("rouge fixe", "Arrêt sur défaut : consulter le code d'alarme"),
    ("rouge clignotant", "Arrêt d'urgence enclenché"),
]

PUMP_TASKS = [
    ("Graissage des roulements", [1000, 1500, 2000], "graisse lithium EP2, {q} g par roulement", [15, 20, 25]),
    ("Contrôle de l'alignement de l'accouplement", [4000, 6000, 8000], "tolérance {q} mm au comparateur", [0.05, 0.08, 0.1]),
    ("Vidange de l'huile du palier", [3000, 4000, 5000], "huile ISO VG {q}", [46, 68]),
    ("Remplacement de la garniture mécanique", [16000, 20000, 24000], "kit garniture réf. GM-{q}", [210, 230, 255]),
    ("Mesure vibratoire", [500, 750, 1000], "seuil d'alerte {q} mm/s", [4.5, 5.6]),
    ("Contrôle du serrage des boulons de pied", [2000, 3000], "couple {q} N·m", [80, 95, 120]),
]
COMP_TASKS = [
    ("Vidange de l'huile", [2000, 3000, 4000], "huile synthétique {q} L", [8, 12, 18]),
    ("Remplacement du filtre à air", [1000, 2000], "cartouche réf. FA-{q}", [102, 118, 140]),
    ("Remplacement du filtre à huile", [2000, 3000, 4000], "cartouche réf. FH-{q}", [21, 34, 47]),
    ("Remplacement de l'élément séparateur", [4000, 6000, 8000], "élément réf. SE-{q}", [310, 325, 360]),
    ("Contrôle de la tension de la courroie", [500, 1000], "flèche {q} mm", [6, 8, 10]),
    ("Purge des condensats", [8, 24, 50], "purge manuelle {q} s", [5, 10]),
]


def _fmt_value(v: float, unit: str) -> str:
    dec = 0 if float(v).is_integer() else (1 if round(v, 1) == v else 2)
    return f"{fmt(v, dec)} {unit}".strip()


def build_models(seed: int = SEED) -> list[Model]:
    models: list[Model] = []
    for family, names in FAMILIES.items():
        spec_def = PUMP_SPECS if family == "pompe" else COMP_SPECS
        alarm_def = PUMP_ALARMS if family == "pompe" else COMP_ALARMS
        task_def = PUMP_TASKS if family == "pompe" else COMP_TASKS
        for size, name in enumerate(names):
            r = random.Random(f"{seed}-{name}")
            specs = {}
            for key, label, unit, gen, dec in spec_def:
                v = round(gen(size, r), dec)
                specs[key] = {"label": label, "value": _fmt_value(v, unit)}
            alarms = []
            for code, label, unit, gen, causes, actions in alarm_def:
                v = gen(r)
                alarms.append({
                    "code": code, "label": label, "threshold": _fmt_value(v, unit) if unit != "code" else f"F{v}",
                    "cause": r.choice(causes), "action": r.choice(actions),
                    "lamp": r.choice(["orange fixe", "rouge fixe"]),
                    "delay": r.choice([0, 5, 10, 30, 60]),
                })
            lamps = []
            for color, base in LAMPS:
                detail = {
                    "vert clignotant": f"durée {r.choice([5, 8, 10, 15, 20])} s",
                    "orange clignotant": f"échéance dans moins de {fmt(r.choice([100, 200, 250, 500]))} h",
                    "orange fixe": f"acquitter sous {r.choice([8, 12, 24, 48])} h",
                    "rouge clignotant": f"réarmement par le bouton {r.choice(['R1', 'R2', 'S3', 'S4'])}",
                }.get(color, "")
                lamps.append({"color": color, "meaning": base, "detail": detail})
            tasks = []
            for label, intervals, det, qs in task_def:
                q = r.choice(qs)
                tasks.append({"label": label, "interval": f"{fmt(r.choice(intervals))} h",
                              "detail": det.format(q=_fmt_value(q, "").strip())})
            procedures = [
                {"title": "Consignation avant intervention",
                 "steps": ["Prévenir le responsable de zone et obtenir l'autorisation de travail.",
                           f"Ouvrir le sectionneur {r.choice(['Q1', 'Q2', 'QS1'])} et poser le cadenas personnel.",
                           "Vérifier l'absence de tension au VAT.",
                           "Isoler et purger les circuits sous pression."]},
                {"title": "Redémarrage après arrêt sur défaut",
                 "steps": ["Identifier le code d'alarme affiché et en traiter la cause.",
                           f"Attendre {r.choice([2, 3, 5, 10])} minutes avant tout réarmement.",
                           "Acquitter le défaut sur le panneau de commande.",
                           f"Redémarrer et surveiller l'intensité pendant {r.choice([5, 10, 15])} minutes."]},
                {"title": "Remplacement de la garniture mécanique" if family == "pompe"
                          else "Remplacement de l'élément séparateur",
                 "steps": ["Consigner l'équipement (voir procédure de consignation).",
                           "Déposer le carter et repérer la position des pièces.",
                           f"Serrer les vis du couvercle au couple de {r.choice([25, 30, 35, 40, 45])} N·m en croix.",
                           f"Effectuer un essai d'étanchéité pendant {r.choice([10, 15, 20, 30])} minutes."]},
            ]
            m = Model(name, family, specs, alarms, lamps, tasks, procedures)
            m.facts = _facts(m)
            models.append(m)
    return models


def _facts(m: Model) -> list[Fact]:
    f: list[Fact] = []
    def add(doc_type, kind, subject, value, anchors, **slots):
        f.append(Fact(f"{m.name}:{kind}:{len(f)}", m.name, m.family, doc_type, kind, subject, value,
                      anchors, {"model": m.name, "famille": FAMILY_LABEL[m.family].lower(), **slots}))
    for key, s in m.specs.items():
        add("manuel", "spec", s["label"].lower(), s["value"], [s["label"], s["value"]],
            label=s["label"].lower())
    for a in m.alarms:
        add("alarmes", "alarm_threshold", a["code"], a["threshold"], [a["code"], a["threshold"]],
            code=a["code"], label=a["label"].lower())
        add("alarmes", "alarm_cause", a["code"], a["cause"], [a["code"], a["cause"]],
            code=a["code"], label=a["label"].lower())
        add("alarmes", "alarm_action", a["code"], a["action"], [a["code"], a["action"]],
            code=a["code"], label=a["label"].lower())
    for lamp in m.lamps:
        if lamp["detail"]:
            add("manuel", "lamp", lamp["color"], lamp["detail"], [lamp["color"], lamp["detail"]],
                color=lamp["color"])
    for t in m.tasks:
        add("maintenance", "interval", t["label"].lower(), t["interval"], [t["label"], t["interval"]],
            task=t["label"].lower())
    for p in m.procedures:
        for step in p["steps"]:
            if any(ch.isdigit() for ch in step):
                add("procedures", "procedure", p["title"].lower(), step.rstrip("."), [step.rstrip(".")],
                    procedure=p["title"].lower(), step=step)
    return f


# ----------------------------------------------------------------- rendu PDF
CSS = """
body { font-family: sans-serif; font-size: 10pt; color: #1b2a36; }
h1 { font-size: 18pt; margin: 0 0 4pt 0; }
h2 { font-size: 12.5pt; margin: 12pt 0 4pt 0; }
h3 { font-size: 11pt; margin: 8pt 0 2pt 0; }
p { margin: 2pt 0 4pt 0; }
.meta { color: #55616b; font-size: 9pt; }
table { border-collapse: collapse; margin: 4pt 0 8pt 0; }
td, th { border: 1px solid #333; padding: 3pt 5pt; vertical-align: top; }
th { background-color: #e3e8ec; }
"""


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _table(headers: list[str], rows: list[list[str]]) -> str:
    h = "".join(f"<th>{_esc(x)}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{h}</tr>{b}</table>"


def _head(m: Model, doc_type: str) -> str:
    return (f"<h1>{FAMILY_LABEL[m.family]} {m.name}</h1>"
            f"<p class='meta'>{DOC_TYPES[doc_type]} — référence {m.name} — révision B — "
            f"document fictif généré pour le projet MaintiDoc</p>")


def html_manuel(m: Model) -> str:
    rows = [[s["label"], s["value"]] for s in m.specs.values()]
    lamps = [[l["color"], l["meaning"] + (f" ({l['detail']})" if l["detail"] else "")] for l in m.lamps]
    return (_head(m, "manuel")
            + f"<h2>1. Présentation</h2><p>{ARTICLE[m.family]} {FAMILY_LABEL[m.family].lower()} {m.name} est "
              f"destiné{'e' if m.family == 'pompe' else ''} à un "
              f"usage industriel. Ce manuel décrit ses caractéristiques, son panneau de commande et la "
              f"signification des voyants. Il ne remplace pas la formation des intervenants habilités.</p>"
            + f"<h2>2. Caractéristiques techniques du {m.name}</h2>"
              f"<p>Tableau 1 : Caractéristiques techniques du {m.name}</p>" + _table(["Caractéristique", "Valeur"], rows)
            + f"<h2>3. Panneau de commande du {m.name}</h2>"
              f"<p>La figure 1 montre le panneau de commande du {m.name}. Les voyants renseignent sur l'état "
              f"de l'équipement.</p><img src='panel.png' width='300'/>"
              f"<p>Figure 1 : panneau de commande du {m.name}</p>"
              f"<p>Tableau 2 : Signification des voyants du {m.name}</p>" + _table(["Voyant", "Signification"], lamps)
            + "<h2>4. Consignes de sécurité</h2><p>Toute intervention nécessite la consignation de "
              "l'équipement. Porter les équipements de protection individuelle adaptés. Ne jamais "
              "neutraliser un dispositif de sécurité.</p>")


def html_alarmes(m: Model) -> str:
    rows = [[a["code"], a["label"], a["threshold"], a["lamp"]] for a in m.alarms]
    sections = "".join(
        f"<h3>Alarme {a['code']} du {m.name} : {_esc(a['label'])}</h3>"
        f"<p>Sur le {m.name}, l'alarme {a['code']} se déclenche au seuil de {a['threshold']} et allume "
        f"le voyant {a['lamp']}. "
        + (f"L'arrêt automatique intervient après {a['delay']} s. " if a["delay"] else "L'arrêt est immédiat. ")
        + f"Cause probable : {a['cause']}. Action recommandée : {a['action']}.</p>"
        for a in m.alarms)
    return (_head(m, "alarmes")
            + f"<h2>1. Tableau des codes d'alarme du {m.name}</h2>"
              f"<p>Tableau 1 : Codes d'alarme du {m.name}</p>"
            + _table(["Code", "Libellé", "Seuil", "Voyant"], rows)
            + f"<h2>2. Dépannage détaillé du {m.name}</h2>" + sections)


def html_maintenance(m: Model) -> str:
    rows = [[t["label"], t["interval"], t["detail"]] for t in m.tasks]
    detail = "".join(f"<h3>{_esc(t['label'])} ({m.name})</h3><p>{_esc(t['label'])} du {m.name} : "
                     f"toutes les {t['interval']} de fonctionnement ; {_esc(t['detail'])}.</p>" for t in m.tasks)
    return (_head(m, "maintenance")
            + f"<h2>1. Intervalles de maintenance du {m.name}</h2>"
              f"<p>Tableau 1 : Plan de maintenance préventive du {m.name}</p>"
            + _table(["Tâche", "Intervalle", "Détail"], rows)
            + f"<h2>2. Détail des tâches du {m.name}</h2>" + detail)


def html_procedures(m: Model) -> str:
    out = _head(m, "procedures")
    for i, p in enumerate(m.procedures, start=1):
        steps = "".join(f"<li>{_esc(s)}</li>" for s in p["steps"])
        out += f"<h2>{i}. {_esc(p['title'])} ({m.name})</h2><ol>{steps}</ol>"
    return out


RENDERERS = {"manuel": html_manuel, "alarmes": html_alarmes, "maintenance": html_maintenance,
             "procedures": html_procedures}


def panel_png(m: Model) -> bytes:
    """Figure raster du panneau de commande (indexée par CLIP / décrite par le VLM)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (600, 300), (214, 220, 224))
    d = ImageDraw.Draw(img)
    d.rectangle([10, 10, 590, 290], outline=(40, 50, 60), width=4)
    d.text((30, 25), f"{m.name}  -  PANNEAU DE COMMANDE", fill=(20, 30, 40))
    colors = {"vert": (46, 160, 90), "orange": (232, 150, 20), "rouge": (200, 50, 40)}
    for i, lamp in enumerate(m.lamps):
        x = 50 + (i % 3) * 180
        y = 90 + (i // 3) * 100
        c = colors[lamp["color"].split()[0]]
        d.ellipse([x, y, x + 40, y + 40], fill=c, outline=(30, 30, 30), width=3)
        d.text((x + 50, y + 14), lamp["color"], fill=(20, 30, 40))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def render_pdf(html: str, path: Path, images: dict[str, bytes] | None = None) -> None:
    import pymupdf

    archive = pymupdf.Archive()
    for name, data in (images or {}).items():
        archive.add(data, name)
    story = pymupdf.Story(html=f"<body>{html}</body>", user_css=CSS, archive=archive)
    writer = pymupdf.DocumentWriter(str(path))
    page = pymupdf.paper_rect("a4")
    where = page + (50, 50, -50, -50)
    more = 1
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    # compression : sous-ensemble des polices + flux compressés (≈ 10× plus léger)
    doc = pymupdf.open(str(path))
    doc.subset_fonts()
    data = doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
    doc.close()
    Path(path).write_bytes(data)


def doc_filename(model: str, doc_type: str) -> str:
    return f"{model}_{doc_type}.pdf"


def generate_corpus(out_dir: Path, seed: int = SEED) -> dict:
    """Écrit les 32 PDF et `facts.jsonl`. Déterministe pour une graine donnée."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    models = build_models(seed)
    n_facts = 0
    with open(out_dir / "facts.jsonl", "w", encoding="utf-8") as fh:
        for m in models:
            for doc_type, render in RENDERERS.items():
                images = {"panel.png": panel_png(m)} if doc_type == "manuel" else None
                render_pdf(render(m), out_dir / doc_filename(m.name, doc_type), images)
            for fact in m.facts:
                fh.write(json.dumps(asdict(fact), ensure_ascii=False) + "\n")
                n_facts += 1
    return {"documents": len(models) * len(RENDERERS), "models": len(models), "facts": n_facts,
            "seed": seed, "dir": str(out_dir)}


def model_split(model: str) -> str:
    return next(s for s, ms in SPLITS.items() if model in ms)


def doc_model(doc_name: str) -> tuple[str, str]:
    """« PCN-65_alarmes.pdf » -> (« PCN-65 », « alarmes »)."""
    stem = Path(doc_name).stem
    model, doc_type = stem.rsplit("_", 1)
    return model, doc_type
