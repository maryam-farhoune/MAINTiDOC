"""Génère le jeu de données du reranker et un manuel PDF fictif pour la démonstration.

Usage : python scripts/generate_corpus.py
"""
import html
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from maintidoc.evaluation.corpus import construire, ecrire  # noqa: E402

CSS = """body{font-family:sans-serif;font-size:10pt} h1{font-size:18pt;color:#1f4e79} h2{font-size:12pt;color:#1f4e79;margin-bottom:2pt}
p{margin-top:0}"""
TABLEAU = {"specs", "vibration", "temperature", "couple", "lubrification"}


def manuel_pdf(sortie: Path, n_equipements: int = 6) -> int:
    """Un chapitre par équipement : sections rédigées, tableau de synthèse, tableau des alarmes."""
    passages = construire()["passages"]
    codes = list(dict.fromkeys(p.equipement for p in passages))[::3][:n_equipements]
    doc = pymupdf.open()
    largeur, hauteur = pymupdf.paper_size("a4")
    for code in codes:
        ps = [p for p in passages if p.equipement == code]
        corps = [f"<h1>{html.escape(ps[0].famille.capitalize())} {code}</h1><p><i>Document fictif créé pour un projet étudiant. Ne pas utiliser sur une machine réelle.</i></p>"]
        corps += [f"<h2>{html.escape(p.titre.split(' — ')[1])}</h2><p>{html.escape(p.texte)}</p>" for p in ps if p.theme not in TABLEAU | {"alarme"}]
        story = pymupdf.Story("".join(corps), user_css=CSS)
        encore = 1
        while encore:
            page = doc.new_page(width=largeur, height=hauteur)
            shape_rect = pymupdf.Rect(50, 50, largeur - 50, hauteur - 50)
            encore, _ = story.place(shape_rect)
            tampon = pymupdf.open("pdf", _dessiner(story, largeur, hauteur))
            page.show_pdf_page(page.rect, tampon, 0)
        for titre, lignes in (
            (f"Table 1: Valeurs de réglage {code}", [("Rubrique", "Valeurs")] + [(p.titre.split(" — ")[1], p.texte) for p in ps if p.theme in TABLEAU]),
            (f"Table 2: Codes d'alarme {code}", [("Code et défaut", "Cause et action")] + [(p.titre.split(" — ")[1], p.texte) for p in ps if p.theme == "alarme"]),
        ):
            _tableau(doc.new_page(width=largeur, height=hauteur), titre, lignes)
    doc.set_metadata({"title": "Manuel de maintenance fictif", "author": "Projet MaintiDoc"})
    doc.subset_fonts()
    doc.save(sortie, garbage=4, deflate=True)
    return len(doc)


def _dessiner(story, largeur, hauteur) -> bytes:
    import io

    buf = io.BytesIO()
    w = pymupdf.DocumentWriter(buf)
    dev = w.begin_page(pymupdf.Rect(0, 0, largeur, hauteur))
    story.draw(dev)
    w.end_page()
    w.close()
    return buf.getvalue()


def _tableau(page, titre, lignes) -> None:
    x0, x1, x2, y = 50, 200, page.rect.width - 50, 90
    page.insert_text((x0, 70), titre, fontsize=12, fontname="hebo", color=(0.12, 0.3, 0.47))
    for i, (a, b) in enumerate(lignes):
        h = 24 if i == 0 else 62
        for r, t in ((pymupdf.Rect(x0, y, x1, y + h), a), (pymupdf.Rect(x1, y, x2, y + h), b)):
            page.draw_rect(r, color=(0.4, 0.4, 0.4), fill=(0.88, 0.92, 0.96) if i == 0 else None, width=0.7)
            reste = page.insert_textbox(r + (5, 5, -5, -3), t, fontsize=9, fontname="hebo" if i == 0 else "helv")
            assert reste >= 0, f"texte trop long : {t}"
        y += h


if __name__ == "__main__":
    print(ecrire(ROOT / "data" / "reranker"))
    pdf = ROOT / "data" / "pdfs" / "manuel_maintenance_fictif.pdf"
    print(pdf.name, manuel_pdf(pdf), "pages")
