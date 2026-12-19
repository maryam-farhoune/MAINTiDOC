"""Comparaison des configurations de reranking (livrable L2.5).

Protocole
  - Requêtes : ensemble de TEST (documents PCN-65 et CVS-22 jamais vus à l'entraînement,
    gabarits de questions jamais vus non plus).
  - Collection : TOUS les passages du corpus (32 documents), découpés comme à l'indexation.
    Les passages des autres modèles (mêmes alarmes, autres valeurs) sont les pièges.
  - Pertinence : passages du bon modèle et du bon document contenant toutes les ancres
    du fait (relevant_pids, calculé à la construction du jeu de données).
  - Premier étage : embeddings denses de l'application (BGE-M3 par défaut) ou BM25 ;
    on garde les `n_candidates` premiers.
  - Configurations : premier étage seul, + reranker initial, + reranker adapté
    (+ éventuellement d'autres rerankers à titre de référence).
  - Mesures : nDCG@5, MRR@10, Hit@1, avec IC à 95 % par bootstrap sur les requêtes, et
    p-valeur bootstrap appariée de l'amélioration adapté vs initial.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .dataset import Passage, load_passages, load_split
from .metrics import bootstrap_ci, hit_at_k, mean, mrr_at_k, ndcg_at_k, paired_bootstrap_p, recall_at_k

KIND_LABEL = {"spec": "Caractéristique", "alarm_threshold": "Seuil d'alarme", "alarm_cause": "Cause d'alarme",
              "alarm_action": "Action d'alarme", "lamp": "Voyant", "interval": "Intervalle",
              "procedure": "Procédure"}


# ------------------------------------------------------------------ premier étage
class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.docs = [self._tok(t) for t in texts]
        self.k1, self.b = k1, b
        self.avg = mean([len(d) for d in self.docs])
        df = Counter(w for d in self.docs for w in set(d))
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.tf = [Counter(d) for d in self.docs]

    @staticmethod
    def _tok(t: str) -> list[str]:
        return re.findall(r"[\wÀ-ÿ'-]+", t.lower())

    def scores(self, query: str) -> list[float]:
        q = self._tok(query)
        out = []
        for tf, d in zip(self.tf, self.docs):
            s = 0.0
            for w in q:
                if w in tf:
                    f = tf[w]
                    s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
            out.append(s)
        return out


class DenseRetriever:
    """Embeddings de l'application (settings.embed_model), similarité cosinus exacte."""

    def __init__(self, texts: list[str], cache: Path | None = None):
        import numpy as np

        from ..config import settings
        from ..models import get_embed_model

        self.np = np
        self.model = get_embed_model()
        self.name = settings.embed_model
        key = re.sub(r"\W+", "_", self.name)
        cache_file = cache / f"passages_{key}_{len(texts)}.npy" if cache else None
        if cache_file and cache_file.exists():
            self.P = np.load(cache_file)
        else:
            self.P = self._norm(np.array(self.model.get_text_embedding_batch(texts, show_progress=True)))
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                np.save(cache_file, self.P)

    def _norm(self, m):
        return m / (self.np.linalg.norm(m, axis=-1, keepdims=True) + 1e-12)

    def scores(self, query: str) -> list[float]:
        q = self._norm(self.np.array(self.model.get_query_embedding(query)))
        return (self.P @ q).tolist()


# ------------------------------------------------------------------ évaluation
def _metrics(rankings: list[list[str]], relevants: list[set[str]]) -> dict[str, list[float]]:
    return {
        "ndcg@5": [ndcg_at_k(r, rel, 5) for r, rel in zip(rankings, relevants)],
        "mrr@10": [mrr_at_k(r, rel, 10) for r, rel in zip(rankings, relevants)],
        "hit@1": [hit_at_k(r, rel, 1) for r, rel in zip(rankings, relevants)],
    }


