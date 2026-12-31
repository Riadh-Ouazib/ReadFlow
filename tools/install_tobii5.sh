#!/usr/bin/env bash
# Installer ce qu'il faut pour utiliser un Tobii Eye Tracker 5 (ou 4C) sous Linux avec ReadFlow.
#
#     cd readflow && bash tools/install_tobii5.sh
#
# Tobii ne publie pas de pilote Linux officiel pour ces modèles grand public. On reprend les
# paquets Tobii rassemblés par un dépôt communautaire (testé sur Ubuntu avec Tobii 4C et 5) :
#   https://github.com/MoscowskyAnton/tobii_eye_tracker_linux_installer
#
# On n'installe QUE le strict nécessaire :
#   1. le service USB de Tobii (tobiiusbserviced + règle udev)       -> demande sudo
#   2. la bibliothèque Stream Engine, copiée dans readflow/vendor/   -> sans sudo
# On n'installe PAS « tobii_engine » : il contient des firmwares pour l'ancienne génération (IS4)
# et pourrait tenter une mise à jour du tracker. Rien d'autre n'est modifié sur le système.
#
# Désinstaller :  sudo dpkg -r tobiiusbservice   (et supprimer readflow/vendor/tobii/)
set -euo pipefail

REPO="https://github.com/MoscowskyAnton/tobii_eye_tracker_linux_installer.git"
COMMIT="1ad41b5b898b946893b25adb5fc702dde7af0cb2"
DEB="tobiiusbservice_l64U14_2.1.5-28fd4a.deb"
DEB_SHA="0d14d2b7f5cf1f98dbe0c05b4dda668a9d07ebff7a22ff66af3ca70ad37c0ab4"
TAR="stream_engine_linux_3.0.4.6031.tar.gz"
TAR_SHA="5a7bd9f48903bc842b0fb25bfacf8a3474afbeddc26ccacc4a939aeaf3353f9f"
LIB_SHA="f801a804cffadca4946d0f0e9f83fb5cf583e82681a6dd84ddbc8fe88e3011c1"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$HERE/vendor/tobii"

if ! lsusb 2>/dev/null | grep -qi "2104:"; then
  echo "⚠ Aucun appareil Tobii (USB 2104:xxxx) détecté. Branchez le tracker puis relancez."
  exit 1
fi
lsusb | grep -i "2104:"

cat <<EOF

Ce script va :
  - télécharger le dépôt communautaire (version figée $COMMIT) ;
  - vérifier l'empreinte SHA-256 des fichiers Tobii ;
  - installer le service USB Tobii avec sudo ($DEB) ;
  - copier libtobii_stream_engine.so dans $VENDOR (sans sudo).
Il n'installe PAS tobii_engine (firmwares IS4) ni Tobii Pro Eye Tracker Manager.
EOF
read -r -p "Continuer ? [o/N] " ok
[[ "$ok" =~ ^[oOyY]$ ]] || { echo "Annulé."; exit 0; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "→ Téléchargement…"
git clone -q "$REPO" "$TMP/repo"
git -C "$TMP/repo" checkout -q "$COMMIT"

echo "→ Vérification des empreintes…"
echo "$DEB_SHA  $TMP/repo/$DEB" | sha256sum -c --quiet
echo "$TAR_SHA  $TMP/repo/$TAR" | sha256sum -c --quiet

echo "→ Installation du service USB Tobii (sudo)…"
sudo dpkg -i "$TMP/repo/$DEB"
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=2104 || true
sudo systemctl daemon-reload || true
sudo systemctl enable --now tobiiusbservice 2>/dev/null || sudo service tobiiusbservice start

echo "→ Copie de la bibliothèque Stream Engine…"
mkdir -p "$VENDOR"
tar -xzf "$TMP/repo/$TAR" -C "$TMP" lib/x64/libtobii_stream_engine.so
install -m 644 "$TMP/lib/x64/libtobii_stream_engine.so" "$VENDOR/"
echo "$LIB_SHA  $VENDOR/libtobii_stream_engine.so" | sha256sum -c --quiet

sleep 1
if pgrep -x tobiiusbserviced >/dev/null; then
  echo "✓ Service USB Tobii en marche."
else
  echo "⚠ Le service ne semble pas tourner : sudo systemctl status tobiiusbservice"
fi
cat <<EOF

Terminé. Étapes suivantes :
  1. Débranchez puis rebranchez le tracker (pour appliquer la règle udev).
  2. Vérifiez :   .venv/bin/python tools/check_tobii.py
  3. Mettez READFLOW_GAZE=tobii dans .env, relancez le serveur, passez le navigateur
     en plein écran (F11), choisissez « Tobii » et gardez « Vérifier la calibration ».
EOF
