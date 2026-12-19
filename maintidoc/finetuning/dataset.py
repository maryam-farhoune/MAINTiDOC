"""Jeu de données d'adaptation du reranker (livrable L2.3).

Chaque exemple = (question, passage pertinent, passage négatif difficile).

Construction
  1. Les 32 PDF du corpus sont découpés EXACTEMENT comme à l'indexation
     (`extract_pdf` + `build_text_nodes`) : les passages d'entraînement ressemblent
     donc à ceux que le reranker verra en production.
  2. Pour chaque fait (seuil d'alarme, voyant, intervalle...), des questions sont
     produites à partir de gabarits en français. Les gabarits de TEST sont distincts
     de ceux d'entraînement/validation (on mesure la généralisation à des formulations
     nouvelles, pas la mémorisation de gabarits).
  3. Passage pertinent : passage du bon document, du bon modèle, contenant toutes les
     ancres du fait (code + valeur, voyant + signification...).
  4. Négatif difficile : passage d'un AUTRE modèle de la même famille, même type de
     document, contenant la même alarme / le même voyant / la même tâche, mais avec
     d'autres valeurs. Repli : autre passage du même document.

Vérification (champ `checks`, exemple rejeté si un contrôle échoue)
  - le passage positif contient toutes les ancres du fait et vient du bon modèle ;
  - le négatif n'est pertinent pour AUCUN fait identique (même modèle + mêmes ancres) ;
  - la question cite le modèle ; pas de question en double.
Les valeurs sont générées puis relues par programme (vérité terrain = facts.jsonl) ;
`scripts/review_dataset.py` tire un échantillon pour une relecture humaine.

Répartition : par DOCUMENT (via le modèle), cf. corpus.SPLITS.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import unicodedata
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .corpus import SPLITS, doc_model, model_split

DATASET_VERSION = "maintidoc-rerank-v1"
N_TRAIN_TEMPLATES = 3      # gabarits 0..2 : entraînement/validation ; 3..4 : test

TEMPLATES: dict[str, list[str]] = {
    "spec": [
        "Quelle est la valeur « {label} » du {model} ?",
        "Donne-moi {label} de la {famille} {model}.",
        "{model} : quelle valeur pour {label} ?",
        "Dans la fiche technique du {model}, combien vaut {label} ?",
        "J'ai besoin de connaître {label} sur le {model}.",
    ],
    "alarm_threshold": [
        "À quel seuil se déclenche l'alarme {code} du {model} ?",
        "Quelle valeur déclenche {code} ({label}) sur le {model} ?",
        "Seuil de déclenchement de l'alarme « {label} » sur le {model} ?",
        "Le {model} affiche {code} : à partir de quelle valeur cette alarme apparaît-elle ?",
        "Quelle limite provoque l'alarme {label} sur la {famille} {model} ?",
    ],
    "alarm_cause": [
        "Quelle est la cause probable de l'alarme {code} sur le {model} ?",
        "Pourquoi le {model} affiche-t-il l'alarme {code} ?",
        "D'où vient l'alarme « {label} » sur le {model} ?",
        "Alarme {code} sur la {famille} {model} : qu'est-ce qui peut la provoquer ?",
        "Le {model} est en défaut « {label} », quelle en est l'origine probable ?",
    ],
    "alarm_action": [
        "Que faire en cas d'alarme {code} sur le {model} ?",
        "Quelle action est recommandée pour l'alarme {label} du {model} ?",
        "Comment traiter le code {code} affiché par le {model} ?",
        "Le {model} est en alarme {code}, quelle intervention dois-je faire ?",
        "Quelle est la marche à suivre face au défaut « {label} » sur la {famille} {model} ?",
    ],
    "lamp": [
        "Que signifie le voyant {color} sur le {model} ?",
        "Le voyant {color} du {model} indique quoi ?",
        "Signification du voyant {color} du panneau du {model} ?",
        "Sur le panneau de la {famille} {model}, le voyant est {color} : qu'est-ce que ça veut dire ?",
        "J'ai un voyant {color} sur le {model}, que dois-je comprendre ?",
    ],
    "interval": [
        "Quel est l'intervalle prévu pour « {task} » sur le {model} ?",
        "Tous les combien faut-il faire : {task}, sur le {model} ?",
        "Périodicité de la tâche « {task} » pour le {model} ?",
        "À quelle fréquence prévoir « {task} » sur la {famille} {model} ?",
        "Combien d'heures entre deux opérations « {task} » sur le {model} ?",
    ],
}

# Les étapes de procédure ont une question qui dépend de leur contenu.
PROCEDURE_TEMPLATES: list[tuple[str, list[str]]] = [
    ("sectionneur", [
        "Quel sectionneur ouvrir pour consigner le {model} ?",
        "Consignation du {model} : quel sectionneur faut-il ouvrir ?",
        "Pour consigner la {famille} {model}, sur quel sectionneur poser le cadenas ?",
        "Avant d'intervenir sur le {model}, quel sectionneur dois-je ouvrir ?",
        "Quel organe de coupure ouvrir lors de la consignation du {model} ?",
    ]),
    ("Attendre", [
        "Combien de temps attendre avant de réarmer le {model} après un défaut ?",
        "Délai d'attente avant réarmement du {model} ?",
        "Après un arrêt sur défaut du {model}, combien de minutes avant de réarmer ?",
        "Le {model} s'est arrêté sur défaut : combien de temps patienter avant le réarmement ?",
        "Quel délai respecter avant d'acquitter et réarmer la {famille} {model} ?",
    ]),
    ("surveiller", [
        "Pendant combien de temps surveiller l'intensité après redémarrage du {model} ?",
        "Durée de surveillance de l'intensité au redémarrage du {model} ?",
        "Après réarmement du {model}, combien de minutes surveiller l'intensité ?",
        "Une fois le {model} redémarré, combien de temps garder un œil sur le courant absorbé ?",
        "Quelle durée de surveillance électrique après remise en marche de la {famille} {model} ?",
    ]),
    ("couple", [
        "À quel couple serrer les vis du couvercle lors de la {procedure} du {model} ?",
        "Couple de serrage des vis du couvercle ({procedure}, {model}) ?",
        "{procedure} sur le {model} : quel couple pour les vis du couvercle ?",
        "En remontant le couvercle du {model}, à combien de N·m serrer les vis ?",
        "Quel serrage appliquer aux vis du couvercle pendant la {procedure} de la {famille} {model} ?",
    ]),
    ("étanchéité", [
        "Combien de temps dure l'essai d'étanchéité après la {procedure} du {model} ?",
        "Durée de l'essai d'étanchéité ({procedure}, {model}) ?",
        "{procedure} du {model} : pendant combien de minutes faire l'essai d'étanchéité ?",
        "Après remontage du {model}, l'essai d'étanchéité doit durer combien de temps ?",
        "Quelle durée pour le test d'étanchéité de la {famille} {model} après {procedure} ?",
    ]),
]


def norm(s: str) -> str:
    """Normalisation pour la recherche d'ancres : sans espaces, <br>, casse ni « ’ »."""
    return re.sub(r"\s+|<br>", "", unicodedata.normalize("NFKC", s).replace("’", "'")).lower()


