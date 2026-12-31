"""Serveur ReadFlow.

Lancer depuis le dossier readflow/ :
    .venv/bin/uvicorn server.main:app --reload
puis ouvrir http://localhost:8000

Variables d'environnement (fichier .env possible) :
    ANTHROPIC_API_KEY=...       clé API (sinon mode hors ligne)
    READFLOW_GAZE=tobii         utiliser le Tobii (par défaut : souris côté navigateur)
    READFLOW_LLM=mock           forcer les réponses factices
"""
import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from .courses import DEMO, UNSORTED, CourseError, CourseStore  # noqa: E402
from .document import clean_word, load_document, load_quiz  # noqa: E402
from .llm import HelpError, generate_help  # noqa: E402
from .pdf_import import MAX_PDF_BYTES, PdfError, UploadStore, pdf_hash, to_markdown  # noqa: E402
from .profile import LEVELS, Profile  # noqa: E402
from .session import Session  # noqa: E402
from .review import Points, label, prepare, reshuffle  # noqa: E402
from .slides import extract_slides, load_slides, looks_like_slides, render_page  # noqa: E402

DOCS_DIR, WEB_DIR = ROOT / "documents", ROOT / "web"
UPLOADS_DIR = DOCS_DIR / "uploads"              # PDF importés (convertis une seule fois, puis gardés)
PROFILES_DIR, LOGS_DIR = ROOT / "profiles", ROOT / "logs"
uploads = UploadStore(UPLOADS_DIR)
courses = CourseStore(UPLOADS_DIR / "courses" / "courses.json")
tobii = None
REVIEW_WAIT_S = 6.0                             # attente maximale d'une question devant l'écran
background: set[asyncio.Task] = set()           # questions préparées après une séance


def doc_path(doc_id: str) -> Path | None:
    """Fichier d'un document : documents contrôlés d'abord, puis PDF importés."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id or ""):
        return None
    for folder in (DOCS_DIR, UPLOADS_DIR):
        path = folder / f"{doc_id}.md"
        if path.is_file():
            return path
    return None


def open_document(doc_id: str) -> dict | None:
    """Document prêt pour une séance, en texte ou en diapos selon le choix fait pour ce PDF."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id or ""):
        return None
    meta = uploads.meta_of(doc_id)
    if meta and meta.get("display") == "diapos":
        return load_slides(uploads.slides_dir(meta["id"]), meta["id"], meta["title"])
    path = doc_path(doc_id)
    return load_document(path) if path else None


def course_of(doc_id: str) -> str:
    """Cours d'un document. Un PDF dont le cours n'existe plus redevient « Sans cours »."""
    meta = uploads.meta_of(doc_id)
    if not meta:
        return DEMO
    return meta.get("course") if courses.name(meta.get("course")) else UNSORTED


def clean_user(name) -> str:
    return "".join(c for c in str(name or "") if c.isalnum() or c in "-_")[:60] or "anonyme"


def open_tobii(loop):
    """Modèles Pro : SDK Tobii Pro. Sinon (Eye Tracker 5, 4C) : Tobii Stream Engine.
    En cas d'échec, le serveur démarre quand même (la souris reste disponible)."""
    errors = []
    try:
        from .gaze_tobii import TobiiGaze
        return TobiiGaze(loop)
    except ImportError:
        errors.append("SDK Tobii Pro non installé")
    except RuntimeError as e:
        errors.append(f"SDK Tobii Pro : {e}")
    try:
        from .gaze_tobii5 import Tobii5Gaze
        return Tobii5Gaze(loop)
    except (OSError, RuntimeError) as e:
        errors.append(str(e))
    print("[Tobii] non disponible : " + " ; ".join(errors))
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global tobii
    if os.environ.get("READFLOW_GAZE", "").lower() == "tobii":
        tobii = open_tobii(asyncio.get_running_loop())
    yield
    if tobii:
        tobii.stop()


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def no_cache(request, call_next):
    # pendant le développement, le navigateur ne doit jamais garder une vieille version de l'interface
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-cache"
    return response
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/config")
def config():
    from . import llm
    return {"tobii": tobii is not None, "llm": llm.PROVIDER, "model": llm.MODEL}


