"""Reranker cross-encoder : relit (question, passage) ensemble pour reclasser les candidats.

Modèle de base multilingue + adaptateur LoRA entraîné à l'étape 2 (quelques Mo, versionné
dans `models/reranker-lora`). Sans adaptateur, le modèle de base est utilisé tel quel.
"""
from __future__ import annotations

import json
import logging
import random
from functools import lru_cache
from pathlib import Path

from ..config import settings

log = logging.getLogger(__name__)
MAX_LENGTH = 256


def fusionner(scores: list[float], alpha: float) -> list[float]:
    """Combine deux classements : alpha/rang(reranker) + (1-alpha)/rang(première recherche).
    alpha = 1 : reranker seul ; alpha = 0 : ordre de départ. Choisi sur la validation."""
    ordre = sorted(range(len(scores)), key=lambda i: -scores[i])
    rang = {i: r for r, i in enumerate(ordre, 1)}
    return [alpha / rang[i] + (1 - alpha) / (i + 1) for i in range(len(scores))]


class Reranker:
    def __init__(self, base: str = settings.reranker_model, adaptateur: str | Path | None = settings.reranker_adapter,
                 device: str | None = None):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(base)
        self.model = AutoModelForSequenceClassification.from_pretrained(base, num_labels=1, dtype=torch.float32)
        self.fine_tune = bool(adaptateur) and (Path(adaptateur) / "adapter_config.json").exists()
        if self.fine_tune:
            from peft import PeftModel

            self.model = PeftModel.from_pretrained(self.model, str(adaptateur))
        reglage = Path(adaptateur) / "reglage.json" if self.fine_tune else None
        self.alpha = json.loads(reglage.read_text())["alpha"] if reglage and reglage.exists() else 1.0
        self.model = self.model.to(self.device).eval()

    def logits(self, paires: list[tuple[str, str]]):
        enc = self.tokenizer([a for a, _ in paires], [b for _, b in paires], padding=True, truncation="only_second",
                             max_length=MAX_LENGTH, return_tensors="pt").to(self.device)
        return self.model(**enc).logits.squeeze(-1)

    def scores(self, question: str, passages: list[str], batch: int = 32) -> list[float]:
        import torch

        out: list[float] = []
        with torch.inference_mode():
            for i in range(0, len(passages), batch):
                out += self.logits([(question, p) for p in passages[i:i + batch]]).float().cpu().tolist()
        return out

    def rerank(self, question: str, hits: list, k: int | None = None) -> list:
        """Reclasse des `Hit` reçus dans l'ordre de la première recherche."""
        if not hits:
            return []
        for h, s in zip(hits, fusionner(self.scores(question, [h.content for h in hits]), self.alpha)):
            h.score = s
        return sorted(hits, key=lambda h: h.score, reverse=True)[:k]


def entrainer(reranker: Reranker, exemples: list[dict], validation=None, epoques: int = 3, lr: float = 5e-4,
              negatifs: int = 7, lot: int = 8, r: int = 16, graine: int = 42) -> list[dict]:
    """Fine-tuning LoRA avec une perte softmax « 1 positif contre n négatifs difficiles ».

    exemples : {"question": str, "positif": str, "negatifs": [str, ...]}
    validation : fonction sans argument renvoyant un dict de métriques contenant "MRR@10".
    Le meilleur état (MRR@10 de validation) est restauré à la fin.
    """
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import get_linear_schedule_with_warmup

    rng = random.Random(graine)
    torch.manual_seed(graine)
    config = LoraConfig(r=r, lora_alpha=2 * r, lora_dropout=0.05, target_modules=["query", "value"],
                        modules_to_save=["classifier"], task_type="SEQ_CLS")
    reranker.model = get_peft_model(reranker.model, config).to(reranker.device)
    params = [p for p in reranker.model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.01)
    pas = epoques * -(-len(exemples) // lot)
    plan = get_linear_schedule_with_warmup(opt, pas // 10, pas)
    amp = reranker.device == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    historique, meilleur, etat = [], -1.0, None

    for ep in range(1, epoques + 1):
        reranker.model.train()
        ordre = exemples[:]
        rng.shuffle(ordre)
        total = n = 0
        for i in range(0, len(ordre), lot):
            groupe = ordre[i:i + lot]
            paires = []
            for ex in groupe:
                neg = rng.sample(ex["negatifs"], min(negatifs, len(ex["negatifs"])))
                neg += [rng.choice(ordre)["positif"] for _ in range(negatifs - len(neg))]
                paires += [(ex["question"], t) for t in [ex["positif"], *neg]]
            with torch.autocast("cuda", enabled=amp, dtype=torch.float16):
                logits = reranker.logits(paires).float().view(len(groupe), negatifs + 1)
            perte = torch.nn.functional.cross_entropy(logits, torch.zeros(len(groupe), dtype=torch.long, device=logits.device))
            opt.zero_grad()
            scaler.scale(perte).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            scaler.step(opt)
            scaler.update()
            plan.step()
            total, n = total + perte.item(), n + 1
        reranker.model.eval()
        ligne = {"époque": ep, "loss": total / n, **(validation() if validation else {})}
        historique.append(ligne)
        score = ligne.get("MRR@10", -ligne["loss"] if not validation else 0.0)
        if etat is None or score > meilleur:
            meilleur = score
            etat = {k: v.detach().clone() for k, v in reranker.model.named_parameters() if v.requires_grad}
    with torch.no_grad():
        for k, v in reranker.model.named_parameters():
            if k in etat:
                v.copy_(etat[k])
    reranker.fine_tune = True
    return historique


@lru_cache(maxsize=1)
def get_reranker() -> Reranker | None:
    """Reranker partagé ; None s'il est désactivé ou impossible à charger (repli sur le RRF)."""
    if not settings.reranker_enabled:
        return None
    try:
        return Reranker()
    except Exception as exc:  # noqa: BLE001
        log.warning("Reranker indisponible (%s) -> classement RRF conservé", exc)
        return None
