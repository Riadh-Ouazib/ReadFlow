"""BOUCLE LONGUE entre les séances : ce qui a posé problème revient sous forme de QCM.

Un « point » est un passage que le lecteur a marqué, ou sur lequel il a demandé une aide. À
chaque nouvelle séance du cours, au plus 3 points sont redemandés, les moins sus d'abord. Un
point quitte la liste quand il est su.

Modèle : Bayesian Knowledge Tracing, comme dans le cours (Corbett & Anderson 1994).
  état caché : le point est su (K = 1) ou non ; observation : réponse juste ou fausse au QCM.
  juste  : P(K|O) = P(1−S) / [P(1−S) + (1−P)G]
  fausse : P(K|O) = P·S    / [P·S    + (1−P)(1−G)]
  puis   : P(essai suivant) = P(K|O) + (1 − P(K|O))·T
Paramètres : ceux de l'exemple du cours (L0 = 0,2 ; T = 0,3 ; S = 0,1), sauf G = 0,25 : avec
4 choix, une réponse au hasard est juste une fois sur 4. Ils sont donnés à la main, pas appris.
Un point est su quand P(K|O) ≥ 0,85, soit deux réponses justes de suite. Deux limites : le BKT ne
modélise pas l'oubli, et il suit chaque point séparément.
"""
import asyncio
import difflib
import json
import random
import re
import time
import uuid

from . import llm
from .document import clean_word, word_cost
from .profile import Profile

L0, T, G, S = 0.2, 0.3, 0.25, 0.1
KNOWN = 0.85
MAX_QUESTIONS = 3
REST_S = 3600.0             # un point interrogé il y a moins d'une heure n'est pas redemandé d'office


def bkt(p: float, correct: bool, t: float = T, g: float = G, s: float = S) -> tuple[float, float]:
    """(P(su | réponse), P(su) avant l'essai suivant)."""
    if correct:
        after = p * (1 - s) / (p * (1 - s) + (1 - p) * g)
    else:
        after = p * s / (p * s + (1 - p) * (1 - g))
    return after, after + (1 - after) * t


