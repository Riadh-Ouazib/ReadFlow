"""Prédicteur de DEMANDES d'aide : apprendre QUAND le lecteur demande de l'aide
(approche de Coco et de Liu et al. 2026, voir l'état de l'art).

Idée : la lecture est découpée en fenêtres d'environ 2,5 s de lecture. Pour chaque
fenêtre on calcule les indices de la phrase lue. Si le lecteur demande une aide
(bouton, double-clic, sélection, question à l'assistant) dans les HORIZON_S secondes
qui suivent, la fenêtre est un exemple POSITIF ; sinon NÉGATIF.
Le modèle apprend P(le lecteur va demander de l'aide | indices), et le système peut
proposer l'aide juste AVANT que le lecteur la demande.

Modèle hiérarchique (peu de données par lecteur) :
    logit = (w_commun + δ_lecteur) · x
  - w_commun : appris hors ligne sur les journaux de tous les lecteurs
               (tools/train_request_model.py -> models/request_model.json) ;
  - δ_lecteur : correction personnelle apprise en ligne, rappelée vers 0 (L2) :
               tant que le lecteur a peu d'historique, le modèle commun domine.

Ce modèle OBSERVE et ne décide pas (alpha = 0) tant que le modèle commun n'a pas été entraîné sur de
vraies séances : appris sur des lecteurs simulés, il surestime beaucoup la probabilité de demande et
n'améliore pas les décisions (voir docs/DOSSIER_EVALUATION.md). Sa prédiction est toujours calculée et journalisée,
pour pouvoir le juger plus tard sur de vraies demandes.

Biais de sélection : quand le système vient de proposer ou de donner une aide, le
lecteur n'a plus besoin de la demander. Ces fenêtres ne sont PAS des négatifs : elles
sont exclues (censurées).
"""
import json
import math
from pathlib import Path

FEATURES = ["biais", "f_time", "f_reg", "f_long", "f_skip", "mot_excès", "temps_phrase"]
WINDOW_MS = 2500          # durée de lecture d'une fenêtre
HORIZON_S = 4.0           # une demande dans les 4 s qui suivent = fenêtre positive
NEG_WEIGHT = 0.1          # les négatifs sont ~10 à 20 fois plus nombreux : rééquilibrage
LR, L2 = 0.05, 0.02

# Poids de départ si aucun modèle commun n'a été entraîné (même logique que le détecteur)
PRIOR_WEIGHTS = [-3.0, 1.0, 0.8, 0.6, -1.0, 0.8, 0.5]
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "request_model.json"


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def window_features(state, sid: str) -> list[float]:
    """Vecteur d'indices d'une fenêtre (phrase en cours de lecture)."""
    f = state.features(sid)
    st = state.stats[sid]
    _, excess = state.hardest_word(sid)
    return [1.0, f["f_time"], f["f_reg"] / 2, f["f_long"] / 2, f["f_skip"],
            min(4.0, excess / max(1.0, state.median_fix)) / 2,
            math.log1p(st.dwell_ms / 1000)]


def load_shared() -> dict:
    if MODEL_PATH.exists():
        m = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
        if m.get("features") == FEATURES:
            return m
    return {"weights": PRIOR_WEIGHTS, "features": FEATURES, "source": "a priori (non entraîné)"}


class RequestModel:
    def __init__(self, profile_data: dict, shared: dict | None = None):
        self.shared = shared or load_shared()
        source = self.shared.get("source", "")
        self.trained = not source.startswith(("a priori", "simulation"))     # sur de vraies séances ?
        pm = profile_data.setdefault("request_model", {"delta": [0.0] * len(FEATURES), "n_pos": 0, "n_neg": 0})
        if len(pm["delta"]) != len(FEATURES):
            pm["delta"] = [0.0] * len(FEATURES)
        self.p = pm
        self.buffer: list[dict] = []      # fenêtres en attente d'étiquette

    @property
    def alpha(self) -> float:
        """Confiance accordée au prédicteur dans la décision (0 = ignoré)."""
        return min(0.6, 0.3 + 0.03 * self.p["n_pos"]) if self.trained else 0.0

    def predict(self, x: list[float]) -> float:
        w = self.shared["weights"]
        d = self.p["delta"]
        return sigmoid(sum((wi + di) * xi for wi, di, xi in zip(w, d, x)))

    # ----- apprentissage en ligne -----
    def add_window(self, t: float, x: list[float], sid: str) -> list[dict]:
        """Ajoute une fenêtre ; renvoie les fenêtres devenues NÉGATIVES (délai écoulé)."""
        self.buffer.append({"t": t, "x": x, "sid": sid})
        done = [w for w in self.buffer if t - w["t"] > HORIZON_S]
        self.buffer = [w for w in self.buffer if t - w["t"] <= HORIZON_S]
        for w in done:
            self._update(w["x"], 0, NEG_WEIGHT)
            self.p["n_neg"] += 1
        return done

    def on_request(self, t: float) -> int:
        """Le lecteur demande de l'aide : les fenêtres récentes deviennent POSITIVES."""
        pos = [w for w in self.buffer if t - w["t"] <= HORIZON_S]
        for w in pos:
            self._update(w["x"], 1, 1.0)
        if pos:
            self.p["n_pos"] += 1
        self.buffer = []
        return len(pos)

    def censor(self):
        """Une aide vient d'être proposée ou donnée : les fenêtres en attente ne sont
        plus de vrais négatifs."""
        self.buffer = []

    def _update(self, x: list[float], y: int, weight: float):
        p = self.predict(x)
        d = self.p["delta"]
        for i, xi in enumerate(x):
            d[i] += LR * (weight * (y - p) * xi - L2 * d[i])

    def summary(self) -> dict:
        w = self.shared["weights"]
        return {"source": self.shared.get("source", "journaux"), "auc": self.shared.get("auc"),
                "n_pos": self.p["n_pos"], "n_neg": self.p["n_neg"], "alpha": round(self.alpha, 2),
                "weights": {f: round(wi + di, 2) for f, wi, di in zip(FEATURES, w, self.p["delta"])}}
