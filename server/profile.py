"""BOUCLE LONGUE : profil du lecteur, mis à jour après chaque aide et chaque séance.

Ce qui est appris (sauvegardé dans profiles/<user>.json) :
  1. BÉNÉFICE par type d'aide B(k) : une loi Beta(a, b) par type.
     accepter -> a += 1 ; refuser -> b += 1 ; ignorer -> b += 0.5.
     Le choix du type se fait par échantillonnage de Thompson.
  2. COÛT D'INTERRUPTION C (Horvitz 1999 ; PRISM 2026). On propose une aide si
         P(difficulté) × B(k) ≥ C
     C augmente après des refus (le lecteur n'aime pas être interrompu) et
     diminue après des demandes manuelles (le système a raté une difficulté).
  3. RÉCOMPENSE NON DÉTOURNABLE : l'acceptation seule pousserait à proposer des
     aides faciles et trop fréquentes. On ajoute donc des signaux de COMPRÉHENSION :
     - après une aide acceptée, le lecteur repart-il sans revenir sur la phrase ?
       (aide efficace -> a += 0.5 ; il continue à buter -> b += 0.5)
     - le score au quiz de fin de lecture (retrait progressif, ci-dessous).
  4. RETRAIT PROGRESSIF (étayage, Wood et al. 1976) : si le quiz est réussi,
     C augmente un peu (moins d'aides, plus d'autonomie) ; s'il est raté, C baisse.
  5. MÉMOIRE DES TERMES (BKT simplifié, Corbett & Anderson 1994) : P(connu) par
     terme. Une définition acceptée fait monter P(connu) ; un terme connu n'est
     plus redéfini automatiquement. Le redemander fait redescendre P(connu).
  6. NIVEAU DE DÉTAIL (0 court, 1 moyen, 2 détaillé) envoyé au LLM.
  7. DÉTECTEUR personnalisé : poids du score corrigés par régression logistique
     en ligne (aide acceptée/demandée = vraie difficulté, refusée = fausse alerte).
  8. PROFIL OUVERT (Bull & Kay) : le lecteur voit tout cela et peut le corriger.
  9. PRÉFÉRENCES DÉCLARÉES (accueil facultatif) : elles servent de POINT DE DÉPART
     (pseudo-observations dans les lois Beta, fréquence, longueur). Le comportement
     réel s'y ajoute et finit par l'emporter. On garde les deux pour comparer
     « déclaré » et « observé ».
"""
import json
import math
import random
from pathlib import Path

KINDS = ["definition", "reformulation", "explication", "exemple", "resume", "mots_cles"]
KIND_LABELS = {
    "definition": "Définition", "reformulation": "Reformulation",
    "explication": "Explication", "exemple": "Exemple",
    "resume": "Résumé", "mots_cles": "Mots-clés",
}
LEVELS = ["debutant", "intermediaire", "avance"]

COST_RANGE = (0.15, 0.60)
COOLDOWN_RANGE = (15.0, 120.0)
LEARNING_RATE = 0.05     # assez lent : un refus isolé ne doit pas "éteindre" le détecteur
BKT_PRIOR, BKT_LEARN, BKT_FORGET, KNOWN = 0.1, 0.75, 0.3, 0.7


def default_profile(user: str) -> dict:
    return {
        "user": user,
        "level": "intermediaire",
        "help_prefs": {k: {"a": 1.0, "b": 1.0} for k in KINDS},
        "disabled": [],            # types d'aide désactivés par le lecteur (profil ouvert)
        "detail": 1,
        "interrupt_cost": 0.35,    # C : avec B = 0.5 au départ, il faut P(diff) ≥ 0.70
        "cooldown_s": 40.0,
        "detector": {"bias": -3.0, "w_time": 1.5, "w_reg": 0.9, "w_long": 0.6},
        "terms": {},               # terme -> P(connu)
        "recent": [],              # 1 = aide acceptée, 0 = refusée/ignorée (10 dernières)
        "quiz_history": [],
        "declared": None,          # préférences déclarées à l'accueil (ou None)
        "behavior": {k: {"acc": 0, "rej": 0, "req": 0} for k in KINDS},   # comportement observé
        "sessions": 0,
        "counts": {"offers": 0, "accepted": 0, "rejected": 0, "ignored": 0, "manual": 0,
                   "resolved": 0, "unresolved": 0},
    }


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


