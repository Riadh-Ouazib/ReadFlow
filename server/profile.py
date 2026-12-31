"""BOUCLE LONGUE : profil du lecteur, mis à jour après chaque aide et chaque séance.

Ce qui est appris (sauvegardé dans profiles/<user>.json) :
  1. BÉNÉFICE par type d'aide B(k) : une loi Beta(a, b) par type.
     accepter -> a += 1 ; refuser -> b += 1 ; ignorer -> b += 0.5.
     Une offre jamais VUE (hors de l'écran) n'apprend rien : ce n'est pas un refus.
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
     en ligne (aide acceptée/demandée = vraie difficulté, refusée = fausse alerte ;
     passage marqué « difficile » par le lecteur = vraie difficulté, poids 0,5).
  8. PROFIL OUVERT (Bull & Kay) : le lecteur voit tout cela et peut le corriger.
  Commun à tous les cours : vitesse de lecture, tolérance aux interruptions, préférences d'aide.
  Propre à chaque cours (data["courses"][id]) : niveau, termes connus, points à revoir, position.
  9. PRÉFÉRENCES DÉCLARÉES (accueil facultatif) : elles servent de POINT DE DÉPART
     (pseudo-observations dans les lois Beta, fréquence, longueur). Le comportement
     réel s'y ajoute et finit par l'emporter. On garde les deux pour comparer
     « déclaré » et « observé ».
"""
import json
import math
import random
import time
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
LABEL_WEIGHT = 0.5       # passage marqué par le lecteur : fiable, mais moins direct qu'une demande
READING_MEMORY = 30      # poids maximum des séances passées dans la vitesse de lecture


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
                   "resolved": 0, "unresolved": 0, "unseen": 0},
        "courses": {},             # cours -> default_course()
        "reading": {},             # vitesse de lecture, par source de regard et type d'affichage
    }


def default_course() -> dict:
    return {
        "level": None,             # None : niveau général du lecteur
        "terms": {},               # terme -> P(connu)
        "points": [],              # points à revoir (voir review.py)
        "progress": {},            # document -> {group, seen, total, t}
        "last": None,              # dernier document ouvert
    }


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


# Profils déjà ouverts dans ce serveur : {fichier: (date du fichier, données)}. Une séance, la page
# du cours et la préparation des questions partagent les mêmes données au lieu de s'écraser.
_OPEN: dict[Path, tuple[int | None, dict]] = {}


