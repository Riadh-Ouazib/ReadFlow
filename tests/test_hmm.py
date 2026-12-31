"""HMM de l'expérience (experiences/hmm) : forward, Viterbi et Baum-Welch, sur des cas vérifiables à la main."""
import math
import random

import pytest

from experiences.hmm.hmm import HMM

# Deux états : lecture fluide (0), difficulté (1). Une observation : 0 = pas de retour en arrière, 1 = retour.
EXAMPLE = HMM(start=[0.9, 0.1], trans=[[0.9, 0.1], [0.3, 0.7]], emit=[[[0.9, 0.1]], [[0.4, 0.6]]])
SEQ = [(1,), (1,), (0,), (0,)]


def test_forward_gives_the_values_worked_out_by_hand():
    assert [round(p[1], 3) for p in EXAMPLE.filter(SEQ)] == [0.4, 0.756, 0.355, 0.168]


def test_viterbi_gives_the_most_likely_path():
    assert EXAMPLE.viterbi(SEQ) == [1, 1, 0, 0]


def test_filter_uses_only_the_past():
    assert EXAMPLE.filter(SEQ)[:2] == EXAMPLE.filter(SEQ[:2])


def test_likelihood_is_the_sum_over_all_paths():
    total = 0.0
    for a in (0, 1):
        for b in (0, 1):
            e = EXAMPLE.emit
            total += EXAMPLE.start[a] * e[a][0][1] * EXAMPLE.trans[a][b] * e[b][0][1]
    assert EXAMPLE.loglik([[(1,), (1,)]]) == pytest.approx(math.log(total))


def sample(model, n, rng):
    draw = lambda p: rng.choices(range(len(p)), p)[0]  # noqa: E731
    s, out = draw(model.start), []
    for _ in range(n):
        out.append(tuple(draw(c) for c in model.emit[s]))
        s = draw(model.trans[s])
    return out


def test_training_never_lowers_the_likelihood_and_finds_the_true_model():
    rng = random.Random(1)
    true = HMM([0.8, 0.2], [[0.9, 0.1], [0.2, 0.8]], [[[0.9, 0.1], [0.2, 0.8]], [[0.2, 0.8], [0.7, 0.3]]])
    seqs = [sample(true, 40, rng) for _ in range(150)]
    model = HMM([0.5, 0.5], [[0.7, 0.3], [0.3, 0.7]], [[[0.7, 0.3], [0.4, 0.6]], [[0.4, 0.6], [0.6, 0.4]]])
    values = [model.loglik(seqs)]
    for _ in range(25):
        model = model.step(seqs)
        values.append(model.loglik(seqs))
    assert all(b >= a - 1e-6 for a, b in zip(values, values[1:]))
    assert model.trans[0][0] == pytest.approx(0.9, abs=0.04) and model.trans[1][1] == pytest.approx(0.8, abs=0.05)
    assert model.emit[1][0][1] == pytest.approx(0.8, abs=0.05)
