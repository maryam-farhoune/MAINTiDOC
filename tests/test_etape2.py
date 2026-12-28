"""Étape 2 : métriques, corpus, reranker (mini-modèle aléatoire) et photos (faux VLM)."""
import io
import json
import math

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from PIL import Image

from maintidoc.evaluation.corpus import construire, ecrire, lire
from maintidoc.evaluation.metrics import evaluer, mrr_at_k, ndcg_at_k
from maintidoc.rag.reranker import Reranker, entrainer, fusionner
from maintidoc.rag.retriever import Hit, MultimodalRetriever
from maintidoc.vision.photo import (AnalysePhoto, PhotoInvalide, VLMIndisponible, analyser_photo,
                                    lire_analyse, preparer_image)


def _hit(texte, i=0):
    return Hit(content=texte, score=0.0, page=1, element_type="text", element_id=f"e{i}", doc_name="d", doc_id="d")


# --- métriques ---
def test_metriques():
    assert ndcg_at_k(["a", "b"], {"a"}) == 1.0
    assert ndcg_at_k(["b", "a"], {"a"}) == pytest.approx(1 / math.log2(3))
    assert ndcg_at_k(list("bcdefa"), {"a"}, 5) == 0
    assert mrr_at_k(["b", "c", "a"], {"a"}) == pytest.approx(1 / 3)
    assert evaluer([["a"], ["b"]], [{"a"}, {"a"}])["MRR@10"] == 0.5
    with pytest.raises(ValueError):
        evaluer([], [])


# --- corpus ---
def test_corpus_sans_fuite(tmp_path):
    ecrire(tmp_path)
    d = lire(tmp_path)
    assert d == construire()                                   # reproductible
    eq = {p.id: p.equipement for p in d["passages"]}
    groupes = {j: {eq[x["pertinents"][0]] for x in d[j]} for j in ("train", "val", "test")}
    assert not groupes["train"] & groupes["test"] and not groupes["val"] & groupes["test"]
    from maintidoc.evaluation.corpus import FAMILLES, PLAINTES, QUESTIONS
    for jeux in QUESTIONS.values():
        assert len({q for j in jeux for q in j}) == sum(map(len, jeux))      # formulations disjointes
    assert all(len({*(p[3] for p in FAMILLES[f][6]), *a, *b}) == 12 for f, (a, b) in PLAINTES.items())


# --- reranker ---
def test_fusion():
    s = [0.1, 0.9, 0.5]                                  # la première recherche préfère 0, le reranker préfère 1
    assert max(range(3), key=fusionner(s, 1.0).__getitem__) == 1
    assert max(range(3), key=fusionner(s, 0.0).__getitem__) == 0


@pytest.fixture(scope="module")
def mini(tmp_path_factory):
    from tokenizers import Tokenizer, models, pre_tokenizers, processors, trainers
    from transformers import PreTrainedTokenizerFast, XLMRobertaConfig, XLMRobertaForSequenceClassification

    t = Tokenizer(models.WordLevel(unk_token="<unk>"))
    t.pre_tokenizer = pre_tokenizers.Whitespace()
    t.train_from_iterator(["pompe moteur graisse vibration couple alarme fuite huile"],
                          trainers.WordLevelTrainer(special_tokens=["<s>", "<pad>", "</s>", "<unk>"]))
    t.post_processor = processors.TemplateProcessing(single="<s> $A </s>", pair="<s> $A </s> </s> $B </s>",
                                                     special_tokens=[("<s>", 0), ("</s>", 2)])
    d = tmp_path_factory.mktemp("mini")
    PreTrainedTokenizerFast(tokenizer_object=t, bos_token="<s>", eos_token="</s>", pad_token="<pad>",
                            unk_token="<unk>", cls_token="<s>", sep_token="</s>").save_pretrained(d)
    XLMRobertaForSequenceClassification(XLMRobertaConfig(
        vocab_size=len(t.get_vocab()), hidden_size=32, num_hidden_layers=2, num_attention_heads=4, intermediate_size=64,
        max_position_embeddings=300, num_labels=1, pad_token_id=1, bos_token_id=0, eos_token_id=2)).save_pretrained(d)
    return str(d)


