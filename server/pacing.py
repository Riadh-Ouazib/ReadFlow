"""RYTHME DE LA SÉANCE : passage survolé, repère de reprise, pause choisie.

Trois petites adaptations qui ne portent pas sur la compréhension d'une phrase, mais sur la façon dont la
séance avance. Le système décrit des FAITS (« diapo lue vite », « regard absent ») et ne dit jamais que
le lecteur n'est pas attentif : il n'en sait rien, et ce n'est pas à lui d'en juger.

  passage survolé   une diapo (ou un paragraphe) riche en termes inconnus est quittée après très peu de
                    regards -> « Lue vite. À revoir ? ». Boucle longue : le signal vaut B = a/(a+b) ; il est
                    montré si degré de survol × B ≥ SKIM_COST. B monte quand le lecteur dit oui ou rate la
                    question à la séance suivante, et baisse quand il refuse ou répond juste (il savait).
  repère de reprise le regard revient après une longue absence -> le dernier mot lu est montré quelques
                    secondes. Boucle longue : si le lecteur repart de là, le délai d'absence diminue ; sinon
                    il augmente.
  pause choisie     le lecteur fixe lui-même un rythme (aucun par défaut) ; la pause est proposée au
                    changement de diapo ou de paragraphe. Boucle longue : s'il la repousse deux fois, un
                    rythme plus long est proposé.

UNE INTERRUPTION À LA FOIS, dans cet ordre : aide demandée, aide proposée, passage survolé, pause. Une
question en attente (`prompt`) s'efface devant une aide. Le repère n'interrompt pas : il ne demande rien.
"""
from .text_analysis import hard_terms

# Passage survolé
MIN_WORDS = 25            # en dessous, il n'y a presque rien à lire
MIN_SHOWN_S = 3.0         # diapo seulement traversée : ce n'est pas une lecture
MAX_SEEN, MAX_TIME = 0.4, 0.5     # part des mots regardés, et du temps attendu, sous lesquelles c'est un survol
MIN_TRACKED = 0.5         # part du temps où le regard a été suivi : sinon on ne sait pas
SKIM_COST = 0.25          # degré de survol demandé : 0,50 au départ, 0,63 après un refus, 0,75 après deux
MAX_LISTED = 3            # dans la liste de fin de séance
AWAY_FIXATIONS = 5        # texte suivi : fixations plus loin avant de dire que le paragraphe est quitté
# Repère de reprise
MARKER_FIXATIONS = 3      # premières fixations après le repère : le lecteur est-il reparti de là ?
# Pause
POSTPONE_S, LONGER_MIN = 300.0, 10


def skim_degree(state, sids: list[str], shown_s: float, tracked_s: float) -> dict | None:
    """Mesures du survol d'un bloc, ou None s'il est trop court, trop vite passé ou mal suivi."""
    words = sum(len(state.doc["sentences"][s]["words"]) for s in sids)
    if words < MIN_WORDS or shown_s < MIN_SHOWN_S or tracked_s < MIN_TRACKED * shown_s:
        return None
    read = [state.stats[s] for s in sids if s in state.stats]
    seen = sum(len(st.words_fixed) for st in read) / words
    time = sum(st.dwell_ms for st in read) / (state.baseline_ms_per_unit * sum(state.sent_cost[s] for s in sids))
    unknown = sum(len(hard_terms(state.doc, s, state.level, state.knows)) for s in sids)
    skimmed = seen < MAX_SEEN and time < MAX_TIME and unknown > 0
    return {"seen": round(seen, 3), "time": round(time, 3), "unknown": unknown,
            "degree": round(1 - (seen + time) / 2, 3) if skimmed else 0.0}


