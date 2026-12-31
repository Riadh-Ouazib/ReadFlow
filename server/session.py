"""Une session de lecture : relie les fixations (boucle courte), le profil
(boucle longue), le LLM, l'évaluation de fin de lecture et le journal.

Modes (pour l'évaluation) :
  - "adaptatif" : aides proposées automatiquement + aides à la demande
  - "manuel"    : aides uniquement à la demande (outil classique, condition de référence)
  - "controle"  : aucune aide

Décision, dans cet ordre (méthode _decide) :
  a. P        : probabilité que le lecteur soit bloqué sur la phrase (difficulty.py) ;
  b. pourquoi : la situation, d'après le regard, le texte et le lecteur (situation.py) ;
  c. aide     : celle qui réussit le mieux à CE lecteur dans CETTE situation, avec son bénéfice B ;
  d. règle    : on propose seulement si P × B ≥ C, avec le B de l'aide choisie.

Déroulé d'une aide proposée (escalade d'intrusivité, état de l'art priorité 3) :
  1. difficulté détectée  -> INDICE discret (léger soulignement + point dans la marge) ;
  2. fin de la phrase     -> OFFRE (type d'aide, « pourquoi cette aide ? », Voir / Non). Si deux
                             situations sont à égalité, deux boutons : le clic dit laquelle était la bonne ;
  3. le lecteur accepte   -> CONTENU (généré à ce moment-là).
Le lecteur peut cliquer sur l'indice pour obtenir l'aide tout de suite.
"""
import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from . import llm
from .difficulty import ReaderState, logit, sigmoid
from .document import clean_word
from .llm import HelpError, answer_question, generate_help
from .pacing import Pacing
from .profile import KIND_LABELS, KINDS, Profile
from .request_model import WINDOW_MS, RequestModel, window_features
from .review import Points, label
from .situation import diagnose, explain, situation_of
from .slides import CONTEXT_WORDS

Send = Callable[[dict], Awaitable[None]]

# Offre "à la frontière" : on attend que le regard quitte la phrase ; si le lecteur
# reste bloqué dessus, on propose quand même après PENDING_MAX_S secondes.
PENDING_MAX_S = 5.0
# Échauffement : pas d'aide tant qu'on ne connaît pas la vitesse normale du lecteur.
WARMUP_S = 20.0
MIN_BASELINE = 3
# Sans vitesse de référence mesurée, on accepte quand même d'aider si la phrase est
# clairement relue (le temps seul n'est alors pas fiable, les retours en arrière si).
REREAD_OVERRIDE = 2
# Signal de compréhension après une aide acceptée
RESOLVE_AHEAD = 2          # le lecteur est 2 phrases plus loin...
RESOLVE_MAX_REG = 1        # ...en étant revenu au plus 1 fois sur la phrase -> aide efficace
CENSOR_S = 15.0            # après une aide, les fenêtres ne servent pas au prédicteur de demandes

# Réglages modifiables pendant les tests (paramètres cachés de l'URL, panneau caché).
# "demo" : préréglage pour les démonstrations (aides beaucoup plus fréquentes).
DEMO = {"cooldown": 8.0, "warmup": 5.0, "pending": 2.5, "min_baseline": 1}
# Bandeau « état du modèle » : pourquoi aucune aide n'est proposée maintenant.
SILENCE = {
    "echauffement": "échauffement : la vitesse normale du lecteur n'est pas encore connue",
    "vitesse_inconnue": "vitesse du lecteur inconnue : il faut au moins deux relectures",
    "deja_proposee": "aide déjà proposée sur cette phrase",
    "bloc_court": "bloc trop court pour proposer une aide",
    "offre_ouverte": "une offre est affichée",
    "delai": "délai minimum entre deux aides",
}
SETTING_KEYS = {"cooldown", "warmup", "pending", "min_baseline", "cost", "pause"}


