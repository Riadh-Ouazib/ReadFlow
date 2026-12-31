"""Comparaison de modèles sur des lecteurs jamais vus (experiences/hmm/comparer.py)."""
import random

import pytest

from experiences.hmm.comparer import Pairs, difficulty_state, folds, logistic, predict, term_effect
from experiences.hmm.hmm import HMM
from tools.metrics import auc


def test_reader_by_reader_counting_gives_the_usual_auc():
    rng = random.Random(0)
    rows = [("tout", str(rng.randrange(6)), round(rng.random(), 1), rng.randrange(2)) for _ in range(200)]
    assert Pairs(rows).auc() == pytest.approx(auc([(s, y) for _, _, s, y in rows]))


def test_only_the_same_sentence_is_compared():
    """La phrase b est plus dure pour tous : à phrase égale, le score ne sépare rien."""
    rows = [("a", "1", 0.1, 1), ("a", "2", 0.1, 0), ("b", "1", 0.9, 1), ("b", "2", 0.9, 0), ("b", "3", 0.9, 0)]
    assert Pairs(rows).auc() == 0.5


def test_logistic_regression_finds_the_weights_back():
    rng = random.Random(0)
    x = [[rng.gauss(0, 1), rng.gauss(0, 1)] for _ in range(6000)]
    y = [int(rng.random() < predict([-1.0, 2.0, 0.0], v)) for v in x]
    w = logistic(x, y)
    assert w == [pytest.approx(v, abs=0.15) for v in (-1.0, 2.0, 0.0)]


def test_a_reader_is_never_in_both_groups():
    groups = folds([str(i) for i in range(75)], 10)
    assert sorted(r for g in groups for r in g) == sorted(str(i) for i in range(75)) and len(groups) == 10


def test_difficulty_is_the_state_with_most_returns():
    calm, back = [[1.0], [0.9, 0.1, 0.0]], [[1.0], [0.2, 0.3, 0.5]]
    assert difficulty_state(HMM([0.5, 0.5], [[0.5, 0.5]] * 2, [back, calm])) == 0


def test_term_effect_removes_what_also_slows_ordinary_words():
    terms = {("autre", True): {"1": 3.0, "2": 3.0}, ("expert", True): {"3": 2.0, "4": 2.0},
             ("autre", False): {"1": 1.5, "2": 1.5}, ("expert", False): {"3": 1.2, "4": 1.2}}
    assert term_effect(terms)[0] == pytest.approx(0.7)
