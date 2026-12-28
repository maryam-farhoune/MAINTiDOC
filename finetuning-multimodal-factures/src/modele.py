"""Chargement de Qwen2.5-VL et prédiction sur une image de facture."""
import torch
from PIL import Image
from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration

from src.donnees import PROMPT

BASE = "Qwen/Qwen2.5-VL-3B-Instruct"
PIXELS_MAX = 768 * 28 * 28  # au plus 768 tokens visuels par image


def choisir_materiel():
    if torch.cuda.is_available():
        bf16 = torch.cuda.is_bf16_supported(including_emulation=False)
        return "cuda", torch.bfloat16 if bf16 else torch.float16
    if torch.backends.mps.is_available():
        return "mps", torch.float16
    return "cpu", torch.float32


def charger_base(nom=BASE):
    """Retourne (modèle, processeur)."""
    device, dtype = choisir_materiel()
    processor = AutoProcessor.from_pretrained(nom)
    processor.image_processor.size["longest_edge"] = PIXELS_MAX
    model = Qwen2_5_VLForConditionalGeneration.from_pretrained(nom, dtype=dtype).to(device)
    return model.eval(), processor


@torch.inference_mode()
def predire(model, processor, chemin, max_new_tokens=1536):
    """Texte brut généré pour une image (décodage glouton)."""
    texte = processor.apply_chat_template(PROMPT, tokenize=False, add_generation_prompt=True)
    with Image.open(chemin) as im:
        entree = processor(text=[texte], images=[im.convert("RGB")], return_tensors="pt").to(model.device)
    sortie = model.generate(**entree, max_new_tokens=max_new_tokens, do_sample=False, use_cache=True)
    nouveaux = sortie[0, entree["input_ids"].shape[1]:]
    return processor.decode(nouveaux, skip_special_tokens=True).strip()
