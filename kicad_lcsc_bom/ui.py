"""wxPython 对话框：显示报价、刷新、导出、打开商品页。"""

from __future__ import annotations

import threading
import time
import webbrowser

import wx

from .bom import BomLine
from .export import fmt_int, fmt_money, write_csv, write_html
from .jlcpcb import JlcpcbClient
from .quote import (
    DEFAULT_RATE,
    MATCH_LABELS,
    STATUS_LABELS,
    STATUS_LOW,
    STATUS_OUT,
    STATUS_ERROR,
    STATUS_UNMATCHED,
    Quote,
    build_quote,
)

COL_REFS = 0
COL_VALUE = 1
COL_FP = 2
COL_QTY = 3
COL_CODE = 4
COL_BRAND = 5
COL_STOCK = 6
COL_UNIT = 7
COL_TOTAL = 8
COL_MATCH = 9
COL_STATUS = 10

COLUMNS = [
    ("位号", 140),
    ("型号", 100),
    ("封装", 150),
    ("数量", 44),
    ("匹配到的料（立创编号 / 型号）", 208),
    ("品牌", 110),
    ("库存", 70),
    ("单价 $", 70),
    ("小计 $", 72),
    ("匹配", 84),
    ("状态", 144),
]


class QuoteDialog(wx.Dialog):
    def __init__(
        self,
        parent,
        lines: list[BomLine],
        dnp_count: int = 0,
        client=None,
        rate: float = DEFAULT_RATE,
        auto_start: bool = True,
    ):
        super().__init__(
            parent,
            title="LCSC BOM 比价",
            size=(1260, 720),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.lines = lines
        self.dnp_count = dnp_count
        self.rate = rate
        self.client = client or JlcpcbClient()
        self.quote: Quote | None = None
        self._busy = False
        self._build_ui()
        self.Centre()
        if auto_start:
            self.start_request(refresh=False)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        self.headline = wx.StaticText(panel, label="BOM 比价 · JLCPCB / LCSC")
        font = self.headline.GetFont()
        font.SetPointSize(max(font.GetPointSize() + 4, 13))
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.headline.SetFont(font)

        self.summary = wx.StaticText(panel, label="正在准备…")
        self.summary.SetForegroundColour(wx.Colour(90, 82, 70))

        outer.Add(self.headline, 0, wx.LEFT | wx.RIGHT | wx.TOP, 16)
        outer.Add(self.summary, 0, wx.LEFT | wx.RIGHT | wx.TOP | wx.BOTTOM, 16)

        self.list = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SIMPLE)
        for i, (title, width) in enumerate(COLUMNS):
            self.list.InsertColumn(i, title, width=width)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_open_link)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_select)
        outer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 16)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.hint = wx.StaticText(panel, label="双击一行打开立创商品页 · 选中带替代料的行可查看建议")
        self.hint.SetForegroundColour(wx.Colour(140, 130, 115))
        btn_row.Add(self.hint, 0, wx.ALIGN_CENTER_VERTICAL)

        btn_row.AddStretchSpacer()

        self.btn_refresh = wx.Button(panel, label="刷新价格")
        self.btn_csv = wx.Button(panel, label="导出 CSV")
        self.btn_html = wx.Button(panel, label="导出 HTML")
        self.btn_close = wx.Button(panel, id=wx.ID_CANCEL, label="关闭")
        for b in (self.btn_refresh, self.btn_csv, self.btn_html, self.btn_close):
            btn_row.Add(b, 0, wx.LEFT, 8)

        self.btn_refresh.Bind(wx.EVT_BUTTON, self.on_refresh)
        self.btn_csv.Bind(wx.EVT_BUTTON, self.on_export_csv)
        self.btn_html.Bind(wx.EVT_BUTTON, self.on_export_html)
        self.btn_close.Bind(wx.EVT_BUTTON, self.on_close)
        self.btn_csv.Enable(False)
        self.btn_html.Enable(False)

        outer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 16)
        panel.SetSizer(outer)
        self.Bind(wx.EVT_CLOSE, lambda evt: self.EndModal(wx.ID_CANCEL))

    def _enable_action_buttons(self, enabled: bool) -> None:
        self.btn_refresh.Enable(enabled)
        has_quote = self.quote is not None
        self.btn_csv.Enable(enabled and has_quote)
        self.btn_html.Enable(enabled and has_quote)

    # --------------------------------------------------------------- query
    def start_request(self, refresh: bool = False) -> None:
        if self._busy:
            return
        self._busy = True
        self._enable_action_buttons(False)
        self.quote = None
        self.list.DeleteAllItems()
        self.summary.SetLabel("正在查询 JLCPCB / LCSC 价格…")
        threading.Thread(target=self._work, args=(refresh,), daemon=True).start()

    def _work(self, refresh: bool) -> None:
        try:
            quote = build_quote(
                self.lines,
                self.client,
                rate=self.rate,
                refresh=refresh,
                progress=lambda i, n, label: wx.CallAfter(self._on_progress, i, n, label),
            )
            wx.CallAfter(self._on_done, quote, None)
        except Exception as exc:  # noqa: BLE001 - 需要把错误显示给用户
            wx.CallAfter(self._on_done, None, exc)

    def _on_progress(self, i: int, n: int, label: str) -> None:
        if not self._busy:
            return
        text = f"正在查询 {i}/{n}：{label}"
        if len(text) > 60:
            text = text[:57] + "…"
        self.summary.SetLabel(text)

    def _on_done(self, quote: Quote | None, error: Exception | None) -> None:
        self._busy = False
        if error is not None:
            msg = str(error) or error.__class__.__name__
            self.summary.SetLabel("查询失败：" + msg)
            self._enable_action_buttons(True)
            wx.MessageBox(
                msg + "\n\n提示：插件需要访问 jlcpcb.com；断网或接口受限时会失败。",
                "查询失败",
                wx.OK | wx.ICON_ERROR,
                self,
            )
            return
        self.quote = quote
        self._populate(quote)
        self._enable_action_buttons(True)

    def _populate(self, quote: Quote) -> None:
        ok = quote.count("ok")
        issues = len(quote.rows) - ok
        summary = (
            f"{len(quote.rows)} 行 · 元件 {quote.component_count} 个 · "
            f"合计 {fmt_money(quote.total_usd)}（约 ¥{quote.total_cny:,.2f}）· 需处理 {issues} 行"
        )
        if quote.dnp_count:
            summary += f" · 已跳过 DNP {quote.dnp_count} 个"
        if quote.mechanical_count:
            summary += f" · 已跳过安装孔/图形 {quote.mechanical_count} 个"
        self.summary.SetLabel(summary)

        colours = {
            "ok": wx.Colour(59, 102, 93),
            STATUS_LOW: wx.Colour(150, 100, 20),
            STATUS_OUT: wx.Colour(160, 40, 30),
            STATUS_UNMATCHED: wx.Colour(160, 40, 30),
            STATUS_ERROR: wx.Colour(120, 60, 120),
        }
        self.list.DeleteAllItems()
        for idx, r in enumerate(quote.rows):
            part = r.part
            self.list.InsertItem(idx, r.line.refs_text)
            self.list.SetItem(idx, COL_VALUE, r.line.value)
            self.list.SetItem(idx, COL_FP, r.line.footprint)
            self.list.SetItem(idx, COL_QTY, str(r.qty))
            self.list.SetItem(idx, COL_CODE, f"{part.code}  {part.mpn}" if part else "—")
            self.list.SetItem(idx, COL_BRAND, part.brand if part else "—")
            self.list.SetItem(idx, COL_STOCK, fmt_int(part.stock) if part else "—")
            self.list.SetItem(idx, COL_UNIT, fmt_money(r.unit_price))
            self.list.SetItem(idx, COL_TOTAL, fmt_money(r.total))
            self.list.SetItem(idx, COL_MATCH, MATCH_LABELS.get(r.match, r.match))
            status = STATUS_LABELS.get(r.status, r.status)
            if r.alternatives:
                status += f"（{len(r.alternatives)} 替代）"
            self.list.SetItem(idx, COL_STATUS, status)
            colour = colours.get(r.status)
            if colour is not None:
                self.list.SetItemTextColour(idx, colour)

    # ------------------------------------------------------------- actions
    def on_refresh(self, _evt) -> None:
        self.start_request(refresh=True)

    def _ask_save_path(self, title: str, default_name: str, wildcard: str) -> str:
        dlg = wx.FileDialog(
            self,
            title,
            defaultFile=default_name,
            wildcard=wildcard,
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return ""
            return dlg.GetPath()
        finally:
            dlg.Destroy()

    def on_export_csv(self, _evt) -> None:
        if not self.quote:
            return
        path = self._ask_save_path("导出 CSV", "bom_quote.csv", "CSV 文件 (*.csv)|*.csv")
        if not path:
            return
        try:
            write_csv(self.quote, path)
            wx.MessageBox(f"已导出：\n{path}", "导出成功", wx.OK | wx.ICON_INFORMATION, self)
        except Exception as exc:  # noqa: BLE001
            wx.MessageBox(f"导出失败：{exc}", "导出失败", wx.OK | wx.ICON_ERROR, self)

    def on_export_html(self, _evt) -> None:
        if not self.quote:
            return
        stamp = time.strftime("%Y%m%d")
        path = self._ask_save_path("导出 HTML", f"bom_quote_{stamp}.html", "HTML 文件 (*.html)|*.html")
        if not path:
            return
        try:
            write_html(self.quote, path)
            wx.MessageBox(f"已导出：\n{path}", "导出成功", wx.OK | wx.ICON_INFORMATION, self)
        except Exception as exc:  # noqa: BLE001
            wx.MessageBox(f"导出失败：{exc}", "导出失败", wx.OK | wx.ICON_ERROR, self)

    def on_open_link(self, evt) -> None:
        if not self.quote:
            return
        idx = evt.GetIndex()
        if 0 <= idx < len(self.quote.rows):
            part = self.quote.rows[idx].part
            if part and part.url:
                webbrowser.open(part.url)

    def on_select(self, evt) -> None:
        default = "双击一行打开立创商品页 · 选中带替代料的行可查看建议"
        if not self.quote:
            return
        idx = evt.GetIndex()
        if not (0 <= idx < len(self.quote.rows)):
            return
        row = self.quote.rows[idx]
        if not row.alternatives:
            self.hint.SetLabel(default)
            self.hint.SetForegroundColour(wx.Colour(140, 130, 115))
            return
        bits = []
        for a in row.alternatives:
            bits.append(f"{a.code} {a.mpn} {fmt_money(a.price_for(1))} 库存 {fmt_int(a.stock)}")
        text = "替代料：" + "  |  ".join(bits)
        if len(text) > 96:
            text = text[:93] + "…"
        self.hint.SetLabel(text)
        self.hint.SetForegroundColour(wx.Colour(59, 102, 93))

    def on_close(self, _evt) -> None:
        self.EndModal(wx.ID_CANCEL)


def show_dialog(lines: list[BomLine], dnp_count: int = 0, client=None, rate: float = DEFAULT_RATE) -> None:
    """在 KiCad 里弹出报价对话框。"""
    try:
        parent = wx.GetActiveWindow()
    except Exception:
        parent = None
    if not isinstance(parent, wx.Window):
        parent = None
    dlg = QuoteDialog(parent, lines, dnp_count=dnp_count, client=client, rate=rate)
    try:
        dlg.ShowModal()
    finally:
        dlg.Destroy()
