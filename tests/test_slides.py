"""Étape 3 : lire la vraie diapo. Les PDF sont fabriqués ici (aucune diapo d'enseignant dans le dépôt)."""
import asyncio
import json

import pytest

from server import llm, main
from server.courses import DEMO  # noqa: F401  (le cours de démonstration reste en mode texte)
from server.difficulty import ReaderState
from server.pdf_import import PdfError
from server.session import Session
from server.slides import extract_slides, looks_like_slides, render_page, slides_document
from tests.test_courses import app, run  # noqa: F401  (fixture)
from tests.test_pdf_import import course_pdf, post_pdf

W, H = 720, 540


def deck(pages, crop=None) -> bytes:
    """pages = [[élément, ...], ...] ; éléments :
        ("t", x, y_haut, taille, texte)  texte          ("r", x, y_haut, texte)  texte tourné de 90°
        ("dot", x, y)                    petite puce    ("img", x, y, l, h)      image
        ("rule", x, y, l)                trait horizontal"""
    def esc(t):
        return "".join(chr(c) if 32 <= c < 127 and chr(c) not in "()\\" else f"\\{c:03o}" for c in t.encode("cp1252"))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 "
            "/Filter /ASCIIHexDecode /Length 3 >>\nstream\nC0>\nendstream"]
    kids = []
    for items in pages:
        s = ""
        for it in items:
            if it[0] == "t":
                s += f"BT /F1 {it[3]} Tf {it[1]} {H - it[2]} Td ({esc(it[4])}) Tj ET\n"
            elif it[0] == "r":
                s += f"BT /F1 10 Tf 0 1 -1 0 {it[1]} {H - it[2]} Tm ({esc(it[3])}) Tj ET\n"
            elif it[0] == "dot":
                s += f"{it[1]} {H - it[2]} 5 5 re f\n"
            elif it[0] == "rule":
                s += f"{it[1]} {H - it[2]} m {it[1] + it[3]} {H - it[2]} l S\n"
            else:
                s += f"q {it[3]} 0 0 {it[4]} {it[1]} {H - it[2] - it[4]} cm /Im1 Do Q\n"
        objs.append(f"<< /Length {len(s.encode('latin-1'))} >>\nstream\n{s}endstream")
        box = f"/CropBox [{' '.join(map(str, crop))}] " if crop else ""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] {box}/Resources << /Font << /F1 3 0 R >> "
                    f"/XObject << /Im1 4 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def slide(n, title, *lines):
    return [("t", 40, 50, 28, title), *[("t", 60, 120 + 40 * i, 16, x) for i, x in enumerate(lines)],
            ("t", 40, 525, 9, "Cours de test"), ("t", 330, 525, 9, "Septembre 2026"), ("t", 670, 525, 9, f"{n} / 5")]


BASIC = [slide(1, "Suivre un apprenant", "Le modèle estime ce que l'apprenant sait", "Chaque réponse met à jour le modèle"),
         slide(2, "Les paramètres", "La chance mesure une bonne réponse au hasard", "L'étourderie mesure une erreur malgré tout"),
         [("img", 100, 100, 500, 350), ("t", 670, 525, 9, "3 / 5"), ("t", 40, 525, 9, "Cours de test"),
          ("t", 330, 525, 9, "Septembre 2026")],
         slide(4, "Un exemple", "On observe trois réponses de suite", "La probabilité monte puis redescend"),
         slide(5, "Conclusion", "Le modèle reste simple à expliquer", "Il demande peu de données")]


def texts(page):
    return [" ".join(w["text"] for w in b["words"]) for b in page["blocks"]]


# ---------- extraction ----------
def test_slides_are_recognised():
    assert looks_like_slides(deck(BASIC)) is True
    assert looks_like_slides(course_pdf(3)) is False


