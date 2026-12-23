import unittest

from kicad_lcsc_bom.bom import BomLine
from kicad_lcsc_bom.jlcpcb import JlcpcbError, Part
from kicad_lcsc_bom.quote import (
    STATUS_LOW,
    STATUS_OK,
    STATUS_OUT,
    STATUS_ERROR,
    STATUS_UNMATCHED,
    build_quote,
    match_line,
)


def mk(code, mpn, **kw):
    kw.setdefault("brand", "Brand")
    kw.setdefault("package", "0603")
    kw.setdefault("stock", 1000)
    kw.setdefault("price", 0.1)
    kw.setdefault("lib", "expand")
    return Part(
        code=code,
        mpn=mpn,
        brand=kw["brand"],
        package=kw["package"],
        category="",
        stock=kw["stock"],
        prices=[(1, -1, kw["price"])],
        url=f"https://www.lcsc.com/product/{code}",
        library_type=kw["lib"],
    )


class FakeClient:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def search(self, keyword, page_size=20, refresh=False, offline=None):
        self.calls.append(keyword)
        return list(self.mapping.get(keyword, []))


class TestMatch(unittest.TestCase):
    def test_lcsc_exact(self):
        client = FakeClient({"C8734": [mk("C8734", "STM32F103C8T6", stock=200, price=1.4), mk("C1", "OTHER")]})
        line = BomLine(value="STM32F103C8T6", footprint="LQFP-48", refs=["U1"], lcsc="C8734")
        row = match_line(line, client)
        self.assertEqual(row.match, "lcsc")
        self.assertEqual(row.status, STATUS_OK)
        self.assertEqual(row.part.code, "C8734")
        self.assertAlmostEqual(row.total, 1.4)

    def test_mpn_exact(self):
        client = FakeClient({"AMS1117-3.3": [mk("C347222", "AMS1117-3.3", stock=10, price=0.05)]})
        line = BomLine(value="AMS1117-3.3", refs=["U2"], mpn="AMS1117-3.3")
        row = match_line(line, client)
        self.assertEqual(row.match, "mpn")
        self.assertEqual(row.status, STATUS_OK)
        self.assertEqual(client.calls, ["AMS1117-3.3"])

    def test_value_keyword_appends_package(self):
        client = FakeClient({"10k 0603": [mk("C25804", "0603WAF1002T5E", stock=500, price=0.002)]})
        line = BomLine(value="10k", footprint="Resistor_SMD:R_0603_1608Metric", refs=["R1", "R2"])
        row = match_line(line, client)
        self.assertEqual(client.calls, ["10k 0603"])
        self.assertEqual(row.match, "value")
        self.assertEqual(row.status, STATUS_OK)
        self.assertAlmostEqual(row.total, 0.004)

    def test_low_stock_gets_alternatives(self):
        parts = [
            mk("C100", "PART-A", stock=2, price=0.2),
            mk("C101", "PART-B", stock=500, price=0.1),
            mk("C102", "PART-C", stock=500, price=0.08, package="0805"),
            mk("C103", "PART-D", stock=2, price=0.05),
            mk("C104", "PART-E", stock=500, price=0.09, lib="base"),
        ]
        client = FakeClient({"C100": parts})
        line = BomLine(value="PART-A", refs=["R1", "R2", "R3"], lcsc="C100")
        row = match_line(line, client)
        self.assertEqual(row.status, STATUS_LOW)
        alts = [a.code for a in row.alternatives]
        self.assertNotIn("C100", alts)
        self.assertNotIn("C102", alts)  # 封装不同
        self.assertNotIn("C103", alts)  # 库存不够
        self.assertEqual(set(alts), {"C101", "C104"})
        self.assertLessEqual(len(alts), 3)

    def test_lcsc_out_of_stock_falls_back_to_model_search_for_alternatives(self):
        client = FakeClient(
            {
                "C300": [
                    mk("C300", "STM32F103C8T6", stock=0, price=1.4, package="LQFP-48(7x7)"),
                    mk("C999", "UNRELATED", stock=100, package="0603"),
                ],
                "STM32F103C8T6": [
                    mk("C393540", "APM32F103C8T6", stock=500, price=1.19, package="LQFP-48(7x7)")
                ],
            }
        )
        line = BomLine(value="STM32F103C8T6", refs=["U1"], lcsc="C300")
        row = match_line(line, client)
        self.assertEqual(row.status, STATUS_OUT)
        self.assertEqual([a.code for a in row.alternatives], ["C393540"])
        self.assertIn("STM32F103C8T6", client.calls)

    def test_out_of_stock_and_unmatched(self):
        client = FakeClient(
            {"C200": [mk("C200", "GONE", stock=0, price=0.3), mk("C201", "FINE", stock=99, price=0.2)]}
        )
        line = BomLine(value="GONE", refs=["U1"], lcsc="C200")
        row = match_line(line, client)
        self.assertEqual(row.status, STATUS_OUT)
        self.assertEqual(row.match, "lcsc")
        self.assertEqual([a.code for a in row.alternatives], ["C201"])

        row2 = match_line(BomLine(value="NOTHING", refs=["U9"]), client)
        self.assertEqual(row2.status, STATUS_UNMATCHED)
        self.assertEqual(row2.match, "none")
        self.assertIsNone(row2.part)
        self.assertEqual(row2.alternatives, [])


