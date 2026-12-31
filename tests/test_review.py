"""Étape 4 : ce qui a posé problème revient à la séance suivante, sous forme de QCM (boucle longue)."""
import asyncio
import json

import pytest

from server import llm, main, review
from server.profile import Profile
from server.review import Points, bkt, cloze, label, parse_question
from server.session import Session
from server.slides import extract_slides, slides_document
from tests.test_courses import app, run  # noqa: F401  (fixture)
from tests.test_slides import BASIC, add_deck, deck

GOOD = json.dumps({"question": "Que mesure la chance dans le modèle ?", "bonne": "Répondre juste au hasard",
                   "fausses": ["Oublier une notion", "Se tromper en sachant", "Apprendre entre deux essais"]})


def make_point(points, **kw):
    return points.add({"doc": "d", "group": "d", "page": 2, "title": "Les paramètres",
                       "text": "La chance mesure une bonne réponse au hasard", "source": "marque", **kw})


# ---------- BKT du cours ----------
def test_bkt_gives_the_values_of_the_course_example():
    """Diapos 59 à 61 : L0 = 0,2 ; T = 0,3 ; G = 0,2 ; S = 0,1 ; réponses juste puis fausse."""
    after, nxt = bkt(0.2, True, t=0.3, g=0.2, s=0.1)
    assert after == pytest.approx(0.529, abs=0.001)
    assert nxt == pytest.approx(0.671, abs=0.001)         # 0,529 + (1 − 0,529) × 0,3
    after2, _ = bkt(0.688, False, t=0.3, g=0.2, s=0.1)
    assert after2 == pytest.approx(0.216, abs=0.001)


def test_a_point_is_known_after_two_right_answers_in_a_row(tmp_path):
    points = Points(Profile("u", tmp_path, course="c"))
    pid = make_point(points)["id"]
    assert points.answer(pid, True)["known"] is False
    assert points.answer(pid, True)["known"] is True
    assert points.active() == []


def test_a_lucky_answer_after_errors_is_not_enough(tmp_path):
    points = Points(Profile("u", tmp_path, course="c"))
    pid = make_point(points)["id"]
    for correct in (False, False, True):
        r = points.answer(pid, correct)
    assert r["known"] is False and points.active()


# ---------- points ----------
def test_same_passage_makes_one_point_and_returns_if_marked_again(tmp_path):
    points = Points(Profile("u", tmp_path, course="c"))
    a = make_point(points)
    assert make_point(points, source="demande")["id"] == a["id"] and len(points.active()) == 1
    points.answer(a["id"], True); points.answer(a["id"], True)
    back = make_point(points)
    assert back["id"] == a["id"] and back["known"] is False and back["p"] == review.L0


def test_points_of_two_courses_never_mix(tmp_path):
    make_point(Points(Profile("u", tmp_path, course="a")))
    assert Points(Profile("u", tmp_path, course="b")).active() == []


def test_at_most_three_questions_the_least_known_first(tmp_path):
    points = Points(Profile("u", tmp_path, course="c"))
    ids = [make_point(points, text=f"passage numéro {i}")["id"] for i in range(5)]
    points.answer(ids[0], True, now=0)
    chosen = [p["id"] for p in points.choose(now=10 * 3600)]
    assert len(chosen) == 3 and ids[0] not in chosen


def test_a_point_just_asked_is_not_asked_again_at_once_unless_wanted(tmp_path):
    points = Points(Profile("u", tmp_path, course="c"))
    pid = make_point(points)["id"]
    assert [p["id"] for p in points.choose(now=1000)] == [pid]      # nouveau : dès la séance suivante
    points.answer(pid, False, now=1000)
    assert points.choose(now=1300) == []
    assert [p["id"] for p in points.choose(now=1300, manual=True)] == [pid]
    assert [p["id"] for p in points.choose(now=1000 + 2 * 3600)] == [pid]


# ---------- questions ----------
def test_question_is_checked_and_shuffled():
    q = parse_question("Voici :\n```json\n" + GOOD + "\n```")
    assert len(q["choices"]) == 4 and q["choices"][q["answer"]] == "Répondre juste au hasard"
    positions = {parse_question(GOOD)["answer"] for _ in range(40)}
    assert len(positions) > 1                              # la bonne réponse n'est pas toujours à la même place


@pytest.mark.parametrize("bad", [
    "pas de json", '{"question": "Quoi ?"}', '{"question": 3, "bonne": "a", "fausses": 4}',
    GOOD.replace("Oublier une notion", "répondre juste au hasard"),       # deux fois le même choix
    GOOD.replace('"Oublier une notion", ', ""), GOOD[:60]])
