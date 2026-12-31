"""Analyse du texte : termes rares, phrases complexes, lien avec la phrase d'avant, formules."""
import re

import pytest

from server.document import word_cost
from server.text_analysis import _needs_previous, analyse, hard_terms, link_words


def make_doc(*sentences, kinds=None):
    doc = {"id": "d", "title": "d", "display": "texte", "paragraphs": {"p0": {"text": "", "sentences": []}},
           "sentences": {}, "words": {}}
    for i, text in enumerate(sentences):
        ids = []
        for tok in text.split():
            wid = f"w{len(doc['words'])}"
            n, zipf, cost = word_cost(tok)
            doc["words"][wid] = {"text": tok, "sent": f"s{i}", "para": "p0", "idx": len(doc["words"]),
                                 "len": n, "zipf": zipf, "cost": cost}
            ids.append(wid)
        doc["sentences"][f"s{i}"] = {"text": text, "para": "p0", "words": ids, "idx": i,
                                     **({"kind": kinds[i]} if kinds else {})}
        doc["paragraphs"]["p0"]["sentences"].append(f"s{i}")
    return doc


def info(*sentences, **kw):
    doc = analyse(make_doc(*sentences, **kw))
    return doc["sentences"][f"s{len(sentences) - 1}"]["info"]


def terms(text, level="intermediaire", known=()):
    doc = analyse(make_doc(text))
    return [t for t, _, _ in hard_terms(doc, "s0", level, lambda t: t in known)]


def test_a_rare_technical_word_is_a_term():
    assert terms("Les scores passent par une fonction softmax.") == ["softmax"]


def test_common_words_are_not_terms():
    assert terms("La fonction augmente le plus vite dans cette direction.") == []


def test_proper_names_are_not_terms_but_acronyms_are():
    assert terms("La méthode, proposée par Vaswani, utilise un HMM.") == ["hmm"]


def test_a_capital_at_the_start_of_the_sentence_is_not_a_proper_name():
    assert terms("Softmax transforme les scores en poids.") == ["softmax"]


def test_the_level_changes_what_counts_as_rare():
    text = "On suit le gradient de la fonction."            # fréquence 2,9
    assert terms(text, "debutant") == ["gradient"]
    assert terms(text, "avance") == []


def test_a_known_term_is_not_hard_anymore():
    assert terms("Les scores passent par une fonction softmax.", known={"softmax"}) == []


def test_rarer_words_weigh_more():
    doc = analyse(make_doc("Le gradient passe par une fonction softmax."))
    w = {t: r for t, _, r in hard_terms(doc, "s0", "intermediaire", lambda t: False)}
    assert w["softmax"] == 1.0 and 0 < w["gradient"] < 0.2


def test_common_english_words_are_not_rare_terms():
    assert "learning" not in terms("On parle ici de learning pour les machines.")


@pytest.mark.parametrize("text, expected", [
    ("Le modèle est simple.", False),
    ("Les paramètres sont des nombres, des vecteurs, des matrices, des tableaux et des listes de valeurs.", False),
    ("Le modèle converge, sauf si le taux est trop grand, car les mises à jour dépassent alors le minimum, "
     "ce qui n'arrive pas avec un petit taux.", True),
])
def test_complex_sentence(text, expected):
    assert info(text)["complex"] is expected


@pytest.mark.parametrize("text, expected", [
    ("Il indique la direction de la pente.", True),
    ("Cette limite a motivé des travaux.", True),
    ("Ces scores sont divisés par deux.", True),
    ("S'il est trop petit, l'algorithme est lent.", True),
    ("Par conséquent, on descend.", True),
    ("Il faut choisir un taux.", False),
    ("Il y a trois étapes.", False),
    ("Le gradient est un vecteur.", False),
])
def test_link_with_the_previous_sentence(text, expected):
    assert info("Une première phrase.", text)["link"] is expected


def test_the_first_sentence_has_no_previous_sentence():
    assert info("Il indique la direction de la pente.")["link"] is False


@pytest.mark.parametrize("text, expected", [
    ("On applique θ ← θ − η ∇J(θ) à chaque pas.", True),
    ("On calcule P(K|O) après la réponse.", True),
    ("La courbe suit R = e^(−t/S) au début.", True),
    ("Le rapport coût (élevé) reste stable.", False),
    ("On compte 32 ou 64 exemples.", False),
])
def test_formula(text, expected):
    assert info(text)["formula"] is expected


def test_slide_titles_and_blocks_are_analysed_without_breaking():
    doc = analyse(make_doc("BKT", "P(L) = 0,2 et P(T) = 0,3", kinds=["title", "text"]))
    assert doc["sentences"]["s1"]["info"]["formula"] and doc["sentences"]["s0"]["info"]["complex"] is False


def test_every_sentence_of_the_demo_texts_is_analysed():
    from pathlib import Path
    from server.document import load_document
    for f in Path("documents").glob("*.md"):
        doc = load_document(f)
        assert all(set(s["info"]) == {"terms", "complex", "link", "formula"} for s in doc["sentences"].values()), f
        assert not any(re.search(r"[.,;:]$", t) for s in doc["sentences"].values() for t, _ in s["info"]["terms"])


@pytest.mark.parametrize("text", [
    "Les états résument le passé.", "Les gens adaptent leurs habitudes.", "La trace s'affaiblirait vite.",
    "On trouve le minimum en approchant la courbe."])
def test_conjugated_forms_of_common_verbs_are_not_terms(text):
    assert terms(text) == []


def test_a_demonstrative_inside_the_sentence_also_refers_to_what_comes_before():
    assert info("Une phrase.", "Le sommeil limite ce phénomène chez l'adulte.")["link"] is True
    assert info("Une phrase.", "Le sommeil aide, ce qui explique le résultat.")["link"] is False


def test_a_very_long_sentence_is_complex_on_its_own():
    assert info(" ".join(["Les", "modèles"] + ["lisent des textes"] * 10) + ".")["complex"] is True


def test_singular_keeps_words_that_naturally_end_with_s():
    from server.text_analysis import singular
    assert [singular(w) for w in ("gradients", "sinus", "biais", "corpus", "réseaux")] == \
        ["gradient", "sinus", "biais", "corpus", "réseau"]


def test_an_item_of_a_list_does_not_refer_to_the_item_before():
    """Sur les diapos, « il … ; » reprend le sujet de la liste, pas la puce précédente."""
    assert not _needs_previous("il ralentit sur les mots rares ;")
    assert _needs_previous("Il ralentit sur les mots rares.") and _needs_previous("ces mots sont rares ;")


@pytest.mark.parametrize("text, words", [
    ("Ces scores sont divisés.", "Ces scores"), ("La somme est pondérée par ces poids.", "ces poids"),
    ("Il a mesuré le temps.", "Il"), ("Mais aucune solution n'existe.", None), ("Il faut relire.", None),
    ("La division vient ensuite.", None)])
def test_words_that_point_to_the_previous_sentence(text, words):
    assert link_words(text) == words
