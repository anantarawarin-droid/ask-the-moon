"""โพธิ์เงิน โพธิ์ทอง: 33 verbatim fortunes and the uniform random draw endpoint."""

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import siamsee  # noqa: E402
from siamsee_fortunes import FORTUNES  # noqa: E402

# The owner's 33 fortunes, verbatim (one per paragraph, blank line between).
SOURCE = Path("/workspace/siamsee-concept/fortunes.txt")


class FortunesVerbatim(unittest.TestCase):
    def test_thirty_three_unique(self):
        self.assertEqual(len(FORTUNES), 33)
        self.assertEqual(len(set(FORTUNES)), 33)
        for f in FORTUNES:
            self.assertEqual(f, f.strip())
            self.assertNotIn("\n", f)

    @unittest.skipUnless(SOURCE.exists(), "source fortunes.txt not on this machine")
    def test_match_source_character_for_character(self):
        text = SOURCE.read_text(encoding="utf-8")
        paras = [p.strip() for p in text.split("\n\n") if p.strip()]
        self.assertEqual(list(FORTUNES), paras)


class DrawEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    cookie = None

    def login(self):
        import accounts
        for lim in (accounts.SIGNUP_BY_IP, accounts.SIGNUP_GLOBAL):
            lim._hits.clear()
        if DrawEndpoint.cookie:
            return
        req = urllib.request.Request(self.base + "/api/auth/signup", method="POST",
                                     data=json.dumps({"username": "siam_draw_shape", "password": "moonlight-88"}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as res:
            DrawEndpoint.cookie = res.headers.get("Set-Cookie").split(";", 1)[0]
        uid = app.SERVICE.session_user(accounts.token_hash(DrawEndpoint.cookie.split("=", 1)[1]))["id"]
        with app.SERVICE.store.transaction() as data:
            app.SERVICE._visitor(data, uid)["credits"] = 10 ** 6

    def draw(self):
        self.login()
        req = urllib.request.Request(self.base + "/api/siamsee/draw", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Cookie": DrawEndpoint.cookie})
        with urllib.request.urlopen(req, timeout=5) as res:
            self.assertEqual(res.status, 200)
            self.assertEqual(res.headers.get("Cache-Control"), "no-store")
            return json.loads(res.read().decode("utf-8"))

    def test_draw_shape(self):
        d = self.draw()
        self.assertTrue(d["ok"])
        self.assertIn(d["fortune"], FORTUNES)
        self.assertIn(d["leaf"], ("gold", "silver"))
        self.assertEqual(set(d) - {"ok"}, {"fortune", "leaf", "credits", "pendingDraw", "drawsLeft", "nextDrawCost", "charged"})

    def test_get_not_allowed_as_draw(self):
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + "/api/siamsee/draw", timeout=5)

    def test_every_fortune_and_leaf_appears(self):
        fortunes, leaves = Counter(), Counter()
        for _ in range(6000):
            d = siamsee.draw()
            fortunes[d["fortune"]] += 1
            leaves[d["leaf"]] += 1
        self.assertEqual(set(fortunes), set(FORTUNES))
        # uniform: each fortune ~1/33; loose bounds catch gross bias only
        expected = 6000 / 33
        for f, n in fortunes.items():
            self.assertTrue(expected * 0.6 < n < expected * 1.4, (n, expected))
        self.assertTrue(2400 < leaves["gold"] < 3600, leaves)
        self.assertEqual(set(leaves), {"gold", "silver"})

    def test_uses_system_random(self):
        import secrets
        self.assertIsInstance(siamsee._rng, secrets.SystemRandom)


if __name__ == "__main__":
    unittest.main()
