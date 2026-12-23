import os
import unittest
from pathlib import Path

os.environ["LCSC_BOM_NO_REGISTER"] = "1"

from kicad_lcsc_bom.bom import group_parts, parts_from_board

FIX = Path(__file__).parent / "fixtures"

try:
    import pcbnew  # type: ignore

    HAS_PCBNEW = True
except Exception:  # pragma: no cover
    HAS_PCBNEW = False


@unittest.skipUnless(HAS_PCBNEW, "需要 KiCad 自带的 pcbnew 模块（用 /usr/bin/python3 运行）")
class TestBoardExtraction(unittest.TestCase):
    def test_demo_board(self):
        board = pcbnew.LoadBoard(str(FIX / "demo.kicad_pcb"))
        self.assertIsNotNone(board)
        parts = parts_from_board(board)
        by_ref = {p["ref"]: p for p in parts}
        self.assertEqual(by_ref["U1"]["lcsc"], "C8734")
        self.assertEqual(by_ref["U1"]["value"], "STM32F103C8T6")
        self.assertEqual(by_ref["U2"]["mpn"], "AMS1117-3.3")
        self.assertTrue(by_ref["D1"]["dnp"])
        self.assertFalse(by_ref["R1"]["dnp"])
        self.assertIn("R_0603", by_ref["R1"]["footprint"])

        lines = group_parts(parts)
        by_value = {ln.value: ln for ln in lines if not ln.dnp}
        self.assertEqual(by_value["10k"].refs, ["R1", "R2"])
        self.assertEqual(by_value["100nF"].refs, ["C1", "C2"])


if __name__ == "__main__":
    unittest.main()