def test_each_page_becomes_a_slide_with_its_title_and_blocks():
    d = extract_slides(deck(BASIC))
    assert [p["title"] for p in d["pages"]] == ["Suivre un apprenant", "Les paramètres", None, "Un exemple", "Conclusion"]
    assert texts(d["pages"][0]) == ["Suivre un apprenant", "Le modèle estime ce que l'apprenant sait",
                                    "Chaque réponse met à jour le modèle"]
    assert d["title"] == "Suivre un apprenant"


def test_repeated_footers_and_page_numbers_are_ignored():
    everything = " ".join(t for p in extract_slides(deck(BASIC))["pages"] for t in texts(p))
    assert "Cours de test" not in everything and "Septembre" not in everything and "/ 5" not in everything


def test_slide_without_text_is_kept_empty():
    assert extract_slides(deck(BASIC))["pages"][2]["blocks"] == []


def test_wrapped_line_stays_in_its_bullet_and_each_bullet_is_a_block():
    page = [("t", 40, 50, 28, "Puces"),
            ("t", 60, 120, 16, "• Première idée qui continue"), ("t", 74, 139, 16, "sur la ligne suivante"),
            ("t", 60, 158, 16, "• Deuxième idée"),
            ("dot", 60, 178), ("t", 74, 177, 16, "Idée avec une puce dessinée"),
            ("dot", 60, 197), ("t", 74, 196, 16, "Autre puce dessinée")]
    assert texts(extract_slides(deck([page]))["pages"][0])[1:] == [
        "• Première idée qui continue sur la ligne suivante", "• Deuxième idée",
        "Idée avec une puce dessinée", "Autre puce dessinée"]


def test_list_without_visible_bullets_is_split_into_items():
    """Beamer dessine ses puces d'une façon que le PDF ne montre pas : seule la mise en page aide."""
    page = [("t", 40, 50, 28, "Boucle courte"),
            ("t", 60, 120, 16, "Principe : une adaptation en temps réel, à partir des traces du lecteur, en"),
            ("t", 60, 139, 16, "quelques secondes"),
            ("t", 60, 158, 16, "Exemples :"),
            ("t", 90, 177, 14, "Défilement automatique du texte"),
            ("t", 90, 194, 14, "Mise en évidence des zones regardées ;"),
            ("t", 90, 211, 14, "piloter avec le regard"),
            ("t", 60, 230, 16, "Limites")]
    assert texts(extract_slides(deck([page]))["pages"][0])[1:] == [
        "Principe : une adaptation en temps réel, à partir des traces du lecteur, en quelques secondes",
        "Exemples :", "Défilement automatique du texte", "Mise en évidence des zones regardées ;",
        "piloter avec le regard", "Limites"]


def test_table_cells_stay_separate_but_a_fraction_stays_whole():
    table = [("rule", 50, 130, 600), ("t", 60, 146, 16, "Temporalité"), ("t", 300, 146, 16, "Immédiate"),
             ("rule", 50, 151, 600), ("t", 60, 167, 16, "Avantages"), ("t", 300, 167, 16, "Réactive")]
    got = texts(extract_slides(deck([[("t", 40, 50, 28, "Tableau"), *table]]))["pages"][0])
    assert {"Temporalité", "Immédiate", "Avantages", "Réactive"} <= set(got)
    fraction = [("t", 300, 146, 16, "TP + TN"), ("rule", 292, 151, 68), ("t", 295, 167, 16, "total vu")]
    got = texts(extract_slides(deck([[("t", 40, 50, 28, "Mesure"), *fraction]]))["pages"][0])
    assert "TP + TN total vu" in got


def test_document_title_comes_from_the_cover_and_symbols_are_not_titles():
    cover = [("t", 200, 250, 40, "Modèles utilisateur"), ("t", 250, 300, 16, "Une enseignante")]
    odd = [("t", 40, 50, 28, "()"), ("t", 60, 120, 16, "Un texte normal sur cette diapo de test")]
    d = extract_slides(deck([cover, odd, odd]))
    assert d["title"] == "Modèles utilisateur" and d["pages"][1]["title"] is None