class Pacing:
    def __init__(self, session):
        self.s = session
        self.prompt: dict | None = None          # question affichée, en attente de réponse
        self.block: dict | None = None           # diapo ou paragraphe en cours : {pid, t0, tracked, away}
        self.judged: set[str] = set()            # blocs déjà jugés (seule la première vraie visite compte)
        self.skimmed: dict[str, dict] = {}       # bloc -> {degree, answer}
        self.last: tuple[str, str] | None = None     # (phrase, mot) de la dernière fixation
        self.marker: dict | None = None          # repère affiché, dont on suit l'effet
        self.paused = False
        self.reading_since = session.clock()     # début de la période de lecture en cours
        self.pause_not_before = 0.0
        self.postponed = 0

    @property
    def adaptive(self) -> bool:
        return self.s.mode == "adaptatif"

    # ---------------- ce que la séance signale ----------------
    async def on_gaze(self, sid: str | None, wid: str | None, dur_ms: float):
        """Chaque fixation, même hors du texte (elle prouve que le regard est suivi)."""
        if self.block:
            self.block["tracked"] += dur_ms / 1000
        if not sid:
            return
        self.last = (sid, wid)
        self._check_marker(sid)
        if self.s.display != "diapos":
            await self._follow_paragraph(self.s.doc["sentences"][sid]["para"])

    async def _follow_paragraph(self, pid: str):
        if self.block is None:
            return self._enter(pid)
        if pid == self.block["pid"]:
            self.block["away"] = 0
            return
        self.block["away"] += 1
        if self.block["away"] >= AWAY_FIXATIONS:
            await self.on_block_change(pid)

    def _enter(self, pid: str | None):
        self.block = {"pid": pid, "t0": self.s.clock(), "tracked": 0.0, "away": 0} if pid else None

    async def on_block_change(self, pid: str):
        """Une diapo ou un paragraphe est quitté : le seul moment où une question peut être posée."""
        first, skim = self.block is None, self._judge()
        self._enter(pid)
        if self.s.display == "diapos":
            self.last = self.marker = None
        if skim:
            para = self.s.doc["paragraphs"][skim]
            await self._ask({"kind": "survol", "para_id": skim, "page": para.get("page"), "title": para.get("title")})
        if not first and self._pause_due():
            await self._ask({"kind": "pause", "minutes": self._minutes(),
                             "suggest": self._minutes() + LONGER_MIN if self.postponed >= 2 else None})

    # ---------------- une question à la fois ----------------
    async def _ask(self, prompt: dict):
        s = self.s
        if self.prompt or s.open_offer or s.pending:
            return
        self.prompt = prompt
        s.log("prompt", **prompt)
        await s.send({"type": "prompt", **prompt})

    async def yield_to_help(self):
        """Une aide va s'afficher : la question en attente s'efface, sans compter comme un refus."""
        if self.prompt:
            s, kind = self.s, self.prompt["kind"]
            if kind == "survol":
                self.skimmed[self.prompt["para_id"]]["answer"] = "ignore"
            self.prompt = None
            s.log("prompt_close", kind=kind)
            await s.send({"type": "prompt_close"})

    async def on_response(self, msg: dict):
        prompt, action = self.prompt, msg.get("action")
        if not prompt or prompt["kind"] != msg.get("kind") or action not in ("accept", "reject", "ignore", "longer"):
            return
        self.prompt = None
        self.s.log("prompt_response", kind=prompt["kind"], action=action)
        if prompt["kind"] == "survol":
            self.skimmed[prompt["para_id"]]["answer"] = action
            if action == "accept":
                await self.s.mark(None, prompt["para_id"], "survol")
            if action in ("accept", "reject"):
                self.s.profile.on_skim(action == "accept")
        elif action == "accept":
            self.paused = True
        else:
            self._postpone(prompt, longer=action == "longer")

    # ---------------- passage survolé ----------------
    def _judge(self) -> str | None:
        """Le bloc qu'on quitte a-t-il été survolé, et faut-il le dire ? (renvoie le bloc)"""
        s, b = self.s, self.block
        if not b or not self.adaptive or not s.points or b["pid"] in self.judged:
            return None
        pid, sids = b["pid"], s.doc["paragraphs"][b["pid"]]["sentences"]
        shown = s.clock() - b["t0"]
        if shown >= MIN_SHOWN_S:
            self.judged.add(pid)
        handled = pid in s.marked or any(x in s.marked for x in sids) \
            or any(o["target"]["para_id"] == pid for o in s.offers.values())
        m = None if handled else skim_degree(s.state, sids, shown, b["tracked"])
        if not m or not m["degree"]:
            return None
        benefit = s.profile.skim_benefit
        said = m["degree"] * benefit >= SKIM_COST
        s.log("skim", para_id=pid, **m, benefit=round(benefit, 3), cost=SKIM_COST, said=said)
        if not said:
            return None
        self.skimmed[pid] = {"degree": m["degree"], "answer": None}
        return pid

    def candidates(self) -> list[tuple[str, dict]]:
        """Blocs survolés restés sans réponse, pour la liste de fin (décochés) : (bloc, point)."""
        left = [(pid, k["degree"]) for pid, k in self.skimmed.items() if k["answer"] in (None, "ignore")]
        left.sort(key=lambda x: -x[1])
        return [(pid, self.s.point_data("survol", None, pid)) for pid, _ in left[:MAX_LISTED]]

    def finish(self):
        self._judge()
        self.block = self.prompt = None

    # ---------------- repère de reprise ----------------
    async def on_gap(self, dur_ms: float):
        if self.adaptive and not self.paused and dur_ms >= 1000 * self.s.profile.data["marker_after_s"]:
            await self._show_marker(learn=True)

    async def _show_marker(self, learn: bool):
        if not self.last:
            return
        sid, wid = self.last
        self.marker = {"sid": sid, "left": MARKER_FIXATIONS} if learn else None
        self.s.log("resume_marker", sent_id=sid, word_id=wid, after_pause=not learn)
        await self.s.send({"type": "resume_marker", "sent_id": sid, "word_id": wid})

    def _check_marker(self, sid: str):
        if not self.marker:
            return
        sents = self.s.doc["sentences"]
        used = abs(sents[sid]["idx"] - sents[self.marker["sid"]]["idx"]) <= 1
        self.marker["left"] -= 1
        if used or self.marker["left"] == 0:
            self.marker = None
            self.s.profile.on_marker(used)
            self.s.log("marker_used", used=used, marker_after_s=self.s.profile.data["marker_after_s"])

    # ---------------- pause choisie ----------------
    def _minutes(self) -> float:
        return self.s.cfg("pause")

    def _pause_due(self) -> bool:
        now, minutes = self.s.clock(), self._minutes()
        return minutes > 0 and now - self.reading_since >= 60 * minutes and now >= self.pause_not_before

    def _postpone(self, prompt: dict, longer: bool):
        self.postponed += 1
        self.pause_not_before = self.s.clock() + POSTPONE_S
        if longer and prompt["suggest"]:
            self.postponed = 0
            self.pause_not_before = self.s.clock() + 60 * LONGER_MIN
            self.s.settings.pop("pause", None)
            self.s.profile.set_pause(prompt["suggest"])

    async def on_resume(self):
        """Fin de la pause : le compteur repart, et on montre où le lecteur en était."""
        if not self.paused:
            return
        self.paused, self.postponed = False, 0
        self.reading_since = self.s.clock()
        if self.block:
            self.block["t0"] = self.reading_since
            self.block["tracked"] = 0.0
        self.s.log("resume")
        if self.adaptive:
            await self._show_marker(learn=False)