class Points:
    """Points à revoir d'un lecteur dans un cours (gardés dans son profil)."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.items: list[dict] = profile.course_data["points"]

    def active(self) -> list[dict]:
        return [p for p in self.items if not p["known"]]

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.items if p["id"] == pid), None)

    def add(self, data: dict) -> dict:
        same = next((p for p in self.items if p["doc"] == data["doc"] and p["text"] == data["text"]
                     and p.get("term") == data.get("term")), None)
        fresh = {"p": L0, "p_seen": L0, "known": False, "asked": None}
        if same:
            if same["known"]:                         # il pose de nouveau problème : on repart de zéro
                same.update(fresh)
            self.profile.save()
            return same
        point = {"id": uuid.uuid4().hex[:8], "term": None, "page": None, "question": None, "n": 0, "right": 0,
                 "created": time.strftime("%Y-%m-%d %H:%M"), **fresh, **data}
        self.items.append(point)
        self.profile.save()
        return point

    def remove(self, pid: str) -> dict | None:
        point = self.get(pid)
        if point:
            self.items.remove(point)
            self.profile.save()
        return point

    def choose(self, now: float | None = None, manual: bool = False) -> list[dict]:
        """Au plus 3 points : les moins sus, puis les plus anciens."""
        now = time.time() if now is None else now
        free = [p for p in self.active() if manual or p["asked"] is None or now - p["asked"] > REST_S]
        return sorted(free, key=lambda p: (p["p_seen"], p["asked"] or 0))[:MAX_QUESTIONS]

    def answer(self, pid: str, correct: bool, now: float | None = None) -> dict:
        point = self.get(pid)
        before = point["p"]
        point["p_seen"], point["p"] = (round(x, 4) for x in bkt(before, correct))
        point["asked"] = time.time() if now is None else now
        point["n"] += 1
        point["right"] += correct
        point["known"] = point["p_seen"] >= KNOWN
        if point["source"] == "survol" and point["n"] == 1:      # ratée : signaler le survol était utile ;
            self.profile.on_skim(not correct)                      # réussie : le lecteur savait déjà
        if correct and point["question"]:            # la prochaine fois, une autre question : sinon on
            point["avoid"] = point["question"]["q"]     # mesurerait la mémoire du QCM, pas du cours
            point["question"] = None
        self.profile.save()
        return {"p_before": round(before, 3), "p_after": round(point["p_seen"], 3), "known": point["known"]}


# ---------------------------------------------------------------- questions
def _shuffled(question: str, right: str, wrong: list[str]) -> dict:
    choices = [right, *wrong]
    random.shuffle(choices)
    return {"q": question, "choices": choices, "answer": choices.index(right)}


def reshuffle(question: dict) -> dict:
    q = _shuffled(question["q"], question["choices"][question["answer"]],
                  [c for i, c in enumerate(question["choices"]) if i != question["answer"]])
    return {**question, **q}


def parse_question(text: str) -> dict | None:
    """Réponse du LLM -> QCM vérifié (None si la forme n'est pas bonne)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("fausses"), list):
        return None
    raw = [data.get("question"), data.get("bonne"), *data["fausses"][:3]]
    if len(raw) != 5 or not all(isinstance(x, str) for x in raw):
        return None
    question, *choices = [" ".join(llm.clean_output(x).split()) for x in raw]
    question = re.sub(r",?(?: \w+ée?s?)? (?:dans|selon|d['’]après) (?:le|ce) (?:passage|texte|extrait)\b", "", question)
    if re.search(r"\b(?:passage|extrait)\b", question):         # incompréhensible sans l'avoir sous les yeux
        return None
    if not 8 <= len(question) <= 300 or not all(0 < len(c) <= 200 for c in choices) \
            or len({c.casefold().strip(" .") for c in choices}) != 4:
        return None
    return _shuffled(question, choices[0], choices[1:])


async def ask_llm(title: str, text: str, context: str, term: str | None = None, avoid: str | None = None) -> dict:
    """Une courte requête, une question. Lève HelpError si le LLM ne répond pas correctement."""
    raw = await llm.write_question(title, text, context, term, avoid)
    question = parse_question(raw)
    if not question or (avoid and _same_question(question["q"], avoid)):
        raise llm.HelpError("La question reçue n'est pas utilisable.")
    return question


def _same_question(a: str, b: str) -> bool:
    a, b = (" ".join(re.findall(r"\w+", x.casefold())) for x in (a, b))
    return difflib.SequenceMatcher(None, a, b).ratio() > 0.75


def _content_words(text: str) -> list[str]:
    words = [clean_word(w) for w in text.split()]
    return [w for w in words if len(w) >= 4 and w.replace("-", "").isalpha()]


def cloze(text: str, pool: list[str]) -> dict | None:
    """Question de secours, sans LLM : retrouver le mot le plus important du passage."""
    words = sorted(_content_words(text), key=lambda w: word_cost(w)[2], reverse=True)
    if not words:
        return None
    right, inside = words[0], {w.casefold() for w in _content_words(text)}
    others = {w.casefold(): w for w in pool if len(w) >= 4 and w.casefold() not in inside}
    near = sorted(others.values(), key=lambda w: abs(word_cost(w)[2] - word_cost(right)[2]))
    if len(near) < 3:
        return None
    blank = re.sub(rf"(?<!\w){re.escape(right)}(?!\w)", "_____", text)
    if len(blank) > 260:                              # garder la partie autour du mot retiré
        i = blank.index("_____")
        blank = "… " + blank[max(0, i - 120): i + 120].strip() + " …"
    return _shuffled(f"Quel mot manque ? « {blank} »", right, near[:3])


async def prepare(points: Points, chosen: list[dict], context_of, wait_s: float | None = None) -> None:
    """Prépare les questions manquantes. context_of(point) -> (texte autour, mots du document).
    Une question de secours est remplacée dès que le LLM répond. wait_s : attente maximale quand le
    lecteur est devant l'écran."""
    async def one(p: dict):
        around, pool = context_of(p)
        try:
            q = await asyncio.wait_for(ask_llm(p["title"] or "", p["text"], around, p.get("term"),
                                               avoid=p.get("avoid")), wait_s)
            p["question"] = {**q, "by": "llm"}
        except (llm.HelpError, TimeoutError):
            if not p["question"]:
                q = cloze(p["text"], pool)
                p["question"] = {**q, "by": "secours"} if q else None
    await asyncio.gather(*(one(p) for p in chosen if not p["question"] or p["question"]["by"] != "llm"))
    points.profile.save()


# ---------------------------------------------------------------- fin de séance
def label(point: dict) -> str:
    """Intitulé court : le terme, le titre pour une diapo entière, sinon les premiers mots du passage."""
    if point.get("term"):
        return f"« {point['term']} »"
    if point.get("slide"):
        return point["title"]
    words = point["text"].lstrip("•▪■–- ").split()
    return " ".join(words[:9]) + (" …" if len(words) > 9 else "")
