"""把报价导出为 CSV 与自包含 HTML。"""

from __future__ import annotations

import csv
import html
import time
from pathlib import Path

from .quote import (
    MATCH_LABELS,
    STATUS_LABELS,
    STATUS_LOW,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_OUT,
    STATUS_UNMATCHED,
    Quote,
    QuoteRow,
)

_STATUS_CSS = {
    STATUS_OK: "ok",
    STATUS_LOW: "low",
    STATUS_OUT: "out",
    STATUS_UNMATCHED: "unmatched",
    STATUS_ERROR: "unmatched",
}


def fmt_money(v, digits: int | None = None) -> str:
    if v is None:
        return "—"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if digits is None:
        digits = 4 if abs(v) < 1 else 2
    return f"${v:,.{digits}f}"


def fmt_int(v) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return "—"


def write_csv(quote: Quote, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "位号",
                "数量",
                "型号",
                "封装",
                "匹配方式",
                "立创编号",
                "品牌",
                "库存",
                "库类型",
                "单价(USD)",
                "小计(USD)",
                "状态",
                "商品链接",
                "替代料(立创编号/型号)",
            ]
        )
        for r in quote.rows:
            part = r.part
            alts = "; ".join(f"{a.code} {a.mpn}" for a in r.alternatives)
            w.writerow(
                [
                    r.line.refs_text,
                    r.qty,
                    r.line.value,
                    r.line.footprint,
                    MATCH_LABELS.get(r.match, r.match),
                    part.code if part else "",
                    part.brand if part else "",
                    part.stock if part else "",
                    part.library_label if part else "",
                    f"{r.unit_price:.4f}" if r.unit_price is not None else "",
                    f"{r.total:.4f}" if r.total is not None else "",
                    STATUS_LABELS.get(r.status, r.status),
                    part.url if part else "",
                    alts,
                ]
            )
    return p


def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _status_pill(r: QuoteRow) -> str:
    cls = _STATUS_CSS.get(r.status, "unmatched")
    label = STATUS_LABELS.get(r.status, r.status)
    extra = ""
    if r.status == STATUS_LOW and r.part is not None:
        extra = f"（需 {r.qty}）"
    return f'<span class="pill {cls}">{_esc(label)}{_esc(extra)}</span>'


def _alt_html(a) -> str:
    name = f"{a.code} · {a.mpn}"
    price = fmt_money(a.price_for(1))
    stock = fmt_int(a.stock)
    lib = a.library_label
    link = f'<a href="{_esc(a.url)}" target="_blank" rel="noopener">{_esc(name)}</a>' if a.url else _esc(name)
    return (
        f'<div class="alt">{link}'
        f'<span class="alt-meta">{_esc(a.brand)} · {_esc(price)} · 库存 {_esc(stock)}'
        + (f" · {_esc(lib)}" if lib else "")
        + "</span></div>"
    )


def render_html(quote: Quote) -> str:
    n_rows = len(quote.rows)
    n_parts = quote.component_count
    n_problem = sum(1 for r in quote.rows if r.status != STATUS_OK)
    gen = quote.generated_at or time.strftime("%Y-%m-%d %H:%M")

    rows_html: list[str] = []
    for r in quote.rows:
        part = r.part
        code_cell = ""
        if part:
            core = f"{part.code} {part.mpn}"
            if part.url:
                core = f'<a href="{_esc(part.url)}" target="_blank" rel="noopener">{_esc(core)}</a>'
            code_cell = (
                f'<div class="strong">{core}</div>'
                f'<div class="sub">{_esc(part.brand)}'
                + (f" · {_esc(part.package)}" if part.package else "")
                + (f" · {_esc(part.library_label)}" if part.library_label else "")
                + "</div>"
            )
        else:
            code_cell = '<span class="none">— 没有找到候选 —</span>'

        alt_cell = ""
        if r.alternatives:
            alt_cell = '<div class="alts">' + "".join(_alt_html(a) for a in r.alternatives) + "</div>"
        elif r.status != STATUS_OK:
            alt_cell = '<span class="none">暂无同封装替代料</span>'
        else:
            alt_cell = '<span class="none">—</span>'

        markup = MATCH_LABELS.get(r.match, r.match)
        match_cls = "match"
        if r.match == "value":
            match_cls += " fuzzy"

        rows_html.append(
            "<tr>"
            f'<td class="refs">{_esc(r.line.refs_text)}</td>'
            f'<td><div class="strong">{_esc(r.line.value)}</div>'
            f'<div class="sub">{_esc(r.line.footprint)}</div></td>'
            f'<td class="num">{r.qty}</td>'
            f"<td>{code_cell}</td>"
            f'<td class="num">{_esc(fmt_int(part.stock) if part else "—")}</td>'
            f'<td class="num">{_esc(fmt_money(r.unit_price))}</td>'
            f'<td class="num strong">{_esc(fmt_money(r.total))}</td>'
            f'<td><span class="{match_cls}">{_esc(markup)}</span><br>{_status_pill(r)}</td>'
            f"<td>{alt_cell}</td>"
            "</tr>"
        )

    body_rows = "\n".join(rows_html)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>BOM 比价单 · {_esc(gen)}</title>
