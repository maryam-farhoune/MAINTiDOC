"""Traitement des images : embeddings CLIP + descriptions textuelles par un VLM.

- CLIP projette images ET textes dans le même espace -> recherche texte→image.
- Le VLM (Qwen2.5-VL via Ollama) génère une description textuelle de chaque
  figure ; cette description est indexée avec les embeddings texte, ce qui rend
  les images interrogeables comme n'importe quel passage.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from ..config import settings

log = logging.getLogger(__name__)


class ClipEncoder:
    """Encodeur CLIP (Hugging Face transformers), chargé à la demande."""

    def __init__(self, model_name: str = settings.clip_model, device: str | None = None):
        import torch
        from transformers import CLIPModel, CLIPProcessor

        self._torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = CLIPModel.from_pretrained(model_name).to(self.device).eval()
        self.processor = CLIPProcessor.from_pretrained(model_name)

    def _normalize(self, feats):
        return (feats / feats.norm(dim=-1, keepdim=True)).cpu().tolist()

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        from PIL import Image

        imgs = [Image.open(p).convert("RGB") for p in paths]
        with self._torch.no_grad():
            inputs = self.processor(images=imgs, return_tensors="pt").to(self.device)
            feats = self.model.get_image_features(**inputs)
        return self._normalize(feats)

    def embed_text(self, text: str) -> list[float]:
        with self._torch.no_grad():
            inputs = self.processor(text=[text], return_tensors="pt", padding=True,
                                    truncation=True, max_length=77).to(self.device)
            feats = self.model.get_text_features(**inputs)
        return self._normalize(feats)[0]


@lru_cache(maxsize=1)
def get_clip_encoder() -> ClipEncoder:
    return ClipEncoder()


CAPTION_PROMPT = (
    "Tu es un assistant de documentation technique. Décris précisément cette figure "
    "extraite d'un document technique : type de schéma, composants, flèches/flux, "
    "textes lisibles, valeurs. 5 à 8 phrases, sans inventer.\n"
    "Légende du document : {caption}\n"
)


def describe_image(image_path: Path, caption_hint: str = "") -> str:
    """Description textuelle de l'image par le VLM. Repli sur la légende si le VLM
    n'est pas disponible (Ollama arrêté ou modèle non téléchargé)."""
    image_path = Path(image_path)
    fallback = caption_hint or "Figure sans légende détectée."
    try:
        import ollama

        client = ollama.Client(host=settings.ollama_base_url)
        resp = client.chat(
            model=settings.vlm_model,
            messages=[{"role": "user",
                       "content": CAPTION_PROMPT.format(caption=caption_hint or "aucune"),
                       "images": [str(image_path)]}],
            options={"temperature": 0.1},
        )
        text = resp["message"]["content"].strip()
        return f"{caption_hint}\n{text}".strip() if text else fallback
    except Exception as exc:  # noqa: BLE001
        log.warning("VLM indisponible pour %s (%s) -> légende utilisée", image_path.name, exc)
        return fallback