@dataclass
class Passage:
    pid: str
    doc_name: str
    model: str
    doc_type: str
    page: int
    element_type: str
    element_id: str
    text: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def chunk_corpus(corpus_dir: Path) -> list[Passage]:
    """Découpe le corpus avec la même chaîne que l'indexation (sans CLIP ni VLM)."""
    from ..indexing.indexer import build_text_nodes
    from ..ingestion.pdf_extractor import extract_pdf

    passages: list[Passage] = []
    with tempfile.TemporaryDirectory() as tmp:
        for pdf in sorted(Path(corpus_dir).glob("*.pdf")):
            model, doc_type = doc_model(pdf.name)
            res = extract_pdf(pdf, Path(tmp))
            for i, node in enumerate(build_text_nodes(res)):
                md = node.metadata
                passages.append(Passage(
                    pid=f"{pdf.stem}#{i}", doc_name=pdf.name, model=model, doc_type=doc_type,
                    page=int(md.get("page", 0)), element_type=md.get("element_type", "text"),
                    element_id=md.get("element_id", ""), text=node.get_content()))
    return passages


def load_facts(corpus_dir: Path) -> list[dict]:
    with open(Path(corpus_dir) / "facts.jsonl", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


class RelevanceIndex:
    """Passages pertinents d'un fait = bon modèle + bon document + toutes les ancres."""

    def __init__(self, passages: list[Passage]):
        self.passages = passages
        self._norm = {p.pid: norm(p.text) for p in passages}
        self.by_model_doc: dict[tuple[str, str], list[Passage]] = defaultdict(list)
        for p in passages:
            self.by_model_doc[(p.model, p.doc_type)].append(p)

    def contains(self, p: Passage, anchors: list[str]) -> bool:
        t = self._norm[p.pid]
        return all(norm(a) in t for a in anchors)

    def relevant(self, fact: dict) -> list[Passage]:
        return [p for p in self.by_model_doc[(fact["model"], fact["doc_type"])]
                if self.contains(p, fact["anchors"])]


def _questions(fact: dict, split: str) -> list[tuple[int, str]]:
    if fact["kind"] == "procedure":
        step = fact["slots"]["step"]
        templates = next((t for key, t in PROCEDURE_TEMPLATES if key in step), None)
        if templates is None:
            return []
    else:
        templates = TEMPLATES[fact["kind"]]
    ids = range(N_TRAIN_TEMPLATES) if split != "test" else range(N_TRAIN_TEMPLATES, len(templates))
    slots = {k: v for k, v in fact["slots"].items() if isinstance(v, str)}
    out = []
    for i in ids:
        q = templates[i].format(**slots)
        out.append((i, q[0].upper() + q[1:]))
    return out


def _key_anchors(fact: dict) -> list[str]:
    """Ancres sans la valeur : « A04 », « orange clignotant », libellé de tâche..."""
    return [a for a in fact["anchors"] if a != fact["value"]] or fact["anchors"][:1]


def build_dataset(corpus_dir: Path, seed: int = 13) -> tuple[dict[str, list[dict]], list[Passage], dict]:
    rng = random.Random(seed)
    passages = chunk_corpus(corpus_dir)
    rel = RelevanceIndex(passages)
    facts = load_facts(corpus_dir)
    family_of = {f["model"]: f["family"] for f in facts}

    splits: dict[str, list[dict]] = {s: [] for s in SPLITS}
    rejected = Counter()
    seen_q: set[str] = set()

    for fact in facts:
        split = model_split(fact["model"])
        positives = rel.relevant(fact)
        if not positives:
            rejected["fait introuvable dans les passages"] += 1
            continue
        relevant_ids = {p.pid for p in positives}

        # négatifs difficiles : même famille, autre modèle, même type de document, même clé
        same_key = [p for p in passages
                    if p.model != fact["model"] and family_of.get(p.model) == fact["family"]
                    and p.doc_type == fact["doc_type"] and rel.contains(p, _key_anchors(fact))
                    # l'entraînement ne voit AUCUN passage des documents de validation/test
                    and (split != "train" or model_split(p.model) == "train")]
        fallback = [p for p in rel.by_model_doc[(fact["model"], fact["doc_type"])]
                    if p.pid not in relevant_ids]

        for tpl_id, question in _questions(fact, split):
            if question in seen_q:
                rejected["question en double"] += 1
                continue
            pos = rng.choice(positives)
            pool, neg_kind = (same_key, "autre_equipement") if same_key else (fallback, "meme_document")
            if not pool:
                rejected["aucun négatif"] += 1
                continue
            neg = rng.choice(pool)
            checks = {
                "positive_contains_answer": rel.contains(pos, fact["anchors"]) and pos.model == fact["model"],
                "negative_not_relevant": not (neg.model == fact["model"] and rel.contains(neg, fact["anchors"])),
                "question_names_model": fact["model"] in question,
                "no_test_leak": split != "train" or model_split(neg.model) == "train",
            }
            if not all(checks.values()):
                rejected["contrôle échoué"] += 1
                continue
            seen_q.add(question)
            splits[split].append({
                "id": f"{split}-{len(splits[split]):04d}",
                "split": split, "question": question, "fact_id": fact["fact_id"],
                "kind": fact["kind"], "model": fact["model"], "family": fact["family"],
                "answer": fact["value"], "template_id": tpl_id,
                "positive_pid": pos.pid, "positive": pos.text,
                "negative_pid": neg.pid, "negative": neg.text, "negative_kind": neg_kind,
                "relevant_pids": sorted(relevant_ids),
                "checks": checks, "verified_by": "auto:rules-v1",
            })

    stats = {
        "version": DATASET_VERSION, "seed": seed,
        "documents": len({p.doc_name for p in passages}), "passages": len(passages),
        "facts": len(facts), "examples": {s: len(v) for s, v in splits.items()},
        "total": sum(len(v) for v in splits.values()),
        "by_kind": dict(Counter(e["kind"] for v in splits.values() for e in v)),
        "negative_kind": dict(Counter(e["negative_kind"] for v in splits.values() for e in v)),
        "split_models": SPLITS, "rejected": dict(rejected),
    }
    return splits, passages, stats


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def write_dataset(splits: dict[str, list[dict]], passages: list[Passage], stats: dict,
                  out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        with open(out_dir / f"{name}.jsonl", "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(out_dir / "passages.jsonl", "w", encoding="utf-8") as fh:
        for p in passages:
            fh.write(json.dumps(p.to_dict(), ensure_ascii=False) + "\n")
    stats = {**stats, "sha256": {n: sha256_file(out_dir / f"{n}.jsonl") for n in splits}}
    (out_dir / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


def load_split(dataset_dir: Path, name: str) -> list[dict]:
    with open(Path(dataset_dir) / f"{name}.jsonl", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def load_passages(dataset_dir: Path) -> list[Passage]:
    with open(Path(dataset_dir) / "passages.jsonl", encoding="utf-8") as fh:
        return [Passage(**json.loads(line)) for line in fh]
