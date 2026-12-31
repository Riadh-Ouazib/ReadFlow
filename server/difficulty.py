"""BOUCLE COURTE : estimer la difficulté locale à partir des fixations.

Indices calculés par phrase (voir l'état de l'art, section « implémentation ») :
  - f_time : écart au TEMPS ATTENDU (log2). Le temps attendu d'une phrase est
             v_u × Σ coût(mot), où coût(mot) dépend de sa longueur et de sa fréquence
             (document.word_cost) et v_u est la vitesse propre du lecteur (ms par
             unité de coût), mesurée sur ses phrases lues d'une traite.
             Un mot long et rare n'est donc plus pris pour une difficulté.
  - f_reg  : régressions dans la phrase, ou depuis cette phrase vers celle d'avant. Les retours
             à la ligne ("sweep") et le petit recul correctif qui les suit ("corrective") ne
             comptent PAS, ni les sauts d'un bloc à l'autre d'une diapo ("jump").
  - f_long : fixations longues (> 2 × la durée médiane du lecteur).
  - f_skip : part des mots de la phrase jamais fixés (indice de survol).
Indices du TEXTE, connus avant la lecture (text_analysis.py) :
  - f_term    : rareté (0 à 1) du terme le plus rare que CE lecteur ne connaît pas encore.
  - f_complex : 1 si la construction de la phrase est difficile.

Score : p = sigmoid(biais + w_time·f_time + w_reg·f_reg + w_long·f_long + w_term·f_term
                    + w_complex·f_complex),
ramené vers un a priori faible tant qu'il y a peu de fixations. Le texte déplace le point de départ :
il ne suffit jamais à lui seul (avec les poids de départ : 0,05 sans rien, 0,13 au maximum).

Filtre d'état (état de l'art, axe 1) : le survol et le regard figé donnent PEU de
régressions, le contraire d'une difficulté de compréhension. Dans ces cas, on ne propose
pas d'aide. On décrit ce qui est OBSERVÉ (« regard figé ») : on ne sait pas si le lecteur
décroche vraiment (mind wandering).
"""
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable

from .text_analysis import hard_terms

PRIOR = 0.05            # probabilité de difficulté a priori
MIN_EVIDENCE = 8        # nb de fixations pour faire pleinement confiance au score
MIN_EVIDENCE_SLIDES = 5 # blocs de diapo plus courts qu'une phrase (à régler sur de vraies séances)
DEFAULT_MS_PER_UNIT = 230
DEFAULT_FIX_MS = 230
REGRESSION_JUMP = 3     # recul d'au moins 3 mots = régression
ONE_WORD, FEW_WORDS = 0.4, 0.5      # part du temps en trop : sur un seul mot, sur quelques mots
MAX_FIX_COUNTED_MS = 2500   # au-delà, une fixation n'ajoute plus de temps (regard « dans le vide »)


WEIGHTS = ("time", "reg", "long", "term", "complex")      # indices du score : f_<nom>, poids w_<nom>


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def logit(detector: dict, f: dict) -> float:
    return detector["bias"] + sum(detector[f"w_{k}"] * f.get(f"f_{k}", 0.0) for k in WEIGHTS)


@dataclass
class SentenceStats:
    dwell_ms: float = 0
    n_fix: int = 0
    n_long: int = 0
    regressions: int = 0         # retours en arrière qui arrivent dans la phrase
    back_out: int = 0            # retours de cette phrase vers celle d'avant
    first_pass_done: bool = False
    words_fixed: set = field(default_factory=set)
    word_dwell: Counter = field(default_factory=Counter)


