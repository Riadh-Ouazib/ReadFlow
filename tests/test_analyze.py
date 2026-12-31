"""Outil d'analyse : les séances d'étude ne se mélangent pas à l'évaluation ; les révisions sont suivies."""
import json

from tools.analyze import analyze, by_situation, paired, review_progress


def write(path, events):
    path.write_text("\n".join(json.dumps({"t": i, **e}) for i, e in enumerate(events)), encoding="utf-8")
    return path


def test_new_columns_and_old_logs(tmp_path):
    new = analyze(write(tmp_path / "a.jsonl", [
        {"event": "start", "user": "u", "doc": "d", "mode": "adaptatif", "usage": "cours", "course": "ia-adapt",
         "display": "diapos", "gaze_source": "mouse"},
        {"event": "mark", "on": True}, {"event": "mark", "on": True}, {"event": "mark", "on": False},
        {"event": "hint_shown", "latency_ms": 20}, {"event": "hint_shown", "latency_ms": 40},
        {"event": "response", "action": "ignore", "seen": False}, {"event": "response", "action": "ignore"},
        {"event": "end", "progress": 0.5}]))
    assert (new["usage"], new["cours"], new["affichage"], new["regard"]) == ("cours", "ia-adapt", "diapos", "mouse")
    assert (new["marques"], new["latence_indice_ms"], new["ignorees"], new["non_vues"]) == (1, 30, 1, 1)
    old = analyze(write(tmp_path / "b.jsonl", [{"event": "start", "user": "u", "doc": "d", "mode": "manuel"}]))
    assert (old["usage"], old["affichage"]) == ("evaluation", "texte")


def test_review_progress_counts_right_answers_by_try(tmp_path):
    ans = lambda pid, ok: {"event": "review_answer", "id": pid, "correct": ok}  # noqa: E731
    f = write(tmp_path / "u_ia-adapt_revision_1.jsonl", [
        {"event": "review_shown", "id": "a"}, ans("a", False), ans("b", True), ans("a", True), ans("b", True)])
    assert analyze(f) is None
    assert review_progress([f]) == {1: (1, 2), 2: (2, 2)}


def test_help_is_counted_by_situation(tmp_path):
    offer = lambda i, s, other=None: {"event": "offer", "help_id": i, "situation": s, "kind": "k", "other": other, "target": {"sent_id": i}}  # noqa: E731
    f = write(tmp_path / "a.jsonl", [
        {"event": "start", "user": "u", "doc": "d", "mode": "adaptatif"},
        offer("a", "terme"), {"event": "response", "help_id": "a", "action": "accept", "situation": "terme"},
        {"event": "resolution", "help_id": "a", "situation": "terme", "resolved": True},
        offer("b", "terme", other={"situation": "phrase"}),
        {"event": "response", "help_id": "b", "action": "accept", "other": True, "situation": "phrase"},
        offer("c", "lien"), {"event": "response", "help_id": "c", "action": "reject", "situation": "lien"},
        {"event": "prompt_response", "kind": "survol", "action": "accept"},
        {"event": "prompt_response", "kind": "survol", "action": "reject"}])
    row = analyze(f)
    assert (row["deux_boutons"], row["survols"], row["survols_acceptes"]) == (1, 2, 1)
    assert by_situation([f]) == {"terme": {"offres": 1, "acceptees": 1, "efficaces": 1},
                                 "phrase": {"offres": 1, "acceptees": 1, "efficaces": 0},
                                 "lien": {"offres": 1, "acceptees": 0, "efficaces": 0}}


def test_workload_is_the_five_nasa_items_even_in_old_logs(tmp_path):
    """Les anciens journaux mettaient notre question sur la gêne dans la moyenne : on la recalcule."""
    r = analyze(write(tmp_path / "a.jsonl", [
        {"event": "start", "user": "u", "doc": "d", "mode": "adaptatif"},
        {"event": "questionnaire", "tlx": {"mental": 40, "effort": 20, "interruption": 90}, "tlx_raw": 50}]))
    assert (r["tlx"], r["gene"]) == (30, 90)


def test_paired_difference_uses_each_reader_as_their_own_reference():
    row = lambda who, cond, quiz, usage="evaluation": {"participant": who, "condition": cond, "quiz": quiz, "usage": usage}  # noqa: E731
    rows = [row("P1", "adaptatif", 0.8), row("P1", "manuel", 0.6), row("P2", "adaptatif", 0.6), row("P2", "manuel", 0.6),
            row("P3", "adaptatif", 0.9), row("P3", "manuel", 0.5),
            row("P4", "adaptatif", 0.1), row("P5", "adaptatif", None), row("P5", "manuel", 0.5),   # paires incomplètes
            row("P6", "adaptatif", 0.0, "cours"), row("P6", "manuel", 1.0, "cours")]                # hors évaluation
    r = paired(rows, "quiz", "adaptatif", "manuel")
    assert r["n"] == 3 and abs(r["diff"] - 0.2) < 1e-9
    # écart-type des différences 0.2 ; t(2) = 4.303 : 0.2 ± 4.303 × 0.2 / √3
    assert abs(r["low"] - (0.2 - 0.4969)) < 1e-3 and abs(r["high"] - (0.2 + 0.4969)) < 1e-3
    assert abs(r["dz"] - 1.0) < 1e-9
    assert paired(rows[:2], "quiz", "adaptatif", "manuel") is None      # une seule paire : pas d'intervalle
