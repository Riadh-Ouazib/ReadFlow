"""Rythme de la séance : passage survolé, repère de reprise, pause choisie, une interruption à la fois."""
import asyncio
import json
from pathlib import Path

import pytest

from server.document import load_document
from server.profile import Profile
from server.review import Points
from server.session import Session
from server.slides import extract_slides, slides_document
from tests.test_slides import deck, slide

DENSE = ["La rétropropagation calcule le gradient de la fonction de coût", "Le discriminant sépare les gaussiennes dans",
         "l'espace latent des représentations apprises", "La régularisation pénalise les coefficients trop élevés du modèle"]
PLAIN = ["Le chat dort sur le grand lit de la maison", "La petite fille joue dans le jardin avec son frère",
         "Il fait très beau dehors et tout le monde est content", "On va manger dans une heure avec les enfants"]
PAGES = [slide(1, "Apprendre", *DENSE), slide(2, "Une journée", *PLAIN), slide(3, "Encore", *DENSE[::-1]),
         slide(4, "Court", "Une rétropropagation"), slide(5, "Fin", *PLAIN[::-1])]


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path, mode="adaptatif", course="c", doc=None, **kw):
    sent, clock = [], Clock()

    async def send(m):
        sent.append(m)
    doc = doc or slides_document("cours", "Cours", extract_slides(deck(PAGES)))
    s = Session("u", doc, mode, send, tmp_path / "p", tmp_path / "l", course=course, clock=clock, **kw)
    return s, sent, clock


def of(sent, kind):
    return [m for m in sent if m["type"] == kind]


def prompts(sent, kind):
    return [m for m in of(sent, "prompt") if m["kind"] == kind]


async def show(s, page):
    await s.handle({"type": "page", "page": page})


async def look(s, clock, words, dur=250):
    for w in words:
        clock.t += dur / 1000 + 0.02
        await s.handle({"type": "fixation", "word_id": w, "dur": dur, "move": "forward"})


def page_words(s, page):
    return [w for sid in s.doc["paragraphs"][f"p{page - 1}"]["sentences"] for w in s.doc["sentences"][sid]["words"]]


async def skim(s, clock, page, seconds=3.2):
    """La diapo reste affichée quelques secondes, avec quelques regards seulement."""
    await show(s, page)
    words = page_words(s, page)[2:6]
    await look(s, clock, words, dur=1000 * seconds / len(words) - 20)


# ---------------------------------------------------------------- passage survolé
def test_a_slide_read_too_fast_is_offered_for_review(tmp_path):
    s, sent, clock = make(tmp_path)
    asyncio.run(_skim_then_leave(s, clock))
    p = prompts(sent, "survol")
    assert len(p) == 1 and p[0]["page"] == 1 and p[0]["title"] == "Apprendre"


async def _skim_then_leave(s, clock, page=1, to=2):
    await skim(s, clock, page)
    await show(s, to)


@pytest.mark.parametrize("case", ["lue", "facile", "courte", "trop bref", "regard perdu", "déjà vue", "marquée", "manuel", "démo"])
def test_when_a_fast_slide_is_not_offered(tmp_path, case):
    s, sent, clock = make(tmp_path, mode="manuel" if case == "manuel" else "adaptatif", course="demo" if case == "démo" else "c")

    async def run():
        if case == "lue":
            await show(s, 1)
            await look(s, clock, page_words(s, 1))
        elif case in ("facile", "courte"):           # rien de rare, ou presque pas de texte
            await skim(s, clock, 2 if case == "facile" else 4)
        elif case == "trop bref":
            await skim(s, clock, 1, seconds=1)
        elif case == "regard perdu":
            await show(s, 1)
            await look(s, clock, page_words(s, 1)[:3])
            clock.t += 30
        elif case == "déjà vue":
            await show(s, 1)
            await look(s, clock, page_words(s, 1))
            await show(s, 5)
            await skim(s, clock, 1)
        else:
            await skim(s, clock, 1)
            if case == "marquée":
                await s.handle({"type": "mark", "sent_id": s.state.current_sent})
        await show(s, 5)
    asyncio.run(run())
    assert prompts(sent, "survol") == []


def test_yes_creates_a_review_point_and_teaches_that_the_signal_is_useful(tmp_path):
    s, sent, clock = make(tmp_path)
    before = s.profile.skim_benefit

    async def run():
        await _skim_then_leave(s, clock)
        await s.handle({"type": "prompt_response", "kind": "survol", "action": "accept"})
    asyncio.run(run())
    point = Points(s.profile).active()[0]
    assert point["source"] == "survol" and point["page"] == 1
    assert s.profile.skim_benefit > before
    assert of(sent, "marked")[0]["para_id"] == "p0"