def evaluate(dataset_dir: Path, rerankers: dict[str, str], first_stage: str = "dense",
             n_candidates: int = 20, split: str = "test", cache_dir: Path | None = None,
             scorer_factory=None, limit: int | None = None) -> dict:
    """`rerankers` : {« nom affiché » : chemin ou identifiant du modèle}."""
    passages: list[Passage] = load_passages(dataset_dir)
    queries = load_split(dataset_dir, split)[:limit] if limit else load_split(dataset_dir, split)
    texts = [p.text for p in passages]
    pids = [p.pid for p in passages]

    t0 = time.time()
    retriever = BM25(texts) if first_stage == "bm25" else DenseRetriever(texts, cache_dir)
    fs_name = "BM25" if first_stage == "bm25" else retriever.name
    candidates, relevants = [], []
    for q in queries:
        s = retriever.scores(q["question"])
        order = sorted(range(len(pids)), key=lambda i: -s[i])[:n_candidates]
        candidates.append([pids[i] for i in order])
        relevants.append(set(q["relevant_pids"]))
    fs_time = (time.time() - t0) / max(1, len(queries))

    by_pid = {p.pid: p.text for p in passages}
    configs: dict[str, dict] = {"Sans reranker": {"rankings": candidates, "latency_ms": fs_time * 1000}}

    if scorer_factory is None:
        from .train import Scorer
        scorer_factory = Scorer
    for name, path in rerankers.items():
        scorer = scorer_factory(path)
        t1 = time.time()
        ranked = []
        for q, cands in zip(queries, candidates):
            sc = scorer.score(q["question"], [by_pid[c] for c in cands])
            ranked.append([c for _, c in sorted(zip(sc, cands), key=lambda x: -x[0])])
        configs[name] = {"rankings": ranked, "model": path,
                         "latency_ms": (fs_time + (time.time() - t1) / max(1, len(queries))) * 1000}

    results = {}
    for name, c in configs.items():
        per_q = _metrics(c["rankings"], relevants)
        results[name] = {
            "model": c.get("model"), "latency_ms_per_query": round(c["latency_ms"], 1),
            **{m: {"mean": round(mean(v), 4), "ci95": [round(x, 4) for x in bootstrap_ci(v)]}
               for m, v in per_q.items()},
            "per_query": per_q,
        }

    # ventilation par type de question et par famille
    for name in results:
        for key in ("kind", "family"):
            groups = defaultdict(list)
            for i, q in enumerate(queries):
                groups[q[key]].append(i)
            results[name][f"by_{key}"] = {
                g: {m: round(mean([results[name]["per_query"][m][i] for i in idx]), 4)
                    for m in ("ndcg@5", "mrr@10")} | {"n": len(idx)}
                for g, idx in sorted(groups.items())}

    names = list(results)
    comparisons = {}
    if len(names) >= 3:
        base, adapted = names[1], names[2]
        for m in ("ndcg@5", "mrr@10"):
            comparisons[f"{adapted} vs {base} ({m})"] = round(paired_bootstrap_p(
                results[base]["per_query"][m], results[adapted]["per_query"][m]), 4)
            comparisons[f"{adapted} vs Sans reranker ({m})"] = round(paired_bootstrap_p(
                results[names[0]]["per_query"][m], results[adapted]["per_query"][m]), 4)

    recall = [recall_at_k(c, r, n_candidates) for c, r in zip(candidates, relevants)]
    return {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "split": split, "queries": len(queries), "passages": len(passages),
        "first_stage": fs_name, "n_candidates": n_candidates,
        "first_stage_recall@candidates": round(mean(recall), 4),
        "results": results, "p_values": comparisons,
    }


def to_markdown(report: dict, title: str = "Étape 2 — Comparaison des configurations de reranking") -> str:
    res = report["results"]
    lines = [f"# {title}", "",
             f"- Date : {report['date']}",
             f"- Requêtes : {report['queries']} (ensemble `{report['split']}` : documents et formulations "
             f"jamais vus à l'entraînement)",
             f"- Collection : {report['passages']} passages (32 documents)",
             f"- Premier étage : `{report['first_stage']}`, {report['n_candidates']} candidats "
             f"(rappel des candidats : {report['first_stage_recall@candidates']:.3f}, plafond atteignable "
             f"par tout reranker)", "",
             "## Résultats", "",
             "| Configuration | nDCG@5 | MRR@10 | Hit@1 | Latence / requête |",
             "|---|---|---|---|---|"]
    for name, r in res.items():
        cell = lambda m: f"{r[m]['mean']:.3f} [{r[m]['ci95'][0]:.3f}–{r[m]['ci95'][1]:.3f}]"
        lines.append(f"| {name} | {cell('ndcg@5')} | {cell('mrr@10')} | {r['hit@1']['mean']:.3f} | "
                     f"{r['latency_ms_per_query']:.0f} ms |")
    lines += ["", "Entre crochets : intervalle de confiance à 95 % (bootstrap sur les requêtes).", ""]
    if report["p_values"]:
        lines += ["## Significativité (bootstrap apparié, p unilatéral)", "", "| Comparaison | p |", "|---|---|"]
        lines += [f"| {k} | {v:.4f} |" for k, v in report["p_values"].items()]
        lines.append("")
    lines += ["## nDCG@5 par type de question", "",
              "| Type | n | " + " | ".join(res) + " |", "|---|---|" + "---|" * len(res)]
    kinds = next(iter(res.values()))["by_kind"]
    for k, v in kinds.items():
        lines.append(f"| {KIND_LABEL.get(k, k)} | {v['n']} | " +
                     " | ".join(f"{res[n]['by_kind'][k]['ndcg@5']:.3f}" for n in res) + " |")
    lines += ["", "## nDCG@5 par famille d'équipements", "",
              "| Famille | n | " + " | ".join(res) + " |", "|---|---|" + "---|" * len(res)]
    for f, v in next(iter(res.values()))["by_family"].items():
        lines.append(f"| {f} | {v['n']} | " + " | ".join(f"{res[n]['by_family'][f]['ndcg@5']:.3f}" for n in res) + " |")
    return "\n".join(lines) + "\n"


def save_report(report: dict, out_dir: Path, stem: str = "etape2_reranking") -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    slim = json.loads(json.dumps(report))
    for r in slim["results"].values():
        r.pop("per_query", None)
    jp, mp = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    jp.write_text(json.dumps(slim, ensure_ascii=False, indent=2), encoding="utf-8")
    mp.write_text(to_markdown(report), encoding="utf-8")
    return jp, mp
