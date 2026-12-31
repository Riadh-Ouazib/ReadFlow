"""Tests : import de PDF (extraction, nettoyage, découpage, stockage, API).

Les PDF de test sont fabriqués ici, en Python pur (police Helvetica standard), pour
maîtriser exactement la mise en page : en-têtes, numéros de page, deux colonnes...
"""
import asyncio
import json

import pytest
from starlette.requests import Request

from server import main
from server.document import load_document
from server.pdf_import import PdfError, UploadStore, fix_accents, split_parts, to_markdown

W, H = 595, 842   # A4 en points


def make_pdf(pages: list[list[tuple[float, float, float, str]]]) -> bytes:
    """pages = [[(x, y_depuis_le_haut, taille, texte), ...], ...] -> PDF (texte en cp1252)."""
    def esc(t: str) -> str:
        b = t.encode("cp1252")
        return "".join(chr(c) if 32 <= c < 127 and chr(c) not in "()\\" else f"\\{c:03o}" for c in b)

    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for lines in pages:
        stream = "".join(f"BT /F1 {s} Tf {x} {H - y} Td ({esc(t)}) Tj ET\n" for x, y, s, t in lines)
        objs.append(f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}endstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


BODY = [
    "La descente de gradient ajuste les paramètres du modèle pas à pas pour",
    "réduire l'erreur. Le taux d'apprentissage fixe la taille de chaque pas et",
    "doit être choisi avec soin, car un pas trop grand fait diverger l'appren-",
    "tissage tandis qu'un pas trop petit le rend très lent.",
]


def course_pdf(n_pages=3) -> bytes:
    pages = []
    for k in range(n_pages):
        lines = [(60, 30, 8, "Cours d'optimisation - Master IA"), (520, 810, 8, f"{k + 1}")]
        y = 80
        if k == 0:
            lines.append((60, y, 22, "Introduction à l'optimisation")); y += 50
        lines.append((60, y, 15, f"{k + 1}. Section numéro {k + 1}")); y += 30
        for _ in range(3):
            for t in BODY:
                lines.append((60, y, 11, t)); y += 15
            y += 12
        pages.append(lines)
    return make_pdf(pages)


def two_column_pdf() -> bytes:
    left = ["Colonne gauche première phrase du texte.", "Elle continue ici sans interruption.",
            "Et se termine sur cette ligne finale."] * 5
    right = ["Colonne droite deuxième partie du texte.", "Elle se lit après la colonne gauche.",
             "Fin de la colonne droite ici même."] * 5
    lines = [(60, 60, 20, "Article à deux colonnes")]
    for i, (a, b) in enumerate(zip(left, right)):
        lines += [(50, 110 + 15 * i, 10, a), (320, 110 + 15 * i, 10, b)]
    return make_pdf([lines])


# ---------------------------------------------------------------- extraction
def test_course_structure_headers_and_hyphenation():
    r = to_markdown(course_pdf(), "cours.pdf")
    md = r["markdown"]
    assert r["title"] == "Introduction à l'optimisation" and r["pages"] == 3
    assert md.startswith("# Introduction à l'optimisation")
    assert "## 1. Section numéro 1" in md and "## 3. Section numéro 3" in md
    assert "Master IA" not in md                       # en-tête répété retiré
    assert "\n\n2\n" not in md and not md.rstrip().endswith("3")   # numéros de page retirés
    assert "apprentissage" in md and "appren-" not in md            # mot coupé recollé
    assert "paramètres" in md and "très" in md                      # accents conservés
    # le texte converti se charge comme un document normal
    doc = load_document_from(md)
    assert len(doc["sentences"]) >= 6 and doc["title"] == "Introduction à l'optimisation"


def load_document_from(md, tmp=None):
    import tempfile
    from pathlib import Path
    d = Path(tempfile.mkdtemp())
    (d / "x.md").write_text(md, encoding="utf-8")
    return load_document(d / "x.md")


def test_two_columns_are_read_in_order():
    md = to_markdown(two_column_pdf(), "a.pdf")["markdown"]
    assert md.index("Colonne gauche") < md.index("Colonne droite")
    assert "gauche première phrase du texte. Colonne droite" not in md   # pas de mélange ligne à ligne


def test_rejects_non_pdf_and_empty_pdf():
    with pytest.raises(PdfError):
        to_markdown(b"bonjour", "x.pdf")
    with pytest.raises(PdfError, match="scanné"):
        to_markdown(make_pdf([[(60, 60, 11, "Deux mots")]]), "scan.pdf")


