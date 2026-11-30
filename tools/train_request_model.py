"""Entraîner le MODÈLE COMMUN du prédicteur de demandes d'aide à partir des journaux.

    # 1) avec de vraies séances (logs/ de l'étude pilote ou des tests du groupe)
    .venv/bin/python tools/train_request_model.py --logs logs

    # 2) en attendant des données réelles : modèle initial appris sur des lecteurs simulés
    .venv/bin/python tools/simulate.py --readers 150 --sessions 2 --logs-out data/sim_logs
    .venv/bin/python tools/train_request_model.py --logs data/sim_logs --source simulation

Le modèle est écrit dans models/request_model.json et chargé au démarrage du serveur.
Chaque lecteur garde ensuite sa propre correction (apprise en ligne, voir server/request_model.py).

Étiquetage (identique à l'apprentissage en ligne) :
  - une fenêtre est POSITIVE si une demande d'aide (bouton, double-clic, sélection,
    clic sur l'indice, question à l'assistant) suit dans les HORIZON_S secondes ;
  - elle est EXCLUE si une offre du système arrive dans ce délai (le lecteur n'avait
    plus besoin de demander : biais de sélection) ;
  - sinon NÉGATIVE.
Évaluation : AUC sur 20 % des séances mises de côté (jamais vues à l'entraînement).
"""
import argparse
import json
import math
import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server.request_model import FEATURES, HORIZON_S, MODEL_PATH, PRIOR_WEIGHTS, sigmoid  # noqa: E402

REQUEST_EVENTS = {"request_label", "question"}


def load_session(path: Path) -> list[tuple[list[float], int]]:
    ev = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
    req_t = [e["t"] for e in ev if e["event"] in REQUEST_EVENTS]
    offer_t = [e["t"] for e in ev if e["event"] == "offer"]
    out = []
    for e in ev:
        if e["event"] != "window" or len(e.get("x", [])) != len(FEATURES):
            continue
        t = e["t"]
        if any(t < o <= t + HORIZON_S for o in offer_t):
            continue
        y = int(any(t < r <= t + HORIZON_S for r in req_t))
        out.append((e["x"], y))
    return out


def fit(data, epochs=300, lr=0.1, l2=1e-3):
    n_pos = sum(y for _, y in data)
    n_neg = len(data) - n_pos
    w_pos = n_neg / max(1, n_pos)            # rééquilibrage des classes
    w = list(PRIOR_WEIGHTS)
    for _ in range(epochs):
        grad = [0.0] * len(w)
        tot = 0.0
        for x, y in data:
            p = sigmoid(sum(wi * xi for wi, xi in zip(w, x)))
            s = w_pos if y else 1.0
            tot += s
            for i, xi in enumerate(x):
                grad[i] += s * (y - p) * xi
        w = [wi + lr * (g / tot - l2 * wi) for wi, g in zip(w, grad)]
    return w


def auc(w, data):
    scored = sorted(((sum(wi * xi for wi, xi in zip(w, x)), y) for x, y in data), key=lambda t: t[0])
    n_pos = sum(y for _, y in scored)
    n_neg = len(scored) - n_pos
    if not n_pos or not n_neg:
        return None
    rank_sum = sum(r + 1 for r, (_, y) in enumerate(scored) if y)
    return (rank_sum - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=str(ROOT / "logs"))
    ap.add_argument("--source", default="journaux", help="description de l'origine des données")
    ap.add_argument("--out", default=str(MODEL_PATH))
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    files = sorted(Path(a.logs).glob("*.jsonl"))
    sessions = [(f, load_session(f)) for f in files]
    sessions = [(f, d) for f, d in sessions if d]
    if len(sessions) < 3:
        sys.exit(f"Pas assez de séances avec des fenêtres ({len(sessions)}). Il en faut au moins 3.")
    random.Random(a.seed).shuffle(sessions)
    k = max(1, len(sessions) // 5)
    test = [x for _, d in sessions[:k] for x in d]
    train = [x for _, d in sessions[k:] for x in d]
    n_pos = sum(y for _, y in train)
    if n_pos < 5:
        sys.exit(f"Trop peu de demandes d'aide dans les journaux ({n_pos}). Il en faut au moins 5.")

    w = fit(train)
    auc_test, auc_prior = auc(w, test), auc(PRIOR_WEIGHTS, test)
    print(f"Séances : {len(sessions)} ({len(sessions) - k} entraînement, {k} test)")
    print(f"Fenêtres d'entraînement : {len(train)} dont {n_pos} positives")
    print(f"AUC test : modèle entraîné = {auc_test:.3f} ; poids a priori = {auc_prior:.3f}")
    print("Poids :", {f: round(x, 2) for f, x in zip(FEATURES, w)})

    w_all = fit(train + test)                 # modèle final sur toutes les données
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "features": FEATURES, "weights": [round(x, 4) for x in w_all],
        "source": a.source, "date": date.today().isoformat(),
        "n_sessions": len(sessions), "n_windows": len(train) + len(test),
        "n_pos": sum(y for _, y in train + test),
        "auc": round(auc_test, 3) if auc_test is not None else None,
        "auc_prior": round(auc_prior, 3) if auc_prior is not None else None,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