# ---------------------------------------------------------------- cours
def _known_course(cid) -> str | None:
    """Cours où l'on peut ranger un PDF (None : à ranger plus tard)."""
    return cid if cid and cid != DEMO and courses.name(cid) else None


def _documents(cid: str, profile: Profile) -> list[dict]:
    progress = profile.course_data["progress"]

    def part(path: Path) -> dict:
        d = load_document(path)
        return {"id": path.stem, "title": d["title"], "words": len(d["words"]), "progress": place(path.stem, "texte")}

    def place(doc_id: str, display: str) -> dict | None:
        p = progress.get(doc_id)           # la place dans les diapos n'a pas de sens dans le texte
        return p if p and bool(p.get("page")) == (display == "diapos") else None

    if cid == DEMO:
        out = []
        for p in sorted(DOCS_DIR.glob("*.md")):
            info = part(p)
            out.append({"id": p.stem, "title": info["title"], "imported": False, "display": "texte",
                        "parts": [info]})
        return out
    out = []
    for m in uploads.groups():
        if course_of(m["id"]) == cid:
            display = m.get("display", "texte")
            if display == "diapos":
                parts = [{"id": m["id"], "title": m["title"], "progress": place(m["id"], display)}]
            else:
                parts = [part(p) for i in m["parts"] if (p := UPLOADS_DIR / f"{i}.md").is_file()]
            out.append({"id": m["id"], "title": m["title"], "imported": True, "pages": m.get("pages"),
                        "created": m["created"], "display": display, "parts": parts})
    return sorted(out, key=lambda d: d["created"])


@app.get("/api/courses")
def list_courses(user: str = ""):
    groups = [course_of(m["id"]) for m in uploads.groups()]
    data = Profile(clean_user(user), PROFILES_DIR).data["courses"]

    def card(cid: str, n_docs: int) -> dict:
        points = [p for p in data.get(cid, {}).get("points", []) if not p.get("known")]
        return {"id": cid, "name": courses.name(cid), "own": cid not in (DEMO, UNSORTED), "documents": n_docs,
                "points": len(points)}
    out = [card(c["id"], groups.count(c["id"])) for c in courses.all()]
    if UNSORTED in groups:
        out.append(card(UNSORTED, groups.count(UNSORTED)))
    return out + [card(DEMO, len(list(DOCS_DIR.glob("*.md"))))]


@app.post("/api/courses")
def create_course(payload: dict = Body(...)):
    try:
        return courses.create(payload.get("name"))
    except CourseError as e:
        raise HTTPException(400, str(e))


@app.get("/api/courses/{cid}")
def get_course(cid: str, user: str = ""):
    if courses.name(cid) is None:
        raise HTTPException(404, "Ce cours n'existe pas.")
    profile = Profile(clean_user(user), PROFILES_DIR, course=cid)
    return {"id": cid, "name": courses.name(cid), "own": cid not in (DEMO, UNSORTED), "level": profile.level,
            "pause_min": profile.data["pause_min"], "last": profile.course_data["last"], "documents": _documents(cid, profile),
            "points": [{"id": p["id"], "label": label(p), "title": p["title"], "page": p["page"], "source": p["source"],
                        "n": p["n"], "right": p["right"], "p": p["p_seen"]} for p in Points(profile).active()]}


@app.patch("/api/courses/{cid}")
def rename_course(cid: str, payload: dict = Body(...)):
    try:
        return courses.rename(cid, payload.get("name"))
    except CourseError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/courses/{cid}")
def delete_course(cid: str):
    """Supprime le cours, ses PDF et ce que les profils contiennent sur lui. Les journaux restent."""
    groups = [m["id"] for m in uploads.groups() if course_of(m["id"]) == cid]
    try:
        courses.remove(cid)
    except CourseError as e:
        raise HTTPException(400, str(e))
    for g in groups:
        uploads.delete(g)
    for path in PROFILES_DIR.glob("*.json"):
        Profile(path.stem, PROFILES_DIR).drop_course(cid)
    return {"deleted": cid, "documents": len(groups)}


@app.post("/api/pause")
def set_pause(payload: dict = Body(...)):
    """Rythme de pause choisi par le lecteur, commun à tous ses cours (0 : aucune)."""
    minutes = payload.get("minutes")
    if not isinstance(minutes, (int, float)) or not 0 <= minutes <= 120:
        raise HTTPException(400, "Durée invalide.")
    profile = Profile(clean_user(payload.get("user")), PROFILES_DIR)
    profile.set_pause(minutes)
    return {"pause_min": profile.data["pause_min"]}


