"""Matériel de l'étude pilote : textes comparables, quiz équilibrés, ordre de passage équilibré."""
import csv
from collections import Counter
from pathlib import Path

from server.document import load_document, load_quiz

TEXTS = sorted(Path("documents").glob("etude_*.md"))
ORDER = Path("evaluation/etude_pilote/ordre_passage.csv")


def test_the_three_texts_are_comparable():
    docs = [load_document(p) for p in TEXTS]
    assert len(docs) == 3
    sizes = [len(d["words"]) for d in docs]
    costs = [sum(w["cost"] for w in d["words"].values()) / len(d["words"]) for d in docs]
    assert min(sizes) >= 650 and max(sizes) - min(sizes) <= 60
    assert max(costs) - min(costs) <= 0.02
    assert max(len(d["sentences"]) for d in docs) - min(len(d["sentences"]) for d in docs) <= 3


def test_each_quiz_has_facts_and_inferences_and_no_pattern_in_the_answers():
    for p in TEXTS:
        quiz = load_quiz(p)
        assert Counter(q["type"] for q in quiz) == {"fait": 4, "inference": 4}, p
        assert Counter(q["answer"] for q in quiz) == {0: 2, 1: 2, 2: 2, 3: 2}, p
        assert all(len(set(q["choices"])) == 4 for q in quiz), p


def test_every_condition_meets_every_text_and_every_place_equally():
    rows = list(csv.DictReader(ORDER.open(encoding="utf-8")))
    names = {p.stem for p in TEXTS}
    for n in (6, 9):                              # 9 participants prévus, 6 au minimum
        part = rows[:n]
        cells = [(k, r[f"condition_{k}"], r[f"texte_{k}"]) for r in part for k in (1, 2, 3)]
        assert {t for _, _, t in cells} == names
        for pair in (Counter((k, c) for k, c, _ in cells), Counter((c, t) for _, c, t in cells),
                     Counter((k, t) for k, _, t in cells)):
            assert len(pair) == 9 and set(pair.values()) == {n // 3}, (n, pair)
        for r in part:                            # chacun lit trois textes différents dans trois conditions
            assert len({r[f"texte_{k}"] for k in (1, 2, 3)}) == len({r[f"condition_{k}"] for k in (1, 2, 3)}) == 3
