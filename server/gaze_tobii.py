"""Source de regard Tobii (SDK Tobii Pro : `pip install tobii-research`).

Le SDK appelle un callback dans son propre thread (60 à 120 Hz). On moyenne
les deux yeux et on renvoie le point dans la boucle asyncio, puis le serveur
le pousse au navigateur. Coordonnées normalisées (0..1) sur l'écran entier.

La calibration se fait avant, avec l'application Tobii Pro Eye Tracker Manager.
"""
import asyncio
import time


class TobiiGaze:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        import tobii_research as tr   # import ici : optionnel si on utilise la souris
        self.tr = tr
        self.loop = loop
        self.queues: set[asyncio.Queue] = set()
        trackers = tr.find_all_eyetrackers()
        if not trackers:
            raise RuntimeError("Aucun eye tracker Tobii détecté.")
        self.tracker = trackers[0]
        print(f"[Tobii] {self.tracker.model} ({self.tracker.serial_number}) "
              f"à {self.tracker.get_gaze_output_frequency()} Hz")
        self.tracker.subscribe_to(tr.EYETRACKER_GAZE_DATA, self._callback, as_dictionary=True)

    def _callback(self, g: dict):
        pts = []
        if g["left_gaze_point_validity"]:
            pts.append(g["left_gaze_point_on_display_area"])
        if g["right_gaze_point_validity"]:
            pts.append(g["right_gaze_point_on_display_area"])
        if not pts:
            sample = {"type": "gaze", "valid": False, "t": time.time() * 1000}
        else:
            x = sum(p[0] for p in pts) / len(pts)
            y = sum(p[1] for p in pts) / len(pts)
            sample = {"type": "gaze", "valid": True, "x": x, "y": y, "t": time.time() * 1000}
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
        self.tracker.unsubscribe_from(self.tr.EYETRACKER_GAZE_DATA, self._callback)
