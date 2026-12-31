"""Les cours : un espace séparé par matière.

Un cours n'est qu'un nom : chaque PDF importé porte l'identifiant de son cours (dans ses
métadonnées, voir pdf_import.UploadStore). Déplacer un PDF revient donc à changer une étiquette.

Deux cours existent toujours et ne se modifient pas :
  - « Démonstration » : les textes du projet (avec quiz), utilisés pour l'évaluation ;
  - « Sans cours »    : les PDF importés qui ne sont rangés nulle part (affiché s'il y en a).
"""
import json
import threading
import time
from pathlib import Path

from .pdf_import import slug

DEMO, UNSORTED = "demo", "sans-cours"
SYSTEM = {DEMO: "Démonstration", UNSORTED: "Sans cours"}


class CourseError(ValueError):
    """Erreur montrée telle quelle au lecteur."""


class CourseStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()        # FastAPI sert deux requêtes à la fois : une seule modifie la liste

    def all(self) -> list[dict]:
        """Cours créés par le lecteur, dans l'ordre de création."""
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, items: list[dict]):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def name(self, cid: str | None) -> str | None:
        return SYSTEM.get(cid) or next((c["name"] for c in self.all() if c["id"] == cid), None)

    def _check_name(self, name: str, but: str | None = None) -> str:
        name = " ".join(str(name or "").split())[:80]
        if not name:
            raise CourseError("Donnez un nom au cours.")
        taken = [n for i, n in SYSTEM.items()] + [c["name"] for c in self.all() if c["id"] != but]
        if name.casefold() in (n.casefold() for n in taken):
            raise CourseError(f"Un cours « {name} » existe déjà.")
        return name

    def _own(self, cid: str):
        if cid in SYSTEM or self.name(cid) is None:
            raise CourseError("Ce cours ne peut pas être modifié.")

    def create(self, name: str) -> dict:
        with self._lock:
            name = self._check_name(name)
            used = set(SYSTEM) | {c["id"] for c in self.all()}
            base = cid = slug(name)
            n = 2
            while cid in used:
                cid, n = f"{base}-{n}", n + 1
            course = {"id": cid, "name": name, "created": time.strftime("%Y-%m-%d %H:%M")}
            self._save(self.all() + [course])
            return course

    def rename(self, cid: str, name: str) -> dict:
        with self._lock:
            self._own(cid)
            name = self._check_name(name, but=cid)
            items = [{**c, "name": name} if c["id"] == cid else c for c in self.all()]
            self._save(items)
            return next(c for c in items if c["id"] == cid)

    def remove(self, cid: str):
        with self._lock:
            self._own(cid)
            self._save([c for c in self.all() if c["id"] != cid])
