"""Adaptation d'un petit reranker multilingue (livrable L2.4).

Modèle de départ : `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (118 M paramètres,
entraîné sur mMARCO multilingue, dont le français). Il tient sur CPU en inférence et
s'adapte en quelques minutes sur un GPU de Colab.

Objectif d'apprentissage (listwise) : pour chaque question, un groupe
[positif, négatif difficile, k négatifs aléatoires du même ensemble] ; perte = entropie
croisée sur les scores du groupe (le positif doit sortir premier). C'est l'objectif
classique des rerankers (cf. bge-reranker), plus informatif qu'une classification
binaire couple par couple.

Le meilleur point de contrôle (MRR de validation) est sauvegardé avec une fiche
`model_card.json` : modèle de base, empreinte SHA-256 des données, hyperparamètres,
métriques, commit Git. Le dossier est chargeable par `sentence_transformers.CrossEncoder`
et donc par `maintidoc.rag.reranker` via RERANKER_MODEL.
"""
from __future__ import annotations

import json
import logging
import math
import random
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .dataset import DATASET_VERSION, load_passages, load_split, sha256_file
from .metrics import mean, mrr_at_k

log = logging.getLogger(__name__)

DEFAULT_BASE = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"


@dataclass
class TrainConfig:
    base_model: str = DEFAULT_BASE
    dataset_dir: str = "data/finetuning/dataset_v1"
    output_dir: str = "models/rerankers/maintidoc-reranker-v1"
    epochs: int = 3
    batch_size: int = 8              # questions par pas (× group_size passages)
    group_size: int = 4              # 1 positif + 1 négatif difficile + 2 aléatoires
    lr: float = 2e-5
    weight_decay: float = 0.01
    warmup_ratio: float = 0.1
    max_length: int = 384
    seed: int = 42
    max_steps: int | None = None     # pour les tests rapides


def pick_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class Scorer:
    """Cross-encoder minimal (transformers seul) : stable d'une version à l'autre."""

    def __init__(self, model_name_or_path: str, max_length: int = 384, device: str | None = None):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.torch = torch
        self.device = device or pick_device()
        self.tokenizer = AutoTokenizer.from_pretrained(model_name_or_path)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            model_name_or_path, num_labels=1, ignore_mismatched_sizes=True).to(self.device)
        self.max_length = max_length

    def _encode(self, queries: list[str], passages: list[str]):
        enc = self.tokenizer(queries, passages, truncation="only_second", max_length=self.max_length,
                             padding=True, return_tensors="pt")
        return {k: v.to(self.device) for k, v in enc.items()}

    def logits(self, queries: list[str], passages: list[str]):
        return self.model(**self._encode(queries, passages)).logits.view(-1)

    def score(self, query: str, passages: list[str], batch_size: int = 32) -> list[float]:
        self.model.eval()
        out: list[float] = []
        with self.torch.no_grad():
            for i in range(0, len(passages), batch_size):
                chunk = passages[i:i + batch_size]
                out += self.logits([query] * len(chunk), chunk).float().cpu().tolist()
        return out


def group_mrr(scorer: Scorer, examples: list[dict], pool_texts: dict[str, str], n_random: int = 8,
              seed: int = 0) -> dict:
    """Validation rapide : rang du positif parmi [positif, négatif difficile, n aléatoires]."""
    rng = random.Random(seed)
    ids = list(pool_texts)
    mrrs, acc = [], []
    for ex in examples:
        excluded = set(ex["relevant_pids"]) | {ex["negative_pid"]}
        cands = [ex["positive"], ex["negative"]] + [pool_texts[p] for p in
                                                    rng.sample([i for i in ids if i not in excluded], n_random)]
        s = scorer.score(ex["question"], cands)
        order = sorted(range(len(cands)), key=lambda i: -s[i])
        mrrs.append(mrr_at_k([str(i) for i in order], {"0"}, 10))
        acc.append(float(s[0] > s[1]))
    return {"mrr": mean(mrrs), "pos_gt_hardneg": mean(acc)}


