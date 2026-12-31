"""Aide selon la situation : le regard, le texte et le lecteur disent ensemble pourquoi il bloque."""
import asyncio
import json
from pathlib import Path

import pytest

from server.difficulty import ReaderState
from server.document import load_document
from server.profile import Profile
from server.session import Session
from server.situation import HELPS, LABELS, diagnose, explain

ATTENTION = Path("documents/article_attention.md")
GRADIENT = Path("documents/cours_descente_gradient.md")
SOFTMAX = "s5"       # « Ces scores sont divisés […] puis transformés en poids par une fonction softmax. »


def reader(doc, knows=lambda t: False, level="intermediaire"):
    return ReaderState(doc, knows=knows, level=level)


def read(state, sid, ms=220, words=None):
    for w in words or state.doc["sentences"][sid]["words"]:
        state.on_fixation(w, ms, "forward")


@pytest.fixture
def doc():
    return load_document(ATTENTION)


def word(doc, sid, start):
    return next(w for w in doc["sentences"][sid]["words"] if doc["words"][w]["text"].startswith(start))


# ---------------------------------------------------------------- pourquoi le lecteur bloque
def test_time_on_a_rare_unknown_word_means_an_unknown_term(doc):
    st = reader(doc)
    read(st, SOFTMAX)
    st.on_fixation(word(doc, SOFTMAX, "softmax"), 2400, "forward")
    d = diagnose(st, SOFTMAX)
    assert d["name"] == "terme" and d["points"]["terme"] == 3
    assert d["target"]["level"] == "word" and doc["words"][d["target"]["word_id"]]["text"] == "softmax."


def test_going_back_to_the_previous_sentence_means_a_lost_link(doc):
    """Même phrase, autre regard : la cause change."""
    st = reader(doc)
    read(st, "s4"), read(st, SOFTMAX)
    st.on_fixation(doc["sentences"]["s4"]["words"][3], 220, "regression")
    read(st, SOFTMAX)
    d = diagnose(st, SOFTMAX)
    assert d["name"] == "lien" and d["points"]["lien"] == 3
    assert d["target"] == {"level": "sentence", "sent_id": SOFTMAX, "para_id": "p1", "word_id": None}


def test_a_known_term_is_not_the_cause(doc):
    st = reader(doc, knows=lambda t: t == "softmax")
    read(st, SOFTMAX)
    st.on_fixation(word(doc, SOFTMAX, "softmax"), 2400, "forward")
    assert diagnose(st, SOFTMAX)["points"]["terme"] == 0


def test_a_tool_word_is_never_the_term_to_define():
    """« ensuite » est un peu moins courant que « donc », mais on ne propose pas de le définir."""
    d = load_document(Path("documents/etude_photosynthese.md"))
    st = reader(d)
    sid = next(s for s, x in d["sentences"].items() if x["text"].startswith("La chlorophylle doit ensuite"))
    read(st, sid)
    st.on_fixation(word(d, sid, "ensuite"), 2400, "forward")
    clues = diagnose(st, sid)["clues"]
    assert clues["stare"] is None and clues["word"] == "chlorophylle"      # le vrai terme rare de la phrase


def test_a_common_noun_can_still_be_the_term_to_define(doc):
    """« poids » est courant, mais il a ici un sens technique."""
    st = reader(doc)
    read(st, SOFTMAX)
    st.on_fixation(word(doc, SOFTMAX, "poids"), 2400, "forward")
    assert diagnose(st, SOFTMAX)["clues"]["stare"] == word(doc, SOFTMAX, "poids")


def test_rereading_inside_a_sentence_means_a_hard_sentence(doc):
    st = reader(doc)
    sid = "s7"                                   # « La normalisation […] n'est pas un détail. »
    for _ in range(3):
        read(st, sid)
    assert diagnose(st, sid)["name"] == "phrase"


def test_long_fixations_in_several_places_on_a_formula_mean_an_abstract_idea():
    d = load_document(GRADIENT)
    st = reader(d, knows=lambda t: True)
    sid = "s10"                                  # θ ← θ − η ∇J(θ)
    read(st, sid)
    for w in d["sentences"][sid]["words"][18:26:2]:
        st.on_fixation(w, 900, "forward")
    assert diagnose(st, sid)["name"] == "idee"


def test_reading_twice_at_a_normal_pace_points_to_no_word(doc):
    """Les mots longs et rares prennent plus de temps : c'est attendu, ce ne sont pas des arrêts."""
    st = reader(doc)
    for _ in range(3):
        for w in doc["sentences"][SOFTMAX]["words"]:
            st.on_fixation(w, 230 * doc["words"][w]["cost"], "forward")
    assert st.focus_words(SOFTMAX) == [] and diagnose(st, SOFTMAX)["points"]["idee"] == 0


