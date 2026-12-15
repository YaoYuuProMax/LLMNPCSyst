"""Offline UI flow tests: python -m unittest tests.test_bargaining_inn -v."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication
from examples.bargaining_inn.bargaining_inn import BargainingInn, GUESTS


class BargainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.transport = patch.object(BargainingInn, "submit")
        self.transport.start()
        self.window = BargainingInn("http://localhost:8000", seed=123)

    def tearDown(self):
        self.window.close()
        self.transport.stop()

    def drain(self):
        calls = []
        while self.window.pending:
            side, path, payload, _ = self.window.pending
            calls.append((side, path, payload))
            self.window.completed({}, "")
        return calls

    def test_returning_guests_keep_identity_and_monotonic_time(self):
        w = self.window
        player = w.player
        guests = set()
        previous = None
        last_minute = 0
        for _ in range(20):
            guest = w.actors["guest"]
            self.assertNotEqual(guest, previous)
            guests.add(guest)
            for side, _, payload in self.drain():
                self.assertEqual(payload["player_id"], player)
                self.assertEqual(payload["character_id"], w.actors[side][0])
                self.assertGreater(payload["game_minute"], last_minute)
                last_minute = payload["game_minute"]
            w.end_round(False, "cancelled")
            self.drain()
            previous = guest
            w.new_round()
        self.assertEqual(guests, set(GUESTS))

    def test_settlement_retry_updates_both_memories_once(self):
        w = self.window
        self.drain()
        w.accepted = {"host": 3, "guest": 5}
        w.wine = (1, 1)
        w.wine_value = 1
        w.settle()
        first = w.pending
        w.completed(None, "network failure")
        self.assertIs(w.pending, first)
        self.assertFalse(w.next_button.isEnabled())
        calls = self.drain()
        self.assertEqual([(s, p) for s, p, _ in calls], [
            ("host", "chat/idle"), ("guest", "chat/lead/remove"), ("guest", "chat/idle"),
            ("host", "evolution/compress"), ("guest", "evolution/compress")])
        self.assertEqual(w.total, 3)
        self.assertTrue(w.finished)
        w.settle()
        self.assertIsNone(w.pending)
        self.assertEqual(w.total, 3)

    def test_cancel_with_no_wine(self):
        w = self.window
        self.drain()
        w.wine = None
        w.setup_lead(None)
        self.assertEqual(self.drain(), [])
        w.end_round(False, "cancelled")
        calls = self.drain()
        self.assertEqual(len(calls), 4)
        self.assertEqual(w.total, 0)
        self.assertTrue(w.finished)

    def test_guest_configs(self):
        root = Path(__file__).resolve().parents[1] / "config" / "game1" / "characters"
        for character_id, name in GUESTS:
            config = json.loads((root / (character_id + ".json")).read_text(encoding="utf-8"))
            self.assertEqual(config["name"], name)
            self.assertTrue(config["persona"])


if __name__ == "__main__":
    unittest.main()