@app.post("/api/courses/{cid}/level")
def set_course_level(cid: str, payload: dict = Body(...)):
    if courses.name(cid) is None or payload.get("level") not in LEVELS:
        raise HTTPException(400, "Niveau inconnu.")
    profile = Profile(clean_user(payload.get("user")), PROFILES_DIR, course=cid)
    profile.edit({"level": payload["level"]})
    return {"level": profile.level}


@app.post("/api/documents/{doc_id}/course")
def move_document(doc_id: str, payload: dict = Body(...)):
    cid = payload.get("course")
    if not _known_course(cid):
        raise HTTPException(400, "Ce cours n'existe pas.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id):
        raise HTTPException(404)
    try:
        meta = uploads.set_course(doc_id, cid)
    except PdfError as e:
        raise HTTPException(400, str(e))
    return {"id": meta["id"], "course": cid}


# ---------------------------------------------------------------- révision (boucle longue)
def _points(payload: dict) -> tuple[Points, str, str]:
    user, cid = clean_user(payload.get("user")), str(payload.get("course") or "")
    if cid == DEMO or courses.name(cid) is None:
        raise HTTPException(404, "Ce cours n'existe pas.")
    return Points(Profile(user, PROFILES_DIR, course=cid)), user, cid


def _point(points: Points, pid: str) -> dict:
    point = points.get(pid)
    if not point:
        raise HTTPException(404, "Ce point n'existe plus.")
    return point


def log_review(user: str, cid: str, event: str, **data):
    """Journal des révisions : une séance de lecture n'est pas forcément ouverte à ce moment-là."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    line = {"t": time.time(), "event": event, "user": user, "course": cid, **data}
    with open(LOGS_DIR / f"{user}_{cid}_revision_{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def _around(point: dict) -> tuple[str, list[str]]:
    """Texte de la diapo (ou du paragraphe) d'un point, et mots du document pour la question de secours."""
    doc = open_document(point["doc"])
    if not doc:                                       # PDF supprimé ou affiché autrement : le passage suffit
        return "", []
    para = next((p["text"] for p in doc["paragraphs"].values() if point["text"] in p["text"]), "")
    context = " ".join(para.split()[:120]) if para != point["text"] else ""
    return context, [clean_word(w["text"]) for w in doc["words"].values() if w["zipf"] < 5 and w["text"].isalpha()]


async def prepare_questions(user: str, cid: str):
    """Après une séance : les questions sont prêtes avant la suivante."""
    points = Points(Profile(user, PROFILES_DIR, course=cid))
    await prepare(points, points.choose(manual=True), _around)


@app.post("/api/courses/{cid}/review")
async def start_review(cid: str, payload: dict = Body(...)):
    points, user, cid = _points({**payload, "course": cid})
    chosen = points.choose(manual=bool(payload.get("manual")))
    await prepare(points, [p for p in chosen if not p["question"]], _around, wait_s=REVIEW_WAIT_S)
    chosen = [p for p in chosen if p["question"]]
    for p in chosen:
        p["question"] = reshuffle(p["question"])
        log_review(user, cid, "review_shown", id=p["id"], question=p["question"], p=p["p"])
    points.profile.save()
    return {"questions": [{"id": p["id"], "title": p["title"], "page": p["page"], "q": p["question"]["q"],
                           "choices": p["question"]["choices"]} for p in chosen]}


@app.post("/api/points/{pid}/answer")
def answer_review(pid: str, payload: dict = Body(...)):
    points, user, cid = _points(payload)
    point = _point(points, pid)
    choice, question = payload.get("choice"), point["question"]
    if choice is None or not question:
        log_review(user, cid, "review_skip", id=pid)
        return {"skipped": True}
    correct = choice == question["answer"]
    by = question["by"]
    result = points.answer(pid, correct)
    log_review(user, cid, "review_answer", id=pid, choice=choice, correct=correct, time_ms=payload.get("time_ms"),
               by=by, **result)
    meta = uploads.meta_of(point["doc"])
    picture = meta and point["page"] and meta.get("display") == "diapos"
    return {"correct": correct, "answer": question["answer"], **result, "text": point["text"], "title": point["title"],
            "page": point["page"], "image": f"/api/slides/{point['doc']}/{point['page']}" if picture else None}


@app.post("/api/points/{pid}/help")
async def review_help(pid: str, payload: dict = Body(...)):
    points, user, cid = _points(payload)
    p = _point(points, pid)
    profile = points.profile
    try:
        content = await generate_help("explication", p["title"] or "", p["text"], _around(p)[0], p.get("term"),
                                      profile.detail, 0.5, level=profile.level)
    except HelpError as e:
        log_review(user, cid, "help_error", id=pid, text=str(e))
        raise HTTPException(503, str(e))
    log_review(user, cid, "review_help", id=pid, content=content)
    return {"content": content}


@app.post("/api/points/{pid}/question")
async def redo_question(pid: str, payload: dict = Body(...)):
    """Question mal posée : on en demande une autre."""
    points, user, cid = _points(payload)
    point = _point(points, pid)
    old, point["question"] = point["question"], None
    point["avoid"] = old["q"] if old else None
    await prepare(points, [point], _around, wait_s=REVIEW_WAIT_S)
    if not point["question"]:
        point["question"] = old
        raise HTTPException(503, "Impossible de préparer une autre question pour l'instant.")
    log_review(user, cid, "question_redone", id=pid, before=old, after=point["question"])
    return {"id": pid, "title": point["title"], "page": point["page"], "q": point["question"]["q"],
            "choices": point["question"]["choices"]}


@app.delete("/api/points/{pid}")
def remove_point(pid: str, user: str = "", course: str = ""):
    points, user, cid = _points({"user": user, "course": course})
    point = _point(points, pid)
    points.remove(pid)
    log_review(user, cid, "point_removed", id=pid, why="retiré par le lecteur", text=point["text"][:200])
    return {"deleted": pid}


def _convert(data: bytes, name: str, display: str) -> dict:
    if not data.startswith(b"%PDF"):
        raise PdfError("Ce fichier n'est pas un PDF.")
    if display not in ("texte", "diapos"):
        display = "diapos" if looks_like_slides(data) else "texte"
    if display == "texte":
        return {**to_markdown(data, name), "display": "texte"}
    slides = extract_slides(data)
    title = slides["title"] or re.sub(r"[_-]+", " ", Path(name).stem).strip() or "Diapos"
    return {"title": title[:150], "display": "diapos", "slides": slides, "pages": len(slides["pages"]),
            "empty_pages": sum(not p["blocks"] for p in slides["pages"])}


@app.post("/api/import/pdf")
async def import_pdf(request: Request, name: str = "document.pdf", force: bool = False, display: str = ""):
    """Corps de la requête = le PDF. Si ce PDF a déjà été importé, on renvoie le document
    existant sans le reconvertir (sauf force=1). Sinon, selon le type deviné (ou demandé avec
    display=texte|diapos) : les diapos, ou le texte extrait, à vérifier dans l'aperçu."""
    if int(request.headers.get("content-length") or 0) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF trop volumineux (25 Mo maximum).")
    data = await request.body()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF trop volumineux (25 Mo maximum).")
    name = Path(name).name[:150] or "document.pdf"
    existing = uploads.find_by_hash(pdf_hash(data)) if data else None
    if existing and not force:
        cid = course_of(existing["id"])
        return {"existing": {**existing, "course": cid, "course_name": courses.name(cid)}}
    try:
        result = await run_in_threadpool(_convert, data, name, display)
    except PdfError as e:
        raise HTTPException(400, str(e))
    draft = uploads.save_draft(data, result, name)
    return {"draft": draft, **{k: v for k, v in result.items() if k != "slides"}}


@app.post("/api/import/save")
def import_save(payload: dict = Body(...)):
    try:
        meta = uploads.finalize(payload.get("draft", ""), payload.get("title", ""),
                                str(payload.get("markdown", ""))[:2_000_000],
                                course=_known_course(payload.get("course")))
    except PdfError as e:
        raise HTTPException(400, str(e))
    return meta


@app.post("/api/documents/{doc_id}/display")
def set_display(doc_id: str, payload: dict = Body(...)):
    """Voir un PDF importé en diapos (image de la page) ou en texte remis en forme."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id):
        raise HTTPException(404)
    try:
        return uploads.set_display(doc_id, str(payload.get("display")))
    except PdfError as e:
        raise HTTPException(400, str(e))


@app.get("/api/slides/{doc_id}/{page}")
async def slide_image(doc_id: str, page: int):
    """Image d'une diapo, fabriquée à la première demande puis gardée."""
    meta = uploads.meta_of(doc_id) if re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id) else None
    if not meta or not 1 <= page <= (meta.get("pages") or 0):
        raise HTTPException(404)
    out = uploads.slides_dir(meta["id"]) / f"{page:03d}.webp"
    if not out.exists():
        await run_in_threadpool(render_page, UPLOADS_DIR / f"{meta['id']}.pdf", page, out)
    return FileResponse(out, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str):
    """Supprime un PDF importé (toutes ses parties). Les documents contrôlés ne sont pas supprimables."""
    group = uploads.group_of(doc_id) if re.fullmatch(r"[A-Za-z0-9_-]{1,120}", doc_id) else None
    if not group:
        raise HTTPException(404, "Seuls les PDF importés peuvent être supprimés.")
    uploads.delete(group)
    return {"deleted": group}


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str):
    doc = open_document(doc_id)
    if doc is None:
        raise HTTPException(404)
    # questions du quiz SANS les réponses (la correction se fait côté serveur)
    quiz = [{"q": q["q"], "choices": q["choices"]} for q in load_quiz(DOCS_DIR / f"{doc['id']}.md")]
    return {"id": doc["id"], "title": doc["title"], "blocks": doc["blocks"], "display": doc["display"],
            "course": course_of(doc["id"]), "n_pages": len(doc["paragraphs"]) if doc["display"] == "diapos" else None,
            "n_words": len(doc["words"]), "quiz": quiz}


