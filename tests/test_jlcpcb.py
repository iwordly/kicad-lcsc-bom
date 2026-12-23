import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path

from kicad_lcsc_bom.jlcpcb import JlcpcbClient, JlcpcbError, Part

FIX = Path(__file__).parent / "fixtures"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls = 0

    def __call__(self, req, timeout=None):
        self.calls += 1
        return _Resp(self.payload)


class TestParse(unittest.TestCase):
    def setUp(self):
        self.payload = (FIX / "search_stm32.json").read_bytes()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.opener = FakeOpener(self.payload)
        self.client = JlcpcbClient(cache_dir=self.tmp.name, opener=self.opener)

    def test_search_filters_placeholders(self):
        parts = self.client.search("STM32F103C8T6")
        self.assertTrue(parts)
        self.assertNotIn("JLCPCB Assembly", {p.brand for p in parts})
        self.assertEqual(parts[0].code, "C8734")
        self.assertEqual(parts[0].mpn, "STM32F103C8T6")
        self.assertEqual(parts[0].stock, 212549)

    def test_price_tiers(self):
        p = self.client.search("STM32F103C8T6")[0]
        self.assertAlmostEqual(p.price_for(1), 1.4406)
        self.assertAlmostEqual(p.price_for(9), 1.4406)
        self.assertAlmostEqual(p.price_for(10), 1.2453)
        self.assertAlmostEqual(p.price_for(250), 0.9816)
        self.assertAlmostEqual(p.price_for(500), 0.923)
        self.assertAlmostEqual(p.price_for(5000), 0.8985)
        self.assertIsNone(Part(code="X", mpn="", brand="", package="", category="", stock=0).price_for(1))

    def test_cache_avoids_second_request(self):
        self.client.search("STM32F103C8T6")
        self.client.search("STM32F103C8T6")
        self.assertEqual(self.opener.calls, 1)
        self.client.search("STM32F103C8T6", refresh=True)
        self.assertEqual(self.opener.calls, 2)

    def test_offline(self):
        offline = JlcpcbClient(cache_dir=self.tmp.name, opener=self.opener, offline=True)
        self.assertEqual(offline.search("STM32F103C8T6"), [])
        self.client.search("STM32F103C8T6")
        cached = offline.search("STM32F103C8T6")
        self.assertEqual(cached[0].code, "C8734")

    def test_stale_cache_used_when_offline(self):
        self.client.search("STM32F103C8T6")
        stale = JlcpcbClient(cache_dir=self.tmp.name, opener=self.opener, offline=True, ttl_hours=0)
        self.assertTrue(stale.search("STM32F103C8T6"))

    def test_http_error(self):
        def boom(req, timeout=None):
            raise urllib.error.URLError("no net")

        client = JlcpcbClient(cache_dir=self.tmp.name, opener=boom)
        with self.assertRaises(JlcpcbError):
            client.search("anything")

    def test_bad_json(self):
        client = JlcpcbClient(cache_dir=self.tmp.name, opener=FakeOpener(b"<html>oops</html>"))
        with self.assertRaises(JlcpcbError):
            client.search("anything")

    def test_empty_keyword(self):
        self.assertEqual(self.client.search("   "), [])
        self.assertEqual(self.opener.calls, 0)


if __name__ == "__main__":
    unittest.main()


class TestRetry(unittest.TestCase):
    def test_retry_after_timeout(self):
        import unittest.mock as mock

        class Flaky:
            def __init__(self, payload):
                self.payload = payload
                self.calls = 0

            def __call__(self, req, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise TimeoutError("read timed out")
                return _Resp(self.payload)

        payload = (FIX / "search_stm32.json").read_bytes()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        opener = Flaky(payload)
        client = JlcpcbClient(cache_dir=tmp.name, opener=opener)
        with mock.patch("kicad_lcsc_bom.jlcpcb.time.sleep", lambda s: None):
            parts = client.search("STM32F103C8T6")
        self.assertTrue(parts)
        self.assertEqual(opener.calls, 2)
