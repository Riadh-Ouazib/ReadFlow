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
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from .document import load_document, load_quiz  # noqa: E402
from .session import Session  # noqa: E402

DOCS_DIR, WEB_DIR = ROOT / "documents", ROOT / "web"
PROFILES_DIR, LOGS_DIR = ROOT / "profiles", ROOT / "logs"
tobii = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global tobii
    if os.environ.get("READFLOW_GAZE", "").lower() == "tobii":
        from .gaze_tobii import TobiiGaze
        tobii = TobiiGaze(asyncio.get_running_loop())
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


@app.get("/api/documents")
def list_documents():
    out = []
    for p in sorted(DOCS_DIR.glob("*.md")):
        d = load_document(p)
        out.append({"id": p.stem, "title": d["title"], "words": len(d["words"]),
                    "quiz": len(load_quiz(p))})
    return out


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str):
    path = DOCS_DIR / f"{doc_id}.md"
    if not path.is_file() or path.parent != DOCS_DIR:
        raise HTTPException(404)
    doc = load_document(path)
    # questions du quiz SANS les réponses (la correction se fait côté serveur)
    quiz = [{"q": q["q"], "choices": q["choices"]} for q in load_quiz(path)]
    return {"id": doc["id"], "title": doc["title"], "blocks": doc["blocks"],
            "n_words": len(doc["words"]), "quiz": quiz}


@app.websocket("/ws")
async def websocket(ws: WebSocket):
    await ws.accept()
    start = await ws.receive_json()
    if start.get("type") != "start":
        await ws.close()
        return
    path = DOCS_DIR / f"{start['doc']}.md"
    if not path.is_file() or path.parent != DOCS_DIR:
        await ws.close()
        return
    user = "".join(c for c in start.get("user", "anonyme") if c.isalnum() or c in "-_") or "anonyme"
    mode = start.get("mode") if start.get("mode") in ("adaptatif", "manuel", "controle") else "adaptatif"
    session = Session(user, load_document(path), mode, ws.send_json, PROFILES_DIR, LOGS_DIR,
                      quiz=load_quiz(path), settings=start.get("settings") or {},
                      debug=bool(start.get("debug")))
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