class TestBuildQuote(unittest.TestCase):
    def test_skips_dnp_and_totals(self):
        client = FakeClient(
            {
                "C8734": [mk("C8734", "STM32F103C8T6", stock=100, price=1.5)],
                "10k 0603": [mk("C25804", "0603WAF1002T5E", stock=1000, price=0.002)],
            }
        )
        lines = [
            BomLine(value="STM32F103C8T6", refs=["U1"], lcsc="C8734"),
            BomLine(value="10k", footprint="R_0603", refs=["R1", "R2"]),
            BomLine(value="LED", refs=["D1"], dnp=True),
        ]
        quote = build_quote(lines, client, rate=7.2)
        self.assertEqual(len(quote.rows), 2)
        self.assertEqual(quote.dnp_count, 1)
        self.assertEqual(quote.component_count, 3)
        self.assertAlmostEqual(quote.total_usd, 1.504)
        self.assertAlmostEqual(quote.total_cny, round(1.504 * 7.2, 2))
        self.assertEqual(quote.count(STATUS_OK), 2)

    def test_progress_callback(self):
        seen = []
        client = FakeClient({})
        lines = [BomLine(value="A", refs=["U1"]), BomLine(value="B", refs=["U2"])]
        build_quote(lines, client, progress=lambda i, n, label: seen.append((i, n, label)))
        self.assertEqual([s[0] for s in seen], [1, 2])
        self.assertEqual(seen[0][1], 2)


if __name__ == "__main__":
    unittest.main()


class TestErrors(unittest.TestCase):
    def test_query_failure_marks_row(self):
        class Failing(FakeClient):
            def search(self, keyword, page_size=20, refresh=False, offline=None):
                if keyword == "BOOM":
                    raise JlcpcbError("无法连接")
                return super().search(keyword, page_size, refresh, offline)

        client = Failing({})
        row = match_line(BomLine(value="BOOM", refs=["U9"]), client)
        self.assertEqual(row.status, STATUS_ERROR)

    def test_build_quote_skips_mechanical(self):
        class Any(FakeClient):
            def search(self, keyword, page_size=20, refresh=False, offline=None):
                return [mk("C1", "10k")]

        lines = [
            BomLine(value="10k", refs=["R1"], footprint="Resistor_SMD:R_0603_1608Metric"),
            BomLine(value="MountingHole", refs=["H1"], footprint="MountingHole:MountingHole_2.2mm_M2", ignored=True),
        ]
        q = build_quote(lines, Any({}), max_workers=1)
        self.assertEqual(len(q.rows), 1)
        self.assertEqual(q.mechanical_count, 1)