@app.websocket("/ws")
async def websocket(ws: WebSocket):
    await ws.accept()
    start = await ws.receive_json()
    if start.get("type") != "start":
        await ws.close()
        return
    doc = open_document(str(start.get("doc", "")))
    if doc is None:
        await ws.close()
        return
    user = clean_user(start.get("user"))
    mode = start.get("mode") if start.get("mode") in ("adaptatif", "manuel", "controle") else "adaptatif"
    course = course_of(doc["id"])
    # Textes de démonstration = évaluation : les conditions de référence ont leur propre profil,
    # pour que ce qu'on y apprend ne change pas la condition adaptative.
    key = f"{user}__{mode}" if course == DEMO and mode != "adaptatif" else user
    session = Session(user, doc, mode, ws.send_json, PROFILES_DIR, LOGS_DIR,
                      quiz=load_quiz(DOCS_DIR / f"{doc['id']}.md"), settings=start.get("settings") or {},
                      debug=bool(start.get("debug")), profile_key=key, course=course,
                      group=uploads.group_of(doc["id"]), gaze_source=str(start.get("gaze") or "mouse")[:20])
    if start.get("level"):
        session.profile.edit({"level": start["level"]})

    gaze_task = None
    if tobii and start.get("gaze") == "tobii":
        queue = tobii.subscribe()

        async def forward():
            while True:
                await ws.send_json(await queue.get())
        gaze_task = asyncio.create_task(forward())

    relay = start.get("gaze") == "relay"
    tasks: set[asyncio.Task] = set()
    try:
        await session.on_get_profile({})
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "mouse_sample":
                # test du chemin Tobii : la souris (coord. écran normalisées) revient
                # au navigateur exactement comme un échantillon du SDK Tobii
                if relay:
                    await ws.send_json({"type": "gaze", "valid": True, "x": msg["x"], "y": msg["y"],
                                        "t": time.time() * 1000})
                continue
            # chaque message est traité dans sa propre tâche : attendre le LLM
            # ne bloque pas la réception des fixations suivantes
            t = asyncio.create_task(session.handle(msg))
            tasks.add(t)
            t.add_done_callback(tasks.discard)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        if gaze_task:
            gaze_task.cancel()
            tobii.unsubscribe(queue)
        session.close()
        if session.points:
            t = asyncio.create_task(prepare_questions(user, course))
            background.add(t)
            t.add_done_callback(background.discard)
