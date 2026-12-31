"""Source de regard pour les eye trackers Tobii GRAND PUBLIC (Tobii Eye Tracker 5, 4C)
sous Linux, via la bibliothèque Tobii Stream Engine (libtobii_stream_engine.so).

Le SDK Tobii Pro (tobii-research) ne reconnaît pas ces modèles. Stream Engine parle au
service USB de Tobii (tobiiusbserviced), installé par tools/install_tobii5.sh.

Même interface que gaze_tobii.TobiiGaze : subscribe() / unsubscribe() / stop(), et des
échantillons {"type": "gaze", "valid", "x", "y", "t"} en coordonnées normalisées (0..1)
sur l'écran entier. Le navigateur les convertit en position dans la page.

Stream Engine donne directement un point de regard combiné (les deux yeux), déjà filtré
par le tracker. La fréquence réelle est mesurée par tools/check_tobii.py.

Bibliothèque cherchée dans cet ordre :
  1. variable d'environnement READFLOW_TOBII_LIB
  2. readflow/vendor/tobii/libtobii_stream_engine.so   (copiée par le script d'installation)
  3. /usr/lib/tobii/libtobii_stream_engine.so
"""
from __future__ import annotations

import asyncio
import ctypes
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB_CANDIDATES = [
    os.environ.get("READFLOW_TOBII_LIB", ""),
    str(ROOT / "vendor" / "tobii" / "libtobii_stream_engine.so"),
    "/usr/lib/tobii/libtobii_stream_engine.so",
]

# tobii_error_t (Stream Engine 3.0.x)
ERRORS = ["NO_ERROR", "INTERNAL", "INSUFFICIENT_LICENSE", "NOT_SUPPORTED", "NOT_AVAILABLE",
          "CONNECTION_FAILED", "TIMED_OUT", "ALLOCATION_FAILED", "INVALID_PARAMETER",
          "CALIBRATION_ALREADY_STARTED", "CALIBRATION_NOT_STARTED", "ALREADY_SUBSCRIBED",
          "NOT_SUBSCRIBED", "OPERATION_FAILED", "CONFLICTING_API_INSTANCES", "CALIBRATION_BUSY",
          "CALLBACK_IN_PROGRESS", "TOO_MANY_SUBSCRIBERS", "CONNECTION_FAILED_DRIVER"]
NO_ERROR, CONNECTION_FAILED, TIMED_OUT = 0, 5, 6
VALIDITY_VALID = 1


def err_name(code: int) -> str:
    return ERRORS[code] if 0 <= code < len(ERRORS) else f"ERREUR_{code}"


class GazePoint(ctypes.Structure):
    _fields_ = [("timestamp_us", ctypes.c_int64),
                ("validity", ctypes.c_int),
                ("position_xy", ctypes.c_float * 2)]


class DeviceInfo(ctypes.Structure):
    _fields_ = [("serial_number", ctypes.c_char * 256), ("model", ctypes.c_char * 256),
                ("generation", ctypes.c_char * 256), ("firmware_version", ctypes.c_char * 256),
                ("integration_id", ctypes.c_char * 128), ("hw_calibration_version", ctypes.c_char * 128),
                ("hw_calibration_date", ctypes.c_char * 128), ("lot_id", ctypes.c_char * 128),
                ("integration_type", ctypes.c_char * 256), ("runtime_build_version", ctypes.c_char * 256)]


URL_CB = ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_void_p)
GAZE_CB = ctypes.CFUNCTYPE(None, ctypes.POINTER(GazePoint), ctypes.c_void_p)


def find_library() -> str | None:
    for path in LIB_CANDIDATES:
        if path and Path(path).is_file():
            return path
    return None


def load_library(path: str | None = None):
    path = path or find_library()
    if not path:
        raise RuntimeError("Bibliothèque Tobii Stream Engine introuvable. "
                           "Lancez d'abord : bash tools/install_tobii5.sh")
    lib = ctypes.CDLL(path)
    vp, pvp = ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    lib.tobii_api_create.argtypes = [pvp, vp, vp]
    lib.tobii_api_destroy.argtypes = [vp]
    lib.tobii_enumerate_local_device_urls.argtypes = [vp, URL_CB, vp]
    lib.tobii_device_create.argtypes = [vp, ctypes.c_char_p, pvp]
    lib.tobii_device_destroy.argtypes = [vp]
    lib.tobii_device_reconnect.argtypes = [vp]
    lib.tobii_get_device_info.argtypes = [vp, ctypes.POINTER(DeviceInfo)]
    lib.tobii_gaze_point_subscribe.argtypes = [vp, GAZE_CB, vp]
    lib.tobii_gaze_point_unsubscribe.argtypes = [vp]
    lib.tobii_wait_for_callbacks.argtypes = [ctypes.c_int, pvp]
    lib.tobii_device_process_callbacks.argtypes = [vp]
    for f in ("tobii_api_create", "tobii_api_destroy", "tobii_enumerate_local_device_urls",
              "tobii_device_create", "tobii_device_destroy", "tobii_device_reconnect",
              "tobii_get_device_info", "tobii_gaze_point_subscribe", "tobii_gaze_point_unsubscribe",
              "tobii_wait_for_callbacks", "tobii_device_process_callbacks"):
        getattr(lib, f).restype = ctypes.c_int
    return lib, path


