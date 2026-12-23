"""把 BOM 行与 JLCPCB/LCSC 查询结果匹配，生成报价单。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from .bom import BomLine, guess_package, search_keyword
from .jlcpcb import JlcpcbClient, JlcpcbError, Part

STATUS_OK = "ok"
STATUS_LOW = "low"
STATUS_OUT = "out"
STATUS_UNMATCHED = "unmatched"
STATUS_ERROR = "error"

STATUS_LABELS = {
    STATUS_OK: "充足",
    STATUS_LOW: "库存不足",
    STATUS_OUT: "无库存",
    STATUS_UNMATCHED: "未找到",
    STATUS_ERROR: "查询失败",
}

MATCH_LABELS = {
    "lcsc": "立创编号",
    "mpn": "型号精确",
    "value": "型号/值匹配",
    "none": "未匹配",
}

DEFAULT_RATE = 7.2  # USD -> CNY 估算汇率，可在界面/命令行修改


@dataclass
class QuoteRow:
    line: BomLine
    part: Optional[Part] = None
    match: str = "none"
    unit_price: Optional[float] = None
    total: Optional[float] = None
    status: str = STATUS_UNMATCHED
    candidates: int = 0
    alternatives: list[Part] = field(default_factory=list)

    @property
    def qty(self) -> int:
        return self.line.quantity


@dataclass
class Quote:
    rows: list[QuoteRow] = field(default_factory=list)
    dnp_count: int = 0
    mechanical_count: int = 0
    rate: float = DEFAULT_RATE
    currency: str = "USD"
    source: str = "JLCPCB / LCSC 公共零件接口"
    generated_at: str = ""

    @property
    def total_usd(self) -> float:
        return round(sum(r.total or 0.0 for r in self.rows), 4)

    @property
    def total_cny(self) -> float:
        return round(self.total_usd * self.rate, 2)

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r.status == status)

    @property
    def active_rows(self) -> list[QuoteRow]:
        return self.rows

    @property
    def component_count(self) -> int:
        return sum(r.qty for r in self.rows)

    @property
    def unmatched_refs(self) -> list[str]:
        refs: list[str] = []
        for r in self.rows:
            if r.status in (STATUS_UNMATCHED, STATUS_OUT, STATUS_LOW):
                refs.extend(r.line.refs)
        return refs


def _exact_key(s: str) -> str:
    return (s or "").strip().casefold()


def _pick_part(candidates: list[Part], line: BomLine) -> Optional[Part]:
    if not candidates:
        return None
    wanted = {_exact_key(line.mpn), _exact_key(line.value)}
    wanted.discard("")

    def exact(p: Part) -> bool:
        return _exact_key(p.mpn) in wanted

    ordered = (
        [p for p in candidates if exact(p) and p.stock > 0 and p.prices]
        + [p for p in candidates if exact(p)]
        + [p for p in candidates if p.stock > 0 and p.prices]
        + list(candidates)
    )
    return ordered[0] if ordered else None


def _find_alternatives(
    chosen: Optional[Part], candidates: list[Part], line: BomLine, qty: int, limit: int = 3
) -> list[Part]:
    pool: list[Part] = []
    seen: set[str] = set()
    pkg = (chosen.package if chosen else "") or guess_package(line.footprint)

    for p in candidates:
        if not p or not p.code:
            continue
        if chosen and p.code == chosen.code:
            continue
        if p.code in seen:
            continue
        if p.stock <= 0 or p.stock < qty:
            continue
        if not p.prices:
            continue
        if pkg and p.package and p.package.strip().casefold() != pkg.strip().casefold():
            continue
        pool.append(p)
        seen.add(p.code)

    if not pool and pkg:
        # 同封装放宽：也接受无封装信息的候选
        for p in candidates:
            if p and p.code and (not chosen or p.code != chosen.code) and p.code not in seen:
                if p.stock >= qty and p.prices:
                    pool.append(p)
                    seen.add(p.code)

    def sort_key(p: Part):
        price = p.price_for(qty)
        return (price if price is not None else 9e9, 0 if p.is_basic else 1)

    pool.sort(key=sort_key)
    return pool[:limit]


def line_keyword(line: BomLine) -> tuple[str, str]:
    """返回 (搜索关键字, 匹配模式)，模式为 lcsc / mpn / value / none。"""
    if line.lcsc:
        return line.lcsc, "lcsc"
    if line.mpn:
        return line.mpn, "mpn"
    if line.value:
        return search_keyword(line), "value"
    return "", "none"


def match_line(
    line: BomLine,
    client: JlcpcbClient,
    page_size: int = 20,
    refresh: bool = False,
    offline: Optional[bool] = None,
    max_alternatives: int = 3,
    prefetched: Optional[dict[str, list[Part]]] = None,
) -> QuoteRow:
    """查询并匹配单行 BOM。prefetched 可传入已经查好的 {关键字: 结果}。"""
    candidates: list[Part] = []
    match = "none"
    part: Optional[Part] = None
    keyword, mode = line_keyword(line)

    if keyword:
        if prefetched is not None and keyword in prefetched:
            candidates = prefetched[keyword]
        else:
            try:
                candidates = client.search(keyword, page_size=page_size, refresh=refresh, offline=offline)
            except JlcpcbError:
                return QuoteRow(line=line, status=STATUS_ERROR)

    if mode == "lcsc":
        part = next((c for c in candidates if c.code.upper() == line.lcsc.upper()), None)
        if part is not None:
            match = "lcsc"
        else:
            part = _pick_part(candidates, line)
            match = "value" if part else "none"
    elif mode == "mpn":
        part = _pick_part(candidates, line)
        if part is not None:
            match = "mpn" if _exact_key(part.mpn) == _exact_key(line.mpn) else "value"
    elif mode == "value":
        part = _pick_part(candidates, line)
        match = "value" if part else "none"

    qty = line.quantity
    if part is None:
        status = STATUS_UNMATCHED
        unit_price = total = None
    else:
        unit_price = part.price_for(qty)
        total = round(unit_price * qty, 4) if unit_price is not None else None
        if part.stock <= 0:
            status = STATUS_OUT
        elif part.stock < qty:
            status = STATUS_LOW
        else:
            status = STATUS_OK

    alternatives: list[Part] = []
    if status != STATUS_OK:
        pool = list(candidates)
        # 用立创编号搜出来的候选里往往没有同封装的可替代料（按 C 编号搜索
        # 会召回一堆名字里带 Cxxxx 的无关型号），这时再用型号裸词补查一次，
        # 由 _find_alternatives 按封装/库存过滤。mpn 模式本身就用型号搜，不用补。
        if part is not None and mode == "lcsc":
            extra_kw = (part.mpn or line.value or "").strip()
            if extra_kw and extra_kw != keyword:
                try:
                    if prefetched is not None and extra_kw in prefetched:
                        extra = prefetched[extra_kw]
                    else:
                        extra = client.search(
                            extra_kw, page_size=page_size, refresh=refresh, offline=offline
                        )
                    pool.extend(extra)
                except Exception:
                    pass
        alternatives = _find_alternatives(part, pool, line, qty, limit=max_alternatives)

    return QuoteRow(
        line=line,
        part=part,
        match=match,
        unit_price=unit_price,
        total=total,
        status=status,
        candidates=len(candidates),
        alternatives=alternatives,
    )


def build_quote(
    lines: list[BomLine],
    client: JlcpcbClient,
    rate: float = DEFAULT_RATE,
    page_size: int = 20,
    refresh: bool = False,
    offline: Optional[bool] = None,
    max_alternatives: int = 3,
    progress: Optional[Callable[[int, int, str], None]] = None,
    max_workers: int = 4,
) -> Quote:
    """批量查询并生成报价。DNP 行不计入报价。

    先对去重后的关键字并发查询（默认 4 路），再逐行匹配，避免重复请求。
    """
    active = [ln for ln in lines if not ln.dnp and not ln.ignored]
    dnp_count = sum(ln.quantity for ln in lines if ln.dnp)
    mechanical_count = sum(ln.quantity for ln in lines if ln.ignored and not ln.dnp)

    keywords: list[str] = []
    seen: set[str] = set()
    for ln in active:
        kw, _mode = line_keyword(ln)
        if kw and kw not in seen:
            seen.add(kw)
            keywords.append(kw)

    prefetched: dict[str, list[Part]] = {}

    def _fetch(kw: str) -> tuple[str, list[Part]]:
        try:
            return kw, client.search(kw, page_size=page_size, refresh=refresh, offline=offline)
        except JlcpcbError:
            # 预取失败不中断：逐行匹配时会再试一次，仍失败则标为「查询失败」
            return kw, []

    if keywords:
        workers = max(1, min(int(max_workers or 1), len(keywords)))
        if workers == 1:
            for kw in keywords:
                prefetched[kw] = _fetch(kw)[1]
        else:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                for kw, parts in ex.map(_fetch, keywords):
                    prefetched[kw] = parts

    rows: list[QuoteRow] = []
    total = len(active)
    for i, line in enumerate(active, start=1):
        if progress:
            label = line.refs_text or line.value
            progress(i, total, label)
        rows.append(
            match_line(
                line,
                client,
                page_size=page_size,
                refresh=refresh,
                offline=offline,
                max_alternatives=max_alternatives,
                prefetched=prefetched,
            )
        )

    import datetime as _dt

    quote = Quote(
        rows=rows,
        dnp_count=dnp_count,
        mechanical_count=mechanical_count,
        rate=rate,
        generated_at=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    return quote
