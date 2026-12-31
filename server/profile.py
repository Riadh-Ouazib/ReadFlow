"""BOUCLE LONGUE : profil du lecteur, mis à jour après chaque aide et chaque séance.

Ce qui est appris (sauvegardé dans profiles/<user>.json) :
  1. BÉNÉFICE B(s, k) de l'aide k dans la situation s (situation.py) : une loi Beta(a, b) par couple.
     Au départ, l'aide conseillée pour la situation vaut 0,60, la deuxième 0,50, les autres 0,40.
     accepter -> a += 1 ; refuser -> b += 1 ; ignorer -> b += 0.5.
     Une offre jamais VUE (hors de l'écran) n'apprend rien : ce n'est pas un refus.
     On propose l'aide qui a le meilleur B dans la situation. Après deux refus, la deuxième passe
     devant ; si elle est refusée aussi, plus aucun B n'atteint le coût et le système se tait.
  2. COÛT D'INTERRUPTION C (Horvitz 1999 ; PRISM 2026). On propose une aide si
         P(difficulté) × B(s, k) ≥ C
     Au départ C = 0,42 : il faut P ≥ 0,70 pour l'aide conseillée, 0,84 pour la deuxième.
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
  7. DÉTECTEUR personnalisé : poids du score (regard et texte) corrigés par régression logistique
     en ligne (aide acceptée/demandée = vraie difficulté, refusée = fausse alerte ;
     passage marqué « difficile » par le lecteur = vraie difficulté, poids 0,5).
  8. PROFIL OUVERT (Bull & Kay) : le lecteur voit tout cela et peut le corriger.
 10. RYTHME (pacing.py) : utilité du signal « passage survolé » (loi Beta), délai avant le repère de
     reprise, rythme de pause choisi par le lecteur.
  Commun à tous les cours : vitesse de lecture, tolérance aux interruptions, préférences d'aide.
  Propre à chaque cours (data["courses"][id]) : niveau, termes connus, points à revoir, position.
  9. PRÉFÉRENCES DÉCLARÉES (accueil facultatif) : elles servent de POINT DE DÉPART
     (pseudo-observations dans les lois Beta, fréquence, longueur). Le comportement
     réel s'y ajoute et finit par l'emporter. On garde les deux pour comparer
     « déclaré » et « observé ».
"""
import json
import threading
import time
from pathlib import Path

from .difficulty import WEIGHTS, logit, sigmoid
from .situation import HELPS, LABELS

KIND_LABELS = {
    "definition": "Définition", "reformulation": "Reformulation",
    "explication": "Explication", "exemple": "Exemple",
    "rappel": "Rappel du lien", "resume": "Résumé", "mots_cles": "Mots-clés",
}
KINDS = list(KIND_LABELS)
LEVELS = ["debutant", "intermediaire", "avance"]

COST_RANGE = (0.15, 0.60)
START_COST = {"rare": 0.50, "normal": 0.42, "souvent": 0.30}      # fréquence d'aide déclarée
OLD_COST_SCALE = 1.2     # anciens profils : le bénéfice de départ était 0,50, il est maintenant 0,60
COOLDOWN_RANGE = (15.0, 120.0)
MARKER_RANGE = (4.0, 60.0)
LEARNING_RATE = 0.05     # assez lent : un refus isolé ne doit pas "éteindre" le détecteur
BKT_PRIOR, BKT_LEARN, BKT_FORGET, KNOWN = 0.1, 0.75, 0.3, 0.7
LABEL_WEIGHT = 0.5       # passage marqué par le lecteur : fiable, mais moins direct qu'une demande
READING_MEMORY = 30      # poids maximum des séances passées dans la vitesse de lecture


def default_helps() -> dict:
    return {s: {k: {"a": a, "b": b} for k, (a, b) in helps.items()} for s, helps in HELPS.items()}


def default_profile(user: str) -> dict:
    return {
        "user": user,
        "level": "intermediaire",
        "help_by_situation": default_helps(),      # situation -> aide -> Beta(a, b)
        "disabled": [],            # types d'aide désactivés par le lecteur (profil ouvert)
        "detail": 1,
        "interrupt_cost": START_COST["normal"],
        "cooldown_s": 40.0,
        "detector": default_detector(),
        "terms": {},               # terme -> P(connu)
        "recent": [],              # 1 = aide acceptée, 0 = refusée/ignorée (10 dernières)
        "quiz_history": [],
        "declared": None,          # préférences déclarées à l'accueil (ou None)
        "behavior": {k: {"acc": 0, "rej": 0, "req": 0} for k in KINDS},   # comportement observé
        "sessions": 0,
        "counts": {"offers": 0, "accepted": 0, "rejected": 0, "ignored": 0, "manual": 0,
                   "resolved": 0, "unresolved": 0, "unseen": 0},
        "courses": {},             # cours -> default_course()
        "skim": {"a": 2.0, "b": 2.0},      # « passage survolé » : signal utile / inutile
        "marker_after_s": 8.0,     # absence du regard à partir de laquelle on montre le repère de reprise
        "pause_min": 0,            # rythme de pause choisi par le lecteur (minutes, 0 = aucune)
        "reading": {},             # vitesse de lecture, par source de regard et type d'affichage
    }


