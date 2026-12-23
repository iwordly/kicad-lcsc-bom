import unittest
from pathlib import Path

from kicad_lcsc_bom.bom import (
    BomLine,
    group_parts,
    guess_package,
    natural_ref_key,
    normalize_lcsc,
    parse_bom_csv,
    parse_bom_text,
    search_keyword,
)

FIX = Path(__file__).parent / "fixtures"


class TestNormalize(unittest.TestCase):
    def test_lcsc(self):
        self.assertEqual(normalize_lcsc("C8734"), "C8734")
        self.assertEqual(normalize_lcsc(" c 12345 "), "C12345")
        self.assertEqual(normalize_lcsc("STM32-C8734-demo"), "C8734")
        self.assertEqual(normalize_lcsc("无"), "")
        self.assertEqual(normalize_lcsc(""), "")
        self.assertEqual(normalize_lcsc(None), "")


class TestPackage(unittest.TestCase):
    def test_0603(self):
        self.assertEqual(guess_package("Resistor_SMD:R_0603_1608Metric"), "0603")
        self.assertEqual(guess_package("Capacitor_SMD:C_0603_1608Metric"), "0603")

    def test_qfp(self):
        self.assertEqual(guess_package("Package_QFP:LQFP-48_7x7mm_P0.5mm"), "LQFP-48")

    def test_sot(self):
        self.assertEqual(guess_package("Package_TO_SOT_SMD:SOT-223-3_TabPin2"), "SOT-223")

    def test_unknown(self):
        self.assertEqual(guess_package(""), "")
        self.assertEqual(guess_package("MyLib:WeirdThing"), "")


class TestGroup(unittest.TestCase):
    def test_merge_and_natural_sort(self):
        parts = [
            {"ref": "R10", "value": "10k", "footprint": "R_0603"},
            {"ref": "R2", "value": "10k", "footprint": "R_0603"},
            {"ref": "R1", "value": "1k", "footprint": "R_0603"},
            {"ref": "#PWR01", "value": "GND"},
        ]
        lines = group_parts(parts)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].refs, ["R1"])
        self.assertEqual(lines[1].refs, ["R2", "R10"])
        self.assertEqual(lines[1].quantity, 2)

    def test_natural_key(self):
        self.assertLess(natural_ref_key("R2"), natural_ref_key("R10"))
        self.assertLess(natural_ref_key("C1"), natural_ref_key("R1"))


class TestCsv(unittest.TestCase):
    def test_fixture(self):
        lines = parse_bom_csv(FIX / "kicad_bom.csv")
        by_value = {}
        for ln in lines:
            by_value.setdefault(ln.value, []).append(ln)
        r = by_value["10k"][0]
        self.assertEqual(r.refs, ["R1", "R2"])
        self.assertEqual(r.quantity, 2)
        self.assertEqual(r.lcsc, "C25804")
        u1 = by_value["STM32F103C8T6"][0]
        self.assertEqual(u1.lcsc, "C8734")
        self.assertEqual(u1.footprint, "Package_QFP:LQFP-48_7x7mm_P0.5mm")
        leds = {ln.dnp: ln for ln in by_value["LED"]}
        self.assertEqual(leds[False].refs, ["D1"])
        self.assertEqual(leds[True].refs, ["D2"])

    def test_chinese_header(self):
        text = "位号,元件值,封装,立创编号\n\"C1, C2\",100nF,C_0603,C1590\n"
        lines = parse_bom_text(text)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].refs, ["C1", "C2"])
        self.assertEqual(lines[0].lcsc, "C1590")

    def test_qty_padding(self):
        text = "Designator,Value,Quantity\nR1,10k,3\n"
        lines = parse_bom_text(text)
        self.assertEqual(lines[0].quantity, 3)

    def test_bad_header(self):
        with self.assertRaises(ValueError):
            parse_bom_text("foo,bar\n1,2\n")

    def test_empty(self):
        self.assertEqual(parse_bom_text(""), [])


class TestKeyword(unittest.TestCase):
    def test_passive(self):
        ln = BomLine(value="10k", footprint="Resistor_SMD:R_0603_1608Metric", refs=["R1"])
        self.assertEqual(search_keyword(ln), "10k 0603")

    def test_already_has_package(self):
        ln = BomLine(value="100nF 0603", footprint="C_0603", refs=["C1"])
        self.assertEqual(search_keyword(ln), "100nF 0603")

    def test_ic(self):
        ln = BomLine(value="STM32F103C8T6", footprint="Package_QFP:LQFP-48_7x7mm_P0.5mm", refs=["U1"])
        self.assertEqual(search_keyword(ln), "STM32F103C8T6 LQFP-48")


if __name__ == "__main__":
    unittest.main()


class TestMechanical(unittest.TestCase):
    def test_mounting_hole_and_logo_are_ignored(self):
        lines = group_parts(
            [
                {"ref": "H1", "value": "MountingHole_2.2mm_M2", "footprint": "MountingHole:MountingHole_2.2mm_M2"},
                {"ref": "G1", "value": "Val**", "footprint": "footprints:dark_logotype_horizontal"},
                {"ref": "R1", "value": "10k", "footprint": "Resistor_SMD:R_0603_1608Metric"},
            ]
        )
        by_ref = {ln.refs[0]: ln for ln in lines}
        self.assertTrue(by_ref["H1"].ignored)
        self.assertTrue(by_ref["G1"].ignored)
        self.assertFalse(by_ref["R1"].ignored)

    def test_mechanical_with_lcsc_is_kept(self):
        lines = group_parts(
            [{"ref": "TP1", "value": "TP", "footprint": "TestPoint:TestPoint_Pad", "lcsc": "C1234"}]
        )
        self.assertFalse(lines[0].ignored)