def test_two_columns_are_not_mixed():
    page = [("t", 40, 50, 28, "Deux colonnes"),
            *[("t", 40, 120 + 19 * i, 16, f"progressivement à gauche la phrase va {i} et") for i in range(3)],
            *[("t", 370, 120 + 19 * i, 16, f"progressivement à droite une autre va {i} et") for i in range(3)]]
    assert texts(extract_slides(deck([page]))["pages"][0])[1:] == [
        " ".join(f"progressivement à gauche la phrase va {i} et" for i in range(3)),
        " ".join(f"progressivement à droite une autre va {i} et" for i in range(3))]


def test_picture_caption_is_separated_from_the_text_beside_it():
    # « observation » finit juste avant l'image, la légende commence dans l'image, à la même hauteur
    page = [("t", 40, 50, 28, "Le schéma"), ("img", 330, 200, 300, 200),
            ("t", 60, 300, 16, "Le noeud du bas est une observation"), ("t", 334, 300, 16, "Figure du modèle"),
            ("t", 60, 460, 16, "Une phrase sous le schéma qui traverse toute la largeur de la diapo")]
    got = texts(extract_slides(deck([page]))["pages"][0])
    assert "Figure du modèle" in got and "Le noeud du bas est une observation" in got
    assert "Une phrase sous le schéma qui traverse toute la largeur de la diapo" in got


def test_rotated_text_is_ignored():
    page = [("t", 40, 50, 28, "Axe"), ("t", 60, 120, 16, "Un texte normal"), ("r", 30, 400, "axe vertical")]
    assert "vertical" not in " ".join(texts(extract_slides(deck([page]))["pages"][0]))


def test_long_block_is_cut_at_sentence_ends():
    lines = ["mots avant la fin. Puis une phrase qui commence au milieu de la ligne et"] * 6
    page = [("t", 40, 50, 28, "Long"), *[("t", 60, 120 + 19 * i, 16, x) for i, x in enumerate(lines)],
            ("t", 60, 120 + 19 * 6, 16, "se termine.")]
    blocks = texts(extract_slides(deck([page]))["pages"][0])[1:]
    assert len(blocks) == 3 and all(len(b.split()) <= 45 and b.endswith(".") for b in blocks)


@pytest.mark.parametrize("crop", [None, (20, 30, 700, 520)])
def test_word_boxes_match_the_rendered_picture(tmp_path, crop):
    """Les mots invisibles doivent tomber pile sur les mots de l'image."""
    from PIL import Image
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(deck([[("t", 60, 200, 24, "Bonjour")]], crop=crop))
    x, y, w, h = extract_slides(pdf.read_bytes())["pages"][0]["blocks"][0]["words"][0]["box"]
    render_page(pdf, 1, tmp_path / "a.webp")
    im = Image.open(tmp_path / "a.webp").convert("L")
    ink = im.point(lambda v: 255 if v < 128 else 0).getbbox()          # rectangle des pixels foncés
    left, top, right, bottom = (100 * ink[0] / im.width, 100 * ink[1] / im.height,
                                100 * ink[2] / im.width, 100 * ink[3] / im.height)
    assert x - 1 <= left and right <= x + w + 1 and right - left > 0.9 * w
    assert y - 1 <= top and bottom <= y + h + 1


def test_scanned_or_broken_files_are_refused():
    with pytest.raises(PdfError, match="Aucun texte"):
        extract_slides(deck([[("img", 0, 0, 700, 500)]] * 3))
    with pytest.raises(PdfError):
        extract_slides(b"%PDF-1.4 cass\xe9")


# ---------- document ----------
@pytest.fixture
def doc():
    return slides_document("cours", "Cours", extract_slides(deck(BASIC)))