def test_a_word_stands_out_even_when_the_sentence_is_reread(doc):
    """C'est la part du temps EN TROP qui compte, pas la part du temps total."""
    st = reader(doc)
    for _ in range(2):
        for w in doc["sentences"][SOFTMAX]["words"]:
            st.on_fixation(w, 230 * doc["words"][w]["cost"], "forward")
    st.on_fixation(word(doc, SOFTMAX, "softmax"), 2400, "regression")
    assert diagnose(st, SOFTMAX)["clues"]["stare"] == word(doc, SOFTMAX, "softmax")


def test_a_second_hard_sentence_points_to_the_whole_paragraph(doc):
    st = reader(doc, knows=lambda t: True)
    st.mark_offered("s3")
    read(st, "s4"), read(st, "s4")
    d = diagnose(st, "s4")
    assert d["name"] == "passage" and d["target"]["level"] == "paragraph"


def test_no_clue_at_all_falls_back_on_the_sentence(doc):
    assert diagnose(reader(doc, knows=lambda t: True), "s3")["name"] == "phrase"


def test_two_equal_causes_are_both_reported(doc):
    st = reader(doc)
    read(st, SOFTMAX), read(st, SOFTMAX)         # une relecture (1 point) et un terme rare inconnu (1 point)
    d = diagnose(st, SOFTMAX)
    assert {d["name"], d["other"]["name"]} == {"terme", "phrase"}


def test_the_reason_is_a_plain_sentence(doc):
    st = reader(doc)
    read(st, SOFTMAX)
    st.on_fixation(word(doc, SOFTMAX, "softmax"), 2400, "forward")
    assert explain(diagnose(st, SOFTMAX)) == "Vous avez passé du temps sur « softmax », un terme rare."


def test_every_situation_has_a_label_and_a_first_help():
    assert set(HELPS) == set(LABELS)
    for helps in HELPS.values():
        b = [a / (a + b) for a, b in helps.values()]
        assert b == sorted(b, reverse=True) and b[0] > b[1]


# ---------------------------------------------------------------- le texte compte dans la probabilité
def test_same_gaze_but_an_unknown_rare_term_raises_the_probability(doc, tmp_path):
    detector = Profile("a", tmp_path).detector
    scores = []
    for knows in (lambda t: True, lambda t: False):
        st = reader(doc, knows=knows)
        read(st, SOFTMAX), read(st, SOFTMAX)
        scores.append(st.score(SOFTMAX, detector)[0])
    assert scores[1] > scores[0] + 0.1


# ---------------------------------------------------------------- ce qui aide CE lecteur dans CETTE situation
def test_refusals_change_the_help_only_in_that_situation(tmp_path):
    p = Profile("a", tmp_path)
    assert p.best_help("terme") == "definition"
    for _ in range(2):
        p.on_outcome("terme", "definition", "reject", None)
    assert p.best_help("terme") == "exemple"
    assert p.best_help("phrase") == "reformulation" and p.benefit("idee", "exemple") == 0.6


def test_a_disabled_help_is_never_chosen(tmp_path):
    p = Profile("a", tmp_path)
    p.edit({"disabled": ["definition"]})
    assert p.best_help("terme") == "exemple"
    p.edit({"disabled": ["definition", "exemple", "explication"]})
    assert p.best_help("terme") is None


def test_at_first_a_help_needs_a_seventy_percent_probability(tmp_path):
    p = Profile("a", tmp_path)
    assert p.cost / p.benefit("terme", "definition") == pytest.approx(0.70, abs=0.005)


def test_old_profiles_are_converted(tmp_path):
    (tmp_path / "old.json").write_text(json.dumps(
        {"user": "old", "interrupt_cost": 0.35, "help_prefs": {"definition": {"a": 9, "b": 1}},
         "detector": {"bias": -2.0, "w_time": 1.5, "w_reg": 0.9, "w_long": 0.6}}))
    p = Profile("old", tmp_path)
    assert p.cost == pytest.approx(0.42) and "help_prefs" not in p.data
    assert p.detector["bias"] == -2.0 and p.detector["w_term"] > 0
    p.save()
    assert Profile("old", tmp_path).cost == pytest.approx(0.42)      # une seule fois


# ---------------------------------------------------------------- dans une séance
def make(tmp_path, path=ATTENTION, mode="adaptatif"):
    sent = []

    async def send(m):
        sent.append(m)
    s = Session("sim", load_document(path), mode, send, tmp_path / "p", tmp_path / "l")
    return s, sent


async def fixate(s, wid, dur=220, move="forward"):
    await s.handle({"type": "fixation", "word_id": wid, "dur": dur, "move": move})


async def fluent(s, *sids):
    for sid in sids:
        for w in s.doc["sentences"][sid]["words"]:
            await fixate(s, w)


