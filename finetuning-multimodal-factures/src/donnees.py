"""Prompts, lecture des factures et conversion au format SFT multimodal."""
import json
from pathlib import Path

from datasets import Dataset, Image

SYSTEME = """Tu extrais les données d'une facture à partir de son image.
Réponds uniquement par un objet JSON valide, sans balise Markdown ni commentaire.

Structure attendue, dans cet ordre :
{"numero", "date", "date_echeance", "mode_paiement", "devise",
 "fournisseur": {"nom", "adresse", "ville"},
 "client": {"nom", "adresse", "ville"},
 "lignes": [{"designation", "quantite", "prix_unitaire_ht", "montant_ht"}],
 "total_ht", "taux_tva", "montant_tva", "total_ttc"}

Règles :
- dates au format AAAA-MM-JJ ;
- quantités, montants et taux en nombres JSON : point décimal, pas d'espace, pas d'unité ;
- textes recopiés à l'identique (accents, majuscules) ;
- articles dans l'ordre de la facture ;
- n'invente rien."""
DEMANDE = "Extrais les données de cette facture."

# Le prompt est identique pour toutes les factures : seule l'image change.
PROMPT = [
    {"role": "system", "content": [{"type": "text", "text": SYSTEME}]},
    {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": DEMANDE}]},
]


def lire_jsonl(chemin):
    with open(chemin, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def vers_sft(exemples, racine):
    """Dataset image / prompt / completion ; la réponse est le JSON compact."""
    lignes = []
    for ex in exemples:
        cible = json.dumps(ex["label"], ensure_ascii=False, separators=(",", ":"))
        lignes.append({
            "image": str((Path(racine) / ex["image"]).resolve()),
            "prompt": PROMPT,
            "completion": [{"role": "assistant", "content": [{"type": "text", "text": cible}]}],
        })
    return Dataset.from_list(lignes).cast_column("image", Image())
