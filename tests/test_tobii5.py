"""Tests : source de regard Tobii Eye Tracker 5 (Stream Engine), sans matériel."""
import asyncio

from server import gaze_tobii5, main


def test_gaze_sample_format_matches_pro_path():
    s = gaze_tobii5.gaze_sample(1, 0.25, 0.75, 1000.0)
    assert s == {"type": "gaze", "valid": True, "x": 0.25, "y": 0.75, "t": 1000.0}
    assert gaze_tobii5.gaze_sample(0, 0.5, 0.5, 1.0)["valid"] is False      # invalide pour le tracker
    assert gaze_tobii5.gaze_sample(1, 7.0, 0.5, 1.0)["valid"] is False      # hors écran aberrant


def test_error_names():
    assert gaze_tobii5.err_name(0) == "NO_ERROR"
    assert gaze_tobii5.err_name(5) == "CONNECTION_FAILED"
    assert gaze_tobii5.err_name(99) == "ERREUR_99"


def test_missing_library_gives_install_hint(monkeypatch):
    monkeypatch.setattr(gaze_tobii5, "LIB_CANDIDATES", ["/nonexistent/libtobii_stream_engine.so"])
    try:
        gaze_tobii5.load_library()
    except RuntimeError as e:
        assert "install_tobii5.sh" in str(e)
    else:
        raise AssertionError("aurait dû échouer")


def test_server_starts_without_any_tobii(monkeypatch):
    """Sans SDK Pro ni Stream Engine, le serveur démarre quand même (souris disponible)."""
    monkeypatch.setattr(gaze_tobii5, "LIB_CANDIDATES", ["/nonexistent/libtobii_stream_engine.so"])
    assert main.open_tobii(asyncio.new_event_loop()) is None