class Profile:
    def __init__(self, user: str, folder: Path):
        self.path = folder / f"{user}.json"
        folder.mkdir(parents=True, exist_ok=True)
        self.data = default_profile(user)
        if self.path.exists():
            old = json.loads(self.path.read_text(encoding="utf-8"))
            # migration des anciens profils (seuil -> coût d'interruption)
            if "interrupt_cost" not in old and "threshold" in old:
                old["interrupt_cost"] = _clip(old["threshold"] * 0.5, *COST_RANGE)
            old.pop("threshold", None)
            for k, v in default_profile(user)["counts"].items():
                old.setdefault("counts", {}).setdefault(k, v)
            old.setdefault("behavior", default_profile(user)["behavior"])
            self.data.update(old)

    def save(self):
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ----- utilisé par la boucle courte -----
    @property
    def cost(self) -> float: return self.data["interrupt_cost"]
    @property
    def cooldown_s(self) -> float: return self.data["cooldown_s"]
    @property
    def detector(self) -> dict: return self.data["detector"]
    @property
    def detail(self) -> int: return self.data["detail"]
    @property
    def level(self) -> str: return self.data.get("level", "intermediaire")

    @property
    def threshold(self) -> float:
        """Seuil de difficulté équivalent pour le type d'aide moyen (affichage)."""
        return self.cost / 0.5

    def benefit(self, kind: str) -> float:
        p = self.data["help_prefs"][kind]
        return p["a"] / (p["a"] + p["b"])

    def enabled(self, candidates: list[str]) -> list[str]:
        return [k for k in candidates if k not in self.data["disabled"]]

    def choose_kind(self, candidates: list[str]) -> str | None:
        prefs = self.data["help_prefs"]
        cands = self.enabled(candidates)
        if not cands:
            return None
        return max(cands, key=lambda k: random.betavariate(prefs[k]["a"], prefs[k]["b"]))

    def best_kind(self, candidates: list[str]) -> str:
        cands = self.enabled(candidates) or candidates
        return max(cands, key=self.benefit)

    def knows(self, term: str) -> bool:
        return self.data["terms"].get(term.lower(), BKT_PRIOR) >= KNOWN

    # ----- mises à jour (boucle longue) -----
    def on_offer(self):
        self.data["counts"]["offers"] += 1

    def on_outcome(self, kind: str, outcome: str, features: dict | None, term: str | None = None):
        """outcome ∈ {accept, reject, ignore}"""
        pref = self.data["help_prefs"][kind]
        c = self.data["counts"]
        if outcome == "accept":
            pref["a"] += 1; c["accepted"] += 1; label, weight = 1, 1.0
        elif outcome == "reject":
            pref["b"] += 1; c["rejected"] += 1; label, weight = 0, 1.0
        else:
            pref["b"] += 0.5; c["ignored"] += 1; label, weight = 0, 0.5
        b = self.data["behavior"][kind]
        if outcome in ("accept", "reject"):
            b["acc" if outcome == "accept" else "rej"] += 1
        if outcome == "accept" and term and kind == "definition":
            self._learn_term(term)
        self._push_recent(label)
        if features:
            self._train_detector(features, label, weight)
        self._adapt_frequency()
        self.save()

    def on_resolution(self, kind: str, resolved: bool):
        """Signal de compréhension après une aide acceptée."""
        if resolved:
            self.data["help_prefs"][kind]["a"] += 0.5
            self.data["counts"]["resolved"] += 1
        else:
            self.data["help_prefs"][kind]["b"] += 0.5
            self.data["counts"]["unresolved"] += 1
        self.save()

    def on_rating(self, kind: str, useful: bool | None, length: str | None):
        if useful is True:
            self.data["help_prefs"][kind]["a"] += 0.5
        elif useful is False:
            self.data["help_prefs"][kind]["b"] += 1
        if length == "plus_court":
            self.data["detail"] = max(0, self.data["detail"] - 1)
        elif length == "plus_detaille":
            self.data["detail"] = min(2, self.data["detail"] + 1)
        self.save()

    def on_manual_request(self, kind: str, features: dict | None, term: str | None = None):
        """Le lecteur a demandé une aide lui-même : le système a raté une difficulté."""
        self.data["counts"]["manual"] += 1
        self.data["help_prefs"][kind]["a"] += 0.5
        self.data["behavior"][kind]["req"] += 1
        if term:
            t = term.lower()
            if t in self.data["terms"]:          # il redemande un terme "connu" : pas acquis
                self.data["terms"][t] *= BKT_FORGET
            self._learn_term(term)
        if features:
            self._train_detector(features, 1, 1.0)
        self.data["interrupt_cost"] = _clip(self.cost - 0.015, *COST_RANGE)
        self.save()

    def on_quiz(self, score: float):
        """Retrait progressif : réussite -> un peu moins d'aides ; échec -> un peu plus."""
        self.data["quiz_history"] = (self.data["quiz_history"] + [round(score, 2)])[-10:]
        if score >= 0.75:
            self.data["interrupt_cost"] = _clip(self.cost + 0.02, *COST_RANGE)
        elif score < 0.5:
            self.data["interrupt_cost"] = _clip(self.cost - 0.03, *COST_RANGE)
        self.save()

    def on_question(self):
        """Question posée à l'assistant : signal de difficulté (comme une demande)."""
        self.data["counts"]["questions"] = self.data["counts"].get("questions", 0) + 1
        self.save()

    def apply_declared(self, prefs: dict):
        """Accueil facultatif : préférences déclarées -> point de départ du profil.
        prefs = {kinds: [...aimés], avoid: [...évités], frequency: rare|normal|souvent,
                 detail: 0-2, level: ..., ab: [type préféré dans chaque paire]}"""
        liked = [k for k in prefs.get("kinds", []) if k in KINDS]
        avoid = [k for k in prefs.get("avoid", []) if k in KINDS]
        ab = [k for k in prefs.get("ab", []) if k in KINDS]
        for k in KINDS:                            # on repart d'un a priori neutre
            self.data["help_prefs"][k] = {"a": 1.0, "b": 1.0}
        for k in liked:
            self.data["help_prefs"][k]["a"] += 3   # = 3 acceptations "fictives"
        for k in avoid:
            self.data["help_prefs"][k]["b"] += 3
        for k in ab:                               # choix entre deux versions : plus fiable
            self.data["help_prefs"][k]["a"] += 2
        freq = prefs.get("frequency")
        if freq in ("rare", "normal", "souvent"):
            self.data["interrupt_cost"] = {"rare": 0.48, "normal": 0.35, "souvent": 0.24}[freq]
            self.data["cooldown_s"] = {"rare": 60.0, "normal": 40.0, "souvent": 25.0}[freq]
        if prefs.get("detail") in (0, 1, 2):
            self.data["detail"] = prefs["detail"]
        if prefs.get("level") in LEVELS:
            self.data["level"] = prefs["level"]
        self.data["declared"] = {"kinds": liked, "avoid": avoid, "ab": ab, "frequency": freq,
                                 "detail": prefs.get("detail")}
        self.save()

    def observed_prefs(self) -> dict:
        """Préférences RÉVÉLÉES par le comportement seul (sans a priori)."""
        out = {}
        for k, b in self.data["behavior"].items():
            n = b["acc"] + b["rej"] + b["req"]
            out[k] = {"n": n, "rate": round((b["acc"] + b["req"]) / n, 2) if n else None}
        return out

    def on_session_end(self):
        self.data["sessions"] += 1
        self.save()

    def edit(self, changes: dict):
        """Corrections faites par le lecteur dans le panneau « Mon profil »."""
        if "frequency" in changes:   # 0 = très peu d'aides, 1 = beaucoup
            f = _clip(float(changes["frequency"]), 0, 1)
            lo, hi = COST_RANGE
            self.data["interrupt_cost"] = round(hi - f * (hi - lo), 4)
        if changes.get("detail") in (0, 1, 2):
            self.data["detail"] = changes["detail"]
        if changes.get("level") in LEVELS:
            self.data["level"] = changes["level"]
        if "disabled" in changes:
            self.data["disabled"] = [k for k in changes["disabled"] if k in KINDS]
        if changes.get("forget_term"):
            self.data["terms"].pop(changes["forget_term"].lower(), None)
        if changes.get("reset"):
            keep = {"user": self.data["user"], "level": self.data["level"],
                    "request_model": self.data.get("request_model")}
            self.data = {**default_profile(self.data["user"]), **keep}
        self.save()

    def summary(self) -> dict:
        d = self.data
        lo, hi = COST_RANGE
        return {
            "level": self.level, "detail": d["detail"],
            "frequency": round((hi - self.cost) / (hi - lo), 2),
            "interrupt_cost": round(self.cost, 3), "threshold": round(self.threshold, 2),
            "cooldown_s": round(d["cooldown_s"], 1),
            "prefs": {k: round(self.benefit(k), 2) for k in KINDS},
            "disabled": d["disabled"],
            "known_terms": sorted(t for t, p in d["terms"].items() if p >= KNOWN),
            "detector": {k: round(v, 2) for k, v in d["detector"].items()},
            "counts": d["counts"], "sessions": d["sessions"], "quiz_history": d["quiz_history"],
            "declared": d.get("declared"), "observed": self.observed_prefs(),
        }

    # ----- interne -----
    def _learn_term(self, term: str):
        t = term.lower()
        p = self.data["terms"].get(t, BKT_PRIOR)
        self.data["terms"][t] = round(p + (1 - p) * BKT_LEARN, 3)

    def _push_recent(self, label: int):
        self.data["recent"] = (self.data["recent"] + [label])[-10:]

    def _adapt_frequency(self):
        recent = self.data["recent"]
        if len(recent) < 4:
            return
        rate = sum(recent[-8:]) / len(recent[-8:])
        clo, chi = COOLDOWN_RANGE
        if rate < 0.3:      # le lecteur refuse souvent -> interrompre coûte plus
            self.data["interrupt_cost"] = _clip(self.cost + 0.03, *COST_RANGE)
            self.data["cooldown_s"] = min(chi, self.data["cooldown_s"] * 1.25)
        elif rate > 0.7:    # le lecteur accepte souvent -> un peu plus d'aides
            self.data["interrupt_cost"] = _clip(self.cost - 0.02, *COST_RANGE)
            self.data["cooldown_s"] = max(clo, self.data["cooldown_s"] * 0.85)

    def _train_detector(self, f: dict, label: int, weight: float):
        d = self.data["detector"]
        logit = d["bias"] + d["w_time"] * f["f_time"] + d["w_reg"] * f["f_reg"] + d["w_long"] * f["f_long"]
        err = label - 1 / (1 + math.exp(-logit))
        step = LEARNING_RATE * weight * err
        d["bias"] += step
        d["w_time"] += step * f["f_time"]
        d["w_reg"] += step * f["f_reg"]
        d["w_long"] += step * f["f_long"]
