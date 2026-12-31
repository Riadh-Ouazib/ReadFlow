"""Étape 2 : un espace par cours. Ce qui est propre à un cours ne se mélange pas avec les autres."""
import asyncio
import json

import pytest
from fastapi import HTTPException

from server import main
from server.courses import DEMO, UNSORTED, CourseStore
from server.pdf_import import UploadStore
from server.profile import Profile
from server.session import Session
from server.document import load_document
from tests.test_adaptation import DOC, read_sentence
from tests.test_pdf_import import course_pdf, post_pdf


def run(c):
    return asyncio.run(c)


@pytest.fixture
def app(tmp_path, monkeypatch):
    up = tmp_path / "uploads"
    monkeypatch.setattr(main, "UPLOADS_DIR", up)
    monkeypatch.setattr(main, "uploads", UploadStore(up))
    monkeypatch.setattr(main, "courses", main.CourseStore(up / "courses" / "courses.json"))
    monkeypatch.setattr(main, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(main, "LOGS_DIR", tmp_path / "logs")
    return tmp_path


def add_pdf(course=None, pages=3):
    d = post_pdf(course_pdf(pages))
    return main.import_save({"draft": d["draft"], "title": d["title"], "markdown": d["markdown"], "course": course})


def ids():
    return [c["id"] for c in main.list_courses("riadh")]


# ---------- créer, renommer, supprimer ----------
def test_create_and_rename_a_course(app):
    c = main.create_course({"name": "  IA-ADAPT "})
    assert c["name"] == "IA-ADAPT" and c["id"] == "ia-adapt"
    main.rename_course(c["id"], {"name": "Interaction adaptative"})
    assert [x["name"] for x in main.list_courses("riadh") if x["id"] == c["id"]] == ["Interaction adaptative"]


@pytest.mark.parametrize("name", ["", "   ", "ia-adapt", "Démonstration"])
def test_empty_or_existing_names_are_refused(app, name):
    main.create_course({"name": "IA-ADAPT"})
    with pytest.raises(HTTPException) as e:
        main.create_course({"name": name})
    assert e.value.status_code == 400


def test_two_courses_with_the_same_slug_stay_distinct(app):
    a, b = main.create_course({"name": "C++"}), main.create_course({"name": "C"})
    assert a["id"] != b["id"]


def test_demo_course_holds_the_project_texts_and_cannot_be_deleted(app):
    demo = main.get_course(DEMO, "riadh")
    assert {d["id"] for d in demo["documents"]} == {"article_attention", "cours_descente_gradient",
                                                       "cours_memoire_oubli", "etude_datation", "etude_photosynthese",
                                                       "etude_politique_monetaire"}
    with pytest.raises(HTTPException):
        main.delete_course(DEMO)
    with pytest.raises(HTTPException):
        main.rename_course(DEMO, {"name": "x"})


def test_deleting_a_course_removes_its_pdfs_and_its_profile_data_only(app):
    c, other = main.create_course({"name": "A"}), main.create_course({"name": "B"})
    meta = add_pdf(c["id"])
    p = Profile("riadh", main.PROFILES_DIR, course=c["id"])
    p._learn_term("slip"); p.save()
    Profile("riadh", main.PROFILES_DIR, course=other["id"])._learn_term("guess")
    main.delete_course(c["id"])
    assert c["id"] not in ids() and other["id"] in ids()
    assert main.doc_path(meta["parts"][0]) is None
    data = json.loads((main.PROFILES_DIR / "riadh.json").read_text())
    assert c["id"] not in data["courses"] and data["courses"][other["id"]]["terms"]


# ---------- ranger les PDF ----------
def test_pdf_is_filed_in_its_course_and_can_be_moved(app):
    a, b = main.create_course({"name": "A"}), main.create_course({"name": "B"})
    meta = add_pdf(a["id"])
    assert [d["id"] for d in main.get_course(a["id"], "riadh")["documents"]] == [meta["id"]]
    main.move_document(meta["parts"][0], {"course": b["id"]})
    assert main.get_course(a["id"], "riadh")["documents"] == []
    assert [d["id"] for d in main.get_course(b["id"], "riadh")["documents"]] == [meta["id"]]
    with pytest.raises(HTTPException):
        main.move_document(meta["id"], {"course": "inconnu"})
    with pytest.raises(HTTPException):
        main.move_document("article_attention", {"course": b["id"]})


def test_old_imports_without_course_are_kept_in_unsorted(app):
    assert UNSORTED not in ids()                     # rien à ranger : on n'affiche pas ce cours
    meta = add_pdf()
    assert UNSORTED in ids()
    assert main.get_course(UNSORTED, "riadh")["documents"][0]["id"] == meta["id"]


def test_reimport_says_where_the_pdf_already_is(app):
    a = main.create_course({"name": "A"})
    add_pdf(a["id"])
    again = post_pdf(course_pdf(3))
    assert again["existing"]["course"] == a["id"] and again["existing"]["course_name"] == "A"


# ---------- profil : commun ou propre au cours ----------
def test_terms_and_level_belong_to_a_course_but_preferences_are_shared(tmp_path):
    a, b = Profile("u", tmp_path, course="a"), Profile("u", tmp_path, course="b")
    a.edit({"level": "avance", "detail": 2})
    a.on_outcome("terme", "definition", "accept", None, term="slip")
    assert a.knows("slip") and not b.knows("slip")
    assert (a.level, b.level) == ("avance", "intermediaire")
    assert b.detail == 2 and b.data["help_by_situation"]["terme"]["definition"]["a"] == 4.0


def test_two_open_views_of_a_profile_never_overwrite_each_other(tmp_path):
    session_view, page_view = Profile("u", tmp_path, course="a"), Profile("u", tmp_path, course="a")
    page_view.edit({"level": "avance"})
    session_view.on_offer(); session_view.save()
    assert json.loads((tmp_path / "u.json").read_text())["courses"]["a"]["level"] == "avance"


def test_profile_changed_on_disk_is_read_again(tmp_path):
    Profile("u", tmp_path).save()
    data = json.loads((tmp_path / "u.json").read_text())
    data["detail"] = 0
    (tmp_path / "u.json").write_text(json.dumps(data) + " ")
    assert Profile("u", tmp_path).detail == 0


def test_old_profile_terms_are_found_in_the_demo_course(tmp_path):
    (tmp_path / "u.json").write_text(json.dumps({"user": "u", "terms": {"gradient": 0.9}}))
    assert Profile("u", tmp_path, course=DEMO).knows("gradient")
    assert not Profile("u", tmp_path, course="autre").knows("gradient")


def test_reset_keeps_the_place_in_each_course(tmp_path):
    p = Profile("u", tmp_path, course="a")
    p.on_position("doc1", "doc1", seen=3, total=10)
    p.edit({"detail": 2}); p.edit({"reset": True})
    assert p.detail == 1 and p.course_data["progress"]["doc1"]["seen"] == 3


# ---------- reprendre ----------
def test_course_page_shows_where_the_reader_stopped(app):
    c = main.create_course({"name": "A"})
    meta = add_pdf(c["id"])
    part = meta["parts"][0]

    async def send(m):
        pass
    s = Session("riadh", load_document(main.doc_path(part)), "adaptatif", send, main.PROFILES_DIR,
                main.LOGS_DIR, course=c["id"], group=meta["id"])
    first = list(s.doc["sentences"])[0]
    run(read_sentence(s, first))
    s.close()
    page = main.get_course(c["id"], "riadh")
    assert page["last"] == part
    prog = page["documents"][0]["parts"][0]["progress"]
    assert prog["seen"] == len(s.doc["sentences"][first]["words"]) and prog["total"] == len(s.doc["words"])


def test_course_level_can_be_changed_from_its_page(app):
    c = main.create_course({"name": "A"})
    main.set_course_level(c["id"], {"user": "riadh", "level": "debutant"})
    assert main.get_course(c["id"], "riadh")["level"] == "debutant"


def test_courses_created_at_the_same_time_are_all_kept(tmp_path):
    """Deux requêtes simultanées (double-clic, deux onglets) : ni erreur, ni cours perdu."""
    from concurrent.futures import ThreadPoolExecutor
    store = CourseStore(tmp_path / "courses" / "courses.json")
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda i: store.create(f"Cours {i}"), range(40)))
    assert sorted(c["id"] for c in store.all()) == sorted(c["id"] for c in made) and len(made) == 40


def test_a_profile_saved_at_the_same_time_stays_readable(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    p = Profile("u", tmp_path)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: p.save(), range(40)))
    assert json.loads((tmp_path / "u.json").read_text(encoding="utf-8"))["user"] == "u"