def test_badly_formed_questions_are_refused(bad):
    assert parse_question(bad) is None


def test_fallback_question_needs_no_llm():
    pool = "compétence apprentissage probabilité étourderie transition".split()
    q = cloze("La chance mesure une bonne réponse au hasard", pool)
    assert "_____" in q["q"] and len(set(q["choices"])) == 4
    word = q["choices"][q["answer"]]
    assert word not in q["q"] and word in "La chance mesure une bonne réponse au hasard"
    assert cloze("a = b", []) is None


# ---------- pendant la séance ----------
def slide_session(tmp_path, course="c", **kw):
    sent = []

    async def send(m):
        sent.append(m)
    doc = slides_document("cours", "Cours", extract_slides(deck(BASIC)))
    return Session("u", doc, "adaptatif", send, tmp_path / "profiles", tmp_path / "logs", course=course, **kw), sent


def active(tmp_path):
    return Points(Profile("u", tmp_path / "profiles", course="c")).active()


def test_marked_passage_is_saved_at_once_and_can_be_unmarked(tmp_path):
    s, sent = slide_session(tmp_path)
    sid = s.doc["blocks"][1]["sentences"][1]["id"]
    run(s.handle({"type": "mark", "sent_id": sid}))
    p = active(tmp_path)[0]
    assert (p["page"], p["title"], p["source"]) == (2, "Les paramètres", "marque")
    assert sent[-1] == {"type": "marked", "sent_id": sid, "para_id": None, "on": True}
    run(s.handle({"type": "mark", "sent_id": sid}))
    assert active(tmp_path) == [] and sent[-1]["on"] is False


def test_whole_slide_can_be_marked(tmp_path):
    s, _ = slide_session(tmp_path)
    run(s.handle({"type": "page", "page": 4}))
    run(s.handle({"type": "mark"}))
    assert active(tmp_path)[0]["page"] == 4 and "trois réponses" in active(tmp_path)[0]["text"]


def test_end_of_session_proposes_points_and_keeps_only_the_chosen_ones(tmp_path):
    s, sent = slide_session(tmp_path)
    a, b, c = [s.doc["blocks"][i]["sentences"][1]["id"] for i in (0, 1, 3)]

    async def go():
        await s.handle({"type": "mark", "sent_id": a})
        await s.handle({"type": "manual_help", "sent_id": b, "kind": "explication"})
        s.offers["x"] = {"help_id": "x", "kind": "exemple", "sid": c, "outcome": "accept", "difficulty": .8,
                         "features": {}, "t": 0,
                         "target": {"level": "sentence", "sent_id": c, "para_id": "p3", "word_id": None}}
        await s.handle({"type": "finish"})
    run(go())
    m = [x for x in sent if x["type"] == "summary"][0]
    assert [(p["source"], p["checked"]) for p in m["points"]] == [("marque", True), ("demande", True), ("aide", False)]
    assert m["tlx_raw"] is None
    run(s.handle({"type": "save_points", "keep": [m["points"][1]["key"], m["points"][2]["key"]]}))
    assert {p["source"] for p in active(tmp_path)} == {"demande", "aide"}     # la marque a été décochée
    assert sent[-1] == {"type": "points_saved", "count": 2}
    s.close()
    assert len(active(tmp_path)) == 2


def test_closing_the_tab_keeps_marked_and_requested_points(tmp_path):
    s, _ = slide_session(tmp_path)
    run(s.handle({"type": "manual_help", "sent_id": s.doc["blocks"][1]["sentences"][1]["id"], "kind": "exemple"}))
    s.close()
    assert [p["source"] for p in active(tmp_path)] == ["demande"]


def test_a_mark_teaches_the_detector_once_at_the_end(tmp_path):
    s, _ = slide_session(tmp_path)
    sid = s.doc["blocks"][1]["sentences"][1]["id"]
    before = dict(s.profile.detector)

    async def go():
        for w in s.doc["sentences"][sid]["words"]:
            await s.handle({"type": "fixation", "word_id": w, "dur": 400})
        await s.handle({"type": "mark", "sent_id": sid})
    run(go())
    assert s.profile.detector == before
    s.close()
    assert s.profile.detector["bias"] > before["bias"]