def test_two_refusals_make_the_signal_rarer(tmp_path):
    s, sent, clock = make(tmp_path)

    async def run():
        for page in (1, 3):
            await _skim_then_leave(s, clock, page, 2)
            await s.handle({"type": "prompt_response", "kind": "survol", "action": "reject"})
    asyncio.run(run())
    assert s.profile.skim_benefit == pytest.approx(2 / 6)
    assert [c for c in s._candidates() if c["source"] == "survol"] == []      # refusé : pas reproposé à la fin


def test_an_ignored_slide_waits_unchecked_in_the_final_list(tmp_path):
    s, sent, clock = make(tmp_path)

    async def run():
        await _skim_then_leave(s, clock)
        await s.handle({"type": "prompt_response", "kind": "survol", "action": "ignore"})
        await s.handle({"type": "finish"})
        points = of(sent, "summary")[0]["points"]
        assert [(p["source"], p["checked"], p["page"]) for p in points] == [("survol", False, 1)]
        await s.handle({"type": "save_points", "keep": [points[0]["key"]]})
    asyncio.run(run())
    assert Points(s.profile).active()[0]["source"] == "survol" and s.profile.skim_benefit == pytest.approx(3 / 5)


def test_the_next_session_quiz_tells_if_skimming_was_justified(tmp_path):
    """Boucle longue : question ratée = le signal était utile ; réussie = le lecteur savait déjà."""
    points = Points(Profile("u", tmp_path, course="c"))
    data = {"doc": "d", "group": "d", "page": 2, "title": "T", "source": "survol"}
    a, b = points.add({**data, "text": "un"}), points.add({**data, "text": "deux"})
    points.answer(a["id"], False)
    assert points.profile.skim_benefit == pytest.approx(3 / 5)
    points.answer(a["id"], True)                               # seule la première réponse compte
    assert points.profile.skim_benefit == pytest.approx(3 / 5)
    points.answer(b["id"], True)
    assert points.profile.skim_benefit == pytest.approx(3 / 6)


def test_a_paragraph_of_a_plain_text_can_be_skimmed_too(tmp_path):
    doc = load_document(Path("documents/article_attention.md"))
    s, sent, clock = make(tmp_path, doc=doc)
    first, second = [[w for sid in p["sentences"] for w in doc["sentences"][sid]["words"]] for p in list(doc["paragraphs"].values())[:2]]

    async def run():
        await look(s, clock, first[:40:8], dur=900)
        await look(s, clock, second[:3])
        assert prompts(sent, "survol") == []                   # un coup d'œil plus bas ne suffit pas
        await look(s, clock, second[3:8])
    asyncio.run(run())
    assert len(prompts(sent, "survol")) == 1


# ---------------------------------------------------------------- repère de reprise
def test_marker_after_a_long_absence_shows_where_the_reader_was(tmp_path):
    s, sent, clock = make(tmp_path)

    async def run():
        await show(s, 1)
        await look(s, clock, page_words(s, 1)[:6])
        await s.handle({"type": "gaze_gap", "dur_ms": 3000})
        assert of(sent, "resume_marker") == []
        await s.handle({"type": "gaze_gap", "dur_ms": 9000})
    asyncio.run(run())
    m = of(sent, "resume_marker")[0]
    assert m["word_id"] == page_words(s, 1)[5] and m["sent_id"] == s.doc["words"][m["word_id"]]["sent"]


@pytest.mark.parametrize("useful", [True, False])
def test_the_delay_of_the_marker_is_learned(tmp_path, useful):
    s, sent, clock = make(tmp_path)
    before = s.profile.data["marker_after_s"]

    async def run():
        await show(s, 1)
        words = page_words(s, 1)
        await look(s, clock, words[:4])
        await s.handle({"type": "gaze_gap", "dur_ms": 9000})
        await look(s, clock, words[3:7] if useful else words[-4:])
    asyncio.run(run())
    after = s.profile.data["marker_after_s"]
    assert after < before if useful else after > before


def test_no_marker_without_adaptation(tmp_path):
    s, sent, clock = make(tmp_path, mode="controle")

    async def run():
        await show(s, 1)
        await look(s, clock, page_words(s, 1)[:6])
        await s.handle({"type": "gaze_gap", "dur_ms": 20000})
    asyncio.run(run())
    assert of(sent, "resume_marker") == []