def _git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


def train(cfg: TrainConfig) -> dict:
    import torch
    from transformers import get_linear_schedule_with_warmup

    rng = random.Random(cfg.seed)
    torch.manual_seed(cfg.seed)
    ds = Path(cfg.dataset_dir)
    train_ex, val_ex = load_split(ds, "train"), load_split(ds, "val")
    passages = load_passages(ds)
    from .corpus import model_split
    train_pool = [(p.pid, p.text) for p in passages if model_split(p.model) == "train"]
    val_pool = {p.pid: p.text for p in passages if model_split(p.model) == "val"}

    # les négatifs aléatoires sont tirés parmi les passages d'entraînement uniquement
    def groups_for_epoch():
        exs = train_ex[:]
        rng.shuffle(exs)
        out = []
        for ex in exs:
            excluded = set(ex["relevant_pids"]) | {ex["negative_pid"]}
            randoms = [t for _, t in rng.sample([x for x in train_pool if x[0] not in excluded],
                                                k=max(0, cfg.group_size - 2))]
            out.append((ex["question"], [ex["positive"], ex["negative"], *randoms]))
        return out

    scorer = Scorer(cfg.base_model, cfg.max_length)
    model = scorer.model
    steps_per_epoch = math.ceil(len(train_ex) / cfg.batch_size)
    total = cfg.max_steps or steps_per_epoch * cfg.epochs
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    sched = get_linear_schedule_with_warmup(opt, int(total * cfg.warmup_ratio), total)
    loss_fn = torch.nn.CrossEntropyLoss()

    before = group_mrr(scorer, val_ex, val_pool)
    log.info("Validation avant adaptation : %s", before)
    history, best, step, t0 = [], None, 0, time.time()
    out_dir = Path(cfg.output_dir)

    for epoch in range(1, cfg.epochs + 1):
        model.train()
        groups = groups_for_epoch()
        losses = []
        for b in range(0, len(groups), cfg.batch_size):
            batch = groups[b:b + cfg.batch_size]
            qs = [q for q, ps in batch for _ in ps]
            ps = [p for _, pl in batch for p in pl]
            logits = scorer.logits(qs, ps).view(len(batch), -1)
            loss = loss_fn(logits, torch.zeros(len(batch), dtype=torch.long, device=scorer.device))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            losses.append(loss.item())
            step += 1
            if cfg.max_steps and step >= cfg.max_steps:
                break
        val = group_mrr(scorer, val_ex, val_pool)
        history.append({"epoch": epoch, "train_loss": round(mean(losses), 4), **{k: round(v, 4) for k, v in val.items()}})
        log.info("Époque %d : %s", epoch, history[-1])
        if best is None or val["mrr"] > best["mrr"]:
            best = {"epoch": epoch, **val}
            out_dir.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(out_dir)
            scorer.tokenizer.save_pretrained(out_dir)
        if cfg.max_steps and step >= cfg.max_steps:
            break

    card = {
        "name": out_dir.name, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_model": cfg.base_model, "task": "reranking (cross-encoder, 1 logit)",
        "dataset": {"version": DATASET_VERSION, "dir": cfg.dataset_dir,
                    "train_sha256": sha256_file(ds / "train.jsonl"),
                    "val_sha256": sha256_file(ds / "val.jsonl"),
                    "train_examples": len(train_ex), "val_examples": len(val_ex)},
        "config": asdict(cfg), "device": scorer.device, "git_commit": _git_commit(),
        "duration_s": round(time.time() - t0, 1),
        "validation_before": {k: round(v, 4) for k, v in before.items()},
        "best": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in best.items()},
        "history": history,
        "usage": "RERANKER_MODEL=<ce dossier> USE_RERANKER=true",
    }
    (out_dir / "model_card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    return card
