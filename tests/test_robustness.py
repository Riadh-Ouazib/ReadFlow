"""Expérience de robustesse (experiences/robustesse) : erreur ajoutée au regard, puis vrai code de ReadFlow."""
import math
import shutil

import pytest

from experiences.robustesse import bruit

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")


def make_doc(lines=4, per_line=6):
    words, sents = {}, {}
    for i in range(lines * per_line):
        line, pos = divmod(i, per_line)
        words[f"w{i}"] = {"text": "lettre", "idx": i, "len": 6, "zipf": 4.5, "cost": 1.0, "sent": f"s{line}", "para": "p0",
                          "line": line + 1, "pos": pos, "n": per_line}
        s = sents.setdefault(f"s{line}", {"text": "", "para": "p0", "words": [], "idx": line, "expert_terms": 0})
        s["words"].append(f"w{i}")
    return {"id": "x", "display": "texte", "words": words, "sentences": sents, "paragraphs": {"p0": {"sentences": list(sents)}}}


READING = list(range(24))


def test_words_are_laid_out_like_a_readflow_page():
    boxes = bruit.lay_out(make_doc())
    assert len(boxes) == 24
    middle = [(b["top"] + b["bottom"]) / 2 for b in boxes]
    assert middle[6] - middle[0] == bruit.PITCH
    assert boxes[0]["left"] == boxes[6]["left"] and boxes[1]["left"] > boxes[0]["right"]


def test_without_error_every_kept_word_is_the_right_one():
    found = bruit.attribute(make_doc(), [bruit.points(make_doc(), READING, 0, 0, seed=1)], bruit.MIN_CONF)[0]
    kept = [(a, b) for a, b in zip(READING, found) if b is not None]
    assert len(kept) >= 20 and all(a == b for a, b in kept)


def test_a_shift_of_one_line_puts_the_gaze_on_a_neighbour_line():
    doc = make_doc()
    pts = [(x, y + bruit.PITCH) for x, y in bruit.points(doc, READING[:6], 0, 0, seed=1)]
    found = bruit.attribute(doc, [pts], 0.0)[0]
    assert all(w is not None and doc["words"][f"w{w}"]["line"] == 2 for w in found)


def test_the_filter_drops_doubtful_fixations():
    doc = make_doc()
    between = [(x, y + bruit.PITCH / 2) for x, y in bruit.points(doc, READING, 0, 0, seed=1)]
    strict, loose = (bruit.attribute(doc, [between], c)[0] for c in (bruit.MIN_CONF, 0.0))
    assert sum(w is not None for w in strict) < sum(w is not None for w in loose)


def test_shift_is_constant_and_tremor_is_not():
    doc = make_doc()
    clean = bruit.points(doc, READING, 0, 0, seed=3)
    shifted = bruit.points(doc, READING, 0, 0.5, seed=3)
    shaky = bruit.points(doc, READING, 0.3, 0, seed=3)
    assert len({round(b[1] - a[1], 6) for a, b in zip(clean, shifted)}) == 1
    assert math.dist(clean[0], shifted[0]) == pytest.approx(0.5 * bruit.PITCH)       # une distance, comme à l'écran de calibration
    assert len({round(b[1] - a[1], 6) for a, b in zip(clean, shaky)}) > 10


def test_summary_compares_with_the_reading_without_error():
    ref = {"words": [0, 1, 2, 3], "moves": ["first", "forward", "regression", "forward"], "peak": {"s0": 0.9, "s1": 0.8, "s2": 0.1}}
    got = {"words": [0, 1, None, 4], "moves": ["first", "forward", "forward"], "peak": {"s0": 0.75, "s2": 0.72}}
    lines = {0: 1, 1: 1, 2: 1, 3: 1, 4: 2}
    m = bruit.summary([(ref, got, lines)])
    assert m["kept"] == 0.75 and m["line"] == pytest.approx(2 / 3) and m["word"] == pytest.approx(2 / 3)
    assert m["back"] == 0
    assert (m["found"], m["right"]) == (0.5, 0.5)          # s0 retrouvée, s1 perdue (jamais fixée), s2 inventée