# ---------------------------------------------------------------- pause choisie
async def read_for(s, clock, minutes, page):
    await show(s, page)
    await look(s, clock, page_words(s, page))
    clock.t += 60 * minutes


def test_pause_is_off_by_default_and_comes_only_at_a_page_change(tmp_path):
    s, sent, clock = make(tmp_path)
    asyncio.run(read_for(s, clock, 60, 1)), asyncio.run(show(s, 2))
    assert prompts(sent, "pause") == []
    s, sent, clock = make(tmp_path, settings={"pause": 25})

    async def run():
        await read_for(s, clock, 26, 1)
        await look(s, clock, page_words(s, 1)[:5])
        assert prompts(sent, "pause") == []                    # on n'interrompt pas au milieu d'une diapo
        await show(s, 2)
    asyncio.run(run())
    assert prompts(sent, "pause")[0]["minutes"] == 25


def test_after_a_pause_the_clock_restarts_and_the_place_is_shown(tmp_path):
    s, sent, clock = make(tmp_path, settings={"pause": 25})

    async def run():
        await read_for(s, clock, 26, 1)
        await show(s, 2)
        await look(s, clock, page_words(s, 2)[:3])
        await s.handle({"type": "prompt_response", "kind": "pause", "action": "accept"})
        clock.t += 600
        await s.handle({"type": "resume"})
        assert of(sent, "resume_marker")[0]["word_id"] == page_words(s, 2)[2]
        await show(s, 3)
    asyncio.run(run())
    assert len(prompts(sent, "pause")) == 1                    # 10 minutes de pause ne comptent pas


def test_postponing_twice_suggests_a_longer_rhythm_kept_in_the_profile(tmp_path):
    s, sent, clock = make(tmp_path, settings={"pause": 25})

    async def run():
        await read_for(s, clock, 26, 1)
        for page in (2, 3, 5):
            await show(s, page)
            await s.handle({"type": "prompt_response", "kind": "pause", "action": "reject"})
            await read_for(s, clock, 6, page)
        await show(s, 1)
        last = prompts(sent, "pause")[-1]
        assert [p["suggest"] for p in prompts(sent, "pause")][:3] == [None, None, 35] and last["suggest"] == 35
        await s.handle({"type": "prompt_response", "kind": "pause", "action": "longer"})
    asyncio.run(run())
    assert s.profile.data["pause_min"] == 35 and s.cfg("pause") == 35


# ---------------------------------------------------------------- une seule interruption à la fois
def test_skimmed_slide_goes_before_the_pause_and_only_one_question_is_shown(tmp_path):
    s, sent, clock = make(tmp_path, settings={"pause": 1})

    async def run():
        clock.t += 120
        await _skim_then_leave(s, clock)
        assert [m["kind"] for m in of(sent, "prompt")] == ["survol"]
        await show(s, 3)                                       # question toujours affichée
        assert len(of(sent, "prompt")) == 1
        await s.handle({"type": "prompt_response", "kind": "survol", "action": "reject"})
        await show(s, 5)
    asyncio.run(run())
    assert [m["kind"] for m in of(sent, "prompt")] == ["survol", "pause"]


def test_a_help_offer_replaces_a_waiting_question(tmp_path):
    s, sent, clock = make(tmp_path, debug=True)

    async def run():
        await _skim_then_leave(s, clock)
        await look(s, clock, page_words(s, 2)[:3])
        await s.handle({"type": "force_difficulty"})
        clock.t += 10
        await look(s, clock, page_words(s, 2)[3:4])
    asyncio.run(run())
    kinds = [m["type"] for m in sent]
    assert kinds.index("prompt_close") < kinds.index("help_offer")
    assert s.pacing.prompt is None and s.pacing.skimmed["p0"]["answer"] == "ignore"


def test_nothing_is_said_about_the_state_of_mind_of_the_reader(tmp_path):
    """Le système décrit des faits (« lue vite »), jamais l'attention ou l'émotion du lecteur."""
    s, sent, clock = make(tmp_path)
    asyncio.run(_skim_then_leave(s, clock))
    s.close()
    text = Path(s.log_path).read_text().lower() + json.dumps(sent, ensure_ascii=False).lower()
    assert not any(w in text for w in ("inattent", "décroch", "distrait", "ennui", "concentr"))