class Session:
    def __init__(self, user: str, doc: dict, mode: str, send: Send,
                 profiles_dir: Path, logs_dir: Path, quiz: list | None = None,
                 clock: Callable[[], float] = time.time, settings: dict | None = None,
                 debug: bool = False, profile_key: str | None = None, gaze_source: str = "mouse",
                 course: str | None = None, group: str | None = None):
        """profile_key : fichier de profil à utiliser (par défaut celui du lecteur). Permet de
        séparer les conditions d'une évaluation, pour que l'une n'influence pas l'autre."""
        self.user, self.doc, self.mode, self.send = user, doc, mode, send
        self.quiz = quiz or []
        self.clock = clock
        self.profile = Profile(profile_key or user, profiles_dir, course=course)
        self.course, self.gaze_source = course, gaze_source
        self.group = group or doc["id"]          # PDF d'origine (un long texte est découpé en parties)
        self.display = doc.get("display", "texte")
        self._speed_key = f"{gaze_source}/{self.display}"
        # Points à revoir : seulement pour les cours du lecteur (les textes de démonstration servent
        # à l'évaluation, où une révision fausserait la comparaison entre conditions).
        self.points = Points(self.profile) if course not in (None, "demo") else None
        self.marked: dict[str, dict] = {}     # passages marqués « à revoir » : clé -> point
        self.asked: dict[str, dict] = {}      # passages d'une question à l'assistant
        self.points_saved = False
        self.state = ReaderState(doc, reading=self.profile.data["reading"].get(self._speed_key),
                                 knows=self.profile.knows, level=self.profile.level)
        self.offers: dict[str, dict] = {}
        self.last_offer_t = -1e9
        self.open_offer: str | None = None
        self.pending: dict | None = None      # difficulté détectée, offre en attente
        self._blocked_logged: set = set()      # (phrase, raison) déjà journalisés
        self.watch: list[dict] = []           # aides acceptées dont on suit l'effet
        self.t_start = clock()                # remis à l'heure quand la lecture commence vraiment (on_reading_start)
        self.t_end: float | None = None
        self._started = False
        self.finished = False
        self.page: int | None = None          # diapo affichée (mode diapos)
        self.debug = debug
        self.show_model = False               # bandeau « état du modèle » demandé par le lecteur
        self.settings: dict = {}
        self.set_settings(settings or {})
        self.requests = RequestModel(self.profile.data)
        self.pacing = Pacing(self)            # passage survolé, repère de reprise, pause choisie
        self._win_ms = 0.0
        self.last_help_t = -1e9
        self.qa: list[tuple[str, str]] = []           # historique de l'assistant
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.log_path = logs_dir / f"{user}_{doc['id']}_{mode}_{stamp}.jsonl"
        self.log_file = open(self.log_path, "a", encoding="utf-8")
        self.log("start", schema=2, course=course, display=self.display, gaze_source=gaze_source,
                 usage="evaluation" if course in (None, "demo") else "cours", eco=llm.ECO, user=user, mode=mode, doc=doc["id"], llm=llm.PROVIDER, model=llm.MODEL,
                 settings=self.settings, profile=self.profile.data)

    # ---------------- réglages (tests / démo) ----------------
    def set_settings(self, raw: dict):
        if raw.get("demo"):
            self.settings.update(DEMO)
        for k, v in raw.items():
            if k in SETTING_KEYS and v is not None:
                try:
                    self.settings[k] = float(v)
                except (TypeError, ValueError):
                    pass

    def cfg(self, key: str) -> float:
        defaults = {"cooldown": self.profile.cooldown_s, "warmup": WARMUP_S, "pending": PENDING_MAX_S,
                    "min_baseline": MIN_BASELINE, "cost": self.profile.cost,
                    "pause": self.profile.data["pause_min"]}       # minutes, 0 = aucune
        return self.settings.get(key, defaults[key])

    def log(self, event: str, **data):
        self.log_file.write(json.dumps({"t": self.clock(), "event": event, **data}, ensure_ascii=False) + "\n")
        self.log_file.flush()

    def close(self):
        if self.log_file.closed:
            return
        if self.points and not self.points_saved:       # onglet fermé trop tôt : on garde l'essentiel
            self._save_points([c["key"] for c in self._candidates() if c["checked"]])
        self._learn_labels([p["sent_id"] for p in self.marked.values() if p["sent_id"]])
        self.profile.on_reading_speed(self._speed_key, self.state.measured_speed())
        self._save_position()
        self.log("end", profile=self.profile.data, progress=round(self.state.progress(), 3))
        self.log_file.close()

    def _save_position(self):
        if not self.course:
            return
        before = self.profile.course_data["progress"].get(self.doc["id"], {}).get("seen", 0)
        if self.display == "diapos":
            if self.page:
                self.profile.on_position(self.doc["id"], self.group, max(before, self.page),
                                         len(self.doc["paragraphs"]), page=self.page)
            return
        self.profile.on_position(self.doc["id"], self.group, max(before, self.state.max_word_idx + 1),
                                 len(self.doc["words"]))

    async def on_page(self, msg: dict):
        """Changement de diapo : le regard repart de zéro, et la place est retenue tout de suite."""
        page = msg.get("page")
        if self.display != "diapos" or not isinstance(page, int) or not 1 <= page <= len(self.doc["paragraphs"]):
            return
        self.log("page", page=page, prev=self.page, dur_ms=msg.get("dur_ms"))
        self.page = page
        self.state.current_sent = None
        if self.pending:                               # la diapo est quittée : aide abandonnée
            sid, self.pending = self.pending["sid"], None
            self.log("pending_dropped", sent_id=sid, why="diapo quittée")
            await self.send({"type": "hint_clear", "sent_id": sid})
        await self.pacing.on_block_change(f"p{page - 1}")
        self._save_position()

    # ------------------------------------------------------------------
    async def handle(self, msg: dict):
        handler = getattr(self, f"on_{msg.get('type')}", None)
        if handler:
            await handler(msg)

    async def on_fixation(self, msg: dict):
        wid, dur, move = msg.get("word_id"), float(msg.get("dur", 0)), msg.get("move")
        self.log("fixation", word_id=wid, dur=dur, x=msg.get("x"), y=msg.get("y"),
                 line=msg.get("line"), conf=msg.get("conf"), move=move, cont=msg.get("cont"))
        if self.pacing.paused:
            return
        if not wid or wid not in self.doc["words"]:
            await self.pacing.on_gaze(None, None, dur)
            return      # hors texte, ou ligne incertaine : on n'en tire rien d'autre
        sid = self.state.on_fixation(wid, dur, move, cont=bool(msg.get("cont")))
        if not sid:
            return
        await self.pacing.on_gaze(sid, wid, dur)
        self._check_resolution(sid)
        self._window(sid, dur)
        if self.mode == "adaptatif":
            await self._decide(sid)
        if self.show_model:
            await self.send({"type": "model", **self._model_state(sid)})

    async def on_watch_model(self, msg: dict):
        self.show_model = bool(msg.get("on"))
        self.log("watch_model", on=self.show_model)

    def _model_state(self, sid: str) -> dict:
        """Ce que le système calcule pour la phrase regardée : les nombres de la règle, sans rien décider."""
        p, f = self.state.score(sid, self.profile.detector)
        start = sigmoid(logit(self.profile.detector, {"f_term": f["f_term"], "f_complex": f["f_complex"]}))
        plan = self._plan(sid)
        score, cost = p * plan["benefit"] if plan else 0.0, self.cfg("cost")
        reason = self._blocked_reason(sid, self.clock())
        if self.mode != "adaptatif":
            decision = f"mode {self.mode} : rien n'est proposé d'office"
        elif self.pending:
            decision = "difficulté probable : l'offre attend la fin de la phrase"
        elif reason:
            decision = SILENCE[reason]
        elif not plan:
            decision = "toutes les aides sont désactivées dans le profil"
        else:
            decision = "pas assez probable, ou aide pas assez utile" if score < cost else "aide à proposer"
        return {"sent_id": sid, "p": round(p, 3), "start": round(start, 3), "features": f,
                "situation": plan["situation"] if plan else None, "points": plan["points"] if plan else {},
                "kind": KIND_LABELS[plan["kind"]] if plan else None, "why": plan["why"] if plan else None,
                "benefit": plan["benefit"] if plan else 0.0, "score": round(score, 3), "cost": round(cost, 3),
                "decision": decision}

    async def on_gaze_gap(self, msg: dict):
        """Regard perdu pendant un moment (mesuré par le navigateur)."""
        self.log("gaze_gap", dur_ms=msg.get("dur_ms"))
        await self.pacing.on_gap(float(msg.get("dur_ms") or 0))

    async def on_prompt_response(self, msg: dict):
        """Réponse à « lue vite, à revoir ? » ou à « faire une pause ? »."""
        await self.pacing.on_response(msg)

    async def on_resume(self, msg: dict):
        await self.pacing.on_resume()

    async def on_hint_shown(self, msg: dict):
        """Délai entre la fin de la fixation et l'affichage de l'indice (mesuré par le navigateur)."""
        self.log("hint_shown", sent_id=msg.get("sent_id"), latency_ms=msg.get("latency_ms"))

    # ---------------- points à revoir ----------------
    def point_data(self, source: str, sid: str | None, pid: str | None, wid: str | None = None) -> dict:
        """pid : tout le paragraphe (ou la diapo) ; sinon la phrase sid, et le terme wid s'il y en a un."""
        if not wid:
            pid = pid or self._slide_of_title(sid)
        para = self.doc["paragraphs"][pid or self.doc["sentences"][sid]["para"]]
        text = para["text"] if pid else self.doc["sentences"][sid]["text"]
        return {"doc": self.doc["id"], "group": self.group, "page": para.get("page"),
                "title": para.get("title") or self.doc["title"], "text": text[:1500], "source": source,
                "slide": bool(pid and para.get("page") and para.get("title")),     # toute une diapo
                "term": clean_word(self.doc["words"][wid]["text"]) if wid else None}

    def _slide_of_title(self, sid: str | None) -> str | None:
        """Titre d'une diapo : c'est toute la diapo qui est visée (un titre seul ne dit rien)."""
        s = self.doc["sentences"].get(sid)
        return s["para"] if s and s.get("kind") == "title" else None

    async def on_mark(self, msg: dict):
        """« À revoir » (touche R) : le passage regardé ou sélectionné, sinon toute la diapo. Un
        second appui retire la marque."""
        if not self.points:
            return
        sid = msg.get("sent_id") if msg.get("sent_id") in self.doc["sentences"] else self.state.current_sent
        pid = self._slide_of_title(sid)
        if pid:
            sid = None
        elif not sid and self.page:
            pid = f"p{self.page - 1}"
        if not sid and (not pid or not self.doc["paragraphs"][pid]["text"]):
            await self.send({"type": "notice", "text": "Regardez d'abord le passage à revoir."})
            return
        await self.mark(sid, pid)

    async def mark(self, sid: str | None, pid: str | None, source: str = "marque"):
        """Marque la phrase sid, ou tout le bloc pid ; retire la marque si elle y est déjà."""
        old = self.marked.pop(sid or pid, None)
        if old:
            self._drop_point(old["point"]["id"], "démarqué")
        else:
            point = self._create_point(self.point_data(source, sid, pid))
            self.marked[sid or pid] = {"point": point, "sent_id": sid}
        self.log("mark", sent_id=sid, para_id=pid, page=self.page, on=not old)
        await self.send({"type": "marked", "sent_id": sid, "para_id": pid, "on": not old})

    def _create_point(self, data: dict) -> dict:
        point = self.points.add(data)
        self.log("point_created", id=point["id"], source=data["source"], page=data["page"], text=data["text"][:200],
                 term=data["term"])
        return point

    def _drop_point(self, pid: str, why: str):
        self.points.remove(pid)
        self.log("point_removed", id=pid, why=why)

    def _candidates(self) -> list[dict]:
        """Points proposés en fin de séance : marqués et demandés cochés d'avance ; aides acceptées et
        passages survolés non cochés."""
        out = [{"key": f"m:{k}", "checked": True, **m["point"]} for k, m in self.marked.items()]
        for o in self.offers.values():
            if o.get("outcome") not in ("manual", "accept"):
                continue
            t, asked = o["target"], o["outcome"] == "manual"
            pid = t["para_id"] if t["level"] == "paragraph" else None
            out.append({"key": f"h:{o['help_id']}", "checked": asked,
                        **self.point_data("demande" if asked else "aide", t["sent_id"], pid, t.get("word_id"))})
        out += [{"key": f"q:{k}", "checked": True, **d} for k, d in self.asked.items()]
        out += [{"key": f"s:{pid}", "checked": False, **d} for pid, d in self.pacing.candidates()]
        seen, unique = set(), []
        for c in sorted(out, key=lambda c: not c["checked"]):       # même passage : une seule ligne
            if c["text"] and (c["text"], c["term"]) not in seen:
                seen.add((c["text"], c["term"]))
                unique.append(c)
        return unique

    def _save_points(self, keep: list[str]) -> int:
        self.points_saved, keep = True, set(keep)
        candidates = self._candidates()
        for c in candidates:
            if c["key"].startswith("m:"):
                if c["key"] not in keep:
                    self._drop_point(self.marked[c["key"][2:]]["point"]["id"], "décoché")
            elif c["key"] in keep:
                if c["source"] == "survol":           # coché : signaler ce passage était utile
                    self.profile.on_skim(True)
                self._create_point({k: c[k] for k in ("doc", "group", "page", "title", "text", "source", "term")})
        return sum(c["key"] in keep for c in candidates)

    async def on_save_points(self, msg: dict):
        if not self.points or self.points_saved:
            return
        n = self._save_points([k for k in msg.get("keep") or [] if isinstance(k, str)])
        await self.send({"type": "points_saved", "count": n})

    async def on_reading_start(self, msg: dict):
        """La lecture commence (après la calibration) : l'échauffement et la durée se comptent d'ici."""
        if not self._started:
            self._started = True
            self.t_start = self.pacing.reading_since = self.clock()
            self.log("reading_start")

    async def on_reading_end(self, msg: dict):
        """« Terminer la lecture » : les questionnaires qui suivent ne comptent pas dans la durée."""
        if self.t_end is None:
            self.t_end = self.clock()
            self.log("reading_end")

    async def on_calibration(self, msg: dict):
        self.log("calibration", **{k: v for k, v in msg.items() if k not in ("type", "text")})

    # ---------------- BOUCLE COURTE : décision ----------------
    def _warmed_up(self, now: float) -> bool:
        return now - self.t_start >= self.cfg("warmup") and self._speed_known()

    def _speed_known(self) -> bool:
        return bool(self.state.reading) or len(self.state.ms_per_unit_samples) >= self.cfg("min_baseline")

    def _blocked_reason(self, sid: str, now: float) -> str | None:
        """Pourquoi on ne peut pas proposer d'aide maintenant (None = on peut)."""
        if now - self.t_start < self.cfg("warmup"):
            return "echauffement"
        if not self._speed_known() and self.state.stats[sid].regressions < REREAD_OVERRIDE:
            return "vitesse_inconnue"
        if sid in self.state.offered:
            return "deja_proposee"
        if not self.doc["sentences"][sid].get("auto", True):
            return "bloc_court"
        if self.open_offer:
            return "offre_ouverte"
        if now - self.last_offer_t < self.cfg("cooldown"):
            return "delai"
        return None

    def _can_offer(self, sid: str, now: float) -> bool:
        return self._blocked_reason(sid, now) is None

    def _plan(self, sid: str) -> dict | None:
        """Pourquoi ce lecteur bloque ici, et l'aide qui lui réussit le mieux dans ce cas.
        En cas d'égalité entre deux situations, `other` porte la deuxième aide possible."""
        d = diagnose(self.state, sid)
        choices = []
        for cause in (d, d["other"]):
            kind = self.profile.best_help(cause["name"]) if cause else None
            if kind and kind not in [c["kind"] for c in choices]:
                choices.append(self._choice(d, cause["name"], kind, cause["target"]))
        if not choices:                                # aides de cette situation toutes désactivées
            kind = self.profile.best_help("phrase")
            if not kind:
                return None
            choices = [self._choice(d, "phrase", kind, {**d["target"], "level": "sentence", "word_id": None})]
        best, *rest = sorted(choices, key=lambda c: -c["benefit"])
        return {**best, "other": rest[0] if rest else None, "points": d["points"], "clues": d["clues"]}

    def _choice(self, diagnosis: dict, situation: str, kind: str, target: dict) -> dict:
        return {"situation": situation, "kind": kind, "target": target,
                "benefit": round(self.profile.benefit(situation, kind), 3),
                "why": explain({**diagnosis, "name": situation}, slide=self.display == "diapos")}

    async def _decide(self, sid: str):
        now = self.clock()
        if self.pending:
            ps = self.pending["sid"]
            if sid != ps or now - self.pending["since"] >= self.cfg("pending"):
                force = self.pending.get("force", False)
                self.pending = None
                await self._offer(ps, now, force=force)
            return
        reason = self._blocked_reason(sid, now)
        if reason in ("deja_proposee", "offre_ouverte", "bloc_court"):
            return
        p_diff, feats = self.state.score(sid, self.profile.detector)
        if reason:
            # Difficulté visible mais aide bloquée : on le note une fois par phrase et par raison
            if p_diff >= 0.5 and (sid, reason) not in self._blocked_logged:
                self._blocked_logged.add((sid, reason))
                self.log("blocked", sent_id=sid, reason=reason, difficulty=round(p_diff, 3),
                         wait_s=round(max(self.cfg("warmup") - (now - self.t_start),
                                          self.cfg("cooldown") - (now - self.last_offer_t), 0), 1))
            return
        # Le prédicteur de demandes est toujours calculé et journalisé, mais il ne compte dans la
        # décision (alpha > 0) qu'une fois entraîné sur de vraies séances.
        a = self.requests.alpha
        p_req = self.requests.predict(window_features(self.state, sid))
        p = (1 - a) * p_diff + a * p_req
        plan = self._plan(sid)
        # Règle d'utilité espérée, avec le bénéfice de l'aide qui serait proposée : P × B(s, k) ≥ C
        if not plan or p * plan["benefit"] < self.cfg("cost"):
            return
        state = self.state.reading_state(sid)
        if state != "lecture":
            if self.state.stats[sid].n_fix % 5 == 0:     # journal sans inonder
                self.log("filtered", sent_id=sid, state=state, difficulty=p, features=feats)
            return
        self.pending = {"sid": sid, "since": now}
        self.log("pending", sent_id=sid, difficulty=p, p_diff=p_diff, p_req=p_req, alpha=a,
                 situation=plan["situation"], kind=plan["kind"], benefit=plan["benefit"],
                 cost=self.cfg("cost"), features=feats)
        await self.send({"type": "help_hint", "sent_id": sid})

    async def on_hint_click(self, msg: dict):
        """Le lecteur clique sur l'indice : il veut l'aide maintenant."""
        sid = msg.get("sent_id")
        if not self.pending or self.pending["sid"] != sid:
            return
        self.pending = None
        n_pos = self.requests.on_request(self.clock())
        self.log("request_label", via="hint", windows=n_pos)
        help_id = await self._offer(sid, self.clock(), force=True, bubble=False)
        if help_id:
            await self.on_help_response({"help_id": help_id, "action": "accept", "via": "hint"})

    async def _offer(self, sid: str, now: float, force: bool = False, bubble: bool = True) -> str | None:
        """force : sans la règle (clic sur l'indice, démonstration) ; bubble=False : sans rien proposer,
        parce que le lecteur a déjà demandé."""
        if (not force and not self._can_offer(sid, now)) or self.open_offer:
            await self.send({"type": "hint_clear", "sent_id": sid})
            return None
        # Tout est recalculé au moment de l'offre : la fin de la phrase (relecture, retour à la
        # phrase d'avant) peut avoir changé la situation, donc l'aide et son bénéfice.
        plan = self._plan(sid)
        p, feats = self.state.score(sid, self.profile.detector)
        if not plan or (not force and p * plan["benefit"] < self.cfg("cost")):
            self.log("pending_dropped", sent_id=sid, why="règle non remplie au moment de l'offre")
            await self.send({"type": "hint_clear", "sent_id": sid})
            return None
        await self.pacing.yield_to_help()
        self.state.mark_offered(sid)
        self.last_offer_t = now
        self.profile.on_offer()

        help_id = uuid.uuid4().hex[:8]
        offer = {"help_id": help_id, "sid": sid, "difficulty": p, "features": feats, "t": now, **plan}
        # Pré-génération (option) : contenu prêt plus vite, mais tokens dépensés même
        # si l'offre est refusée. Par défaut : génération seulement si acceptée.
        offer["task"] = asyncio.create_task(self._generate(offer)) if llm.PREFETCH else None
        self.offers[help_id] = offer
        self.open_offer = help_id
        self.requests.censor()
        self.last_help_t = now

        self.log("offer", help_id=help_id, difficulty=p, features=feats, cost=self.cfg("cost"), **plan)
        if bubble:
            await self.send({"type": "help_offer", "help_id": help_id, "difficulty": round(p, 2), **self._shown(plan),
                             "other": self._shown(plan["other"]) if plan["other"] else None})
        return help_id

    def _shown(self, choice: dict) -> dict:
        """Ce que l'interface montre d'une aide choisie."""
        return {"kind": choice["kind"], "label": KIND_LABELS[choice["kind"]], "situation": choice["situation"],
                "why": choice.get("why"), "target": choice["target"], "term": self._term(choice["target"])}

    async def on_help_response(self, msg: dict):
        offer = self.offers.get(msg.get("help_id"))
        action = msg.get("action")
        if not offer or action not in ("accept", "reject", "ignore") or "outcome" in offer:
            return
        offer["outcome"] = action
        self.open_offer = None
        seen = msg.get("seen") is not False
        other = bool(msg.get("other") and offer["other"] and action == "accept")
        if other:                       # deux causes possibles : le lecteur dit que c'était l'autre
            offer.update(offer["other"])
            if offer["task"]:
                offer["task"].cancel()
                offer["task"] = None
        if action == "reject":          # fausse alerte : cette phrase n'était pas difficile
            self.state.difficult.discard(offer["sid"])
        self.log("response", help_id=offer["help_id"], action=action, via=msg.get("via"), seen=seen,
                 situation=offer["situation"], kind=offer["kind"], other=other, latency=self.clock() - offer["t"])
        # BOUCLE LONGUE : mise à jour du profil
        term = self._term(offer["target"])
        p_term = self.profile.terms.get((term or "").lower())
        self.profile.on_outcome(offer["situation"], offer["kind"], action, offer["features"], term, seen=seen)
        if action == "accept":
            if await self._deliver(offer, offer["task"] or self._generate(offer), p_term):
                self._start_watch(offer)
        elif offer["task"]:
            offer["task"].cancel()
        await self._send_profile()

    # ---------------- signal de compréhension ----------------
    def _start_watch(self, offer: dict):
        sid = offer["target"]["sent_id"]
        self.watch.append({"help_id": offer["help_id"], "situation": offer["situation"], "kind": offer["kind"],
                           "sid": sid, "reg0": self.state.stats[sid].regressions})

    def _check_resolution(self, current_sid: str):
        cur = self.doc["sentences"][current_sid]["idx"]
        for w in list(self.watch):
            extra = self.state.stats[w["sid"]].regressions - w["reg0"]
            if extra > RESOLVE_MAX_REG:
                resolved = False
            elif cur >= self.doc["sentences"][w["sid"]]["idx"] + RESOLVE_AHEAD:
                resolved = True
            else:
                continue
            self.watch.remove(w)
            self.profile.on_resolution(w["situation"], w["kind"], resolved)
            self.log("resolution", help_id=w["help_id"], situation=w["situation"], kind=w["kind"],
                     resolved=resolved, extra_regressions=extra)

    # ---------------- autres messages ----------------
    async def on_help_rating(self, msg: dict):
        offer = self.offers.get(msg.get("help_id"))
        if not offer:
            return
        self.log("rating", help_id=offer["help_id"], useful=msg.get("useful"), length=msg.get("length"))
        self.profile.on_rating(offer["situation"], offer["kind"], msg.get("useful"), msg.get("length"))
        await self._send_profile()

    async def on_manual_help(self, msg: dict):
        """Aide demandée par le lecteur (double-clic sur un mot, ou sélection + H)."""
        if self.mode == "controle":
            return
        if not msg.get("_labelled"):
            n_pos = self.requests.on_request(self.clock())
            self.log("request_label", via="here" if msg.get("here") else "manual", windows=n_pos)
        if msg.get("here"):
            await self._help_here()
            return
        wid, sid, pid = msg.get("word_id"), msg.get("sent_id"), msg.get("para_id")
        if pid in self.doc["paragraphs"] and self.doc["paragraphs"][pid]["sentences"]:
            wid, sid = None, self.doc["paragraphs"][pid]["sentences"][0]
        else:
            pid = None
        if wid and wid not in self.doc["words"]:
            return
        if wid and not sid:
            sid = self.doc["words"][wid]["sent"]
        if sid not in self.doc["sentences"]:
            return
        level = "paragraph" if pid else "word" if wid else "sentence"
        pid = pid or self.doc["sentences"][sid]["para"]
        target = {"level": level, "sent_id": sid, "para_id": pid, "word_id": wid}
        observed = {"paragraph": "passage", "word": "terme"}.get(level) or diagnose(self.state, sid)["name"]
        kind = msg.get("kind") if msg.get("kind") in KINDS else self.profile.best_help(observed) or "explication"
        await self._give(sid, kind, situation_of(kind, observed), target)

    async def _give(self, sid: str, kind: str, situation: str, target: dict):
        """Donne une aide demandée par le lecteur, et l'apprend comme une difficulté que le système a ratée."""
        # une demande sur tout un paragraphe ne dit rien des indices d'une phrase en particulier
        feats = self.state.features(sid) if self.mode == "adaptatif" and sid in self.state.stats else None
        term = self._term(target) if kind == "definition" else None
        p_term = self.profile.terms.get((term or "").lower())
        help_id = uuid.uuid4().hex[:8]
        offer = {"help_id": help_id, "kind": kind, "situation": situation, "target": target, "sid": sid,
                 "difficulty": 0.5, "features": feats, "t": self.clock(), "outcome": "manual"}
        self.offers[help_id] = offer
        self.state.difficult.add(sid)
        self.log("manual_request", help_id=help_id, kind=kind, situation=situation, target=target, features=feats)
        self.profile.on_manual_request(situation, kind, feats, term)
        await self._deliver(offer, self._generate(offer), p_term)
        await self._send_profile()

    async def _help_here(self):
        """Bouton « Aide ici » : aide sur ce que le lecteur regarde, choisie selon la situation."""
        sid = self.state.current_sent
        if not sid and self.page:                      # diapo affichée, regard pas encore posé
            pid = f"p{self.page - 1}"
            if not self.doc["paragraphs"][pid]["sentences"]:
                await self.send({"type": "notice",
                                 "text": "Cette diapo est une image : je ne peux pas encore l'expliquer."})
                return
            await self.on_manual_help({"para_id": pid, "_labelled": True})
            return
        if not sid:
            await self.send({"type": "notice", "text": "Regardez d'abord le passage sur lequel vous voulez de l'aide."})
            return
        plan = self._plan(sid)
        if not plan:
            await self.send({"type": "notice", "text": "Tous les types d'aide sont désactivés dans votre profil."})
            return
        await self._give(sid, plan["kind"], plan["situation"], plan["target"])

    # ---------------- assistant ----------------
    async def on_ask(self, msg: dict):
        """Question libre à l'assistant, ancrée dans le passage regardé (ou sélectionné)."""
        if self.mode == "controle":
            return
        question = (msg.get("question") or "").strip()[:1000]
        if not question:
            return
        now = self.clock()
        n_pos = self.requests.on_request(now)
        sid = msg.get("sent_id") if msg.get("sent_id") in self.doc["sentences"] else self.state.current_sent
        selection = (msg.get("selection") or "").strip()[:600]
        if sid:
            focus = selection or self.doc["sentences"][sid]["text"]
            context = self._context(sid)
        elif self.page:
            focus = selection or self.doc["paragraphs"][f"p{self.page - 1}"]["text"] or "(diapo sans texte : une image)"
            context = ""
        else:
            focus = selection or "(début de la lecture)"
            context = "\n\n".join(p["text"] for p in list(self.doc["paragraphs"].values())[:2])
        qid = uuid.uuid4().hex[:8]
        self.log("question", qid=qid, question=question, sent_id=sid, selection=selection,
                 features=self.state.features(sid) if sid else None, request_windows=n_pos)
        self.profile.on_question()
        if self.points and sid:
            self.asked[sid] = self.point_data("demande", sid, None)
        error = False
        try:
            answer = await answer_question(question, self.doc["title"], focus, context, self.qa,
                                           self.profile.level)
            self.qa.append((question, answer))
            self.last_help_t = self.clock()
            self.log("answer", qid=qid, answer=answer)
        except HelpError as e:
            answer, error = str(e), True
            self.log("help_error", qid=qid, text=answer)
        await self.send({"type": "answer", "qid": qid, "question": question, "answer": answer, "error": error,
                         "sent_id": sid, "focus": focus[:200]})
        await self._send_profile()

    # ---------------- accueil, réglages de test, magicien ----------------
    async def on_onboarding(self, msg: dict):
        prefs = msg.get("prefs") or {}
        self.profile.apply_declared(prefs)
        self.state.level = self.profile.level
        self.log("onboarding", prefs=prefs)
        await self._send_profile()

    async def on_settings(self, msg: dict):
        if not self.debug:
            return
        self.set_settings(msg.get("settings", {}))
        self.log("settings", settings=self.settings)
        await self.send({"type": "settings", "settings": self.settings})

    async def on_force_difficulty(self, msg: dict):
        """Magicien d'Oz (démo, mode debug) : simule une difficulté sur la phrase lue."""
        sid = self.state.current_sent
        if not self.debug or self.mode != "adaptatif" or not sid or self.open_offer:
            return
        self.pending = {"sid": sid, "since": self.clock(), "force": True}
        self.log("wizard", sent_id=sid)
        await self.send({"type": "help_hint", "sent_id": sid})

    # ---------------- fenêtres pour le prédicteur de demandes ----------------
    def _window(self, sid: str, dur: float):
        now = self.clock()
        if self.open_offer or self.pending or now - self.last_help_t < CENSOR_S:
            self._win_ms = 0.0
            return
        self._win_ms += dur
        if self._win_ms < WINDOW_MS:
            return
        self._win_ms = 0.0
        x = window_features(self.state, sid)
        p_req = self.requests.predict(x)
        self.requests.add_window(now, x, sid)
        self.log("window", sent_id=sid, x=[round(v, 3) for v in x], p_req=round(p_req, 3))

    async def on_profile_edit(self, msg: dict):
        self.profile.edit(msg.get("changes", {}))
        self.state.level = self.profile.level
        self.log("profile_edit", changes=msg.get("changes", {}))
        await self._send_profile()

    async def on_get_profile(self, msg: dict):
        await self._send_profile()

    async def on_finish(self, msg: dict):
        """Fin de lecture : étiquetage a posteriori, quiz, NASA-TLX, SUS."""
        if self.finished:
            return
        self.finished = True
        self.pacing.finish()
        answers = msg.get("quiz", [])
        correct = sum(1 for q, a in zip(self.quiz, answers) if a == q["answer"])
        score = correct / len(self.quiz) if self.quiz else None
        tlx = msg.get("tlx") or {}
        # Score brut du NASA-TLX sans « interruption » : cette question est la nôtre, et n'est pas posée en contrôle.
        nasa = [v for k, v in tlx.items() if k != "interruption"]
        tlx_raw = round(sum(nasa) / len(nasa), 1) if nasa else None
        sus = msg.get("sus") or []
        sus_score = None
        if len(sus) == 10 and all(isinstance(v, int) for v in sus):
            # SUS : items impairs (positifs) v-1, items pairs (négatifs) 5-v ; × 2.5 -> 0..100
            sus_score = 2.5 * sum((v - 1) if i % 2 == 0 else (5 - v) for i, v in enumerate(sus))
        labels = [s for s in msg.get("difficult_sentences", []) if s in self.doc["sentences"]]
        self._learn_labels(labels)
        offered = sorted({o["sid"] for o in self.offers.values()
                          if o.get("outcome") != "manual" and "sid" in o})
        duration = round((self.t_end or self.clock()) - self.t_start, 1)
        self.log("questionnaire", quiz_answers=answers, quiz_score=score, tlx=tlx, tlx_raw=tlx_raw,
                 sus=sus, sus_score=sus_score, difficult_sentences=labels, offered_sentences=offered,
                 duration_s=duration)
        if score is not None and self.mode != "controle":
            self.profile.on_quiz(score)
        self.profile.on_session_end()
        c = list(self.offers.values())
        await self.send({
            "type": "summary", "quiz_score": score, "quiz_correct": correct, "quiz_total": len(self.quiz),
            "corrections": [q["answer"] for q in self.quiz],
            "tlx_raw": tlx_raw, "sus_score": sus_score, "duration_s": round(duration),
            "offers": sum(1 for o in c if o.get("outcome") != "manual"),
            "accepted": sum(1 for o in c if o.get("outcome") == "accept"),
            "manual": sum(1 for o in c if o.get("outcome") == "manual"),
            "hits": len(set(offered) & set(labels)), "labelled": len(labels),
            **({"points": [{"key": p["key"], "checked": p["checked"], "source": p["source"], "page": p["page"],
                            "title": p["title"], "label": label(p)} for p in self._candidates()]}
               if self.points else {}),
        })

    # ---------------- helpers ----------------
    def _term(self, target: dict) -> str | None:
        wid = target.get("word_id")
        return clean_word(self.doc["words"][wid]["text"]) if wid else None

    def _context(self, sid: str) -> str:
        """Texte donné au LLM autour de la phrase : paragraphe précédent + paragraphe courant,
        ou seulement la phrase précédente en mode économe."""
        sents, paras = self.doc["sentences"], self.doc["paragraphs"]
        if self.display == "diapos":              # titre + bloc précédent, ou titre + reste de la diapo
            para = paras[sents[sid]["para"]]
            i = para["sentences"].index(sid)
            others = para["sentences"][max(0, i - 1): i] if llm.ECO else [s for s in para["sentences"] if s != sid]
            texts = [sents[s]["text"] for s in others if sents[s]["text"] != para["title"]]
            words = " ".join(texts).split()[:CONTEXT_WORDS]
            title = para["title"] if para["title"] != sents[sid]["text"] else None
            return ". ".join(x for x in (title, " ".join(words)) if x)
        if llm.ECO:
            keys = list(sents)
            i = keys.index(sid)
            return sents[keys[i - 1]]["text"] if i else ""
        keys = list(paras)
        i = keys.index(sents[sid]["para"])
        return "\n\n".join(paras[k]["text"] for k in keys[max(0, i - 1): i + 1])

    def _previous(self, sid: str) -> str:
        keys = list(self.doc["sentences"])
        i = keys.index(sid)
        return self.doc["sentences"][keys[i - 1]]["text"] if i else ""

    async def _generate(self, offer: dict) -> str:
        """Le système a déjà choisi quoi, sur quoi et pourquoi : le LLM ne fait qu'écrire l'aide."""
        kind, target = offer["kind"], offer["target"]
        sid = target["sent_id"]
        text = self.doc["paragraphs"][target["para_id"]]["text"] if target["level"] == "paragraph" \
            else self.doc["sentences"][sid]["text"]
        context = self._previous(sid) if kind == "rappel" else self._context(sid)
        return await generate_help(kind, self.doc["title"], text, context, self._term(target), self.profile.detail,
                                   offer["difficulty"], level=self.profile.level, situation=offer["situation"])

    def _learn_labels(self, sids: list[str]):
        """Passages marqués difficiles : utiles seulement s'ils ont été lus, et si une réponse à une
        aide ne les a pas déjà fait compter."""
        if self.mode != "adaptatif":
            return
        done = {o["sid"] for o in self.offers.values() if o.get("outcome") in ("accept", "reject", "manual")}
        self.profile.learn_labels([(self.state.features(s), 1) for s in sids
                                   if s not in done and s in self.state.stats and self.state.stats[s].n_fix])

    async def _deliver(self, offer: dict, work: Awaitable[str], p_term: float | None) -> bool:
        """Annonce l'aide, attend son contenu, puis l'envoie. En cas de panne : message d'erreur, et le
        terme n'est pas compté comme appris."""
        help_id, kind = offer["help_id"], offer["kind"]
        shown = {"help_id": help_id, **self._shown(offer)}
        await self.send({"type": "help_loading", **shown})
        try:
            content = await work
        except HelpError as e:
            if kind == "definition":
                self.profile.restore_term(shown["term"], p_term)
            self.log("help_error", help_id=help_id, kind=kind, text=str(e))
            await self.send({"type": "help_error", **shown, "text": str(e)})
            return False
        self.last_help_t = self.clock()
        self.requests.censor()
        self.log("content", help_id=help_id, kind=kind, content=content)
        await self.send({"type": "help_content", **shown, "content": content})
        return True

    async def _send_profile(self):
        self.profile.save()
        await self.send({"type": "profile", **self.profile.summary(), "labels": KIND_LABELS,
                         "requests": self.requests.summary(), "settings": self.settings,
                         "debug": self.debug})
