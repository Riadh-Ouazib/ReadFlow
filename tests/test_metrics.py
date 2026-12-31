"""Mesures d'évaluation : valeurs calculées à la main sur de petits exemples."""
import math

import pytest

from tools.metrics import auc, brier, calibration_error, detection, rates, reliability

# (probabilité annoncée, vraie difficulté)
PAIRS = [(0.9, 1), (0.8, 0), (0.7, 1), (0.4, 1), (0.2, 0), (0.1, 0)]


def test_precision_recall_and_f1_at_a_threshold():
    m = rates(PAIRS, 0.7)                    # 3 alertes, 2 justes ; 3 vraies difficultés, 2 trouvées
    assert (m["precision"], m["recall"], m["f1"]) == (pytest.approx(2 / 3),) * 3
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 1, 2)


def test_auc_is_the_chance_to_rank_a_hard_sentence_above_an_easy_one():
    assert auc(PAIRS) == pytest.approx(7 / 9)            # 9 couples, 2 mal classés
    assert auc([(0.5, 1), (0.5, 0)]) == 0.5              # à égalité : un demi
    assert auc([(0.5, 1)]) is None


def test_brier_and_calibration():
    assert brier([(1.0, 1), (0.0, 0)]) == 0
    assert brier([(0.5, 1), (0.5, 0)]) == 0.25
    sure = [(0.8, 1)] * 8 + [(0.8, 0)] * 2               # annonce 80 %, arrive 8 fois sur 10
    assert calibration_error(sure) == pytest.approx(0)
    assert calibration_error([(0.8, 0)] * 10) == pytest.approx(0.8)


def test_reliability_groups_by_announced_probability():
    table = reliability(PAIRS, bins=2)
    assert [(r["n"], round(r["said"], 3), round(r["real"], 3)) for r in table] == [(3, 0.233, 0.333), (3, 0.8, 0.667)]
    assert reliability([(1.0, 1)], bins=10)[0]["n"] == 1          # 1,0 tombe dans la dernière case


def test_nothing_to_measure_gives_none_and_no_crash():
    m = detection([], 0.7)
    assert m["precision"] is None and m["auc"] is None and m["brier"] is None and m["n"] == 0
    assert all(not isinstance(v, float) or not math.isnan(v) for v in m.values())