def test_slide_is_a_paragraph_and_block_is_a_sentence(doc):
    assert doc["display"] == "diapos" and len(doc["paragraphs"]) == 5
    first = doc["blocks"][0]
    assert first["type"] == "slide" and first["page"] == 1
    sid = first["sentences"][1]["id"]
    assert doc["sentences"][sid]["para"] == first["id"]
    assert doc["words"][doc["sentences"][sid]["words"][0]]["cost"] > 0
    assert len(first["sentences"][1]["words"][0]["box"]) == 4


def test_titles_and_tiny_blocks_never_trigger_automatic_help(doc):
    auto = {s["text"]: s["auto"] for s in doc["sentences"].values()}
    assert auto["Les paramètres"] is False and auto["On observe trois réponses de suite"] is True


def test_jump_between_blocks_is_not_a_regression(doc):
    st = ReaderState(doc)
    a, b = [s["id"] for s in doc["blocks"][0]["sentences"]][1:3]
    st.on_fixation(doc["sentences"][b]["words"][3], 200, "forward")
    st.on_fixation(doc["sentences"][a]["words"][0], 200, "jump")
    assert st.stats[a].regressions == 0
    st.on_fixation(doc["sentences"][a]["words"][4], 200, "forward")
    st.on_fixation(doc["sentences"][a]["words"][0], 200, "regression")
    assert st.stats[a].regressions == 1


# ---------- séance sur des diapos ----------
def slide_session(tmp_path, doc, **kw):
    sent = []

    async def send(m):
        sent.append(m)
    return Session("u", doc, "adaptatif", send, tmp_path / "p", tmp_path / "l", course="c", **kw), sent


async def struggle(s, sid):
    for _ in range(3):
        for w in s.doc["sentences"][sid]["words"]:
            await s.handle({"type": "fixation", "word_id": w, "dur": 420, "move": "regression"})


def test_title_block_gets_no_offer_but_a_text_block_does(tmp_path, doc, monkeypatch):
    s, sent = slide_session(tmp_path, doc)
    s.settings.update({"warmup": 0, "pending": 0, "min_baseline": 0})
    title, text = [x["id"] for x in doc["blocks"][1]["sentences"]][:2]
    run(struggle(s, title))
    assert not [m for m in sent if m["type"] == "help_hint"]
    run(struggle(s, text))
    assert [m for m in sent if m["type"] == "help_hint"]


def test_changing_page_is_logged_and_remembered(tmp_path, doc):
    s, _ = slide_session(tmp_path, doc)
    run(s.handle({"type": "page", "page": 1}))
    run(s.handle({"type": "page", "page": 2, "dur_ms": 5200}))
    s.close()
    ev = [json.loads(x) for x in open(s.log_path)]
    assert [(e["page"], e["prev"]) for e in ev if e["event"] == "page"] == [(1, None), (2, 1)]
    assert ev[0]["display"] == "diapos"
    prog = s.profile.course_data["progress"]["cours"]
    assert (prog["seen"], prog["total"], prog["page"]) == (2, 5, 2)


def test_help_here_on_a_picture_slide_explains_the_limit(tmp_path, doc):
    s, sent = slide_session(tmp_path, doc)
    run(s.handle({"type": "fixation", "word_id": "w0", "dur": 200}))
    run(s.handle({"type": "page", "page": 3}))
    run(s.handle({"type": "manual_help", "here": True}))
    assert "image" in [m for m in sent if m["type"] == "notice"][0]["text"]
    assert not [m for m in sent if m["type"] == "help_content"]


def test_help_here_without_gaze_covers_the_whole_slide(tmp_path, doc):
    s, sent = slide_session(tmp_path, doc)
    run(s.handle({"type": "page", "page": 2}))
    run(s.handle({"type": "manual_help", "here": True}))
    target = [m for m in sent if m["type"] == "help_content"][0]["target"]
    assert target["level"] == "paragraph" and target["para_id"] == doc["blocks"][1]["id"]