def test_latex_detached_accents():
    assert fix_accents("Th´eorie de la d´ecision") == "Théorie de la décision"
    assert fix_accents("Universit ́e Paris") == "Université Paris"
    assert fix_accents("des ́elections") == "des élections"     # début du mot suivant
    assert fix_accents("Paris `a la fran¸caise") == "Paris à la française"
    assert fix_accents("code `x = 1`") == "code `x = 1`"


def test_long_document_is_split_at_sections():
    para = " ".join(["Une phrase assez ordinaire pour remplir le cours."] * 30)   # 240 mots
    md = "# Long cours\n\n" + "\n\n".join(f"## Chapitre {i}\n\n{para}\n\n{para}" for i in range(8))
    title, parts = split_parts(md)
    assert title == "Long cours" and 3 <= len(parts) <= 5
    assert all(p.startswith("## Chapitre") for p in parts)         # coupe aux frontières de section
    assert sum(p.count("## ") for p in parts) == 8
    short_title, short = split_parts("# Court\n\n" + para)
    assert len(short) == 1


# ---------------------------------------------------------------- stockage et API
def run(c):
    return asyncio.run(c)


def post_pdf(data: bytes, name="cours.pdf", force=False):
    scope = {"type": "http", "method": "POST", "path": "/api/import/pdf", "query_string": b"",
             "headers": [(b"content-length", str(len(data)).encode())]}

    async def receive():
        return {"type": "http.request", "body": data, "more_body": False}
    return run(main.import_pdf(Request(scope, receive), name=name, force=force))


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main, "uploads", UploadStore(tmp_path / "uploads"))
    return tmp_path / "uploads"


def test_import_save_reuse_and_delete(store):
    pdf = course_pdf()
    r = post_pdf(pdf)
    assert r["draft"] and "## 1. Section" in r["markdown"]

    meta = main.import_save({"draft": r["draft"], "title": "Mon cours", "markdown": r["markdown"]})
    doc_id = meta["parts"][0]
    assert (store / f"{doc_id}.md").exists() and (store / f"{meta['id']}.pdf").exists()
    listed = main.get_course("sans-cours")["documents"]          # importé sans cours : à ranger plus tard
    assert listed[0]["title"] == "Mon cours" and listed[0]["parts"][0]["id"] == doc_id
    assert main.get_document(doc_id)["title"] == "Mon cours"
    assert main.doc_path(doc_id) is not None

    # réimport du même fichier : retrouvé, PAS reconverti
    again = post_pdf(pdf)
    assert again["existing"]["id"] == meta["id"] and "markdown" not in again
    # reconversion demandée explicitement, puis enregistrement : remplace l'ancien
    redo = post_pdf(pdf, force=True)
    meta2 = main.import_save({"draft": redo["draft"], "title": "Mon cours v2", "markdown": redo["markdown"]})
    assert len(list(store.glob("*.json"))) == 1 and meta2["title"] == "Mon cours v2"

    main.delete_document(meta2["parts"][0])
    assert not list(store.glob("*.md")) and not list(store.glob("*.pdf"))


def test_edited_preview_is_what_gets_saved(store):
    r = post_pdf(course_pdf())
    edited = "## Partie choisie\n\n" + " ".join(["Texte corrigé par le lecteur avant la séance."] * 5)
    meta = main.import_save({"draft": r["draft"], "title": "Corrigé", "markdown": edited})
    text = (store / f"{meta['parts'][0]}.md").read_text(encoding="utf-8")
    assert text.startswith("# Corrigé") and "corrigé par le lecteur" in text and "Section numéro" not in text


def test_project_documents_cannot_be_deleted_and_ids_are_checked(store):
    with pytest.raises(main.HTTPException):
        main.delete_document("article_attention")
    assert main.doc_path("../../etc/passwd") is None
    assert main.doc_path("article_attention") is not None


def test_import_errors_are_readable(store):
    with pytest.raises(main.HTTPException) as e:
        post_pdf(b"pas un pdf")
    assert e.value.status_code == 400 and "PDF" in e.value.detail
    with pytest.raises(main.HTTPException):
        main.import_save({"draft": "deadbeef", "title": "x", "markdown": "y"})
    json.dumps(main.list_courses())        # la liste reste sérialisable