<style>
  :root{{
    --paper:#F7F2E8; --card:#FFFCF5; --ink:#211C16; --sub:#6E6355; --faint:#9A8E7C;
    --line:#E2D8C6; --red:#9C2B21; --red-soft:#F3E3DD; --amber:#806425; --amber-soft:#F4ECD9;
    --teal:#3B665D; --teal-soft:#E3EDE9;
  }}
  *{{box-sizing:border-box}}
  body{{margin:0;background:var(--paper);color:var(--ink);
    font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;font-size:13.5px;line-height:1.6}}
  .page{{max-width:1180px;margin:0 auto;padding:36px 32px 48px}}
  .kicker{{display:flex;justify-content:space-between;font-size:11px;letter-spacing:.14em;color:var(--red);font-weight:700;margin-bottom:8px}}
  .kicker span:last-child{{color:var(--faint);letter-spacing:.04em;font-weight:400}}
  h1{{font-family:"Noto Serif SC","Source Han Serif SC","Songti SC",Georgia,serif;font-size:30px;margin:0 0 6px;font-weight:700}}
  .meta{{color:var(--sub);font-size:12.5px;margin-bottom:20px}}
  .tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:18px}}
  .tile{{background:var(--card);border:1px solid var(--line);padding:12px 16px}}
  .tile .k{{font-size:11px;color:var(--faint);letter-spacing:.06em}}
  .tile .v{{font-size:21px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}}
  .tile .v small{{font-size:12px;color:var(--sub);font-weight:400;margin-left:3px}}
  .tile.warn .v{{color:var(--red)}}
  .tablewrap{{background:var(--card);border:1px solid var(--line);overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:12.5px}}
  thead th{{text-align:left;font-size:11px;letter-spacing:.05em;color:var(--sub);border-bottom:2px solid var(--ink);padding:9px 10px;white-space:nowrap}}
  tbody td{{border-bottom:1px solid var(--line);padding:9px 10px;vertical-align:top}}
  tbody tr:last-child td{{border-bottom:none}}
  .num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
  .strong{{font-weight:600}}
  .sub{{color:var(--faint);font-size:11px;line-height:1.5}}
  .none{{color:var(--faint)}}
  .refs{{font-weight:600;white-space:nowrap}}
  .pill{{display:inline-block;font-size:10.5px;font-weight:700;padding:1px 7px;border-radius:999px;white-space:nowrap;margin-top:3px}}
  .pill.ok{{background:var(--teal-soft);color:var(--teal)}}
  .pill.low{{background:var(--amber-soft);color:var(--amber)}}
  .pill.out,.pill.unmatched{{background:var(--red-soft);color:var(--red)}}
  .match{{font-size:11px;color:var(--sub)}}
  .match.fuzzy{{color:var(--amber)}}
  .alt{{font-size:11px;line-height:1.5;margin-bottom:3px}}
  .alt a{{color:var(--ink);text-decoration:none;border-bottom:1px dotted var(--faint)}}
  .alt a:hover{{border-bottom-color:var(--red)}}
  .alt-meta{{display:block;color:var(--faint)}}
  a{{color:var(--red);text-decoration:none}}
  .notes{{margin-top:16px;font-size:11.5px;color:var(--sub);border-top:1px solid var(--line);padding-top:12px}}
  .notes li{{margin-bottom:4px}}
  @media print{{body{{background:#fff}} .page{{padding:0}}}}
</style>
</head>
<body>
<div class="page">
  <div class="kicker"><span>LCSC BOM 比价 · KiCad 插件生成</span><span>{_esc(gen)}</span></div>
  <h1>BOM 比价单</h1>
  <div class="meta">数据源：{_esc(quote.source)}（美元价格与库存，查询于 {_esc(gen)}） · 汇率按 1 USD = {quote.rate:.2f} CNY 估算</div>

  <div class="tiles">
    <div class="tile"><div class="k">BOM 行数</div><div class="v">{n_rows}<small>行</small></div></div>
    <div class="tile"><div class="k">元件总数</div><div class="v">{n_parts}<small>个</small></div></div>
    <div class="tile"><div class="k">器件合计 (USD)</div><div class="v">{_esc(fmt_money(quote.total_usd))}</div></div>
    <div class="tile"><div class="k">估算 (CNY)</div><div class="v">¥{quote.total_cny:,.2f}</div></div>
    <div class="tile{' warn' if n_problem else ''}"><div class="k">需处理的料</div><div class="v">{n_problem}<small>行</small></div></div>
  </div>

  <div class="tablewrap">
  <table>
    <thead>
      <tr>
        <th>位号</th><th>型号 / 封装</th><th>数量</th><th>匹配到的料</th>
        <th>库存</th><th>单价</th><th>小计</th><th>状态</th><th>替代料建议</th>
      </tr>
    </thead>
    <tbody>
{body_rows}
    </tbody>
  </table>
  </div>

  <div class="notes">
    <ul>
      <li>价格与库存来自 JLCPCB / LCSC 公共零件接口，为<b>美元参考价</b>，不含运费、税费与 SMT 工程费；实际以下单页面为准。</li>
      <li>CNY 金额仅按 {quote.rate:.2f} 的固定汇率估算，不是结算金额。</li>
      <li>“型号/值匹配”表示未提供立创编号或精确型号，按数值/型号搜索取的首个结果，<b>下单前请人工核对</b>。</li>
      <li>被标记为 DNP 的元件 {quote.dnp_count} 个未计入本单。</li>
      <li>安装孔、定位点、logo 等非电气封装 {quote.mechanical_count} 个未计入本单。</li>
    </ul>
  </div>
</div>
</body>
</html>
"""


def write_html(quote: Quote, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_html(quote), encoding="utf-8")
    return p
