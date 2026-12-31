"""Lecture des données PoTeC (experiences/hmm/potec.py), sur un petit faux corpus."""
import pytest

from experiences.hmm import potec
from server.document import word_cost

WORDS = [("Das", 1, 1), ("Zyklotron", 1, 1), ("steht", 1, 1), ("dort.", 1, 1),
         ("Ionen", 2, 2), ("fliegen", 2, 2), ("sehr", 2, 2), ("schnell", 2, 2), ("im", 2, 2), ("Kreis.", 2, 2)]


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "word_features").mkdir()
    (tmp_path / "scanpaths").mkdir()
    head = "word_with_punct\tword_index_in_text\tsent_index_in_text\tis_expert_technical_term"
    rows = [f"{w}\t{i + 1}\t{s}\t{int(w == 'Zyklotron')}" for i, (w, s, _) in enumerate(WORDS)]
    (tmp_path / "word_features/word_features_p0.tsv").write_text("\n".join([head, *rows]), encoding="utf-8")
    return tmp_path


def scan(folder, path, reader=0, trial=1, disc=1, level=1, acc=(1, 1, 1)):
    """path : [(mot, durée)]"""
    head = ("reader_id\ttext_id\ttrial\tword_index_in_text\tline\tfixation_duration\treader_discipline_numeric"
            "\ttext_domain_numeric\tlevel_of_studies_numeric\tacc_tq_1\tacc_tq_2\tacc_tq_3")
    rows = [f"{reader}\tp0\t{trial}\t{w}\t{WORDS[w - 1][2]}\t{d}\t{disc}\t1\t{level}\t" + "\t".join(map(str, acc))
            for w, d in path]
    (folder / f"scanpaths/reader{reader}_p0_scanpath.tsv").write_text("\n".join([head, *rows]), encoding="utf-8")


def test_text_becomes_a_readflow_document(folder):
    scan(folder, [(w, 200) for w in range(1, 11)])
    doc = potec.load_texts(folder)["p0"]
    assert [len(s["words"]) for s in doc["sentences"].values()] == [4, 6]
    assert doc["sentences"]["s0"]["expert_terms"] == 1 and doc["sentences"]["s1"]["expert_terms"] == 0
    assert doc["words"]["w1"]["cost"] == word_cost("Zyklotron", "de")[2] > word_cost("Zyklotron")[2] - 1
    assert (doc["words"]["w0"]["line"], doc["words"]["w9"]["line"]) == (1, 2)


def test_moves_follow_the_same_rules_as_the_browser(folder):
    scan(folder, [(1, 200), (4, 200), (5, 200), (7, 200), (5, 200), (5, 200), (2, 200)])
    doc = potec.load_texts(folder)["p0"]
    moves = potec.moves(doc, [0, 3, 4, 6, 4, 4, 1])
    assert moves == ["first", "forward", "sweep", "forward", "regression", "refix", "regression"]


def test_a_sentence_left_then_read_again_counts_as_a_return(folder):
    first = [(w, 200) for w in range(1, 5)]
    leave = [(w, 200) for w in range(5, 9)]
    scan(folder, first + leave + [(2, 300), (3, 300), (4, 300)] + [(9, 200), (10, 200)])
    r = potec.read_trials(folder)[0]
    s0 = {x["sid"]: x for x in r["exits"]}["s0"]
    assert s0["returned"] is True
    scan(folder, first + leave + [(2, 300)] + [(9, 200), (10, 200)])                      # un seul coup d'œil
    assert potec.read_trials(folder)[0]["exits"][0]["returned"] is False
    scan(folder, first + leave + [(8, 6000), (8, 6000)] + [(2, 300), (3, 300), (4, 300)] + [(9, 200)] * 3)
    assert potec.read_trials(folder)[0]["exits"][0]["returned"] is False                  # trop tard : plus de 10 s


def test_windows_describe_only_their_own_moment(folder):
    slow = [(1, 700), (1, 700), (1, 700), (1, 700)]
    scan(folder, slow + [(2, 200), (3, 200), (4, 200)])
    w = potec.read_trials(folder)[0]["windows"]
    assert len(w) == 2 and w[0]["sid"] == w[1]["sid"] == "s0"
    assert w[0]["obs"][0] < w[1]["obs"][0]                # n'avance pas, puis avance
    assert w[0]["obs"][2] == 1 and w[1]["obs"][2] == 0    # fixations longues seulement dans la première


def test_expert_and_outsider_are_told_apart(folder):
    path = [(w, 200) for w in range(1, 11)]
    scan(folder, path, reader=0, disc=1, level=1)
    scan(folder, path, reader=1, disc=0, level=1)
    scan(folder, path, reader=2, disc=1, level=0, acc=("", 1, 1))
    kinds = {r["reader"]: (r["kind"], r["correct"]) for r in potec.read_trials(folder)}
    assert kinds == {"0": ("expert", 3), "1": ("autre", 3), "2": ("débutant", None)}
