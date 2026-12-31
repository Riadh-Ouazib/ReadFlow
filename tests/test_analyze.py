"""Outil d'analyse : les séances d'étude ne se mélangent pas à l'évaluation ; les révisions sont suivies."""
import json

from tools.analyze import analyze, review_progress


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
