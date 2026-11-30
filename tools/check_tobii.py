"""Vérifier le Tobii AVANT de lancer ReadFlow.

    .venv/bin/python tools/check_tobii.py

Affiche le modèle, la fréquence, puis enregistre 5 secondes de regard :
nombre d'échantillons reçus, % d'échantillons valides, position moyenne.
Regardez le centre de l'écran pendant la mesure : la position moyenne doit être
proche de (0.50, 0.50).
"""
import sys
import time

try:
    import tobii_research as tr
except ImportError:
    sys.exit("tobii_research introuvable : `pip install tobii-research` "
             "(si l'installation échoue, créer le venv avec Python 3.10).")

trackers = tr.find_all_eyetrackers()
if not trackers:
    sys.exit("Aucun eye tracker détecté. Vérifier le câble USB et que Tobii Pro "
             "Eye Tracker Manager voit l'appareil. Rappel : ce SDK ne gère que les modèles Pro.")

t = trackers[0]
print(f"Modèle      : {t.model}")
print(f"N° de série : {t.serial_number}")
print(f"Adresse     : {t.address}")
print(f"Fréquence   : {t.get_gaze_output_frequency()} Hz "
      f"(possibles : {t.get_all_gaze_output_frequencies()})")

samples = []
t.subscribe_to(tr.EYETRACKER_GAZE_DATA, samples.append, as_dictionary=True)
print("\nRegardez le CENTRE de l'écran pendant 5 secondes...")
time.sleep(5)
t.unsubscribe_from(tr.EYETRACKER_GAZE_DATA, samples.append)

n = len(samples)
valid = [s for s in samples if s["left_gaze_point_validity"] or s["right_gaze_point_validity"]]
print(f"\nÉchantillons : {n} ({n / 5:.0f} par seconde)")
print(f"Valides      : {len(valid)} ({100 * len(valid) / max(1, n):.0f} %)")
if valid:
    pts = []
    for s in valid:
        for eye in ("left", "right"):
            if s[f"{eye}_gaze_point_validity"]:
                pts.append(s[f"{eye}_gaze_point_on_display_area"])
    mx = sum(p[0] for p in pts) / len(pts)
    my = sum(p[1] for p in pts) / len(pts)
    print(f"Position moyenne : ({mx:.2f}, {my:.2f})  -> attendu ≈ (0.50, 0.50)")
if n == 0 or len(valid) / max(1, n) < 0.8:
    print("\n⚠ Peu d'échantillons valides : vérifier la position (50-70 cm), l'éclairage, "
          "puis refaire la calibration dans Eye Tracker Manager.")
else:
    print("\nOK : mettre READFLOW_GAZE=tobii dans .env et relancer le serveur.")