def test_llm_context_is_the_slide_not_the_whole_course(tmp_path, doc, monkeypatch):
    s, _ = slide_session(tmp_path, doc)
    sid = doc["blocks"][1]["sentences"][2]["id"]
    monkeypatch.setattr(llm, "ECO", True)
    assert s._context(sid) == "Les paramètres. La chance mesure une bonne réponse au hasard"
    monkeypatch.setattr(llm, "ECO", False)
    ctx = s._context(sid)
    assert "Les paramètres" in ctx and "La chance" in ctx and "Suivre un apprenant" not in ctx


# ---------- import et changement d'affichage ----------
def add_deck(course=None, **kw):
    d = post_pdf(deck(BASIC), "diapos.pdf")
    return d, main.import_save({"draft": d["draft"], "title": d["title"], "course": course, **kw})


def test_import_proposes_slides_and_saves_them_without_text_review(app):
    d, meta = add_deck()
    assert d["display"] == "diapos" and d["pages"] == 5 and d["empty_pages"] == 1
    got = main.get_document(meta["id"])
    assert got["display"] == "diapos" and got["n_pages"] == 5 and got["blocks"][0]["page"] == 1
    assert main.get_course("sans-cours", "u")["documents"][0]["display"] == "diapos"


def test_display_can_be_switched_both_ways_and_corrected_text_is_kept(app):
    _, meta = add_deck()
    text = main.set_display(meta["id"], {"display": "texte"})
    assert main.get_document(text["parts"][0])["display"] == "texte"
    path = main.UPLOADS_DIR / f"{text['parts'][0]}.md"
    path.write_text(path.read_text() + "\nPhrase ajoutée à la main.\n")
    main.set_display(meta["id"], {"display": "diapos"})
    assert main.get_document(meta["id"])["display"] == "diapos"
    main.set_display(meta["id"], {"display": "texte"})
    assert "ajoutée à la main" in path.read_text()


def test_written_pdf_can_be_shown_as_pages_too(app):
    d = post_pdf(course_pdf(3))
    assert d["display"] == "texte"
    meta = main.import_save({"draft": d["draft"], "title": d["title"], "markdown": d["markdown"]})
    main.set_display(meta["id"], {"display": "diapos"})
    assert main.get_document(meta["id"])["n_pages"] == 3


def test_page_picture_is_made_once_and_checked(app):
    _, meta = add_deck()
    r = asyncio.run(main.slide_image(meta["id"], 2))
    first = r.path
    stamp = first.stat().st_mtime_ns
    assert first.stat().st_size > 500
    assert asyncio.run(main.slide_image(meta["id"], 2)).path.stat().st_mtime_ns == stamp
    for bad in (0, 6):
        with pytest.raises(main.HTTPException):
            asyncio.run(main.slide_image(meta["id"], bad))
    with pytest.raises(main.HTTPException):
        asyncio.run(main.slide_image("../secret", 1))


def test_deleting_slides_leaves_no_file(app):
    _, meta = add_deck()
    asyncio.run(main.slide_image(meta["id"], 1))
    main.delete_document(meta["id"])
    left = [p.name for p in main.UPLOADS_DIR.rglob("*") if p.is_file() and p.name != "courses.json"]
    assert left == []


def test_turning_the_page_forgets_a_pending_help(tmp_path, doc):
    """Proposer une aide sur la diapo d'avant, déjà quittée, serait incompréhensible."""
    s, sent = slide_session(tmp_path, doc)
    s.settings.update({"warmup": 0, "pending": 60, "min_baseline": 0})
    sid = doc["blocks"][1]["sentences"][1]["id"]
    run(struggle(s, sid))
    assert s.pending["sid"] == sid
    run(s.handle({"type": "page", "page": 4}))
    run(s.handle({"type": "fixation", "word_id": doc["blocks"][3]["sentences"][1]["words"][0]["id"], "dur": 200}))
    assert not [m for m in sent if m["type"] == "help_offer"]
    assert {"type": "hint_clear", "sent_id": sid} in sent
