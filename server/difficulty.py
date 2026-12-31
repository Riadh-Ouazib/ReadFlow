"""BOUCLE COURTE : estimer la difficulté locale à partir des fixations.

Indices calculés par phrase (voir l'état de l'art, section « implémentation ») :
  - f_time : écart au TEMPS ATTENDU (log2). Le temps attendu d'une phrase est
             v_u × Σ coût(mot), où coût(mot) dépend de sa longueur et de sa fréquence
             (document.word_cost) et v_u est la vitesse propre du lecteur (ms par
             unité de coût), mesurée sur ses phrases lues d'une traite.
             Un mot long et rare n'est donc plus pris pour une difficulté.
  - f_reg  : régressions vers la phrase. Les retours à la ligne ("sweep") et le
             petit recul correctif qui les suit ("corrective") ne comptent PAS, ni les
             sauts d'un bloc à l'autre d'une diapo ("jump").
  - f_long : fixations longues (> 2 × la durée médiane du lecteur).
  - f_skip : part des mots de la phrase jamais fixés (indice de survol).

Score : p = sigmoid(biais + w_time·f_time + w_reg·f_reg + w_long·f_long),
ramené vers un a priori faible tant qu'il y a peu de fixations.

Filtre d'état (état de l'art, axe 1) : le survol et le regard figé donnent PEU de
régressions, le contraire d'une difficulté de compréhension. Dans ces cas, on ne propose
pas d'aide. On décrit ce qui est OBSERVÉ (« regard figé ») : on ne sait pas si le lecteur
décroche vraiment (mind wandering).
"""
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

PRIOR = 0.05            # probabilité de difficulté a priori
MIN_EVIDENCE = 8        # nb de fixations pour faire pleinement confiance au score
MIN_EVIDENCE_SLIDES = 5 # blocs de diapo plus courts qu'une phrase (à régler sur de vraies séances)
DEFAULT_MS_PER_UNIT = 230
DEFAULT_FIX_MS = 230
REGRESSION_JUMP = 3     # recul d'au moins 3 mots = régression
MAX_FIX_COUNTED_MS = 2500   # au-delà, une fixation n'ajoute plus de temps (regard « dans le vide »)


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


@dataclass
class SentenceStats:
    dwell_ms: float = 0
    n_fix: int = 0
    n_long: int = 0
    regressions: int = 0
    first_pass_done: bool = False
    words_fixed: set = field(default_factory=set)
    word_dwell: Counter = field(default_factory=Counter)


class ReaderState:
    def __init__(self, doc: dict, reading: dict | None = None):
        """reading : vitesse mesurée aux séances précédentes ({ms_per_unit, fix_ms, n}), utilisée
        tant que la séance en cours n'a pas assez de phrases de référence."""
        self.doc = doc
        self.reading = reading or {}
        self.min_evidence = MIN_EVIDENCE_SLIDES if doc.get("display") == "diapos" else MIN_EVIDENCE
        self.stats: dict[str, SentenceStats] = defaultdict(SentenceStats)
        self.fix_durations: list[float] = []
        self.ms_per_unit_samples: list[float] = []
        self.max_word_idx = -1
        self.last_word_idx = -1
        self.current_sent: str | None = None
        self.offered: set[str] = set()                 # phrases déjà aidées
        self.difficult_by_para: Counter = Counter()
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
        return {
            "f_time": min(3.0, max(0.0, math.log2(ratio))) if ratio > 0 else 0.0,
            "f_reg": float(min(st.regressions, 4)),
            "f_long": float(min(st.n_long, 4)),
            "f_skip": round(1 - len(st.words_fixed) / n_words, 3),
        }

    def score(self, sid: str, detector: dict) -> tuple[float, dict]:
        f = self.features(sid)
        logit = (detector["bias"] + detector["w_time"] * f["f_time"]
                 + detector["w_reg"] * f["f_reg"] + detector["w_long"] * f["f_long"])
        p = sigmoid(logit)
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
    def hardest_word(self, sid: str) -> tuple[str | None, float]:
        """Mot dont le temps dépasse le plus son temps attendu."""
        st = self.stats[sid]
        best, excess = None, 0.0
        unit = self.baseline_ms_per_unit
        for wid, d in st.word_dwell.items():
            e = d - unit * self.doc["words"][wid].get("cost", 1.0)
            if e > excess:
                best, excess = wid, e
        return best, excess

    def choose_target(self, sid: str) -> dict:
        st = self.stats[sid]
        pid = self.doc["sentences"][sid]["para"]
        # Plusieurs phrases difficiles dans le même paragraphe -> aide au niveau paragraphe
        if self.difficult_by_para[pid] >= 1:
            return {"level": "paragraph", "sent_id": sid, "para_id": pid, "word_id": None}
        # Un mot concentre le temps EN EXCÈS -> aide centrée sur ce mot
        wid, excess = self.hardest_word(sid)
        if wid and st.word_dwell[wid] >= 0.35 * st.dwell_ms and excess >= 1.5 * self.median_fix:
            return {"level": "word", "sent_id": sid, "para_id": pid, "word_id": wid}
        return {"level": "sentence", "sent_id": sid, "para_id": pid, "word_id": None}

    def mark_offered(self, sid: str):
        self.offered.add(sid)
        self.difficult_by_para[self.doc["sentences"][sid]["para"]] += 1

    def progress(self) -> float:
        return (self.max_word_idx + 1) / max(1, len(self.doc["words"]))


# Types d'aide pertinents selon la cible ; le profil choisit parmi eux.
CANDIDATES = {
    "word": ["definition", "exemple"],
    "sentence": ["reformulation", "explication", "exemple", "mots_cles"],
    "paragraph": ["resume", "mots_cles", "explication"],
}