def default_detector() -> dict:
    return {"bias": -3.0, "w_time": 1.5, "w_reg": 0.9, "w_long": 0.6, "w_term": 0.7, "w_complex": 0.4}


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
_SAVING = threading.Lock()      # deux requêtes simultanées n'écrivent pas le même fichier temporaire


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
            if "help_by_situation" not in old:     # préférences par type seul : les situations manquaient
                old.pop("help_prefs", None)
                if "interrupt_cost" in old:
                    old["interrupt_cost"] = _clip(round(old["interrupt_cost"] * OLD_COST_SCALE, 4), *COST_RANGE)
            old["help_by_situation"] = {s: {**helps, **old.get("help_by_situation", {}).get(s, {})}
                                        for s, helps in default_helps().items()}
            old["detector"] = {**default_detector(), **old.get("detector", {})}
            for k, v in default_profile(user)["counts"].items():
                old.setdefault("counts", {}).setdefault(k, v)
            old["behavior"] = {**default_profile(user)["behavior"], **old.get("behavior", {})}
            data.update(old)
        return data

    def save(self):
        with _SAVING:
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
        """Seuil de difficulté équivalent pour une aide conseillée jamais essayée (affichage)."""
        return self.cost / 0.6

    def benefit(self, situation: str, kind: str) -> float:
        p = self.data["help_by_situation"][situation][kind]
        return p["a"] / (p["a"] + p["b"])

    def best_help(self, situation: str) -> str | None:
        """L'aide qui réussit le mieux à CE lecteur dans CETTE situation (None si toutes sont désactivées)."""
        kinds = [k for k in HELPS[situation] if k not in self.data["disabled"]]
        return max(kinds, key=lambda k: self.benefit(situation, k)) if kinds else None

    def knows(self, term: str) -> bool:
        return self.terms.get(term.lower(), BKT_PRIOR) >= KNOWN

    # ----- mises à jour (boucle longue) -----
    def on_offer(self):
        self.data["counts"]["offers"] += 1

    def on_outcome(self, situation: str, kind: str, outcome: str, features: dict | None,
                   term: str | None = None, seen: bool = True):
        """outcome ∈ {accept, reject, ignore}"""
        if outcome == "ignore" and not seen:
            self.data["counts"]["unseen"] += 1
            self.save()
            return
        pref = self.data["help_by_situation"][situation][kind]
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

    def on_resolution(self, situation: str, kind: str, resolved: bool):
        """Signal de compréhension après une aide acceptée."""
        pref = self.data["help_by_situation"][situation][kind]
        pref["a" if resolved else "b"] += 0.5
        self.data["counts"]["resolved" if resolved else "unresolved"] += 1
        self.save()

    def on_rating(self, situation: str, kind: str, useful: bool | None, length: str | None):
        pref = self.data["help_by_situation"][situation][kind]
        if useful is True:
            pref["a"] += 0.5
        elif useful is False:
            pref["b"] += 1
        if length == "plus_court":
            self.data["detail"] = max(0, self.data["detail"] - 1)
        elif length == "plus_detaille":
            self.data["detail"] = min(2, self.data["detail"] + 1)
        self.save()

    def on_manual_request(self, situation: str, kind: str, features: dict | None, term: str | None = None):
        """Le lecteur a demandé une aide lui-même : le système a raté une difficulté."""
        self.data["counts"]["manual"] += 1
        self.data["help_by_situation"][situation][kind]["a"] += 0.5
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

    # ----- rythme de la séance (pacing.py) -----
    @property
    def skim_benefit(self) -> float:
        k = self.data["skim"]
        return k["a"] / (k["a"] + k["b"])

    def on_skim(self, useful: bool):
        self.data["skim"]["a" if useful else "b"] += 1
        self.save()

    def on_marker(self, used: bool):
        """Le lecteur est reparti du repère : le montrer plus tôt ; sinon, plus tard."""
        self.data["marker_after_s"] = round(_clip(self.data["marker_after_s"] * (0.85 if used else 1.3), *MARKER_RANGE), 1)
        self.save()

    def set_pause(self, minutes: float):
        self.data["pause_min"] = _clip(minutes, 0, 120)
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
        # On repart de la table des situations. Un goût déclaré ne la déplace que de peu : il compte
        # comme une acceptation (ou deux refus) dans chaque situation où cette aide a un sens.
        self.data["help_by_situation"] = default_helps()
        for helps in self.data["help_by_situation"].values():
            for k, pref in helps.items():
                pref["a"] += (k in liked) + (k in ab)
                pref["b"] += 2 * (k in avoid)
        freq = prefs.get("frequency")
        if freq in START_COST:
            self.data["interrupt_cost"] = START_COST[freq]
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
                    "pause_min": self.data["pause_min"],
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
            "situations": [{"id": s, "label": LABELS[s], "best": self.best_help(s),
                            "helps": {k: round(self.benefit(s, k), 2) for k in helps}}
                           for s, helps in HELPS.items()],
            "disabled": d["disabled"],
            "known_terms": sorted(t for t, p in self.terms.items() if p >= KNOWN),
            "detector": {k: round(v, 2) for k, v in d["detector"].items()},
            "skim_benefit": round(self.skim_benefit, 2), "marker_after_s": d["marker_after_s"], "pause_min": d["pause_min"],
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
        step = LEARNING_RATE * weight * (label - sigmoid(logit(d, f)))
        d["bias"] += step
        for k in WEIGHTS:
            d[f"w_{k}"] += step * f.get(f"f_{k}", 0.0)