class Profile:
    def __init__(self, user: str, folder: Path, course: str | None = None):
        self.path = (folder / f"{user}.json").resolve()
        self.course = course
        folder.mkdir(parents=True, exist_ok=True)
        mtime = self.path.stat().st_mtime_ns if self.path.exists() else None
        known = _OPEN.get(self.path)
        if known and known[0] == mtime:
            self.data = known[1]
        else:
            self.data = self._load(user)
            _OPEN[self.path] = (mtime, self.data)

    def _load(self, user: str) -> dict:
        data = default_profile(user)
        if self.path.exists():
            old = json.loads(self.path.read_text(encoding="utf-8"))
            # migration des anciens profils (seuil -> coût d'interruption)
            if "interrupt_cost" not in old and "threshold" in old:
                old["interrupt_cost"] = _clip(old["threshold"] * 0.5, *COST_RANGE)
            old.pop("threshold", None)
            for k, v in default_profile(user)["counts"].items():
                old.setdefault("counts", {}).setdefault(k, v)
            old.setdefault("behavior", default_profile(user)["behavior"])
            data.update(old)
        return data

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        _OPEN[self.path] = (self.path.stat().st_mtime_ns, self.data)

    # ----- propre au cours -----
    @property
    def course_data(self) -> dict:
        courses = self.data["courses"]
        if self.course not in courses:
            courses[self.course] = default_course()
            if self.course == "demo":        # anciens profils : ils ne connaissaient que ces textes
                courses[self.course]["terms"] = dict(self.data["terms"])
        return courses[self.course]

    @property
    def terms(self) -> dict:
        return self.course_data["terms"] if self.course else self.data["terms"]

    def _set_level(self, level):
        if level in LEVELS:
            (self.course_data if self.course else self.data)["level"] = level

    def on_position(self, doc_id: str, group: str, seen: int, total: int, page: int | None = None):
        """Jusqu'où le lecteur est allé dans un document (mots, ou diapos), et la diapo affichée."""
        c = self.course_data
        c["progress"][doc_id] = {"group": group, "seen": seen, "total": total, "page": page,
                                 "t": time.strftime("%Y-%m-%d %H:%M")}
        c["last"] = doc_id
        self.save()

    def drop_course(self, cid: str):
        if self.data["courses"].pop(cid, None) is not None:
            self.save()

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
    def level(self) -> str:
        own = self.course_data["level"] if self.course else None
        return own or self.data.get("level", "intermediaire")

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
        return self.terms.get(term.lower(), BKT_PRIOR) >= KNOWN

    # ----- mises à jour (boucle longue) -----
    def on_offer(self):
        self.data["counts"]["offers"] += 1

    def on_outcome(self, kind: str, outcome: str, features: dict | None, term: str | None = None,
                   seen: bool = True):
        """outcome ∈ {accept, reject, ignore}"""
        if outcome == "ignore" and not seen:
            self.data["counts"]["unseen"] += 1
            self.save()
            return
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
            if t in self.terms:          # il redemande un terme "connu" : pas acquis
                self.terms[t] *= BKT_FORGET
            self._learn_term(term)
        if features:
            self._train_detector(features, 1, 1.0)
        self.data["interrupt_cost"] = _clip(self.cost - 0.015, *COST_RANGE)
        self.save()

    def learn_labels(self, examples: list[tuple[dict, int]]):
        """Passages que le lecteur a marqués lui-même : (indices, 1 = difficile)."""
        for feats, label in examples:
            self._train_detector(feats, label, LABEL_WEIGHT)
        if examples:
            self.save()

    def on_reading_speed(self, key: str, measured: dict | None):
        """Moyenne pondérée avec les séances précédentes (key : source du regard + affichage)."""
        if not measured:
            return
        old, n = self.data["reading"].get(key), measured["n"]
        if old:
            n0 = min(old["n"], READING_MEMORY)
            measured = {k: round((old[k] * n0 + measured[k] * n) / (n0 + n), 2) for k in ("ms_per_unit", "fix_ms")}
            measured["n"] = n0 + n
        self.data["reading"][key] = measured
        self.save()

    def restore_term(self, term: str | None, before: float | None):
        """L'aide n'est jamais arrivée : le lecteur n'a pas pu apprendre ce terme."""
        if not term:
            return
        if before is None:
            self.terms.pop(term.lower(), None)
        else:
            self.terms[term.lower()] = before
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
        self._set_level(prefs.get("level"))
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
        self._set_level(changes.get("level"))
        if "disabled" in changes:
            self.data["disabled"] = [k for k in changes["disabled"] if k in KINDS]
        if changes.get("forget_term"):
            self.terms.pop(changes["forget_term"].lower(), None)
        if changes.get("reset"):
            # on oublie ce qui a été appris, mais on garde la place et les points de chaque cours
            for c in self.data["courses"].values():
                c["terms"] = {}
            keep = {"user": self.data["user"], "level": self.data["level"], "courses": self.data["courses"],
                    "request_model": self.data.get("request_model")}
            self.data.clear()                      # même objet : les autres vues ouvertes suivent
            self.data.update({**default_profile(keep["user"]), **keep})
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
            "known_terms": sorted(t for t, p in self.terms.items() if p >= KNOWN),
            "detector": {k: round(v, 2) for k, v in d["detector"].items()},
            "counts": d["counts"], "sessions": d["sessions"], "quiz_history": d["quiz_history"],
            "declared": d.get("declared"), "observed": self.observed_prefs(),
        }

    # ----- interne -----
    def _learn_term(self, term: str):
        t = term.lower()
        p = self.terms.get(t, BKT_PRIOR)
        self.terms[t] = round(p + (1 - p) * BKT_LEARN, 3)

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