async def stuck_on_softmax(s):
    await fluent(s, "s0", "s1", "s2", "s3", "s4", SOFTMAX)
    w = word(s.doc, SOFTMAX, "softmax")
    await fixate(s, s.doc["sentences"][SOFTMAX]["words"][10], 300, "regression")
    for _ in range(4):
        await fixate(s, w, 900)
    await fixate(s, s.doc["sentences"]["s6"]["words"][0])


def of(sent, kind):
    return [m for m in sent if m["type"] == kind]


def log(s):
    return [json.loads(x) for x in s.log_path.read_text().splitlines()]


def test_offer_says_which_help_for_what_and_why(tmp_path):
    s, sent = make(tmp_path)
    asyncio.run(stuck_on_softmax(s))
    o = of(sent, "help_offer")[0]
    assert (o["kind"], o["term"], o["situation"]) == ("definition", "softmax", "terme")
    assert "softmax" in o["why"]


def test_the_rule_uses_the_benefit_of_the_help_that_is_offered(tmp_path):
    """Avant, la règle prenait le meilleur B, puis le type était tiré au sort."""
    s, sent = make(tmp_path)
    helps = s.profile.data["help_by_situation"]["terme"]
    helps["definition"], helps["exemple"] = {"a": 1, "b": 9}, {"a": 1, "b": 9}
    asyncio.run(stuck_on_softmax(s))
    assert of(sent, "help_offer") == []                 # aucune aide n'a fait ses preuves dans cette situation
    s.profile.data["help_by_situation"]["terme"]["exemple"] = {"a": 9, "b": 1}
    s2, sent2 = make(tmp_path)
    asyncio.run(stuck_on_softmax(s2))
    assert of(sent2, "help_offer")[0]["kind"] == "exemple"
    pending = next(e for e in log(s2) if e["event"] == "pending")
    assert pending["benefit"] == 0.9 and pending["kind"] == "exemple"


def test_answering_teaches_the_pair_situation_reader(tmp_path):
    s, sent = make(tmp_path)

    async def run():
        await stuck_on_softmax(s)
        await s.handle({"type": "help_response", "help_id": of(sent, "help_offer")[0]["help_id"], "action": "reject"})
    asyncio.run(run())
    assert s.profile.benefit("terme", "definition") == 0.5
    assert s.profile.benefit("phrase", "reformulation") == 0.6


def test_with_two_likely_causes_the_reader_chooses(tmp_path):
    s, sent = make(tmp_path)

    async def run():
        await fluent(s, "s0", "s1", "s2", "s3", "s4", SOFTMAX)
        s.settings["cost"] = 0.2                 # une seule relecture suffit dans ce test
        await fluent(s, SOFTMAX)
        await fixate(s, s.doc["sentences"]["s6"]["words"][0])
        o = of(sent, "help_offer")[0]
        assert {o["kind"], o["other"]["kind"]} == {"definition", "reformulation"}
        await s.handle({"type": "help_response", "help_id": o["help_id"], "action": "accept", "other": True})
        return o
    o = asyncio.run(run())
    shown = of(sent, "help_content")[0]
    assert shown["kind"] == o["other"]["kind"]
    s.profile.save()
    assert s.profile.benefit(o["other"]["situation"], o["other"]["kind"]) > 0.6
    assert s.profile.benefit(o["situation"], o["kind"]) == 0.6              # pas un refus : l'autre cause était la bonne


def test_a_reminder_gives_the_previous_sentence_to_the_llm(tmp_path, monkeypatch):
    import server.session as session
    s, sent = make(tmp_path)
    seen = {}

    async def fake(kind, title, text, context, *a, **k):
        seen.update(kind=kind, text=text, context=context)
        return "ok"
    monkeypatch.setattr(session, "generate_help", fake)
    asyncio.run(s.handle({"type": "manual_help", "sent_id": SOFTMAX, "kind": "rappel"}))
    assert seen["kind"] == "rappel" and "pertinence d'une position j" in seen["context"]


def test_request_model_is_logged_but_does_not_decide(tmp_path):
    s, sent = make(tmp_path)
    s.requests.p["n_pos"] = 50
    asyncio.run(stuck_on_softmax(s))
    pending = next(e for e in log(s) if e["event"] == "pending")
    assert pending["difficulty"] == pending["p_diff"] and "p_req" in pending


def test_clicking_the_hint_gives_the_help_without_an_offer_bubble(tmp_path):
    s, sent = make(tmp_path)

    async def run():
        await fluent(s, "s0", "s1", "s2", "s3", "s4", SOFTMAX)
        await fixate(s, s.doc["sentences"][SOFTMAX]["words"][10], 300, "regression")
        for _ in range(4):
            await fixate(s, word(s.doc, SOFTMAX, "softmax"), 900)
        await s.handle({"type": "hint_click", "sent_id": SOFTMAX})
    asyncio.run(run())
    assert of(sent, "help_offer") == []
    shown = of(sent, "help_content")[0]
    assert shown["kind"] == "definition" and "softmax" in shown["why"]      # la raison reste visible avec l'aide
