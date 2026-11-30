"""Une session de lecture : relie les fixations (boucle courte), le profil
(boucle longue), le LLM, l'évaluation de fin de lecture et le journal.

Modes (pour l'évaluation) :
  - "adaptatif" : aides proposées automatiquement + aides à la demande
  - "manuel"    : aides uniquement à la demande (outil classique, condition de référence)
  - "controle"  : aucune aide

Déroulé d'une aide proposée (escalade d'intrusivité, état de l'art priorité 3) :
  1. difficulté détectée  -> INDICE discret (léger soulignement + point dans la marge) ;
  2. fin de la phrase     -> OFFRE (ampoule + type d'aide, ✓ / ✕) ;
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
from .difficulty import CANDIDATES, ReaderState
from .document import clean_word
from .llm import answer_question, generate_help
from .profile import KIND_LABELS, KINDS, Profile
from .request_model import WINDOW_MS, RequestModel, window_features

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
SETTING_KEYS = {"cooldown", "warmup", "pending", "min_baseline", "cost"}


class Session:
    def __init__(self, user: str, doc: dict, mode: str, send: Send,
                 profiles_dir: Path, logs_dir: Path, quiz: list | None = None,
                 clock: Callable[[], float] = time.time, settings: dict | None = None,
                 debug: bool = False):
        self.user, self.doc, self.mode, self.send = user, doc, mode, send
        self.quiz = quiz or []
        self.clock = clock
        self.state = ReaderState(doc)
        self.profile = Profile(user, profiles_dir)
        self.offers: dict[str, dict] = {}
        self.last_offer_t = -1e9
        self.open_offer: str | None = None
        self.pending: dict | None = None      # difficulté détectée, offre en attente
        self._blocked_logged: set = set()      # (phrase, raison) déjà journalisés
        self.watch: list[dict] = []           # aides acceptées dont on suit l'effet
        self.t_start = clock()
        self.finished = False
        self.debug = debug
        self.settings: dict = {}
        self.set_settings(settings or {})
        self.requests = RequestModel(self.profile.data)
        self._win_ms = 0.0
        self.last_help_t = -1e9
        self.qa: list[tuple[str, str]] = []           # historique de l'assistant
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.log_path = logs_dir / f"{user}_{doc['id']}_{mode}_{stamp}.jsonl"
        self.log_file = open(self.log_path, "a", encoding="utf-8")
        self.log("start", user=user, mode=mode, doc=doc["id"], llm=llm.PROVIDER, model=llm.MODEL,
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
                    "min_baseline": MIN_BASELINE, "cost": self.profile.cost}
        return self.settings.get(key, defaults[key])

    def log(self, event: str, **data):
        self.log_file.write(json.dumps({"t": self.clock(), "event": event, **data}, ensure_ascii=False) + "\n")
        self.log_file.flush()

    def close(self):
        if self.log_file.closed:
            return
        self.log("end", profile=self.profile.data, progress=round(self.state.progress(), 3))
        self.log_file.close()

    # ------------------------------------------------------------------
    async def handle(self, msg: dict):
        handler = getattr(self, f"on_{msg.get('type')}", None)
        if handler:
            await handler(msg)

    async def on_fixation(self, msg: dict):
        wid, dur, move = msg.get("word_id"), float(msg.get("dur", 0)), msg.get("move")
        self.log("fixation", word_id=wid, dur=dur, x=msg.get("x"), y=msg.get("y"),
                 line=msg.get("line"), conf=msg.get("conf"), move=move, cont=msg.get("cont"))
        if not wid or wid not in self.doc["words"]:
            return      # hors texte, ou ligne incertaine : on n'en tire rien
        sid = self.state.on_fixation(wid, dur, move, cont=bool(msg.get("cont")))
        if not sid:
            return
        self._check_resolution(sid)
        self._window(sid, dur)
        if self.mode == "adaptatif":
            await self._decide(sid)

    async def on_calibration(self, msg: dict):
        self.log("calibration", **{k: v for k, v in msg.items() if k not in ("type", "text")})

    # ---------------- BOUCLE COURTE : décision ----------------
    def _warmed_up(self, now: float) -> bool:
        return (now - self.t_start >= self.cfg("warmup")
                and len(self.state.ms_per_unit_samples) >= self.cfg("min_baseline"))

    def _blocked_reason(self, sid: str, now: float) -> str | None:
        """Pourquoi on ne peut pas proposer d'aide maintenant (None = on peut)."""
        if now - self.t_start < self.cfg("warmup"):
            return "echauffement"
        if (len(self.state.ms_per_unit_samples) < self.cfg("min_baseline")
                and self.state.stats[sid].regressions < REREAD_OVERRIDE):
            return "vitesse_inconnue"
        if sid in self.state.offered:
            return "deja_proposee"
        if self.open_offer:
            return "offre_ouverte"
        if now - self.last_offer_t < self.cfg("cooldown"):
            return "delai"
        return None

    def _can_offer(self, sid: str, now: float) -> bool:
        return self._blocked_reason(sid, now) is None

    def _plan(self, sid: str) -> tuple[dict, list[str]] | None:
        """Cible + types d'aide possibles (sans les types désactivés ni les termes déjà connus)."""
        target = self.state.choose_target(sid)
        cands: list[str] = []
        if target["level"] == "word":
            term = clean_word(self.doc["words"][target["word_id"]]["text"])
            cands = self.profile.enabled(CANDIDATES["word"])
            if self.profile.knows(term):
                cands = [k for k in cands if k != "definition"]   # terme acquis : pas de redéfinition
            if not cands:
                target = {**target, "level": "sentence", "word_id": None}
        if target["level"] != "word":
            cands = self.profile.enabled(CANDIDATES[target["level"]])
        return (target, cands) if cands else None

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
        if reason in ("deja_proposee", "offre_ouverte"):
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
        # Deux estimateurs combinés : le détecteur de difficulté et le prédicteur de
        # demandes (appris sur QUAND ce lecteur et les autres demandent de l'aide).
        a = self.requests.alpha
        p_req = self.requests.predict(window_features(self.state, sid)) if a else 0.0
        p = (1 - a) * p_diff + a * p_req
        plan = self._plan(sid)
        if not plan:
            return
        benefit = max(self.profile.benefit(k) for k in plan[1])
        # Règle d'utilité espérée : P(diff) × B(k) ≥ C_interruption
        if p * benefit < self.cfg("cost"):
            return
        state = self.state.reading_state(sid)
        if state != "lecture":
            if self.state.stats[sid].n_fix % 5 == 0:     # journal sans inonder
                self.log("filtered", sent_id=sid, state=state, difficulty=p, features=feats)
            return
        self.pending = {"sid": sid, "since": now}
        self.log("pending", sent_id=sid, difficulty=p, p_diff=p_diff, p_req=p_req, alpha=a,
                 benefit=benefit, features=feats)
        await self.send({"type": "help_hint", "sent_id": sid})

    async def on_hint_click(self, msg: dict):
        """Le lecteur clique sur l'indice : il veut l'aide maintenant."""
        sid = msg.get("sent_id")
        if not self.pending or self.pending["sid"] != sid:
            return
        self.pending = None
        n_pos = self.requests.on_request(self.clock())
        self.log("request_label", via="hint", windows=n_pos)
        help_id = await self._offer(sid, self.clock(), force=True)
        if help_id:
            await self.on_help_response({"help_id": help_id, "action": "accept", "via": "hint"})

    async def _offer(self, sid: str, now: float, force: bool = False) -> str | None:
        if (not force and not self._can_offer(sid, now)) or self.open_offer:
            await self.send({"type": "hint_clear", "sent_id": sid})
            return None
        plan = self._plan(sid)
        if not plan:
            await self.send({"type": "hint_clear", "sent_id": sid})
            return None
        target, cands = plan
        # score recalculé au moment de l'offre (plus de fixations = plus fiable)
        p, feats = self.state.score(sid, self.profile.detector)
        kind = self.profile.choose_kind(cands)
        self.state.mark_offered(sid)
        self.last_offer_t = now
        self.profile.on_offer()

        help_id = uuid.uuid4().hex[:8]
        offer = {"help_id": help_id, "kind": kind, "target": target, "sid": sid,
                 "difficulty": p, "features": feats, "t": now}
        # Pré-génération (option) : contenu prêt plus vite, mais tokens dépensés même
        # si l'offre est refusée. Par défaut : génération seulement si acceptée.
        offer["task"] = asyncio.create_task(self._generate(kind, target, p)) if llm.PREFETCH else None
        self.offers[help_id] = offer
        self.open_offer = help_id
        self.requests.censor()
        self.last_help_t = now

        self.log("offer", help_id=help_id, kind=kind, target=target, difficulty=p,
                 features=feats, cost=self.profile.cost, benefit=self.profile.benefit(kind))
        await self.send({"type": "help_offer", "help_id": help_id, "kind": kind,
                         "label": KIND_LABELS[kind], "target": target, "difficulty": round(p, 2),
                         "term": self._term(target)})
        return help_id

    async def on_help_response(self, msg: dict):
        offer = self.offers.get(msg.get("help_id"))
        action = msg.get("action")
        if not offer or action not in ("accept", "reject", "ignore") or "outcome" in offer:
            return
        offer["outcome"] = action
        self.open_offer = None
        self.log("response", help_id=offer["help_id"], action=action, via=msg.get("via"),
                 latency=self.clock() - offer["t"])
        # BOUCLE LONGUE : mise à jour du profil
        self.profile.on_outcome(offer["kind"], action, offer["features"], self._term(offer["target"]))
        if action == "accept":
            await self.send({"type": "help_loading", "help_id": offer["help_id"], "kind": offer["kind"],
                             "label": KIND_LABELS[offer["kind"]], "target": offer["target"]})
            content = await offer["task"] if offer["task"] else await self._generate(
                offer["kind"], offer["target"], offer["difficulty"])
            await self._send_content(offer["help_id"], offer["kind"], offer["target"], content)
            self._start_watch(offer)
        elif offer["task"]:
            offer["task"].cancel()
        await self._send_profile()

    # ---------------- signal de compréhension ----------------
    def _start_watch(self, offer: dict):
        sid = offer["target"]["sent_id"]
        self.watch.append({"help_id": offer["help_id"], "kind": offer["kind"], "sid": sid,
                           "reg0": self.state.stats[sid].regressions})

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
            self.profile.on_resolution(w["kind"], resolved)
            self.log("resolution", help_id=w["help_id"], kind=w["kind"], resolved=resolved,
                     extra_regressions=extra)

    # ---------------- autres messages ----------------
    async def on_help_rating(self, msg: dict):
        offer = self.offers.get(msg.get("help_id"))
        if not offer:
            return
        self.log("rating", help_id=offer["help_id"], useful=msg.get("useful"), length=msg.get("length"))
        self.profile.on_rating(offer["kind"], msg.get("useful"), msg.get("length"))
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
        wid, sid = msg.get("word_id"), msg.get("sent_id")
        if wid and wid not in self.doc["words"]:
            return
        if wid and not sid:
            sid = self.doc["words"][wid]["sent"]
        if sid not in self.doc["sentences"]:
            return
        pid = self.doc["sentences"][sid]["para"]
        level = "word" if wid else "sentence"
        target = {"level": level, "sent_id": sid, "para_id": pid, "word_id": wid}
        kind = msg.get("kind") if msg.get("kind") in KINDS else self.profile.best_kind(CANDIDATES[level])
        feats = self.state.features(sid) if self.mode == "adaptatif" else None
        term = self._term(target)

        help_id = uuid.uuid4().hex[:8]
        self.offers[help_id] = {"help_id": help_id, "kind": kind, "target": target, "sid": sid,
                                "features": feats, "t": self.clock(), "outcome": "manual"}
        self.log("manual_request", help_id=help_id, kind=kind, target=target, features=feats)
        self.profile.on_manual_request(kind, feats, term if kind == "definition" else None)
        await self.send({"type": "help_loading", "help_id": help_id, "kind": kind,
                         "label": KIND_LABELS[kind], "target": target})
        content = await self._generate(kind, target, 0.5)
        await self._send_content(help_id, kind, target, content)
        await self._send_profile()

    async def _help_here(self):
        """Bouton « Aide ici » : aide sur ce que le lecteur regarde, type choisi par le profil."""
        sid = self.state.current_sent
        if not sid:
            await self.send({"type": "notice", "text": "Regardez d'abord le passage sur lequel vous voulez de l'aide."})
            return
        plan = self._plan(sid)
        if not plan:
            await self.send({"type": "notice", "text": "Tous les types d'aide sont désactivés dans votre profil."})
            return
        target, cands = plan
        kind = self.profile.best_kind(cands)
        await self.on_manual_help({"word_id": target.get("word_id"), "sent_id": sid, "kind": kind,
                                   "_labelled": True})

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
            pid = self.doc["sentences"][sid]["para"]
            focus = selection or self.doc["sentences"][sid]["text"]
            keys = list(self.doc["paragraphs"])
            i = keys.index(pid)
            context = "\n\n".join(self.doc["paragraphs"][k]["text"] for k in keys[max(0, i - 1): i + 1])
        else:
            focus = selection or "(début de la lecture)"
            context = "\n\n".join(p["text"] for p in list(self.doc["paragraphs"].values())[:2])
        qid = uuid.uuid4().hex[:8]
        self.log("question", qid=qid, question=question, sent_id=sid, selection=selection,
                 features=self.state.features(sid) if sid else None, request_windows=n_pos)
        self.profile.on_question()
        answer = await answer_question(question, self.doc["title"], focus, context, self.qa,
                                       self.profile.level)
        self.qa.append((question, answer))
        self.last_help_t = self.clock()
        self.log("answer", qid=qid, answer=answer)
        await self.send({"type": "answer", "qid": qid, "question": question, "answer": answer,
                         "sent_id": sid, "focus": focus[:200]})
        await self._send_profile()

    # ---------------- accueil, réglages de test, magicien ----------------
    async def on_onboarding(self, msg: dict):
        prefs = msg.get("prefs") or {}
        self.profile.apply_declared(prefs)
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
        self.log("profile_edit", changes=msg.get("changes", {}))
        await self._send_profile()

    async def on_get_profile(self, msg: dict):
        await self._send_profile()

    async def on_finish(self, msg: dict):
        """Fin de lecture : étiquetage a posteriori, quiz, NASA-TLX, SUS."""
        if self.finished:
            return
        self.finished = True
        answers = msg.get("quiz", [])
        correct = sum(1 for q, a in zip(self.quiz, answers) if a == q["answer"])
        score = correct / len(self.quiz) if self.quiz else None
        tlx = msg.get("tlx") or {}
        tlx_raw = round(sum(tlx.values()) / len(tlx), 1) if tlx else None
        sus = msg.get("sus") or []
        sus_score = None
        if len(sus) == 10 and all(isinstance(v, int) for v in sus):
            # SUS : items impairs (positifs) v-1, items pairs (négatifs) 5-v ; × 2.5 -> 0..100
            sus_score = 2.5 * sum((v - 1) if i % 2 == 0 else (5 - v) for i, v in enumerate(sus))
        labels = [s for s in msg.get("difficult_sentences", []) if s in self.doc["sentences"]]
        offered = sorted({o["sid"] for o in self.offers.values()
                          if o.get("outcome") != "manual" and "sid" in o})
        duration = round(self.clock() - self.t_start, 1)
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
        })

    # ---------------- helpers ----------------
    def _term(self, target: dict) -> str | None:
        wid = target.get("word_id")
        return clean_word(self.doc["words"][wid]["text"]) if wid else None

    async def _generate(self, kind: str, target: dict, difficulty: float) -> str:
        sents, paras = self.doc["sentences"], self.doc["paragraphs"]
        pid = target["para_id"]
        if target["level"] == "paragraph":
            target_text = paras[pid]["text"]
        else:
            target_text = sents[target["sent_id"]]["text"]
        # contexte = paragraphe précédent + paragraphe courant
        keys = list(paras)
        i = keys.index(pid)
        context = "\n\n".join(paras[k]["text"] for k in keys[max(0, i - 1): i + 1])
        return await generate_help(kind, self.doc["title"], target_text, context,
                                   self._term(target), self.profile.detail, difficulty,
                                   level=self.profile.level)

    async def _send_content(self, help_id: str, kind: str, target: dict, content: str):
        self.last_help_t = self.clock()
        self.requests.censor()
        self.log("content", help_id=help_id, kind=kind, content=content)
        await self.send({"type": "help_content", "help_id": help_id, "kind": kind,
                         "label": KIND_LABELS[kind], "target": target, "content": content,
                         "term": self._term(target)})

    async def _send_profile(self):
        self.profile.save()
        await self.send({"type": "profile", **self.profile.summary(), "labels": KIND_LABELS,
                         "requests": self.requests.summary(), "settings": self.settings,
                         "debug": self.debug})
