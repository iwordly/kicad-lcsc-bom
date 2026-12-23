"""KiCad PCB Editor ActionPlugin 入口。仅在 KiCad 进程内被加载。"""

from __future__ import annotations

import os
import traceback

try:  # 在 KiCad 之外（单元测试、CLI）允许没有 pcbnew
    import pcbnew  # type: ignore
except Exception:  # pragma: no cover
    pcbnew = None  # type: ignore

_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")


if pcbnew is not None and hasattr(pcbnew, "ActionPlugin"):

    class LcscBomAction(pcbnew.ActionPlugin):
        def defaults(self) -> None:
            self.name = "LCSC BOM 比价"
            self.category = "BOM Tools"
            self.description = (
                "读取当前 PCB 的 BOM，查询 JLCPCB/LCSC 库存与价格，标记缺货并推荐替代料"
            )
            self.show_toolbar_button = True
            self.icon_file_name = _ICON

        def Run(self) -> None:  # noqa: N802 (KiCad API)
            import wx

            try:
                board = pcbnew.GetBoard()
                if board is None:
                    raise RuntimeError("没有找到当前打开的 PCB。")

                from .bom import group_parts, parts_from_board

                parts = parts_from_board(board)
                lines = group_parts(parts)
                if not lines:
                    wx.MessageBox(
                        "当前板卡没有可报价的元件。",
                        "LCSC BOM 比价",
                        wx.OK | wx.ICON_INFORMATION,
                    )
                    return

                from .ui import show_dialog

                show_dialog(lines)
            except Exception as exc:  # noqa: BLE001 - 把错误体面地展示给用户
                detail = traceback.format_exc()
                try:
                    from .jlcpcb import default_cache_dir

                    log_dir = default_cache_dir()
                    log_dir.mkdir(parents=True, exist_ok=True)
                    (log_dir / "error.log").write_text(detail, encoding="utf-8")
                except Exception:
                    pass
                try:
                    wx.MessageBox(
                        f"LCSC BOM 比价运行出错：\n{exc}\n\n详细日志：{default_cache_dir() / 'error.log'}",
                        "LCSC BOM 比价",
                        wx.OK | wx.ICON_ERROR,
                    )
                except Exception:
                    print(detail)

else:  # pragma: no cover

    class LcscBomAction:  # type: ignore[no-redef]
        """占位：没有 pcbnew 时不应被注册。"""

        pass
