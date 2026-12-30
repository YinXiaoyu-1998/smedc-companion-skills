import unittest
from dsh.tests.browser_fixture import Fixture


class FixtureTests(unittest.TestCase):
    def test_once_only_downloads_and_nonresetting_cutoff(self):
        now = [0]
        page = Fixture(dict.fromkeys(["async.xlsx", "direct.xlsx", "batch.zip"], b"demo"),
                       timeout=30, clock=lambda: now[0])
        self.assertEqual(page.request("/")[0], 404)
        self.assertEqual(page.request(page.prefix + "../expect.json")[0], 404)
        get = lambda name: page.request(page.prefix + name)
        self.assertEqual(get("async.xlsx")[0], 409)
        self.assertEqual(get("direct.xlsx"), (200, "direct.xlsx", b"demo"))
        self.assertEqual(get("direct.xlsx")[0], 410)
        self.assertNotIn(b"Download ready", get("queue")[2])
        now[0] = 4
        self.assertNotIn(b"Download ready", get("queue")[2])
        now[0] = 5
        self.assertIn(b"Download ready", get("queue")[2])
        self.assertEqual(get("async.xlsx")[0], 200)
        now[0] = 30
        self.assertEqual(get("batch.zip")[0], 410)