def test_demo_texts_create_no_review_point(tmp_path):
    s, sent = slide_session(tmp_path, course="demo")
    sid = s.doc["blocks"][1]["sentences"][1]["id"]
    run(s.handle({"type": "mark", "sent_id": sid}))
    run(s.handle({"type": "manual_help", "sent_id": sid, "kind": "exemple"}))
    run(s.handle({"type": "finish"}))
    s.close()
    assert "points" not in [m for m in sent if m["type"] == "summary"][0]
    assert s.profile.course_data["points"] == []


# ---------- séance suivante, par l'API ----------
@pytest.fixture
def course(app, monkeypatch):
    c = main.create_course({"name": "IA-ADAPT"})
    _, meta = add_deck(c["id"])
    p = Points(Profile("riadh", main.PROFILES_DIR, course=c["id"]))
    point = p.add({"doc": meta["id"], "group": meta["id"], "page": 2, "title": "Les paramètres",
                   "text": "La chance mesure une bonne réponse au hasard", "source": "marque"})
    return c["id"], point["id"]


def logged(app):
    return [json.loads(x) for f in (app / "logs").glob("*revision*.jsonl") for x in open(f)]


def test_review_asks_answers_and_updates_the_model(app, course):
    cid, pid = course
    r = run(main.start_review(cid, {"user": "riadh"}))
    q = r["questions"][0]
    assert q["id"] == pid and len(q["choices"]) == 4 and "answer" not in q
    stored = Points(Profile("riadh", main.PROFILES_DIR, course=cid)).get(pid)["question"]
    wrong = main.answer_review(pid, {"user": "riadh", "course": cid, "choice": (stored["answer"] + 1) % 4, "time_ms": 4200})
    assert wrong["correct"] is False and wrong["answer"] == stored["answer"]
    assert wrong["page"] == 2 and "hasard" in wrong["text"] and wrong["p_after"] < wrong["p_before"]
    ev = logged(app)
    assert [e["event"] for e in ev] == ["review_shown", "review_answer"]
    assert (ev[1]["correct"], ev[1]["time_ms"], ev[1]["course"]) == (False, 4200, cid)


def test_skipping_changes_nothing_in_the_model(app, course):
    cid, pid = course
    run(main.start_review(cid, {"user": "riadh"}))
    before = Points(Profile("riadh", main.PROFILES_DIR, course=cid)).get(pid)["p"]
    main.answer_review(pid, {"user": "riadh", "course": cid, "choice": None})
    assert Points(Profile("riadh", main.PROFILES_DIR, course=cid)).get(pid)["p"] == before
    assert logged(app)[-1]["event"] == "review_skip"


def test_course_page_lists_points_and_they_can_be_removed(app, course):
    cid, pid = course
    page = main.get_course(cid, "riadh")
    assert page["points"][0]["id"] == pid and page["points"][0]["page"] == 2
    assert [c["points"] for c in main.list_courses("riadh") if c["id"] == cid] == [1]
    main.remove_point(pid, user="riadh", course=cid)
    assert main.get_course(cid, "riadh")["points"] == []
    assert logged(app)[-1]["event"] == "point_removed"


def test_question_comes_from_the_llm_when_it_works(app, course, monkeypatch):
    cid, pid = course
    seen = []

    async def fake(title, text, context, term=None, avoid=None):
        seen.append((title, text, term))
        return parse_question(GOOD)
    monkeypatch.setattr(review, "ask_llm", fake)
    q = run(main.start_review(cid, {"user": "riadh"}))["questions"][0]
    assert q["q"].startswith("Que mesure") and len(seen) == 1
    run(main.start_review(cid, {"user": "riadh"}))
    assert len(seen) == 1                                   # déjà prête : pas payée deux fois
    run(main.redo_question(pid, {"user": "riadh", "course": cid}))
    assert len(seen) == 2


def test_llm_failure_gives_the_fallback_then_a_better_question_later(app, course, monkeypatch):
    cid, pid = course

    async def down(*a, **k):
        raise llm.HelpError("panne")
    monkeypatch.setattr(review, "ask_llm", down)
    q = run(main.start_review(cid, {"user": "riadh"}))["questions"][0]
    assert "_____" in q["q"]

    async def up(*a, **k):
        return parse_question(GOOD)
    monkeypatch.setattr(review, "ask_llm", up)
    run(main.prepare_questions("riadh", cid))
    assert Points(Profile("riadh", main.PROFILES_DIR, course=cid)).get(pid)["question"]["q"].startswith("Que mesure")