class ReaderState:
    def __init__(self, doc: dict, reading: dict | None = None,
                 knows: Callable[[str], bool] = lambda term: False, level: str = "intermediaire"):
        """reading : vitesse mesurée aux séances précédentes ({ms_per_unit, fix_ms, n}), utilisée
        tant que la séance en cours n'a pas assez de phrases de référence.
        knows, level : ce que le profil sait du lecteur (termes connus, niveau)."""
        self.doc = doc
        self.knows, self.level = knows, level
        self.reading = reading or {}
        self.min_evidence = MIN_EVIDENCE_SLIDES if doc.get("display") == "diapos" else MIN_EVIDENCE
        self.stats: dict[str, SentenceStats] = defaultdict(SentenceStats)
        self.fix_durations: list[float] = []
        self.ms_per_unit_samples: list[float] = []
        self.max_word_idx = -1
        self.last_word_idx = -1
        self.current_sent: str | None = None
        self.offered: set[str] = set()                 # phrases déjà aidées
        self.difficult: set[str] = set()               # phrases où le lecteur a bloqué
        self._fix_run = 0.0                            # durée cumulée de la fixation en cours
        self.sent_cost = {sid: sum(doc["words"][w].get("cost", 1.0) for w in s["words"])
                          for sid, s in doc["sentences"].items()}

    # ---------- références personnelles du lecteur ----------
    @property
    def median_fix(self) -> float:
        return statistics.median(self.fix_durations[-200:]) if len(self.fix_durations) >= 10 \
            else self.reading.get("fix_ms", DEFAULT_FIX_MS)

    @property
    def baseline_ms_per_unit(self) -> float:
        s = self.ms_per_unit_samples
        return statistics.median(s[-30:]) if len(s) >= 3 \
            else self.reading.get("ms_per_unit", DEFAULT_MS_PER_UNIT)

    def measured_speed(self) -> dict | None:
        """Vitesse mesurée pendant CETTE séance (None s'il n'y a pas assez de phrases)."""
        n = len(self.ms_per_unit_samples)
        if n < 3:
            return None
        return {"ms_per_unit": round(statistics.median(self.ms_per_unit_samples), 2),
                "fix_ms": round(self.median_fix, 1), "n": n}

    # compatibilité (ancien nom)
    @property
    def ms_per_word_samples(self) -> list[float]:
        return self.ms_per_unit_samples

    # ---------- mise à jour à chaque fixation ----------
    def on_fixation(self, word_id: str, dur: float, move: str | None = None,
                    cont: bool = False) -> str | None:
        """cont=True : suite d'une fixation déjà commencée (envoyée par morceaux).
        Elle ajoute du temps, mais ne compte pas comme une nouvelle fixation."""
        w = self.doc["words"].get(word_id)
        if w is None:
            return None
        sid, idx = w["sent"], w["idx"]
        st = self.stats[sid]
        long_thr = max(400, 2 * self.median_fix)

        # durée prise en compte plafonnée (regard posé sans lire)
        self._fix_run = self._fix_run + dur if cont else dur
        counted = max(0.0, min(dur, MAX_FIX_COUNTED_MS - (self._fix_run - dur)))

        if (not cont and move not in ("sweep", "corrective", "jump") and self.last_word_idx >= 0
                and idx <= self.last_word_idx - REGRESSION_JUMP):
            st.regressions += 1
            s = self.doc["sentences"]
            if self.current_sent and s[self.current_sent]["idx"] == s[sid]["idx"] + 1:
                self.stats[self.current_sent].back_out += 1

        # Quand on quitte une phrase vers l'avant pour la 1re fois, on en tire
        # la vitesse "normale" du lecteur (ms par unité de coût, premier passage).
        if self.current_sent and self.current_sent != sid:
            prev = self.stats[self.current_sent]
            prev_idx = self.doc["sentences"][self.current_sent]["idx"]
            if not prev.first_pass_done and self.doc["sentences"][sid]["idx"] > prev_idx:
                prev.first_pass_done = True
                n = len(self.doc["sentences"][self.current_sent]["words"])
                covered = len(prev.words_fixed) / n
                if prev.regressions == 0 and n >= 4 and covered >= 0.4 and prev.n_long <= 1:
                    self.ms_per_unit_samples.append(prev.dwell_ms / self.sent_cost[self.current_sent])

        st.dwell_ms += counted
        st.word_dwell[word_id] += counted
        st.words_fixed.add(word_id)
        if not cont:
            st.n_fix += 1
            st.n_long += dur > long_thr
            self.fix_durations.append(dur)
        self.last_word_idx = idx
        self.max_word_idx = max(self.max_word_idx, idx)
        self.current_sent = sid
        return sid

    # ---------- score de difficulté ----------
    def features(self, sid: str) -> dict:
        st = self.stats[sid]
        n_words = max(1, len(self.doc["sentences"][sid]["words"]))
        expected = self.baseline_ms_per_unit * self.sent_cost[sid]
        ratio = st.dwell_ms / expected if expected else 0
        hard = hard_terms(self.doc, sid, self.level, self.knows)
        return {
            "f_time": min(3.0, max(0.0, math.log2(ratio))) if ratio > 0 else 0.0,
            "f_reg": float(min(st.regressions + st.back_out, 4)),
            "f_long": float(min(st.n_long, 4)),
            "f_skip": round(1 - len(st.words_fixed) / n_words, 3),
            "f_term": hard[0][2] if hard else 0.0,
            "f_complex": float(self.doc["sentences"][sid].get("info", {}).get("complex", False)),
        }

    def score(self, sid: str, detector: dict) -> tuple[float, dict]:
        f = self.features(sid)
        p = sigmoid(logit(detector, f))
        evidence = min(1.0, self.stats[sid].n_fix / self.min_evidence)
        return evidence * p + (1 - evidence) * PRIOR, f

    def reading_state(self, sid: str) -> str:
        """'lecture' | 'survol' | 'regard_fige' (filtre d'état)."""
        st = self.stats[sid]
        f = self.features(sid)
        if st.regressions == 0 and f["f_skip"] > 0.6 and f["f_time"] < 0.5:
            return "survol"
        if st.regressions == 0 and st.word_dwell and st.dwell_ms > 0:
            wid, wd = st.word_dwell.most_common(1)[0]
            # long regard figé sur un mot très fréquent (« le », « et »...) sans retour
            # en arrière : ce n'est probablement pas ce mot qui est difficile
            if wd >= 0.5 * st.dwell_ms and self.doc["words"][wid].get("zipf", 4) >= 5.5:
                return "regard_fige"
        return "lecture"

    # ---------- sur quoi porte l'aide ? ----------
    def _excess(self, sid: str) -> dict[str, float]:
        """Temps en trop par mot : ce qui dépasse le temps attendu pour ce mot et ce lecteur."""
        unit = self.baseline_ms_per_unit
        out = {wid: d - unit * self.doc["words"][wid].get("cost", 1.0) for wid, d in self.stats[sid].word_dwell.items()}
        return {wid: e for wid, e in out.items() if e > 0}

    def hardest_word(self, sid: str) -> tuple[str | None, float]:
        """Mot dont le temps dépasse le plus son temps attendu."""
        return max(self._excess(sid).items(), key=lambda x: x[1], default=(None, 0.0))

    def focus_words(self, sid: str) -> list[str]:
        """Mots qui concentrent le temps EN TROP de la phrase : un seul, ou deux à quatre s'ils font moins
        d'un tiers des mots lus. Liste vide si ce temps est réparti sur la phrase (relecture)."""
        excess = self._excess(sid)
        total = sum(excess.values())
        top = sorted((w for w, e in excess.items() if e >= 1.5 * self.median_fix), key=lambda w: -excess[w])
        if top and excess[top[0]] >= ONE_WORD * total:
            return top[:1]
        for n in range(2, min(4, len(top), len(self.stats[sid].words_fixed) // 3) + 1):
            if sum(excess[w] for w in top[:n]) >= FEW_WORDS * total:
                return top[:n]
        return []

    def mark_offered(self, sid: str):
        self.offered.add(sid)
        self.difficult.add(sid)          # retiré si le lecteur refuse l'aide (voir session.py)

    def progress(self) -> float:
        return (self.max_word_idx + 1) / max(1, len(self.doc["words"]))
