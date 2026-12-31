"""Vérifier le Tobii AVANT de lancer ReadFlow.

    .venv/bin/python tools/check_tobii.py

Deux chemins possibles :
  - modèles Pro (Spark, Nano, Fusion...) : SDK Tobii Pro (`tobii-research`) ;
  - modèles grand public (Eye Tracker 5, 4C) : Tobii Stream Engine
    (installer d'abord avec `bash tools/install_tobii5.sh`).

Affiche le modèle, puis enregistre 5 secondes de regard : nombre d'échantillons par
seconde, % d'échantillons valides, position moyenne. Regardez le CENTRE de l'écran
pendant la mesure : la position moyenne doit être proche de (0.50, 0.50).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DURATION = 5.0


def report(samples: list[tuple[bool, float, float]]):
    n = len(samples)
    valid = [(x, y) for ok, x, y in samples if ok]
    print(f"\nÉchantillons : {n} ({n / DURATION:.0f} par seconde)")
    print(f"Valides      : {len(valid)} ({100 * len(valid) / max(1, n):.0f} %)")
    if valid:
        mx = sum(p[0] for p in valid) / len(valid)
        my = sum(p[1] for p in valid) / len(valid)
        print(f"Position moyenne : ({mx:.2f}, {my:.2f})  -> attendu ≈ (0.50, 0.50)")
    if n == 0 or len(valid) / max(1, n) < 0.8:
        print("\n⚠ Peu d'échantillons valides : vérifier la distance (50-70 cm), l'éclairage, "
              "que le tracker est bien fixé sous l'écran, puis recalibrer.")
        return False
    print("\nOK : mettre READFLOW_GAZE=tobii dans .env et relancer le serveur.")
    return True


def check_pro() -> bool | None:
    """None = SDK Pro absent ou aucun tracker Pro (on essaie l'autre chemin)."""
    try:
        import tobii_research as tr
    except ImportError:
        return None
    trackers = tr.find_all_eyetrackers()
    if not trackers:
        return None
    t = trackers[0]
    print(f"[SDK Tobii Pro] {t.model} · n° {t.serial_number} · {t.get_gaze_output_frequency()} Hz")
    raw = []
    t.subscribe_to(tr.EYETRACKER_GAZE_DATA, raw.append, as_dictionary=True)
    print("\nRegardez le CENTRE de l'écran pendant 5 secondes...")
    time.sleep(DURATION)
    t.unsubscribe_from(tr.EYETRACKER_GAZE_DATA, raw.append)
    samples = []
    for s in raw:
        pts = [s[f"{e}_gaze_point_on_display_area"] for e in ("left", "right") if s[f"{e}_gaze_point_validity"]]
        if pts:
            samples.append((True, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)))
        else:
            samples.append((False, 0.0, 0.0))
    return report(samples)


def check_stream_engine() -> bool:
    from server.gaze_tobii5 import StreamEngineDevice, find_library
    if not find_library():
        sys.exit("Ni SDK Tobii Pro, ni Tobii Stream Engine.\n"
                 "  Tobii Eye Tracker 5 / 4C : bash tools/install_tobii5.sh\n"
                 "  Modèle Pro : pip install tobii-research (venv Python 3.10)")
    samples: list[tuple[bool, float, float]] = []

    def on_sample(s):
        samples.append((s["valid"], s.get("x", 0.0), s.get("y", 0.0)))
    try:
        dev = StreamEngineDevice(on_sample)
    except RuntimeError as e:
        sys.exit(str(e))
    info = dev.info
    print(f"[Stream Engine] {info.get('model', '?')} · n° {info.get('serial', '?')} · "
          f"firmware {info.get('firmware', '?')} · {dev.url}")
    print("\nRegardez le CENTRE de l'écran pendant 5 secondes...")
    end = time.time() + DURATION
    try:
        while time.time() < end:
            dev.step()
    finally:
        dev.close()
    return report(samples)


if __name__ == "__main__":
    ok = check_pro()
    if ok is None:
        ok = check_stream_engine()
    sys.exit(0 if ok else 1)
