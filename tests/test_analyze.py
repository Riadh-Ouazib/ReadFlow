"""Outil d'analyse : les séances d'étude ne se mélangent pas à l'évaluation ; les révisions sont suivies."""
import json

from tools.analyze import analyze, by_situation, review_progress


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
