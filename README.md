# kicad-lcsc-bom

**KiCad 的 BOM 比价插件**：读取当前 PCB 的 BOM，查询 JLCPCB / LCSC（立创商城）的库存与阶梯价，标出缺货/库存不足的行，并给出同封装替代料建议。一键导出 CSV 或 HTML 比价单。

![插件界面](docs/screenshot.png)

> 截图：U1 的料被标记为「无库存（3 替代）」，底部显示按型号搜到的同封装替代料。示例报价单见 [`docs/sample-quote.html`](docs/sample-quote.html)。

## 功能

- 从当前打开的 PCB 直接读取封装、位号、Value 与自定义字段（`LCSC` / `MPN` 等），按位号聚合合并
- 按 **立创编号（Cxxxx）→ 型号（MPN）→ 型号/值 + 封装** 的优先级匹配元器件
- 显示库存、阶梯单价（按该行数量取价）与小计；汇总 USD 合计与 CNY 估算
- 自动标记：`充足` / `库存不足` / `无库存` / `未找到` / `查询失败`（接口超时自动重试 3 次，单行失败不会中断整份报价）
- 安装孔、定位点、logo 等非电气封装自动跳过；DNP 元件不计入
- 缺货或未找到时，按型号搜索并筛选同封装、库存足够的候选作为替代料
- 导出 CSV（Excel 可直接打开）与自包含 HTML 比价单（适合发给采购/贴片厂）
- 本地文件缓存（24 小时），二次打开秒出结果；双击行打开立创商品页
- 跳过 DNP（不贴装）元件

## 安装

需要 KiCad 8 / 9 / 10（在 **KiCad 10.0.9** 上开发与测试；理论兼容 8.x 及以上）。

1. 找到你的插件目录。最可靠的办法：打开 PCB Editor → **工具 → 脚本控制台**，执行：

   ```python
   import pcbnew; print(pcbnew.PLUGIN_DIRECTORIES_SEARCH)
   ```

   常见位置：
   - Windows：`%APPDATA%\kicad\10.0\scripting\plugins\` 或 `文档\KiCad\10.0\scripting\plugins\`
   - macOS：`~/Library/Application Support/kicad/10.0/scripting/plugins/`
   - Linux：`~/.local/share/kicad/10.0/scripting/plugins/`

2. 下载本仓库（`git clone` 或 Release 页的 zip）。
3. 把 **`kicad_lcsc_bom` 整个文件夹** 复制到上面找到的插件目录里（目录里直接有 `__init__.py`）。
4. 重启 PCB Editor。工具栏会出现 **LCSC BOM 比价** 按钮；也可以从 **工具 → 外部插件 → LCSC BOM 比价** 打开。

> 不想装进 KiCad 也可以直接用命令行，见下文「命令行」。

## 使用

1. 在 PCB Editor 打开一块已经放了元件的板子。
2. 点工具栏上的 **LCSC BOM 比价**。弹窗会逐行查询（并发 4 路，几秒到十几秒）。
3. 看结果：
   - **绿色状态**（充足）：可以直接用
   - **橙色**（库存不足）/ **红色**（无库存、未找到）：需要处理
   - 选中一行，底部会显示替代料建议（`立创编号 型号 单价 库存`）
   - 双击一行打开立创商品页
4. 点 **导出 CSV** / **导出 HTML** 保存比价单；窗口顶部的摘要会显示合计与需处理行数。

### 匹配规则

| 情况 | 用的字段 | 匹配方式 | 「匹配」列显示 |
| --- | --- | --- | --- |
| 有立创编号 | `LCSC` / `LCSC Part` / `JLCPCB Part` 等字段 | 按 C 编号精确取 | 立创编号 |
| 有型号 | `MPN` / `Part Number` / `Manufacturer Part` 等字段 | 型号字符串精确匹配 | 型号精确 |
| 只有 Value | `Value` + 从封装名猜出的封装代号（如 `10k` + `0603`） | 取搜索结果里第一个合适的 | 型号/值匹配 |
| 都没找到 | — | — | 未匹配 |

- 「型号/值匹配」来自关键词搜索，**下单前请人工核对**。
- 立创编号查询不到该编号时，会退回到关键词匹配并标为「型号/值匹配」。
- 替代料只在同封装、库存 ≥ 需求量、且不是同一个料号时给出；按单价从低到高最多 3 个。

### 数据来源与免责声明

价格与库存来自 JLCPCB 零件搜索页使用的公开 JSON 接口（即 JLCPCB / LCSC 全球站零件库），**价格是美元、含阶梯价、不含运费税费与 SMT 工程费**。该接口不是官方承诺的长期 API，可能随时变动；实际下单金额以立创/JLCPCB 页面为准。CNY 金额按固定汇率（默认 7.2）估算，仅作参考。

缓存目录（可用环境变量 `LCSC_BOM_CACHE` 覆盖）：

- Windows：`%LOCALAPPDATA%\kicad-lcsc-bom`
- macOS：`~/Library/Caches/kicad-lcsc-bom`
- Linux：`~/.cache/kicad-lcsc-bom`

## 命令行

不打开 KiCad 也能出报价单：

```bash
# 读取 KiCad 导出的 BOM CSV（列名支持 Reference/Designator/位号、Value、Footprint、LCSC、MPN、DNP 等）
python -m kicad_lcsc_bom --bom tests/fixtures/kicad_bom.csv --out quote.html --csv quote.csv

# 直接读 .kicad_pcb（需要 KiCad 自带的 Python，能 import pcbnew）
/usr/bin/python3 -m kicad_lcsc_bom --board tests/fixtures/demo.kicad_pcb --out quote.html
```

参数：`--rate 7.3` 改汇率；`--refresh` 忽略缓存重查；`--offline` 只用缓存。

## 开发与测试

纯 Python 标准库实现（网络用 `urllib`，无第三方依赖），KiCad 内只额外用内置的 `wx` 与 `pcbnew`。

```bash
python3 -m unittest discover -s tests -t .          # 核心测试（无 KiCad 也能跑）
/usr/bin/python3 -m unittest discover -s tests -t . # 带 pcbnew 时会额外跑板卡解析测试
```

目录结构：

```
kicad_lcsc_bom/
  action.py    # KiCad ActionPlugin 入口（读取当前 PCB）
  ui.py        # wx 对话框
  bom.py       # BOM 解析、字段读取、合并、封装代号猜测
  jlcpcb.py    # 查询客户端 + 缓存
  quote.py     # 匹配、状态判断、替代料
  export.py    # CSV / HTML 导出
  __main__.py  # 命令行
tests/         # unittest + 真实接口夹具 + 用 pcbnew 生成的真实板卡
```

## 已知限制 / 路线

- 依赖 JLCPCB 的公开接口，若对方改版需要更新 `jlcpcb.py`；目前没有官方 API Key 通道
- 价格只有美元；立创商城国内站的人民币价格尚未接入（需要另找数据源）
- 替代料为「同封装 + 同型号关键字」的启发式推荐，不保证电气参数完全一致
- 目前只读 PCB；从原理图（`.kicad_sch`）直接取 BOM 还没做
- 尚未打包成 KiCad PCM 插件库

## License

MIT
