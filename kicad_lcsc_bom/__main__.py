"""命令行入口：

    python -m kicad_lcsc_bom --bom bom.csv --out quote.html --csv quote.csv
    /usr/bin/python3 -m kicad_lcsc_bom --board demo.kicad_pcb --out quote.html
"""

from __future__ import annotations

import argparse
import sys
import unicodedata

from .bom import BomLine, group_parts, parse_bom_csv, parts_from_board
from .export import fmt_int, fmt_money, write_csv, write_html
from .jlcpcb import JlcpcbClient
from .quote import (
    DEFAULT_RATE,
    MATCH_LABELS,
    STATUS_LABELS,
    STATUS_OK,
    build_quote,
)


def _width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s: str, width: int) -> str:
    s = str(s)
    pad = max(0, width - _width(s))
    return s + " " * pad


def print_quote(quote) -> None:
    headers = ["位号", "型号", "数量", "立创编号", "库存", "单价", "小计", "状态"]
    widths = [24, 20, 4, 22, 10, 9, 10, 10]
    print("  ".join(_pad(h, w) for h, w in zip(headers, widths)))
    print("  ".join("-" * w for w in widths))
    for r in quote.rows:
        part = r.part
        code = f"{part.code} {part.mpn}" if part else "—"
        row = [
            r.line.refs_text,
            r.line.value,
            str(r.qty),
            code,
            fmt_int(part.stock) if part else "—",
            fmt_money(r.unit_price),
            fmt_money(r.total),
            STATUS_LABELS.get(r.status, r.status),
        ]
        print("  ".join(_pad(v, w) for v, w in zip(row, widths)))
    print()
    print(
        f"合计 {fmt_money(quote.total_usd)}（约 ¥{quote.total_cny:,.2f}，按 {quote.rate:.2f}） · "
        f"{len(quote.rows)} 行 / {quote.component_count} 个元件 · 需处理 "
        f"{sum(1 for r in quote.rows if r.status != STATUS_OK)} 行"
        + (f" · 已跳过 DNP {quote.dnp_count} 个" if quote.dnp_count else "")
        + (f" · 已跳过安装孔/图形 {quote.mechanical_count} 个" if quote.mechanical_count else "")
    )


def load_lines(args) -> list[BomLine]:
    if args.bom:
        return parse_bom_csv(args.bom)
    try:
        import pcbnew  # type: ignore
    except Exception:
        sys.exit("错误：--board 需要 KiCad 自带的 Python（无法 import pcbnew）。请改用 --bom 读取 BOM CSV。")
    board = pcbnew.LoadBoard(str(args.board))
    if board is None:
        sys.exit(f"错误：无法读取板卡文件 {args.board}")
    return group_parts(parts_from_board(board))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m kicad_lcsc_bom",
        description="读取 KiCad BOM（CSV 或 .kicad_pcb），查询 JLCPCB/LCSC 价格与库存，输出比价单。",
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--bom", metavar="CSV", help="KiCad 导出的 BOM CSV 文件")
    src.add_argument("--board", metavar="KICAD_PCB", help=".kicad_pcb 文件（需要 pcbnew）")
    parser.add_argument("--out", metavar="HTML", help="输出 HTML 比价单路径")
    parser.add_argument("--csv", metavar="CSV", dest="csv_out", help="输出 CSV 比价单路径")
    parser.add_argument("--rate", type=float, default=DEFAULT_RATE, help="USD→CNY 估算汇率（默认 7.2）")
    parser.add_argument("--refresh", action="store_true", help="忽略本地缓存，重新查询")
    parser.add_argument("--offline", action="store_true", help="只读本地缓存，不联网")
    args = parser.parse_args(argv)

    lines = load_lines(args)
    if not lines:
        print("没有可报价的元件。", file=sys.stderr)
        return 1

    client = JlcpcbClient(offline=args.offline)

    def progress(i, n, label):
        print(f"[{i}/{n}] {label}", file=sys.stderr, flush=True)

    try:
        quote = build_quote(lines, client, rate=args.rate, refresh=args.refresh, progress=progress)
    except Exception as exc:  # noqa: BLE001
        print(f"查询失败：{exc}", file=sys.stderr)
        return 2

    print_quote(quote)
    if args.csv_out:
        p = write_csv(quote, args.csv_out)
        print(f"CSV 已写入：{p}")
    if args.out:
        p = write_html(quote, args.out)
        print(f"HTML 已写入：{p}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