def gaze_sample(validity: int, x: float, y: float, t_ms: float) -> dict:
    """Échantillon au format attendu par le navigateur (identique au chemin Tobii Pro)."""
    if validity != VALIDITY_VALID or not (-0.5 <= x <= 1.5 and -0.5 <= y <= 1.5):
        return {"type": "gaze", "valid": False, "t": t_ms}
    return {"type": "gaze", "valid": True, "x": float(x), "y": float(y), "t": t_ms}


class StreamEngineDevice:
    """Connexion bas niveau : API, appareil, abonnement au point de regard."""

    def __init__(self, on_sample, lib_path: str | None = None):
        self.lib, self.lib_path = load_library(lib_path)
        self.on_sample = on_sample
        self.api = ctypes.c_void_p()
        self.device = ctypes.c_void_p()
        self._gaze_cb = GAZE_CB(self._on_gaze)        # garder une référence (sinon libéré par Python)
        self._check(self.lib.tobii_api_create(ctypes.byref(self.api), None, None), "création de l'API")
        urls: list[str] = []
        url_cb = URL_CB(lambda u, _: urls.append(u.decode()))
        self._check(self.lib.tobii_enumerate_local_device_urls(self.api, url_cb, None), "recherche du tracker")
        if not urls:
            self.lib.tobii_api_destroy(self.api)
            raise RuntimeError("Aucun eye tracker trouvé par Stream Engine. Vérifiez le câble USB et "
                               "que le service tourne : systemctl status tobiiusbservice")
        self.url = urls[0]
        self._check(self.lib.tobii_device_create(self.api, self.url.encode(), ctypes.byref(self.device)),
                    "connexion au tracker")
        info = DeviceInfo()
        self.info = {}
        if self.lib.tobii_get_device_info(self.device, ctypes.byref(info)) == NO_ERROR:
            self.info = {"model": info.model.decode(errors="replace"),
                         "serial": info.serial_number.decode(errors="replace"),
                         "firmware": info.firmware_version.decode(errors="replace"),
                         "generation": info.generation.decode(errors="replace")}
        self._check(self.lib.tobii_gaze_point_subscribe(self.device, self._gaze_cb, None),
                    "abonnement au point de regard")

    def _check(self, code: int, what: str):
        if code != NO_ERROR:
            hint = ""
            if code == 2:
                hint = " (licence insuffisante pour ce flux sur ce modèle)"
            elif code in (CONNECTION_FAILED, 18):
                hint = " (service USB Tobii arrêté ? systemctl status tobiiusbservice)"
            raise RuntimeError(f"Tobii Stream Engine : échec de {what} : {err_name(code)}{hint}")

    def _on_gaze(self, gp, _user):
        g = gp.contents
        self.on_sample(gaze_sample(g.validity, g.position_xy[0], g.position_xy[1], time.time() * 1000))

    def step(self, timeout_ok: bool = True) -> int:
        """Attend les données (au plus ~quelques centaines de ms) puis déclenche les callbacks."""
        arr = (ctypes.c_void_p * 1)(self.device)
        code = self.lib.tobii_wait_for_callbacks(1, arr)
        if code not in (NO_ERROR, TIMED_OUT):
            return code
        return self.lib.tobii_device_process_callbacks(self.device)

    def reconnect(self) -> int:
        return self.lib.tobii_device_reconnect(self.device)

    def close(self):
        try:
            self.lib.tobii_gaze_point_unsubscribe(self.device)
            self.lib.tobii_device_destroy(self.device)
        finally:
            self.lib.tobii_api_destroy(self.api)


class Tobii5Gaze:
    """Thread de lecture + diffusion vers les séances (files asyncio)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, lib_path: str | None = None):
        self.loop = loop
        self.queues: set[asyncio.Queue] = set()
        self.dev = StreamEngineDevice(self._from_thread, lib_path)
        self.info = self.dev.info
        print(f"[Tobii] Stream Engine ({self.dev.lib_path}) : {self.info.get('model', '?')} "
              f"{self.info.get('serial', '')} firmware {self.info.get('firmware', '?')}")
        self._running = True
        self._thread = threading.Thread(target=self._run, name="tobii-stream-engine", daemon=True)
        self._thread.start()

    def _run(self):
        while self._running:
            code = self.dev.step()
            if code == CONNECTION_FAILED or code == 18:
                print("[Tobii] connexion perdue, tentative de reconnexion…")
                while self._running and self.dev.reconnect() != NO_ERROR:
                    time.sleep(1.0)
            elif code != NO_ERROR:
                print(f"[Tobii] erreur Stream Engine : {err_name(code)}")
                time.sleep(0.2)

    def _from_thread(self, sample: dict):
        self.loop.call_soon_threadsafe(self._publish, sample)

    def _publish(self, sample: dict):
        for q in self.queues:
            if q.qsize() < 500:
                q.put_nowait(sample)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        self.queues.discard(q)

    def stop(self):
        self._running = False
        self._thread.join(timeout=2)
        self.dev.close()
