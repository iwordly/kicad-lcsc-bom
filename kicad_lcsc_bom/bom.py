"""BOM 提取与解析：不依赖 KiCad，可独立测试。"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

_LCSC_RE = re.compile(r"C\s*\d{3,}", re.IGNORECASE)

_PKG_RE = re.compile(
    r"(?i)\b("
    r"0201|0402|0603|0805|1206|1210|1812|2010|2512|"
    r"SOT-?23(?:-\d+)?|SOT-?223(?:-\d+)?|SOD-?123|SOD-?323|"
    r"SOIC-?\d+|TSSOP-?\d+|SSOP-?\d+|MSOP-?\d+|"
    r"QFN-?\d+|LQFP-?\d+|TQFP-?\d+|QFP-?\d+|DIP-?\d+|"
    r"TO-?220(?:-\d+)?|HC-?49|3225|2520|2016|1612"
    r")\b"
)

_MECH_RE = re.compile(
    r"(?i)(mountinghole|mounting_hole|fiducial|testpoint|test_point|logo|logotype|"
    r"graphic|net_?tie|solderjumper|hook|hole)"
)

_REF_SPLIT_RE = re.compile(r"[,;\s]+")
_NAT_RE = re.compile(r"^([^\d]*)(\d+)(.*)$")


@dataclass
class BomLine:
    """BOM 中的一行（同名器件已合并）。"""

    value: str
    footprint: str = ""
    refs: list[str] = field(default_factory=list)
    lcsc: str = ""
    mpn: str = ""
    dnp: bool = False
    ignored: bool = False  # 机械件/图形/占位封装，不参与比价

    @property
    def quantity(self) -> int:
        return len(self.refs)

    @property
    def refs_text(self) -> str:
        return ", ".join(self.refs)


def normalize_lcsc(text: str) -> str:
    """从任意文本里抽出立创编号（C 开头），抽不到返回空串。"""
    if not text:
        return ""
    m = _LCSC_RE.search(text)
    if not m:
        return ""
    return m.group(0).replace(" ", "").upper()


def guess_package(footprint: str) -> str:
    """从 KiCad 封装名里猜出封装代号，用于补全搜索关键字。

    例：Resistor_SMD:R_0603_1608Metric -> 0603
        Package_QFP:LQFP-48_7x7mm_P0.5mm -> LQFP-48
    """
    if not footprint:
        return ""
    m = _PKG_RE.search(footprint.replace("_", " "))
    if not m:
        return ""
    pkg = m.group(1).upper().replace(" ", "")
    if pkg.startswith("SOT-223"):  # SOT-223 天生 3 脚，后缀 -3 没有信息量
        return "SOT-223"
    return pkg


def natural_ref_key(ref: str):
    """R2 排在 R10 前面。"""
    m = _NAT_RE.match(ref)
    if not m:
        return (ref.upper(), 0, "")
    return (m.group(1).upper(), int(m.group(2)), m.group(3).upper())


def _clean(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if s in ("~", "-"):
        return ""
    return s


def is_mechanical(value: str, footprint: str) -> bool:
    """判断是否是安装孔、定位点、logo 等非电气元件。"""
    name = (footprint or "").split(":")[-1]
    if name and _MECH_RE.search(name):
        return True
    if "**" in (value or ""):
        return True
    return False


def group_parts(parts: Iterable[dict]) -> list[BomLine]:
    """把元件列表按 (value, footprint, lcsc, mpn, dnp) 合并成 BOM 行。

    每个 part 是 dict：ref, value, footprint, lcsc, mpn, dnp。
    """
    buckets: dict[tuple, BomLine] = {}
    for p in parts:
        ref = _clean(p.get("ref"))
        if not ref or ref.startswith("#"):
            continue
        value = _clean(p.get("value"))
        footprint = _clean(p.get("footprint"))
        lcsc = normalize_lcsc(_clean(p.get("lcsc")))
        mpn = _clean(p.get("mpn"))
        dnp = bool(p.get("dnp"))
        key = (value, footprint, lcsc, mpn, dnp)
        line = buckets.get(key)
        if line is None:
            line = BomLine(
                value=value,
                footprint=footprint,
                lcsc=lcsc,
                mpn=mpn,
                dnp=dnp,
                ignored=is_mechanical(value, footprint) and not (lcsc or mpn),
            )
            buckets[key] = line
        line.refs.append(ref)

    lines = list(buckets.values())
    for line in lines:
        line.refs.sort(key=natural_ref_key)
    lines.sort(key=lambda ln: natural_ref_key(ln.refs[0]) if ln.refs else ("", 0, ""))
    return lines


# ---------------------------------------------------------------------------
# 从 KiCad BOARD 对象提取（鸭子类型，import pcbnew 由调用方负责）
# ---------------------------------------------------------------------------

_LCSC_FIELD_NAMES = ("LCSC", "LCSC Part", "LCSC Part #", "LCSC Part Number", "LCSC_PART", "LCSC_CODE", "JLCPCB Part", "JLCPCB Part #")
_MPN_FIELD_NAMES = ("MPN", "Part Number", "Mfr Part", "MFR Part Number", "Manufacturer Part", "Manufacturer Part Number")


def _field_get(fields: dict, names) -> str:
    low = {str(k).lower(): str(v) for k, v in fields.items()}
    for n in names:
        v = low.get(n.lower(), "").strip()
        if v:
            return v
    return ""


def _fields_of(footprint) -> dict:
    try:
        raw = footprint.GetFieldsText()
    except Exception:
        return {}
    try:
        return {str(k): str(v) for k, v in dict(raw).items()}
    except Exception:
        try:
            return {str(k): str(v) for k, v in raw.items()}
        except Exception:
            return {}


def parts_from_board(board) -> list[dict]:
    """从 pcbnew.BOARD 读取所有封装，返回 part 字典列表。"""
    parts: list[dict] = []
    for fp in board.GetFootprints():
        try:
            ref = str(fp.GetReference()).strip()
        except Exception:
            continue
        if not ref or ref.startswith("#"):
            continue
        try:
            dnp = bool(fp.IsDNP())
        except Exception:
            dnp = False
        try:
            value = str(fp.GetValue()).strip()
        except Exception:
            value = ""
        try:
            footprint = str(fp.GetFPIDAsString())
        except Exception:
            footprint = ""
        fields = _fields_of(fp)
        parts.append(
            {
                "ref": ref,
                "value": value,
                "footprint": footprint,
                "lcsc": normalize_lcsc(_field_get(fields, _LCSC_FIELD_NAMES)),
                "mpn": _field_get(fields, _MPN_FIELD_NAMES),
                "dnp": dnp,
            }
        )
    return parts


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

_REF_KEYS = {"reference", "references", "ref", "refs", "designator", "designators", "refdes", "位号", "元件位号"}
_VALUE_KEYS = {"value", "comment", "值", "元件值", "标称值"}
_FP_KEYS = {"footprint", "footprints", "package", "封装"}
_QTY_KEYS = {"qty", "quantity", "数量"}
_LCSC_KEYS = {"lcsc", "lcscpart", "lcscpartnumber", "lcsc编号", "商品编号", "立创编号", "立创料号", "jlcpcbpart", "jlcpcbpartnumber"}
_MPN_KEYS = {"mpn", "manufacturerpart", "manufacturerpartnumber", "mfrpart", "mfrpartnumber", "partnumber", "型号", "厂家型号"}
_DNP_KEYS = {"dnp", "donotpopulate", "notfitted", "不贴装", "不贴", "不焊"}


def _norm_header(h: str) -> str:
    return re.sub(r"[\s_\-\(\)#\.]+", "", (h or "").strip().lower())


def _find_col(headers: list[str], keys: set[str]) -> Optional[int]:
    norm = [_norm_header(h) for h in headers]
    for i, n in enumerate(norm):
        if n in keys:
            return i
    # 宽松匹配：包含关系（例如 "Reference (designator)" / "LCSC Part Number"）
    for i, n in enumerate(norm):
        if not n:
            continue
        for k in keys:
            if len(k) >= 4 and (k in n or n in k):
                return i
    return None


def parse_bom_text(text: str) -> list[BomLine]:
    """解析 KiCad 导出的 BOM CSV（也兼容常见自定义表头）。"""
    text = text.lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        return []

    headers = rows[0]
    col_ref = _find_col(headers, _REF_KEYS)
    if col_ref is None:
        raise ValueError("无法识别 BOM 表头：需要 Reference / Designator / 位号 列。")
    col_val = _find_col(headers, _VALUE_KEYS)
    col_fp = _find_col(headers, _FP_KEYS)
    col_qty = _find_col(headers, _QTY_KEYS)
    col_lcsc = _find_col(headers, _LCSC_KEYS)
    col_mpn = _find_col(headers, _MPN_KEYS)
    col_dnp = _find_col(headers, _DNP_KEYS)

    parts: list[dict] = []
    for row in rows[1:]:
        def cell(idx):
            if idx is None or idx >= len(row):
                return ""
            return (row[idx] or "").strip()

        refs = [r for r in _REF_SPLIT_RE.split(cell(col_ref)) if r]
        if not refs:
            continue
        value = cell(col_val)
        footprint = cell(col_fp)
        lcsc = cell(col_lcsc)
        mpn = cell(col_mpn)
        dnp_raw = cell(col_dnp).strip().lower()
        dnp = dnp_raw in {"1", "true", "yes", "y", "x", "dnp", "dni", "不贴", "不贴装", "不焊"}
        for ref in refs:
            parts.append(
                {
                    "ref": ref,
                    "value": value,
                    "footprint": footprint,
                    "lcsc": lcsc,
                    "mpn": mpn,
                    "dnp": dnp,
                }
            )
        # 行里带数量但位号只有一个的情况：按数量补齐占位，保证数量正确
        qty_cell = cell(col_qty)
        if len(refs) == 1 and qty_cell.isdigit() and int(qty_cell) > 1:
            for k in range(2, int(qty_cell) + 1):
                parts.append(
                    {
                        "ref": f"{refs[0]}#{k}",
                        "value": value,
                        "footprint": footprint,
                        "lcsc": lcsc,
                        "mpn": mpn,
                        "dnp": dnp,
                    }
                )
    return group_parts(parts)


def parse_bom_csv(path: str | Path) -> list[BomLine]:
    p = Path(path)
    data = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover
        text = data.decode("utf-8", errors="replace")
    return parse_bom_text(text)


def search_keyword(line: BomLine) -> str:
    """为「只有 Value」的行拼搜索词：值 + 从封装猜出的封装代号。"""
    value = (line.value or "").strip()
    pkg = guess_package(line.footprint)
    if pkg and pkg.lower() not in value.lower():
        return f"{value} {pkg}".strip()
    return value
