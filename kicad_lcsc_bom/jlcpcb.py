"""JLCPCB / LCSC 元器件查询客户端（纯标准库）。

接口来自 jlcpcb.com 零件搜索页使用的公开 JSON 端点，返回的是
JLCPCB/LCSC 全球站的美元价格与库存。数据仅作比价参考，最终以
下单页面为准。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

API_URL = (
    "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/"
    "smtGood/selectSmtComponentList"
)

_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Origin": "https://jlcpcb.com",
    "Referer": "https://jlcpcb.com/parts",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
}


class JlcpcbError(Exception):
    """查询失败（网络、接口变更、限流等）。"""


@dataclass
class Part:
    code: str
    mpn: str
    brand: str
    package: str
    category: str
    stock: int
    prices: list[tuple[int, int, float]] = field(default_factory=list)
    url: str = ""
    datasheet: str = ""
    library_type: str = ""
    description: str = ""

    def price_for(self, qty: int) -> Optional[float]:
        """取该数量对应的阶梯单价（USD）。"""
        for start, end, price in self.prices:
            if qty >= start and (end == -1 or qty <= end):
                return price
        if self.prices:
            return self.prices[-1][2]
        return None

    @property
    def is_basic(self) -> bool:
        return (self.library_type or "").lower() in ("base", "basic")

    @property
    def library_label(self) -> str:
        if self.is_basic:
            return "基础库"
        if (self.library_type or "").lower() == "expand":
            return "扩展库"
        return self.library_type or ""

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "mpn": self.mpn,
            "brand": self.brand,
            "package": self.package,
            "category": self.category,
            "stock": self.stock,
            "prices": self.prices,
            "url": self.url,
            "datasheet": self.datasheet,
            "library_type": self.library_type,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Part":
        return cls(
            code=str(d.get("code") or ""),
            mpn=str(d.get("mpn") or ""),
            brand=str(d.get("brand") or ""),
            package=str(d.get("package") or ""),
            category=str(d.get("category") or ""),
            stock=int(d.get("stock") or 0),
            prices=[tuple(p) for p in (d.get("prices") or [])],
            url=str(d.get("url") or ""),
            datasheet=str(d.get("datasheet") or ""),
            library_type=str(d.get("library_type") or ""),
            description=str(d.get("description") or ""),
        )

    @classmethod
    def from_api(cls, raw: dict) -> "Part":
        prices: list[tuple[int, int, float]] = []
        for p in raw.get("componentPrices") or []:
            try:
                prices.append((int(p.get("startNumber") or 0), int(p.get("endNumber") if p.get("endNumber") is not None else -1), float(p.get("productPrice") or 0)))
            except (TypeError, ValueError):
                continue
        prices.sort(key=lambda t: t[0])
        return cls(
            code=str(raw.get("componentCode") or ""),
            mpn=str(raw.get("componentModelEn") or ""),
            brand=str(raw.get("componentBrandEn") or ""),
            package=str(raw.get("componentSpecificationEn") or ""),
            category=str(raw.get("componentTypeEn") or ""),
            stock=int(raw.get("stockCount") or 0),
            prices=prices,
            url=str(raw.get("lcscGoodsUrl") or ""),
            datasheet=str(raw.get("dataManualUrl") or ""),
            library_type=str(raw.get("componentLibraryType") or ""),
            description=str(raw.get("describe") or ""),
        )


def _is_placeholder(raw: dict) -> bool:
    """过滤 JLCPCB Assembly 的占位器件（无库存、价格 0.02 的虚拟料号）。"""
    brand = str(raw.get("componentBrandEn") or "").strip().lower()
    return brand == "jlcpcb assembly"


def default_cache_dir() -> Path:
    env = os.environ.get("LCSC_BOM_CACHE")
    if env:
        return Path(env)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "kicad-lcsc-bom"


class JlcpcbClient:
    """带本地文件缓存的查询客户端。

    offline=True 时只读缓存、不发请求；缓存过期后仍会退回使用（stale），
    适合断网时快速出报价。
    """

    def __init__(
        self,
        cache_dir: Optional[str | Path] = None,
        timeout: float = 12.0,
        ttl_hours: float = 24.0,
        offline: bool = False,
        opener=None,
    ):
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.timeout = timeout
        self.ttl_hours = ttl_hours
        self.offline = offline
        self._opener = opener or urllib.request.urlopen

    # -- cache ---------------------------------------------------------
    def _cache_path(self, keyword: str, page_size: int) -> Path:
        key = hashlib.sha1(f"{keyword}|{page_size}|v1".encode("utf-8")).hexdigest()[:20]
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, keyword: str, page_size: int):
        p = self._cache_path(keyword, page_size)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None, None
        return data, p.stat().st_mtime

    def _write_cache(self, keyword: str, page_size: int, items: list[dict]) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {"ts": time.time(), "keyword": keyword, "page_size": page_size, "items": items}
            self._cache_path(keyword, page_size).write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass  # 缓存写失败不影响查询

    # -- api -----------------------------------------------------------
    def search(
        self,
        keyword: str,
        page_size: int = 20,
        refresh: bool = False,
        offline: Optional[bool] = None,
    ) -> list[Part]:
        keyword = " ".join((keyword or "").split())
        if not keyword:
            return []
        offline_mode = self.offline if offline is None else offline

        data, mtime = self._read_cache(keyword, page_size)
        fresh = data is not None and (time.time() - (data.get("ts") or 0)) <= self.ttl_hours * 3600
        if data is not None and fresh and not refresh:
            return [Part.from_dict(x) for x in data.get("items", [])]

        if offline_mode:
            if data is not None:
                return [Part.from_dict(x) for x in data.get("items", [])]
            return []

        items = self._fetch_with_retry(keyword, page_size)
        self._write_cache(keyword, page_size, items)
        return [Part.from_dict(x) for x in items]

    def _fetch_with_retry(self, keyword: str, page_size: int, attempts: int = 3):
        """接口偶尔会超时/断连，重试几次再报错，避免整份报价中断。"""
        last: Optional[JlcpcbError] = None
        for i in range(max(1, attempts)):
            try:
                return self._fetch(keyword, page_size)
            except JlcpcbError as exc:
                last = exc
                if i + 1 < attempts and ("无法连接" in str(exc) or "HTTP 5" in str(exc)):
                    time.sleep(1.0 * (i + 1))
                    continue
                raise
        raise last  # pragma: no cover

    def _fetch(self, keyword: str, page_size: int) -> list[dict]:
        payload = json.dumps(
            {"keyword": keyword, "currentPage": 1, "pageSize": page_size}
        ).encode("utf-8")
        req = urllib.request.Request(API_URL, data=payload, headers=_HEADERS, method="POST")
        try:
            with self._opener(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise JlcpcbError(f"JLCPCB 接口返回 HTTP {exc.code}，请稍后再试或检查网络。") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise JlcpcbError(
                f"无法连接 JLCPCB 接口（{exc}）。请检查网络/代理，或稍后再试。"
            ) from exc

        try:
            obj = json.loads(body)
        except json.JSONDecodeError as exc:
            raise JlcpcbError("JLCPCB 接口返回内容不是 JSON，接口可能已调整。") from exc

        if not isinstance(obj, dict):
            raise JlcpcbError("JLCPCB 接口返回格式异常。")
        code = obj.get("code")
        if code not in (200, "200", None) and not obj.get("data"):
            raise JlcpcbError(f"JLCPCB 接口错误：{obj.get('msg') or code}")

        page = ((obj.get("data") or {}).get("componentPageInfo") or {})
        raw_list = page.get("list") or []

        out: list[dict] = []
        for raw in raw_list:
            if not isinstance(raw, dict) or _is_placeholder(raw):
                continue
            try:
                out.append(Part.from_api(raw).to_dict())
            except Exception:
                continue
        return out
