"""Mesures d'évaluation d'une probabilité annoncée, en Python pur (utilisées par replay.py et les expériences).

Une mesure = une liste de paires (p, y) : p = probabilité annoncée, y = 1 si la difficulté était réelle.

    précision   parmi les alertes, combien étaient justes
    rappel      parmi les vraies difficultés, combien ont été trouvées
    F1          moyenne harmonique des deux
    AUC         chance qu'une phrase difficile reçoive une probabilité plus haute qu'une phrase facile
                (0,5 = hasard) ; ne dépend pas du seuil
    Brier       moyenne de (p - y)² : 0 = parfait ; à comparer avec la valeur d'un modèle qui annonce
                toujours la fréquence moyenne (brier_ref)
    calibration quand le système annonce 80 %, est-ce vrai 8 fois sur 10 ? (tableau reliability, et son
                écart moyen calibration_error). Indispensable ici : la règle P × B ≥ C utilise la VALEUR
                de P, pas seulement l'ordre.
"""


def _ratio(a: float, b: float) -> float | None:
    return a / b if b else None


def rates(pairs, threshold: float) -> dict:
    tp = sum(1 for p, y in pairs if p >= threshold and y)
    fp = sum(1 for p, y in pairs if p >= threshold and not y)
    fn = sum(1 for p, y in pairs if p < threshold and y)
    return {"precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn), "f1": _ratio(2 * tp, 2 * tp + fp + fn),
            "tp": tp, "fp": fp, "fn": fn, "tn": len(pairs) - tp - fp - fn}


def auc(pairs) -> float | None:
    """Rangs moyens (les ex æquo comptent pour un demi)."""
    pairs = sorted(pairs, key=lambda x: x[0])
    pos = sum(1 for _, y in pairs if y)
    neg = len(pairs) - pos
    if not pos or not neg:
        return None
    ranks, i = 0.0, 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        ranks += (i + j + 1) / 2 * sum(1 for _, y in pairs[i:j] if y)
        i = j
    return (ranks - pos * (pos + 1) / 2) / (pos * neg)


def brier(pairs) -> float | None:
    return _ratio(sum((p - y) ** 2 for p, y in pairs), len(pairs))


def reliability(pairs, bins: int = 10) -> list[dict]:
    """Par tranche de probabilité annoncée : moyenne annoncée (said), fréquence observée (real), effectif (n)."""
    groups: dict[int, list] = {}
    for p, y in pairs:
        groups.setdefault(min(bins - 1, int(p * bins)), []).append((p, y))
    return [{"said": sum(p for p, _ in g) / len(g), "real": sum(y for _, y in g) / len(g), "n": len(g)}
            for _, g in sorted(groups.items())]


def calibration_error(pairs, bins: int = 10) -> float | None:
    return _ratio(sum(r["n"] * abs(r["said"] - r["real"]) for r in reliability(pairs, bins)), len(pairs))


def detection(pairs, threshold: float) -> dict:
    """Toutes les mesures d'un coup."""
    base = _ratio(sum(y for _, y in pairs), len(pairs))
    return {"n": len(pairs), "rate": base, **rates(pairs, threshold), "auc": auc(pairs), "brier": brier(pairs),
            "brier_ref": None if base is None else base * (1 - base), "calibration": calibration_error(pairs)}


def show(m: dict) -> str:
    """Une ligne lisible."""
    f = lambda v: "-" if v is None else f"{v:.3f}"  # noqa: E731
    return (f"n={m['n']} (difficiles {f(m['rate'])})  précision {f(m['precision'])}  rappel {f(m['recall'])}  "
            f"F1 {f(m['f1'])}  AUC {f(m['auc'])}  Brier {f(m['brier'])} (référence {f(m['brier_ref'])})  "
            f"écart de calibration {f(m['calibration'])}")
