import csv
import tempfile
import unittest
from pathlib import Path

from kicad_lcsc_bom.bom import BomLine
from kicad_lcsc_bom.export import fmt_money, render_html, write_csv, write_html
from kicad_lcsc_bom.jlcpcb import Part
from kicad_lcsc_bom.quote import STATUS_LOW, STATUS_OK, Quote, QuoteRow


def _part():
    return Part(
        code="C8734",
        mpn="STM32F103C8T6",
        brand="STMicroelectronics",
        package="LQFP-48(7x7)",
        category="Microcontrollers",
        stock=212549,
        prices=[(1, 9, 1.4406), (10, -1, 1.2453)],
        url="https://www.lcsc.com/product/C8734",
        library_type="expand",
    )


def _quote():
    p = _part()
    rows = [
        QuoteRow(line=BomLine(value="STM32F103C8T6", refs=["U1"], lcsc="C8734"), part=p, match="lcsc", unit_price=1.4406, total=1.4406, status=STATUS_OK),
        QuoteRow(
            line=BomLine(value="10k <script>", footprint="R_0603", refs=["R1", "R2", "R3"]),
            part=None,
            match="none",
            unit_price=None,
            total=None,
            status=STATUS_LOW,
            alternatives=[p],
        ),
    ]
    return Quote(rows=rows, dnp_count=2, rate=7.2, generated_at="2026-12-23 11:30")


class TestFormat(unittest.TestCase):
    def test_money(self):
        self.assertEqual(fmt_money(None), "—")
        self.assertEqual(fmt_money(0.0069), "$0.0069")
        self.assertEqual(fmt_money(1.4406), "$1.44")
        self.assertEqual(fmt_money(2.0, 2), "$2.00")


class TestExport(unittest.TestCase):
    def test_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "quote.csv"
            write_csv(_quote(), p)
            raw = p.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
            self.assertEqual(rows[0][0], "位号")
            self.assertEqual(rows[1][0], "U1")
            self.assertEqual(rows[1][5], "C8734")
            self.assertIn("充足", rows[1][11])
            self.assertEqual(rows[2][0], "R1, R2, R3")
            self.assertEqual(rows[2][13], "C8734 STM32F103C8T6")

    def test_html_escapes_and_contains_summary(self):
        html = render_html(_quote())
        self.assertIn("BOM 比价单", html)
        self.assertIn("STM32F103C8T6", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("10k <script>", html)
        self.assertIn("库存不足", html)
        self.assertIn("C8734", html)
        self.assertIn("$1.44", html)
        self.assertIn("7.20", html)

    def test_write_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sub" / "quote.html"
            write_html(_quote(), p)
            self.assertTrue(p.exists())
            self.assertIn("<!DOCTYPE html>", p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
