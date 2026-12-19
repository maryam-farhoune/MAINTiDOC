import importlib.util
import json
from pathlib import Path

import pytest

from maintidoc.finetuning.corpus import SPLITS, build_models, generate_corpus, model_split
from maintidoc.finetuning.dataset import N_TRAIN_TEMPLATES, load_passages, load_split, norm
from maintidoc.finetuning.metrics import bootstrap_ci, mrr_at_k, ndcg_at_k

ROOT = Path(__file__).resolve().parent.parent
DS = ROOT / "data" / "finetuning" / "dataset_v1"
CORPUS = ROOT / "data" / "corpus"
has_torch = importlib.util.find_spec("torch") is not None and importlib.util.find_spec("transformers") is not None


def test_corpus_is_deterministic_and_matches_committed_facts(tmp_path):
    stats = generate_corpus(tmp_path)
    assert stats["documents"] == 32 and stats["models"] == 8
    assert (tmp_path / "facts.jsonl").read_text() == (CORPUS / "facts.jsonl").read_text()
    families = {m.family for m in build_models()}
    assert families == {"pompe", "compresseur"}


def test_same_alarm_differs_between_models():
    """Condition des négatifs difficiles : même code, valeurs différentes."""
    pumps = [m for m in build_models() if m.family == "pompe"]
    thresholds = {m.alarms[0]["threshold"] for m in pumps} | {m.alarms[1]["threshold"] for m in pumps}
    assert len(thresholds) > 2


def test_dataset_size_and_split_by_document():
    stats = json.loads((DS / "stats.json").read_text())
    assert 800 <= stats["total"] <= 1500
    split_of_pid = {p.pid: model_split(p.model) for p in load_passages(DS)}
    for split in SPLITS:
        for ex in load_split(DS, split):
            assert ex["model"] in SPLITS[split]
            assert split_of_pid[ex["positive_pid"]] == split
            if split == "train":       # aucun document de validation/test vu à l'entraînement
                assert split_of_pid[ex["negative_pid"]] == "train"
            assert all(ex["checks"].values())


def test_positives_contain_answer_and_negatives_are_hard():
    train = load_split(DS, "train")
    for ex in train:
        assert norm(ex["answer"]) in norm(ex["positive"])
        assert ex["negative_pid"] not in ex["relevant_pids"]
    hard = sum(e["negative_kind"] == "autre_equipement" for e in train) / len(train)
    assert hard > 0.8


def test_test_questions_use_unseen_templates():
    assert {e["template_id"] for e in load_split(DS, "test")} >= {N_TRAIN_TEMPLATES}
    assert max(e["template_id"] for e in load_split(DS, "train")) < N_TRAIN_TEMPLATES
    train_q = {e["question"] for e in load_split(DS, "train")}
    assert not train_q & {e["question"] for e in load_split(DS, "test")}


def test_ranking_metrics():
    assert ndcg_at_k(["a", "b"], {"a"}, 5) == 1.0
    assert round(ndcg_at_k(["x", "a"], {"a"}, 5), 4) == round(1 / 1.585, 4)
    assert mrr_at_k(["x", "y", "a"], {"a"}, 10) == pytest.approx(1 / 3)
    assert mrr_at_k(["x"] * 10 + ["a"], {"a"}, 10) == 0.0
    lo, hi = bootstrap_ci([0.0, 1.0] * 50)
    assert lo < 0.5 < hi


@pytest.mark.skipif(not has_torch, reason="torch/transformers non installés")
def test_train_save_load_and_evaluate(tmp_path):
    """Chaîne complète avec un mini cross-encoder aléatoire (aucun téléchargement)."""
    from tiny_reranker import build_tiny_cross_encoder

    from maintidoc.finetuning.evaluate import evaluate, to_markdown
    from maintidoc.finetuning.train import TrainConfig, train
    from maintidoc.rag.reranker import CrossEncoderReranker

    base = build_tiny_cross_encoder(tmp_path / "base", [p.text for p in load_passages(DS)])
    out = tmp_path / "adapted"
    card = train(TrainConfig(base_model=str(base), output_dir=str(out), epochs=1, max_length=96, max_steps=3))
    assert (out / "model_card.json").exists() and card["dataset"]["train_sha256"]

    # le modèle sauvegardé se charge comme reranker de l'application
    scores = CrossEncoderReranker(str(out)).score("alarme A01 PCN-65", ["texte un", "texte deux"])
    assert len(scores) == 2

    rep = evaluate(DS, {"Reranker initial": str(base), "Reranker adapté (v1)": str(out)},
                   first_stage="bm25", limit=15)
    assert set(rep["results"]) == {"Sans reranker", "Reranker initial", "Reranker adapté (v1)"}
    assert "| Sans reranker |" in to_markdown(rep)