def test_entrainement_sauvegarde_rechargement(mini, tmp_path):
    mots = ["pompe", "moteur", "graisse", "vibration", "couple", "alarme"]
    # tâche apprenable par un modèle aléatoire figé : « pompe » est toujours le bon passage
    ex = [{"question": m, "positif": "pompe", "negatifs": mots[1:]} for m in mots] * 8
    r = Reranker(mini, None, "cpu")
    assert not r.fine_tune
    h = entrainer(r, ex, epoques=6, lr=1e-2, negatifs=3, lot=8)
    assert h[-1]["loss"] < h[0]["loss"] * 0.7
    r.model.save_pretrained(tmp_path / "lora")
    r2 = Reranker(mini, tmp_path / "lora", "cpu")
    assert r2.fine_tune
    assert r2.scores("pompe", mots) == pytest.approx(r.scores("pompe", mots), abs=1e-4)
    top = r2.rerank("moteur", [_hit(m, i) for i, m in enumerate(mots)], k=2)
    assert [h.content for h in top][0] == "pompe" and len(top) == 2


def test_retriever_reclasse_les_candidats(monkeypatch):
    r = object.__new__(MultimodalRetriever)
    r.top_k = 2

    class Faux:
        def rerank(self, q, hits, k):
            return list(reversed(hits))[:k]

    r.reranker = Faux()
    demandes = []
    monkeypatch.setattr(r, "search_text", lambda q, k, doc_id: demandes.append(k) or [_hit(str(i), i) for i in range(k)], raising=False)
    out = r.search("q", use_images=False)
    assert demandes == [20] and [h.content for h in out] == ["19", "18"]


# --- photo ---
def _photo(fmt="JPEG", taille=(2000, 1000)):
    b = io.BytesIO()
    Image.new("RGB", taille, "gray").save(b, fmt)
    return b.getvalue()


ANALYSE = {"equipement": "pompe centrifuge", "composants": ["volute"], "anomalies": ["fuite"],
           "textes_lus": ["PC-920", "DANGER"], "requete": "fuite garniture pompe"}


class FauxVLM:
    def __init__(self, texte):
        self.texte, self.appels = texte, []

    def chat(self, **kw):
        self.appels.append(kw)
        return {"message": {"content": self.texte}}


def test_photo_preparee_et_fichiers_refuses():
    im = Image.open(io.BytesIO(preparer_image(_photo("PNG"))))
    assert im.format == "JPEG" and max(im.size) == 1280 and not im.getexif()
    for mauvais in (b"%PDF-1.7", b"", _photo("GIF")):
        with pytest.raises(PhotoInvalide):
            preparer_image(mauvais)


def test_analyse_photo():
    a = analyser_photo(_photo(), FauxVLM("```json\n" + json.dumps(ANALYSE) + "\n```"))
    assert a.equipement == "pompe centrifuge"
    q = a.requete_recherche("que faire ?")
    assert "PC-920" in q and "fuite" in q and "DANGER" not in q
    with pytest.raises(VLMIndisponible):
        lire_analyse("je ne sais pas")


def test_assistant_photo():
    from maintidoc.rag.pipeline import PhotoAssistant

    class R:
        def search(self, q, doc_id=None):
            self.q = q
            return [_hit("Remplacer la garniture mécanique")]

    r = R()
    rep = PhotoAssistant(r, GenericFakeChatModel(messages=iter([AIMessage("D'après le manuel : garniture [S1].")])),
                         FauxVLM(json.dumps(ANALYSE))).answer(_photo())
    assert rep.cited == [1] and "PC-920" in r.q and isinstance(rep.analyse, AnalysePhoto)