def test_review_help_explains_the_passage_or_says_it_failed(app, course, monkeypatch):
    cid, pid = course
    assert run(main.review_help(pid, {"user": "riadh", "course": cid}))["content"]

    async def down(*a, **k):
        raise llm.HelpError("Service saturé.")
    monkeypatch.setattr(main, "generate_help", down)
    with pytest.raises(main.HTTPException) as e:
        run(main.review_help(pid, {"user": "riadh", "course": cid}))
    assert e.value.status_code == 503 and "saturé" in e.value.detail


def test_unknown_point_is_a_clean_error(app, course):
    with pytest.raises(main.HTTPException) as e:
        main.answer_review("zzz", {"user": "riadh", "course": course[0], "choice": 0})
    assert e.value.status_code == 404


def test_second_question_on_a_point_is_a_different_one(app, course, monkeypatch):
    """Sinon, deux réponses justes prouveraient seulement que le QCM a été retenu."""
    cid, pid = course
    avoided = []

    async def fake(title, text, context, term=None, avoid=None):
        avoided.append(avoid)
        return parse_question(GOOD)
    monkeypatch.setattr(review, "ask_llm", fake)
    run(main.start_review(cid, {"user": "riadh"}))
    points = Points(Profile("riadh", main.PROFILES_DIR, course=cid))
    main.answer_review(pid, {"user": "riadh", "course": cid, "choice": points.get(pid)["question"]["answer"]})
    run(main.prepare_questions("riadh", cid))
    assert avoided == [None, "Que mesure la chance dans le modèle ?"]


def test_choices_change_place_between_two_reviews(app, course):
    cid, pid = course
    orders = set()
    for _ in range(12):
        q = run(main.start_review(cid, {"user": "riadh", "manual": True}))["questions"][0]
        stored = Points(Profile("riadh", main.PROFILES_DIR, course=cid)).get(pid)["question"]
        assert stored["choices"] == q["choices"]
        orders.add((tuple(q["choices"]), stored["choices"][stored["answer"]]))
    assert len(orders) > 1 and len({right for _, right in orders}) == 1


def test_the_same_question_again_is_refused(monkeypatch):
    """Un petit modèle repose souvent la même question malgré la consigne."""
    async def same(*a, **k):
        return GOOD
    monkeypatch.setattr(llm, "write_question", same)
    with pytest.raises(llm.HelpError):
        run(review.ask_llm("t", "x", "", avoid="Que mesure la « chance » dans ce modèle ?"))
    assert run(review.ask_llm("t", "x", "", avoid="Combien de paramètres le modèle a-t-il ?"))["q"]


def test_the_reader_never_waits_long_for_a_question(app, course, monkeypatch):
    """Le service met parfois plus de 10 s : la question de secours prend alors le relais."""
    cid, _ = course

    async def slow(*a, **k):
        await asyncio.sleep(5)
        return parse_question(GOOD)
    monkeypatch.setattr(review, "ask_llm", slow)
    monkeypatch.setattr(main, "REVIEW_WAIT_S", 0.05)
    q = run(asyncio.wait_for(main.start_review(cid, {"user": "riadh"}), 1))["questions"][0]
    assert "_____" in q["q"]


def test_marking_a_slide_title_keeps_the_whole_slide(tmp_path):
    """Une question sur un titre seul ne vérifierait rien."""
    s, sent = slide_session(tmp_path)
    run(s.handle({"type": "page", "page": 2}))
    title = s.doc["blocks"][1]["sentences"][0]["id"]
    run(s.handle({"type": "mark", "sent_id": title}))
    assert sent[-1]["para_id"] == "p1" and sent[-1]["sent_id"] is None
    assert len(active(tmp_path)[0]["text"]) > len(s.doc["sentences"][title]["text"])


@pytest.mark.parametrize("asked, shown", [
    ("Quel est l'avantage principal du BKT mentionné dans le passage ?", "Quel est l'avantage principal du BKT ?"),
    ("Quelle valeur obtient δ₂(R) selon le passage ?", "Quelle valeur obtient δ₂(R) ?"),
    ("Lequel décrit l'idée principale du passage ?", None)])
def test_a_question_must_stand_without_the_passage(asked, shown):
    q = parse_question(json.dumps({**json.loads(GOOD), "question": asked}))
    assert (q and q["q"]) == shown


def test_a_whole_slide_is_named_by_its_title(tmp_path):
    """Avant : « Les paramètres Les paramètres du modèle … »."""
    s, _ = slide_session(tmp_path)
    slide = s.doc["paragraphs"]["p1"]
    assert label(s.point_data("marque", None, "p1")) == "Les paramètres"
    assert label(s.point_data("marque", slide["sentences"][1], None)) != "Les paramètres"
