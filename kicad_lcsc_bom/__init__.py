"""KiCad BOM 比价插件 —— 读取 BOM，查询 JLCPCB/LCSC 库存与价格，推荐替代料。"""

from .version import __version__

__all__ = ["__version__"]


def _maybe_register() -> bool:
    """仅在 KiCad 的 PCB Editor 进程内（pcbnew 已加载）时注册 ActionPlugin。

    这样 `python -m kicad_lcsc_bom` 和单元测试导入本包时不会触发注册。
    """
    import os
    import sys

    if os.environ.get("LCSC_BOM_NO_REGISTER"):
        return False
    pcbnew = sys.modules.get("pcbnew")
    if pcbnew is None or not hasattr(pcbnew, "ActionPlugin"):
        return False
    try:
        from .action import LcscBomAction

        LcscBomAction().register()
        return True
    except Exception as exc:  # pragma: no cover - 只在 KiCad 启动时发生
        print(f"[kicad-lcsc-bom] 插件注册失败: {exc}")
        return False


_REGISTERED = _maybe_register()
