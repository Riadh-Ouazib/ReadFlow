"""Chargement d'un document "contrôlé" (Markdown très simple) et découpage
en paragraphes > phrases > mots, chacun avec un identifiant.

Format accepté :
    # Titre            (titre du document, 1re ligne)
    ## Section         (titre de section, non suivi par le regard)
    Paragraphe ...     (paragraphes séparés par une ligne vide)
"""
import json
import math
import re
from pathlib import Path

try:   # fréquences lexicales du français (sous-titres, Wikipédia...) ; même rôle que Lexique
    from wordfreq import zipf_frequency
except ImportError:      # sans wordfreq : seule la longueur compte
    zipf_frequency = None


def word_cost(token: str, lang: str = "fr") -> tuple[int, float, float]:
    """Coût de lecture RELATIF d'un mot (1 = mot moyen), d'après la littérature :
    le temps de fixation augmente avec la longueur du mot et quand sa fréquence
    baisse (Rayner 1998 ; New et al. 2007). Les mots très courts et fréquents
    sont souvent sautés, d'où un coût plancher bas.
    Retourne (longueur, fréquence zipf 0-8, coût)."""
    w = clean_word(token).lower()
    n = len(w)
    zipf = zipf_frequency(w, lang) if (zipf_frequency and w) else 4.0
    if zipf == 0 and w:      # mot absent du lexique : rare / technique (ex. « softmax »)
        zipf = 1.5
    cost = 1 + 0.06 * (n - 5) + 0.12 * (4.5 - zipf)
    return n, round(zipf, 2), round(min(2.5, max(0.3, cost)), 3)

# Coupure de phrase : après . ! ? suivi d'un espace et d'une majuscule / chiffre.
SENT_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Ý0-9«\"(])")


def load_document(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]

    doc = {"id": path.stem, "title": path.stem, "display": "texte", "blocks": [],
           "paragraphs": {}, "sentences": {}, "words": {}}
    p_n = s_n = w_n = 0

    for block in raw_blocks:
        if block.startswith("# "):
            doc["title"] = block[2:].strip()
            continue
        if block.startswith("#"):
            level = len(block) - len(block.lstrip("#"))
            doc["blocks"].append({"type": "heading", "level": level,
                                  "text": block.lstrip("#").strip()})
            continue

        pid = f"p{p_n}"; p_n += 1
        para = {"type": "paragraph", "id": pid, "sentences": []}
        flat = " ".join(block.split())
        for sent_text in SENT_SPLIT.split(flat):
            sid = f"s{s_n}"; s_n += 1
            words = []
            for tok in sent_text.split():
                wid = f"w{w_n}"; w_n += 1
                n, zipf, cost = word_cost(tok)
                doc["words"][wid] = {"text": tok, "sent": sid, "para": pid, "idx": w_n - 1,
                                     "len": n, "zipf": zipf, "cost": cost}
                words.append({"id": wid, "text": tok})
            doc["sentences"][sid] = {"text": sent_text, "para": pid,
                                     "words": [w["id"] for w in words], "idx": s_n - 1}
            para["sentences"].append({"id": sid, "words": words})
        doc["paragraphs"][pid] = {"text": flat,
                                  "sentences": [s["id"] for s in para["sentences"]]}
        doc["blocks"].append(para)
    from .text_analysis import analyse   # import ici : text_analysis a besoin de clean_word
    return analyse(doc)


def clean_word(tok: str) -> str:
    tok = tok.strip(".,;:!?()[]«»\"'’")
    # élision : « l'écart » -> « écart »
    m = re.match(r"^(?:[ldjmnstc]|qu|jusqu|lorsqu|puisqu)['’](.+)$", tok, re.I)
    return m.group(1) if m else tok


def load_quiz(doc_path: Path) -> list[dict]:
    """Questions de compréhension : documents/<id>.quiz.json (facultatif)."""
    q = doc_path.with_suffix(".quiz.json")
    return json.loads(q.read_text(encoding="utf-8")) if q.exists() else []
