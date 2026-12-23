# YGO DIY 卡工坊 稳定版（分发说明）
> **当前版本：1.0.2（2026-12-23）**——前端「秘术刻印工房」重构、文本标准化防误改护栏（官方 4000 句抽检改动率 26.12%→10.43%）、测试反馈文件 v2（双 diff 与旧记录兼容）；luaforge.py 未改动，行为基线与 v1.0.1 一致。详见本文件末尾「v1.0.2 版本更新报告」章节与 `CHANGELOG.md`。
> **上一版：3.8（2026-12-20）**——v2 开发集 118/246 → 186/246；产物 Setup-3.8 / Update-3.8。详见 `CHANGELOG.md` 3.8 与 `WORK_STATE.md`。

> **当前版本：3.6.30（2026-12-14）**——多选项口语变体识别：「可以从以下效果选择1个发」「以下效果直到回合结束时各适用」并入多效果选择（31280211 等生效）；全量 12,604：成功 **12,495**（+2）、空壳 **32**（-2）、无效果 77、异常 0；单测 204 passed。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.30.exe`（1,195,031,959 bytes，sha256 `45F6D3B134F17C44F7AFBC2808A041D0C1BFF488B3BE317683A7B4EE913CB4E2`）+ `YGO-DIY-Update-3.6.30.exe`（48,550,046 bytes，sha256 `8B89CA3FB61090B193277932233046E6C3339DA52C17BF4FE91D0038178259A1`）。本机已装 3.6.30，实测 31280211 → SelectOption、13500617 → SelectOption/Release/IsLevel/TYPE_RITUAL，sandbox 空。
> **上一版：3.6.29（2026-12-14）**——行为修复 A/B/C：①多选项通用选项条件（手卡解放按星级/卡组仪式怪兽加手/对方场上怪兽破坏，13500617/626 生效，修复送墓/解放选项分叉）；②时点补码（「被选择作为攻击对象的场合」→EVENT_BE_BATTLE_TARGET、「等级上升的场合」→EVENT_LEVEL_UP，13501315 变 2 效果）；③多选项口语变体「可以从以下效果选择1个发…」仍未覆盖（stub 34 张里 110 条片段属此类）。单测 **204 passed**；全量 12,604 张：成功 **12,493**、空壳 **34**、无效果 77、异常 0；行为 300 卡（150 有效对局）**55.3%**（与 3.6.28 的 56.4% 持平，命中的卡不在该样本）。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.29.exe`（1,195,030,784 bytes，sha256 `CF0A34BEED0FC4A5EE4C87FEC29E75DFCE9D387C5AD00666F61C76B192FA0954`）+ `YGO-DIY-Update-3.6.29.exe`（48,550,732 bytes，sha256 `2D5F2178AA7175FB2B876A028B2228DDAAEC3C2D6563AE12D8830E9F7EA31857`）。本机已静默升级 3.6.29，实测 13500617 → SelectOption/Release/IsLevel/TYPE_RITUAL、13501315 → EVENT_LEVEL_UP + EVENT_BE_BATTLE_TARGET、sandbox 空。
> **上一版：3.6.28（2026-12-14）**——示例句修复 + 口语映射 + 时点拆分进标准化：①应用内示例句改为能正常标准化的写法（「对面打我时让他那只怪消失，自己抽1张」→「对方怪兽攻击宣言时才能发动。那只怪兽破坏，自己抽1张。」）；②`textnorm` 补「打脸→攻击」「回手→回到手卡」「去『让』字」，`normalize_service` 现在也会补「时/场合才能发动」（之前只有 Lua 路径的 normalize_line 有）；③随包附 `docs\测试示例说明.md`（5 条标准输入范例，避免测试者再踩示例坑）。单测 198 passed。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.28.exe`（1,195,019,916 bytes，sha256 `D55E3416BFD3E79147BADB147D9133627EF4AAD28D8EB2515D5CE635207A83A3`）+ `YGO-DIY-Update-3.6.28.exe`（48,542,720 bytes，sha256 `08899F86E2AB21738CC8241F5B636D13E1FB8BA349A15A3C351BA823FAC8ACBA`）。
> **上一版：3.6.27（2026-12-13）**——行为修复：选项条件严格化 + ocgcore 兼容 shim：①`_opt_check` 未建模选项从「可发动」改「不发动」（避免对局中假发动/选项分叉，13500620 案例）；②`aux.AddCodeList`/`aux.IsCodeListed` 自建实现（ocgcore 的 utility.lua 缺失、deprecated_functions 会映射成报错函数，13500611 等「卡名列表」卡不再报 Lua 错误）；③行为 50 卡复测 **36/50=72%**（+18pp，从 54%）；④「才能发动」合并尝试复测 68%（-4）已回滚。单测 197 passed；全量 12,604 张：成功 12,491、空壳 36、无效果 77、空文本 10。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.27.exe`（1,195,017,199 bytes，sha256 `0F333146AC4350BC67A1E79D0B2A2CCE4B6AC3FD2C2AA28533A32EF5B17CBCF2`）+ `YGO-DIY-Update-3.6.27.exe`（48,541,067 bytes，sha256 `9C367585332517B688726BD9453EB0892665B1BA9BAD87168B0C8A3129A0357C`）。
> **上一版：3.6.26（2026-12-13）**——多选项选择 + 官方 utility shim：①「从以下效果选择1个适用」→ 多选项 `SelectOption` 渲染块（按选项可用性过滤，`cands` 映射回原始选项索引，修复选项少时 op 分支不命中）；②ocgduel 注入 `aux.AddCodeList`/`aux.SelectFromOptions` 兼容 shim（官方 13500611 等因旧 utility.lua 缺函数而效果未注册）；③行为单卡 13500611 双跑 888 条消息全一致。单测 197 passed；全量 12,604 张：成功 12,491、空壳 36、无效果 77、空文本 10。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.26.exe`（1,195,014,364 bytes，sha256 `26E9A4F74BA99485D701CC3F2468C1919260FEE3DA28CA52C1B9F47993FB7CA9`）+ `YGO-DIY-Update-3.6.26.exe`（48,540,543 bytes，sha256 `A50BDA70E882A9323882E0C695EAB3ED8E9DB2916DEDCB66268F317758741918`）。
> **上一版：3.6.25（2026-12-13）**——触发时点修复 + 召唤双触发：句内条件（「…变成0轮的场合」）不再覆盖触发时点（血式少女 14 张从 IGNITION 空壳死循环恢复为正常触发）；「召唤·特殊召唤的场合」双挂 `EVENT_SUMMON_SUCCESS` + `EVENT_SPSUMMON_SUCCESS`；全角括号注释不再生成效果块。单测 197 passed；全量 12,604 张：成功 12,491、空壳 36、无效果 77、空文本 10。
> 产物：`YGO-DIY-Card-Studio-Setup-3.6.25.exe`（1,139.7MB，sha256 `328D07DB92A803DF490FA1C2012FAE5419531B2B6270CF21DB4E8306122FFF58`）、`YGO-DIY-Update-3.6.25.exe`（46.3MB，sha256 `7427CB2708DF612FEC0F4AEF495060924797B46C1FE6CB6D8CDBDB8627516591`）。
> 上一版 3.6.23：引擎扩展第四波：放置 / 同调召唤 / 抗性——「表侧表示放置」→ `Duel.MoveToField`；「把X连接召唤」句式 → `Duel.LinkSummon`；「进行…同调召唤」→ `Duel.SynchroSummon`；抗性句补 `EFFECT_IMMUNE_EFFECT`（不受效果影响）/`EFFECT_CANNOT_DISABLE`（不会被无效化）。单测 192 passed；全量 12,604 张：成功 12,479、空壳 48、无效果 77、空文本 10。
> 产物（3.6.23）：`YGO-DIY-Card-Studio-Setup-3.6.23.exe`（1,139.7MB，sha256 `A5DBF47BD423B556867F02A1D6D103A4E0A82CF578B83D43C8FFF91CFF74A42B`）、`YGO-DIY-Update-3.6.23.exe`（46.3MB，sha256 `F533732E82E54817312186E069F64A2D2A57DC0DCC6D1C32A91DAAF95035E481`）。
> 上一版 3.6.22：引擎扩展第三波收尾多效果选择——「从以下效果选择1个发动」+ ● 选项 → 三战之才式 `SelectOption` 块（按选项可用性生成 b1/b2/b3、`Duel.SelectOption` + `SetLabel`、`op` 按 label 分支抽卡/控制权/确认手卡回卡组）。单测 188 passed；全量 12,604 张：成功 12,469、空壳 58、无效果 77、空文本 10（多效果选择解锁约 74 张）。
> 上一版 3.6.21：引擎扩展第三波区域移动 + 字段 filter 细化——「这张卡移动到另1个没有使用的主要怪兽区」→ `Duel.MoveSequence`（`SelectDisableField` 选区域）；「自己场上的「X」怪兽不会成为对方效果的对象」→ filter 细化到 `IsCode`/`IsRace`/`IsAttribute`。
> 上一版 3.6.20：引擎扩展第二波连接召唤——「进行1只「X」连接怪兽的连接召唤」→ `Duel.LinkSummon`（`HINTMSG_SPSUMMON` + `SelectMatchingCard(LOCATION_EXTRA)` + `CATEGORY_SPECIAL_SUMMON`）。
> 上一版 3.6.19：引擎扩展第一波字段效果（`EFFECT_TYPE_FIELD`）——「攻击表示的怪兽不能把效果发动」（`EFFECT_CANNOT_ACTIVATE`+`IsAttackPos`）、「不持有等级的怪兽不能攻击宣言/不能把效果发动」（`CANNOT_ATTACK_ANNOUNCE`+`CANNOT_ACTIVATE`）、「自己场上的…怪兽不会成为对方效果的对象」（字段型 `EFFECT_CANNOT_BE_EFFECT_TARGET`+`aux.tgoval`）。
> 上一版 3.6.18：召唤时点口语变体「融合/同调/超量/连接召唤的场合」「召唤的场合」，新增「作为连接素材」；抗性句补「不能选择…作为攻击对象」。
> 上一版 3.6.17：`SetCountLimit` 按文本生成（官方 59% 有该限制，生成 60.6%）。
> 上一版 3.6.16：「选择」类取对象（规则书 3.4.2），新增覆盖约 500 张卡。
> 上一版 3.6.13：时点修正面板（按效果查看规则/模型判断并手动改时点后立即重生成）。
> 上一版 3.6.12：效果时点模型换成 NW 训练版（官方 OCG 简中语料），同基准 222 个效果 header 71.2%（旧 v7 61.3%）、type 73.4%、code 78.4%。
> 本文件的历史章节编号较乱（多轮追加所致），**用户可见的版本变更以根目录 `CHANGELOG.md` 为准**；这里保留各版本的工程细节。

本版用于**分发出去做数据收集**：工具要稳定、出错要有痕迹、回收的数据要能定位到具体卡。给测试者的简版说明见 `docs/tester_guide.md`（也随安装包一起装）。

3.3.0 相比 3.2.1：① 换成 **v4b LoRA**（训练文本只用 `corpus_v2.db` 的 MD 卡文，不再含 520 文本）；② 新增**单文件反馈渠道**（生成结果 / 测试者修改后的 Lua / diff / 问题说明 / 署名，一键导出 `.md` 发回，用于回收改进数据）。

（3.2.1 相对 3.2 只改了 Lua 生成器对「不是效果的文本」的处理：风味文本、召唤素材、`这个卡名的①②…` 总述句、DIY 署名行不再各自生成一个什么都不做的空壳效果。全量冒烟（12,604 张）的空壳从 231（1.8%）降到 **157（1.2%）**，另有 79 张识别为「无效果」并给出可直接加载的空脚本；这些卡的官方脚本本来也不注册效果，所以这是正确性修复，不是功能裁剪。）

## 一、这一版包含什么

| 部分 | 版本 | 说明 |
|---|---|---|
| 桌面程序 | 3.3.0 | `dist_release\ygo-backend\`（PyInstaller onedir）+ 安装包 `dist\installer\YGO-DIY-Card-Studio-Setup-3.3.0.exe` |
| 文本标准化 | rules21 + textsim S1–S10 + cardfmt | **桌面程序内可用**：Lua 页「标准化文本」按钮 → `POST /api/normalize`（卡名展开 + 规则改写 + 同义压缩，确定性、不经过模型）；`names.json` 随包分发 |
| ygopro Lua 生成 | luaforge | 规则生成 + 16 个动作模板 + 时点表（含阶段类 QUICK_O）+ 沙盒校验 |
| **AI 判断时点（3.3 换 v4b）** | LoRA v4b 的 **GGUF 适配器**（`models/eff_v4b.gguf` 36.9MB） | 勾选 Lua 页的「AI 判断时点」后，`SetType/SetCode/SetCategory` 由 LoRA 判断、动作与 target/operation 仍由规则生成；不勾选就是纯规则。**可在安装包内运行**（走 llama.cpp，不依赖 torch），做法见 `docs/lora_gguf.md` |
| 整卡脚本模型 | LoRA v4b（HF 版 `lora_15b_eff_v4b`） | 单效果 75.7% SetType / 71.6% SetCode / 68.9% 效果头（74 效果同口径，`docs/effect_eval.md`）。HF 版不在包内，包内是它的 GGUF 版本 |
| 反馈渠道（3.3 新增） | backend/feedback.py | 单效果反馈：输入 / 生成结果 / 测试者修改后的 Lua / diff / 问题类型 / 说明 / 沙盒报错 / 环境 / 署名；导出单个 `feedback_*.md` 发回，见 `docs/feedback.md` |
| 日→中模型 | LoRA zh_v1（`lora_15b_zh_v1`） | 相似度 78.4%、术语召回 43.0%（`docs/zh_eval.md`）。**不在安装包内**（依赖 torch） |
| 行为一致率 | duelcmp / behave_batch | 官方脚本 vs 生成脚本同场景双跑，40 张样本 50%（`docs/behavior_consistency.md`）；需要 32 位解释器 + ocgcore，仅开发机可用 |

## 二、怎么跑

源码：

```bat
cd /d <项目目录>
.venv\Scripts\python.exe run_backend.py
```

打包版：双击 `dist_release\ygo-backend\start.bat`（自动开 http://127.0.0.1:8077）。

关键环境变量（见 `backend/config.py`）：

| 变量 | 默认 | 用途 |
|---|---|---|
| `YGO_PORT` | 8077 | 端口 |
| `YGO_LLM` | 1 | 设为 0 只用规则（快，不加载 1.1GB 模型） |
| `YGO_USAGE_LOG` | 1 | 设为 0 关闭使用记录 |
| `YGO_LOG_DIR` | `%LOCALAPPDATA%\YGO-DIY-Card-Studio\logs` | 使用记录位置（装到 Program Files 时程序目录不可写，所以默认放用户目录） |

## 二之二、文本标准化（3.1 新增，桌面程序内可用）

Lua 页的「标准化文本」按钮走 `POST /api/normalize`，与命令行同一条管线：

1. **卡名展开**：`names.json` 的别称 → 官方卡名（随安装包放在程序目录）；
2. **rules21 逐条改写**：①②编号、术语（对手→对方、送入→送去、此卡→这张卡）、量词、标点、句号；按钮下方会显示命中了哪几条；
3. **textsim 同义压缩**：S1–S10，只收语料里长写为少数派的写法（「进行攻击宣言」→「攻击宣言」）。

同一条文本永远得到同一个结果（不经过模型）。规则命中率见 `docs/rules21_stats.md`、`docs/textsim_stats.md`。
3.1 同时修了两条与语料冲突的旧替换：不再把「场上存在」改成「场上有」（语料里「场上有的」只有 1 篇，「场上存在的」257 篇），不再无条件把「卡组最下面」改成「卡组下面」（顺序问题交给 R16）。

## 三、稳定性（本版最重要的指标）

`scripts/smoke_lua.py` 对 `ypk520\520.cdb` 全量 12,604 张卡逐张跑 `parse_effects → render → lua_sandbox.check`：

```
样本 12604 张（520.cdb）
  生成成功 12373（98.2%）
  空壳（识别不出动作） 231（1.8%）
  抛异常 0（0.0%）
  沙盒有问题 0（0.0%）
```

复现：`.venv\Scripts\python.exe scripts\smoke_lua.py --limit 0`

本版修掉的稳定性问题：

1. **多行描述把注释撑破**：卡文是多行的，`--[[ 来源描述：… ]]` 里的换行会让后半段变成代码，Lua 直接语法错。现在统一 `_one_line()` 压成一行（这是之前「沙盒报错」的最大来源）。
2. **全角数字进代码**：`c:IsLevel(４)`。现在 `parse_effects` 入口把全角数字转半角。
3. **魔陷被塞召唤流程**：效果正文里「把1只同调怪兽同调召唤」被误判成这张卡的同调手续，导致整卡只剩 `aux.AddSynchroProcedure`、一个效果都不注册。现在只有出现在 ① 之前的召唤词才算手续。
4. **识别不出动作就抛 SystemExit**：SystemExit 继承 BaseException，FastAPI 兜不住，会让整个后端退出。现在改为输出**可加载的空壳脚本** + 前端显式提示「空壳 · 未识别动作」，命令行 stderr 也有警告。
5. **沙盒把纯召唤手续卡误报**：融合/同调/超量/连接素材卡本来就不注册效果，现在放行。
6. **被跳过的效果无声消失**：现在每条跳过的效果都会留一行 `-- 未能识别动作，已跳过：<时点>`。

## 四、数据收集（分发后的回收口径）

每次点「生成 Lua」都会往 `logs/usage.jsonl` 追加一行（`YGO_USAGE_LOG=0` 可关；打包版默认落在 `%LOCALAPPDATA%\YGO-DIY-Card-Studio\logs\`）：

```json
{"ts":"2026-12-06 16:40:00","version":"3.0.0","kind":"effect","name":"未命名DIY卡",
 "text":"...原始效果文本...","stub":false,"ok":true,"sandbox":[],"warnings":[],
 "code_len":1193,"elapsed_ms":31.2}
```

回收时请让测试者点界面右上角的「**导出反馈数据**」按钮（等价于打开 `http://127.0.0.1:8077/api/usage/export`），或直接把 `%LOCALAPPDATA%\YGO-DIY-Card-Studio\logs\usage.jsonl` 发回（里面没有个人信息，只有效果文本与生成结果摘要）。**重点看三类**：

1. `stub=true`：文本里没有任何可识别动作 —— 这是动作词表要补的（当前 1.8%）。
2. `sandbox` 非空：脚本加载就失败 —— 属于严重 bug，优先修。
3. `warnings` 非空：能生成但结构和官方参考脚本对不上（`luaforge.check_refs` 逐段佐证）。

**3.3.0 起加了单文件反馈渠道**（`docs/feedback.md`）：生成页下方「反馈」面板选问题类型、贴修改后的 Lua、写说明，点「提交并导出反馈文件」就能下载一个 `feedback_YYYYmmdd_HHMM.md`，里面包含输入文本、生成结果、修改版与 diff、沙盒报错、警告、问题说明和环境信息。多个样本可累积后点「导出全部历史反馈」一次导出。这比 `usage.jsonl` 更适合逐条分析手改原因。

另外让测试者随手记两件事最有用：**哪张卡「复制出去直接能用」**、**哪一步必须手改**（时点？筛选？数量？）。这就是下一轮补规则/补动作的排期依据。

## 五、已知边界（不要当成 bug 报）

- Lua 生成只覆盖 16 个动作：破坏/抽卡/加入手卡/除外/送去墓地/解放/无效/回复/攻击力/守备力/回到手卡/回到卡组/控制权/表示形式/特殊召唤/丢弃。指示物、装备、当作同名卡、素材相关等动作会走「空壳/跳过」。
- 中文正文长度上限（200 字）与官方语料冲突：官方一半以上卡超过 200 字，`cardfmt.fit_body` 只警告不改写，不会丢效果（`docs/textsim_stats.md`）。
- 规则集以语料统计为准，不采用《效果格式说明 2.1.5》；已知与语料相矛盾的规则：R5c 行首 ●、R18 风味文本误伤（R16 已改为幂等，但「最下面→下面」仍未动），见 `docs/rules21_stats.md` 末尾。
- 本地只有 1.5B 模型；7B 需要 24GB 显存，当前瓶颈是数据对齐与动作词表，不是模型容量。
- 「AI 判断时点」用的是 q4_k_m 量化基座，效果头 51.3%（HF 原版 65.4%），且只用 CPU，一条效果 5–20 秒；它只决定 `SetType/SetCode/SetCategory/SetRange`，**不动** target/operation 逻辑（那部分永远是规则生成）。

## 六、怎么复现这个包

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_release.ps1
```

脚本做五步：PyInstaller 打包 → 合并进 `dist\ygo-backend`（保留 `models/`、`refs/`、`cards.cdb`、`ygo_cards_standard.db` 这些数据文件，不重复打）→ 模块/单测冒烟 → Inno Setup 出安装包 → 打印产物。`installer.iss` 装到 `{localappdata}\Programs\YGO DIY Card Studio`（免管理员），`OutputDir=dist\installer`。

两个容易再踩的坑已经写进脚本注释：

- `ygo-backend.spec` 的 `excludes` 必须留着（`torch/transformers/sklearn/scipy/pandas/pyarrow/bitsandbytes...`），否则 `_internal` 会从 123MB 涨到 5GB。
- `.ps1` 里出现中文 + Windows PowerShell 5.1 无 BOM 读取 = 解析报错，所以 `packaging\build_release.ps1` 全程 ASCII；`unittest` 的 stderr 警告要临时把 `$ErrorActionPreference` 降级，否则会被当成终止错误。

3.2 起脚本还会把 `models\eff_v3b.gguf`（LoRA 的 GGUF 适配器）复制进 `dist\ygo-backend\models\`；
缺少这个文件时脚本只打警告、包仍然能出（前端勾「AI 判断时点」会退回规则结果）。适配器怎么重新生成见 `docs/lora_gguf.md`。

## 六之二、3.5.7 文本标准化语义细化（2026-12-09）

`textnorm.normalize_line` 增加一层「口胡 → 官方语体」语义归一，全部由官方用语表驱动，不经过模型：

- 口胡动作词：`摸一张`→`抽1张卡`、`特招`→`特殊召唤`、`通招`→`通常召唤`、`堆墓`→`送去墓地`、`炸掉`→`破坏`、`无效掉`→`无效化`、`弹回手卡`→`回到持有者手卡`、`释放/献祭`→`解放`、`扣血/回血`→`失去/回复基本分`
- 指代与数字：`对面`→`对方`；中文数字量词 `一张/两只/两枚`→`1张/2只/2枚`
- 口语时点：`对面打我的时候`→`对方怪兽攻击宣言时`、`对方发动效果时`→`对方把效果发动时`、`我召唤它的时候`→`这张卡召唤成功时`、`它被破坏的时候`→`这张卡被破坏的场合`、`让X消失`→`把X破坏`
- 修正 `所有X + 动作` 的「全部」跨句错位（匹配对象不再跨逗号/句号）

单测 **145 passed**（新增 2 条）；官方语体回归用例确认不误改。

> 入口：`backend/normalize_service.normalize` 在卡名展开之后调用 `textnorm.colloquial`，所以「标准化文本」按钮（`POST /api/normalize`）直接吃口语输入；`Lua 生成` 页的规则解析仍用原文本。

## 六之三、3.5.8 并列条件过滤（2026-12-09）

效果文本里的并列种族/属性（`龙族·魔法师族`、`光属性或暗属性`）之前只取第一个，另一个条件被静默丢掉、过滤范围被放大。现在：

- `ygoengine/rules.parse` 每个步骤同时保留 `races` / `attrs` 完整列表（兼容原 `race` / `attr` 首值）
- `luaforge._filter_of` 多值时生成 OR 组：`(c:IsRace(RACE_DRAGON) or c:IsRace(RACE_SPELLCASTER))`；单值仍是 `c:IsRace(...)`
- 单测 **148 passed**（新增 `tests/test_parallel_filters.py` 3 条：双种族、双属性、单种族无 OR）
- 全量冒烟 **12,423 / 103 / 78 / 10**，与 3.5.7 持平（过滤更准，不改变「能否生成」）

## 六之四、3.5.9 并列卡种与等级区间（2026-12-09）

- 「魔法卡·陷阱卡」并列：生成 `(c:IsType(TYPE_SPELL) or c:IsType(TYPE_TRAP))`；单种仍是单条件。修正前「魔法陷阱卡」会被拆成「既魔法又陷阱」的与条件。
- 等级区间「1～4星」：生成 `(c:IsLevelAbove(1) and c:IsLevelBelow(4))`；之前只认「N星以上/以下」，区间会退化成只取「4星」。
- 单测 **151 passed**（`tests/test_parallel_filters.py` 增至 6 条）；全量冒烟 **12,423 / 103 / 78 / 10** 持平。
- 界面标题旁显示当前版本（`v3.5.9`）：`/api/info` 的 `version` 由前端写入 `#appVer`，打包版与源码版一致。

## 六之五、3.5.10 卡名变更（2026-12-09）

- 「这张卡的卡名只要在场上·墓地存在当作「X」使用」→ 生成官方写法 `aux.EnableChangeCode(c,<卡号>,<位置>)`（与 `lua/repo` 里 100+ 张官方脚本一致；无位置限制时省略第三参）。
- `luaforge._card_code` 在标准库之外追加 `ypk520/520.cdb` 的「卡名→卡号」表——只取名称和卡号，**不读卡文、不参与训练**；解决 DIY 卡名（1999xxxx/3330xxxx）查不到卡号的问题。
- 修复 4 张空壳：`19991006`、`19991012`、`19991024`（疯狂国度系列，卡名当作「爱丽丝的疯狂国度」）、`33300912`（诞地邪徒，卡名当作「诞地领主 拜月邪教主」）；空壳 **103 → 99**。
- 单测 **151 passed**；全量冒烟 **12,427 / 99 / 78 / 10、异常 0**（3.5.9 为 12,423/103）。

## 六之五、3.6.1 快速时点提示（2026-12-09）

- `luaforge._hint_of` 按文本时点词给 `EFFECT_TYPE_QUICK_O` 补 `SetHintTiming`（映射取官方 2,072 次分布：结束阶段 624+400、主要阶段 168+94、战斗、伤害步骤）；只影响提示显示，不影响能否发动
- 单测 **151 passed**；全量冒烟 12,427 / 99 / 78 / 10；本机已升级，打包版 QUICK_O 实测输出 `SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)`、sandbox 0
- 产物：Setup 1,139.6MB sha256 `2C093005EC7AAB98134A0D77B13429692263AC9108C4B6B07D1AA356A6B148AB`、Update 46.3MB sha256 `66B17155098699327076AD27EC5DE9AA01677B6244D218DC88C95EF25B2FA096`

## 六之六、3.6.2 官方库对齐（2026-12-09）

全量官方卡相似度（`scripts/script_similarity.py`）显示 SetType 一致率只有 15.0%，主因是魔法/陷阱「每段都注册一个 ACTIVATE」：

- **魔法/陷阱多段合并**：官方通常只注册一个「卡发动」效果（e1），多段效果写在同一个 tg/op 里；现在多段魔法/陷阱合并成一个 ACTIVATE，避免块数与 SetType 双重偏离
- **召唤规则句过滤**：`这张卡不能通常召唤` / `不能作为…素材` 这类规则不注册效果，不再生成 IGNITION 空转
- 官方相似度：SetType **15.0% → 20.4%**（2,030/13,523 → 2,762/13,523）、SetCode 14.2% → 18.4%、块数一致 40.1% → 41.9%
- 单测 **153 passed**；全量冒烟 12,427 / 99 / 78 / 10（DIY 库无回退）
- 产物（2026-12-09 11:1x 构建）：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.6.2.exe`（1,139.6MB，sha256 待补）
  - `dist\installer\YGO-DIY-Update-3.6.2.exe`（46.3MB，sha256 待补）

## 六之五、3.6.0 官方库对齐（2026-12-09）

- 新增 `scripts/coverage_official.py`：用 `lua/repo` 的 13,523 份官方脚本做「官方常用、生成器从不生成」的覆盖度统计（`docs/official_coverage.md`）。
- 取对象可用性检查改为官方惯用 `Duel.IsExistingTarget`（官方 5,782 次），选卡仍是 `Duel.SelectTarget`。
- 每条效果补描述行 `SetDescription(aux.Stringid(id,i))`（官方 14,516 次，几乎每条效果都有）。
- 单测 **151 passed**；全量冒烟 **12,427 / 99 / 78 / 10**（不变：两项只改写法，不改可生成性）。

## 六之六、3.6.1 快速时点提示（2026-12-09）

- `luaforge._hint_of`：快速时点（`EFFECT_TYPE_QUICK_O`）按文本时点词补 `SetHintTiming`，映射取官方 2,072 次的分布（结束阶段 624+400、主要阶段 168+94、战斗阶段、伤害步骤）。
- 只影响客户端提示时机，不影响能否发动；`SetHintTiming` 是官方快速效果的标准写法。
- 单测 **151 passed**；全量冒烟 **12,427 / 99 / 78 / 10**（不变）。

## 六之十、3.6.5 代价句识别（2026-12-09）

- 新增代价模式：「把这张卡从手卡丢弃去墓地发动」整句是发动代价（8233522 这类卡），之前被切成独立效果段、多出一个块；现在并进同一效果块的 op 开头（`Duel.SendtoGrave(...,REASON_COST+REASON_DISCARD)`）。
- 官方 15,248 张块数一致：5,675 → **5,692（40.2%）**；动作 API 交集 4,928 → 4,940。
- 单测 **159 passed**；全量冒烟 **12,429 / 97 / 78 / 10**（不变）。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.5.exe`（1,139.6MB，sha256 `67E98F387BA8DF3FB2CFEA8047EFD6E3255AB3C886EA197098C47A9AD40C1F90`）+ `YGO-DIY-Update-3.6.5.exe`（46.3MB，sha256 `75A2234ADB7FD30442791FAC2B94FA959F41CA22A76ED2AED40B4D16735C4928`）；本机已升级并验证（8233522 文本 → 1 块、含 REASON_COST、sandbox 0）。

## 六之十一、3.6.6 带圈编号前缀的代价（2026-12-09）

- 「①：1回合1次，丢弃1张手卡，以…为对象才能发动」这类文本，`split_cost` 原先只在「1回合1次，」「可以」后找代价，带 `①：` 前缀时认不出 → 多切一个块（62592805 类）。现在先剥 `^[①-⑩]\s*[：:]?` 再匹配。
- 相似度（15,248 张官方卡）：count_ok 5,692→**5,712（+20）**、type_ok 2,785→2,804、code_ok 2,516→2,533、cat_ok 1,749→1,756、api_ok 4,940→4,958；生成效果块 24,430→24,369。
- 单测 **160 passed**；全量冒烟 **12,428 / 98 / 78 / 10、异常 0**。
- 打包版实测：62592805 文本 → 1 块、`Duel.DiscardHand(...,REASON_COST+REASON_DISCARD)`、`SelectTarget`、`SendtoHand`，sandbox 0。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.6.exe`（1,139.6MB，sha256 `4A7377DE710382CD8F2707C5AC24E2F68E6C17D6B186EFF1CF2E2025F4D38DA2`）+ `YGO-DIY-Update-3.6.6.exe`（46.3MB，sha256 `92B092469EAF4D60A9BA393A70F91A2EAA2AAE96D3ED424C8DC326D2221AC3A5`）；本机已升级验证。

## 六之十五、3.6.10（2026-12-11 09:3x，静态抗性与破坏代替）

- 静态抗性/被动句（「不会被效果破坏」「不会成为对象」）：能解析的按官方写法生成静态标记（`EFFECT_INDESTRUCTABLE_EFFECT` / `EFFECT_CANNOT_BE_EFFECT_TARGET`）；解析不了的由 `_STATIC_SKIP_RE` 兜底跳过（留注释，不生成错误效果）
- 「作为代替」破坏代替：生成 `EFFECT_DESTROY_SUBSTITUTE`（`SetValue(REASON_BATTLE+REASON_EFFECT)`，支付方式暂不展开）
- 空壳 98 → 96；全量冒烟 **12,430 / 96 / 78 / 10、异常 0**；**169 tests OK**
- 产物（重建后）：`YGO-DIY-Card-Studio-Setup-3.6.10.exe`（1,139.6MB，sha256 `1B4112CBC42B0809C9E91348C7D84908BBBC8B240E834EDC73964FB2D1E5D16F`）+ `YGO-DIY-Update-3.6.10.exe`（46.3MB，sha256 `90C37CD41B33F3E8EF22ACA01E304CC566C555633CD5C3917EBA3DEE1C42FE5D`）；本机已升级
- 打包版实测：`/health` 3.6.10；静态抗性 2 块（`EFFECT_CANNOT_BE_EFFECT_TARGET` + `EFFECT_INDESTRUCTABLE_EFFECT`）；代替 `EFFECT_DESTROY_SUBSTITUTE`；sandbox 0
- 下一步（3.6.11）：「得到以下效果」（12 张）、「在灵摆区域放置」（8 张）、「移动到其他怪兽区」（约 10 张）

## 六之十四、3.6.9（2026-12-11 08:3x，触发类型按官方口径重写）

对应反馈：模型把强制/可选触发区分错。按官方语料统计（2,302 个 TRIGGER_O 块、247 个 TRIGGER_F 块）：**「才能发动」= 可选（TRIGGER_O）**（2,233/2,302），**只写「发动」= 强制（TRIGGER_F）**（175/247）；「可以发动」官方几乎不写（17/2,302），不作判据；与「场合/时」无关。

- 改动 `luaforge._trigger_kind`：文本含「才能发动」保持 `EFFECT_TYPE_TRIGGER_O`，否则含「发动」改 `TRIGGER_F`；判定用「步骤原文 + 时点词」拼接（切分可能把「发动」留在正文）
- 官方脚本相似度：type 匹配 **2,811 → 2,861（+50）**，code/Category 不变；全套 **166 tests OK**；全量冒烟 12,604 张：ok 12,426、stub 100、no_effect 78、异常 0
- 产物：`YGO-DIY-Card-Studio-Setup-3.6.9.exe`（1,139.6MB，sha256 `A4635513F0325DE089170E1758B202C7B26D9DA554C0BA7259FDC976B9F23284`）+ `YGO-DIY-Update-3.6.9.exe`（46.3MB，sha256 `D778C41D7E86C89498811274761FDC802C78F063DE19CEA4BA0B5590E9C42D98`）；已静默升级本机
- 打包版实测：`/health` 3.6.9；「召唤成功时才能发动」→ `TRIGGER_O`；「召唤成功时发动」→ `TRIGGER_F`
- 同轮实验结论：v6（CONTINUOUS ×3 + F ×2 加权）评测 **header 63.1%**、type 66.2%，低于 v5（68.0%/77.3%），**不采用**；v7（只给 F 加权）训练中，结果另记

## 六之十三、3.6.8（2026-12-09 18:4x，SetCode 时点精度）

**做了什么**：官方库 13,523 张的 SetCode 错因分析发现三类时点映射写错，同时修正时点短语吞并范围（12→16 字，原先「作为同调素材送去自己的墓地的场合」会从「为」开始匹配、丢掉「作为」），修正后 **code 一致 2,539 → 2,634（+95）**：

| 文本 | 之前 | 现在 | 语料依据 |
| --- | --- | --- | --- |
| 被战斗破坏送去墓地 | `EVENT_BATTLE_DESTROYING` | `EVENT_BATTLE_DESTROYED` | 官方 174 例用 DESTROYED（战斗破坏后仍在墓地） |
| 成为攻击对象 | `EVENT_ATTACK_ANNOUNCE` | `EVENT_BE_BATTLE_TARGET` | 官方 61 例（被选为攻击对象 ≠ 自己宣言攻击） |
| 作为（融合/同调/超量）素材送去墓地 | `EVENT_TO_GRAVE` | `EVENT_BE_MATERIAL` | 官方 67 例（作为素材送去墓地的场合） |

- 同时集计：type 2,812（+2）、count 5,731（+11）、cat 1,784（+13）、api 4,975（+9）——净收益明确（code 少量让位给块数/类别对齐）
- 单测 **165 passed**（新增四条：三条时点映射 + 一条 normalize 改写回归）；全量冒烟 **12,428 / 98 / 78 / 10、异常 0**
- 产物：`YGO-DIY-Card-Studio-Setup-3.6.8.exe`（1,139.6MB，sha256 `B476E6F616E0B5EB69A8B0783395D5E43C3A63668066156B499BD814A9727229`）+ `YGO-DIY-Update-3.6.8.exe`（46.3MB，sha256 `BAD1C5F06F87BFB23712C8132991529E4595BB8C0A993B9E20899CAA302031FC`）；已静默升级本机

**验证中发现并修复的回归**：服务端默认 `normalize=True`，标准化规则 R6 会把「送去墓地」改写成「送去自己的墓地」，于是时点键「被战斗破坏送去墓地」失配、降级成 `EVENT_BATTLE_DESTROYING`（打包版实测复现）。修复：`_timing` 匹配前先把「送去自己的墓地/送去我方墓地」还原成「送去墓地」，再走键表与 `timing_rules`；新增回归测试「……送去自己的墓地……」→ `EVENT_BATTLE_DESTROYED`。全量 **165 passed**。

**验证**：打包版输入「这张卡被战斗破坏送去墓地的场合才能发动。从卡组把1张卡加入手卡。」→ 含 `EVENT_BATTLE_DESTROYED`、无 `EVENT_BATTLE_DESTROYING`（含 normalize 默认开启路径）；输入「这张卡作为同调素材送去墓地的场合才能发动。…」→ 含 `EVENT_BE_MATERIAL`。

## 六之十二、3.6.7 泛化「送去墓地」代价（2026-12-09）

- `COST_PATTERNS` 末尾加一条泛化写法：「把/将自己/双方场上的…（0–20 字）卡/怪兽送去墓地」→ `SendtoGrave(...,REASON_COST)`（先 `SelectMatchingCard` 选 `IsAbleToGraveAsCost`）。72903645 类不再多切块。
- 相似度（15,248 张官方卡，相对 3.6.6）：count_ok 5,712→**5,720（+8）**、type_ok 2,804→2,811、code_ok 2,533→2,539、cat_ok 1,756→1,771、api_ok 4,958→4,966；生成效果块 24,369→24,357。
- 单测 **161 passed**；全量冒烟 **12,428 / 98 / 78 / 10、异常 0**。
- 打包版实测：72903645 文本 → 1 块、含 `REASON_COST`，sandbox 0。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.7.exe`（1,139.6MB，sha256 `0E242DD686D16871F722918E6A38EA379870270CCCE7C45D02981193178F6B61`）+ `YGO-DIY-Update-3.6.7.exe`（46.3MB，sha256 `E8A678A28FEE2597761D627E1D742D84B2489E1767E027BFC6F8245ED84BACE2`）；本机已升级验证。

## 六之九、3.6.4 限制型属性效果（2026-12-09）

- 「这张卡不能攻击 / 不能攻击宣言」→ `EFFECT_CANNOT_ATTACK` / `EFFECT_CANNOT_ATTACK_ANNOUNCE`（官方 597 次）。
- 「这张卡不能特殊召唤」→ `EFFECT_SPSUMMON_CONDITION` + `aux.FALSE`（官方 667 个 SPSUMMON_CONDITION 里的标准写法）。
- 素材限制（不能作为融合/同调素材）**不生成**：语料里这类句子多数是召唤规则（官方脚本不注册效果），生成会反向拉低一致率；`test_summon_rule_is_not_effect` 守护这条。
- 单测 **158 passed**；全量冒烟 **12,429 / 97 / 78 / 10、异常 0**（空壳 99→97）。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.4.exe`（1,139.6MB，sha256 `DEE4AF6D6639AA83024828AA89ACA6B735A835EF8561AE4B51C214B7F369F3EB`）+ `YGO-DIY-Update-3.6.4.exe`（46.3MB，sha256 `DB2906AAEDDF08292B22AACD77740452B2CC959A6750B6D16EDD7AC8DE71B3F1`）；本机已升级并验证（不能攻击 → `EFFECT_CANNOT_ATTACK`、不能特殊召唤 → `EFFECT_SPSUMMON_CONDITION`+`aux.FALSE`，沙盒 0）。

## 六之八、3.6.3 自身属性型效果（2026-12-09）

- **自身攻守强化**：「这张卡的攻击力上升500」「攻击力·守备力上升300」→ `EFFECT_TYPE_SINGLE` + `EFFECT_UPDATE_ATTACK/DEFENSE` + `SetValue`（官方 lua/repo 里 1,881 次，是 SINGLE 类最大单项）。此前这类文本被当成「攻击力」动作，生成成「选一只怪兽改攻击力」，语义错误且空壳计数不动。
- **魔陷合并保留**：用 584 张魔陷样本量化，合并后块数一致率 **44.3%**、不合并 39.7%（官方 44% 是 1 块，但 56% 的 2–4 块里混着 EQUIP_LIMIT/CONTINUOUS 等非发动效果，逐段注册会多算），所以 3.6.2 的合并保留。
- **全量相似度（15,248 张官方卡口径）**：SetType 15.0%→**18.3%**、SetCode 14.2%→**16.5%**、效果块数 40.1%→37.2%（合并的代价，520 卡口径是上升的）。
- 单测 **156 passed**；全量冒烟 **12,427 / 99 / 78 / 10、异常 0**。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.3.exe`（1,139.6MB，sha256 `8A40C95C5AB31B58A55F64F629026F1D6E2B4350F707BE6D6721755E06F6EC4B`）+ `YGO-DIY-Update-3.6.3.exe`（46.3MB，sha256 `DA481BAAC496B88FE3CC6DD5AF465699471034C4B6AEB8A7600BB7375B441208`）；本机已升级并验证（`/api/lua` 输出 EFFECT_UPDATE_ATTACK + SetValue(500)、无 SelectTarget、沙盒 0）。

## 六之七、3.6.2 结构对齐（2026-12-09）

- **魔法/陷阱多段合并**：官方魔陷通常只注册一个「卡发动」效果（e1），多段文本写在同一个 tg/op 里；我们原来逐段各注册 ACTIVATE，ACTIVATE 生成量是官方的 1.9 倍。现在 `luaforge.render` 把多段（无流程/无卡名变更/无抗性）合并成一个效果块 → 全量语料 ACTIVATE 9348→4888，与官方 4,917 对齐。
- **规则句不再生成效果**：`不能通常召唤`、`把这张卡解放`、`作为同调/超量/连接素材`、`在自己场上只能有1只表侧`、`不取对象`、`卡名不同`、`1回合只能有1次` 等，从效果段里剔除（只删整段是规则句的情况）→ IGNITION 误判收敛，空壳 99→97。
- **相似度**：同一批卡从 13.7% → **20.4%**（口径：520 里 2,411 张真 DIY 卡、官方 Lua 有对应脚本；官方 13,523 张的全量对比待跑）。
- **接口修复**：`backend/server.py::_lua_kind` 之前只认中文卡种（「魔法卡」），传 `"spell"` 会落回 `"effect"`，导致 API 侧看不到合并；现在也认枚举值。
- 单测 **154 passed**；全量冒烟 **12,427 / 99 / 78 / 10**（生成数 -2，空壳 -2）。
- 打包版实测：多段魔法 → 1 个 ACTIVATE、1 个效果块；规则句 → 0 个效果；取对象 → `SelectTarget` 且沙盒 0。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.6.2.exe`（1,139.6MB，sha256 `79A776233C7EB109CA0B23A9694C1876C4C54B6DD90E4F0C8314C59B0CBB28CB`）+ `YGO-DIY-Update-3.6.2.exe`（46.3MB，sha256 `DC177E6FC9E5457AE2EEAA4A671A3BFAC13B426F049AB6BF767C7E0F0EBB1EBF`）；本机已升级 3.6.1 → 3.6.2。

## 七、发布验证记录（2026-12-06）

- 冒烟（源码）：12,604 张卡 parse→render→sandbox，成功 12,373 / 空壳 231 / 异常 0 / 沙盒失败 0。
- 单测：`python -m unittest discover -s tests` → **67 passed**（3.1 新增 `tests/test_official.py` 5 条）。
- 打包版手动验证（3.0）：`/health`、语料 9,747 张；LLM 加载 960ms；`/api/lua` 正常路径 ok 且无沙盒问题、乱文本走空壳；`/api/usage/export` 可下载。
- 安装包端到端（3.0）：`/VERYSILENT` 装到**含空格与中文的路径**，从该路径启动，模型正常加载、`/api/lua`、`/api/parse`、`/api/usage/export` 全部通过；卸载器可静默卸载。

### 3.1（2026-12-06 17:16 重打）

- 新增 `POST /api/normalize` 与 Lua 页「标准化文本」按钮；`names.json` 随包分发（`dist\ygo-backend\names.json` → `{app}\names.json`）。
- 修复与语料冲突的两条 `official.TERMS`（`场上存在→场上有`、`卡组最下面→卡组下面`），并让 R16 幂等（不再出现「用喜欢的顺序用喜欢的顺序」）。
- 源码与打包版实测一致：`「生物质」召唤成功时…`（R6e 卡名展开）、`攻击宣言/对方`（S5/S9 压缩）、`场上存在的→场上的`（S8）、空文本 422。
- 安装包端到端（3.1）：静默装到临时目录 → 从装好的 exe 启动 → `/health` 3.1.0、`/api/normalize` 三例与源码一致、`/api/lua` ok（676 字符、无沙盒问题）、`usage.jsonl` 正常落盘（`YGO_LOG_DIR` 生效）→ 静默卸载并清空目录。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.1.exe`，1,106.4 MB，sha256 `F93CB6F77CD15D17805877DEF2163013A8EEA9592B1AF0CACC621BAD48272337`。

### 3.2（2026-12-06 18:41）

把 LoRA 真正装进了安装包，方式是转成 GGUF 适配器（见 `docs/lora_gguf.md`），安装包只多了 31MB。

- 单测：**72 passed**（新增 `tests/test_luaforge.py` 两条 header_gen 用例、`tests/test_lora_header.py` 三条白名单用例）。
- 效果级基准（同一批 78 个效果）：GGUF 版 LoRA 效果头 **51.3%**（type 59.0% / code 66.7% / cat 61.5%，5.6s 一条）；规则引擎自己判断只有 **25.7%**（type 27.1% / code 51.4%）。HF bf16 原版是 65.4% —— 量化掉约 14 个点，但仍是规则引擎的两倍。
- 打包版（`dist\ygo-backend`）实测：`/health` 3.2.0 且 `lora.available=true`；同一条效果文本 —— 不勾 LoRA：0.8s、`EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O` / `EVENT_SUMMON_SUCCESS`；勾 LoRA：8.2s、结果相同且 `header_lora=true`；`/api/usage/export` 正常（918B / 3 行）。
- 安装包端到端（3.2）：静默装到含中文与空格的临时目录 → 文件齐全（含 `models\eff_v3b.gguf` 35.2MB、`docs\lora_gguf.md`）→ 从装好的 exe 启动：`/health` 3.2.0、`lora.available=true`、`/api/normalize` 命中 R6e、`/api/lua` 勾选 LoRA 后 9.5s、`header_lora=true`、沙盒通过 → 静默卸载、目录清空无残留。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.2.exe`，1,137.7 MB，sha256 `64FC1625DFAE2651A0ACDBC25377367ED0224D3E5305408A673F1D6CC8F38C57`。

### 3.2.1（2026-12-06 19:20）

只改 Lua 生成器的一个判断：风味文本、召唤素材、`这个卡名的①②…` 总述句、DIY 署名行不再各自变成一个空壳效果。

- 单测：**75 passed**（新增 `tests/test_luaforge.py` 的 `TestFlavorText` 三条：风味文本不产生效果、总述句被剥掉后①仍能生成 `Duel.Draw`、真空壳仍要提示「未能识别」）。
- 全量冒烟（12,604 张，`out\smoke_lua_v33.json`）：成功 12,368（98.1%）/ 空壳 **157（1.2%，原 231）** / 无效果 79（0.6%）/ 异常 0 / 沙盒失败 0。剩余空壳主要是融合·同调召唤作为效果、超量素材取除、指示物、作为连接素材这几类没有模板的写法。
- 打包版（`dist\ygo-backend`）实测：`/health` 3.2.1 且 `lora.available=true`；风味文本 → `stub=false empty=true ok=true`；勾 LoRA → 8.3s、`header_lora=true`、`EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O`。
- 安装包端到端（3.2.1）：`/VERYSILENT` 安装 rc=0，装出的目录含 `models\eff_v3b.gguf` 35.2MB 与 5 份 docs；从装好的 exe 启动：`/health` 3.2.1、风味 → `empty=true`、勾 LoRA → `header_lora=true` 且沙盒通过 → 静默卸载、目录清空。
- 顺带修了 `packaging\build_release.ps1` 的两个问题：unittest 改走 `cmd /c` 并检查真实退出码，测试失败会中止构建（以前 stderr 的「[字数]」警告会让脚本整体以 exit 1 结束、看起来像失败）；脚本末尾显式 `exit 0`，避免 `$LASTEXITCODE` 残留 robocopy 的 1 被误判为失败。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.2.1.exe`，1,137.7 MB，sha256 `8721C1FB075C0D9CBF5F56B9649CC37139F412F362EA5E30615CF44F4E53C349`（用修好后的脚本重打过一次，因此与首次构建的哈希不同）。

### 3.3.0（2026-12-07 16:14，已构建）

- 新增**单文件反馈渠道**：`POST /api/feedback`（收一条：输入文本 / 生成结果 / 测试者修改后的 Lua / 问题类型 / 说明 / 沙盒报错 / 环境 / **署名**）+ `GET /api/feedback/export`（导出累积记录，默认 `.md`，`?fmt=jsonl` 给机器读）；页面「反馈」面板与右上角「导出反馈文件」入口见 `docs/feedback.md`。署名用于标识反馈来源（可选）。
- **换用 v4b LoRA**（训练文本只用 `corpus_v2.db` 的 MD 卡文，不含 520 文本；`--no-4bit` bf16 训练，795 步，train_loss 0.1356），GGUF 适配器 `models/eff_v4b.gguf` 36.9MB，套在包内 `qwen2.5-1.5b-instruct-q4_k_m.gguf` 上；`backend/config.py`、`packaging/build_release.ps1` 已同步，旧 `eff_v3b.gguf` 备份在 `out/eff_v3b_backup.gguf`。
- **v4b 与 v3b 同口径对比**（74 个效果、当前 `split_effects` 规则，均 bf16 评测）：v3b type 78.4 / code 73.0 / header 70.3 / cat 63.5；v4b type 75.7 / code 71.6 / header 68.9 / cat 58.1。差距 1–3 个效果（74 样本下不显著），因训练文本合规要求采用 v4b。
- 单测：**81 passed**（新增 `tests/test_feedback.py` 六条：写入/读取、Markdown 全字段含署名、可选段省略、未署名占位、JSONL 往返、空记录）。
- 打包版实测（`dist\ygo-backend`，YGO_LLM=1）：`/api/lua` 带 `header:true` → `ok=true stub=false header_lora=true elapsed_ms≈7.6s sandbox=[]`；反馈 `POST /api/feedback` 200（署名写入）、`GET /api/feedback/export` 200 且 md 含「署名：…」。
- 新增**使用者指南** `docs/user_guide.md`（随安装包装到 `{app}\docs`，开始菜单「使用指南」直达；覆盖安装、两个页签流程、AI 判断时点、徽章含义、导入 ygopro、反馈、FAQ）。
- **界面定为两个页面**：① 文本标准化（任意文本 → 标准文本，中文 + 日文同时输出）、② Lua 生成（效果文本 → Lua）。标准化已并入两条生成链路（`/api/generate` 生成后、`/api/lua` 生成前自动走 `normalize_service`），② 页「预览标准化」只预览不改代码；`/api/normalize` 保留给只想看标准化的场合。单测 **95 passed**（新增 `tests/test_normalize_service.py` 六条）。
- **字段（系列）名接入标准化**：`backend/fieldnames.py` 把「「ブルーアイズ」」「「青眼(Blue-Eyes)」」这类写法统一成 `strings.conf` 的官方中文名（如「青眼」），并在 `/api/normalize` 的 `fields` 里返回 `{raw, name, code}`；Lua 端 `luaforge._series_code` 改为「精确 → 官方表 → 唯一最长子串兜底」，消除旧版把「英雄」误配成「元素英雄」(0x3008) 的子串错误，正确输出 `IsSetCard(0x8)`。卡名优先于字段名（「青眼白龙」仍走 `IsCode`）。单测 **95 passed**（新增 `tests/test_fieldnames.py` 八条）。
- **DIY 字段库**：`GET/POST /api/diy_fields`、`DELETE /api/diy_fields/{name}`，把用户自建的系列名登记成 `IsSetCard` 编号（存 `%LOCALAPPDATA%\YGO-DIY-Card-Studio\diy_fields.json`，可用 `YGO_DATA_DIR` 覆盖）。编号从 0x1000 起自动分配，与官方字段同名/同号、或与已有 DIY 冲突一律拒绝；`fieldnames.resolve` 合并 DIY 表，标准化端与 `luaforge._series_code` 同时生效，`/api/normalize` 的 `fields` 里标 `action="DIY字段"`。前端在 ①/② 两页都有「字段库」按钮（弹窗增删查）。单测 **105 passed**（新增 `tests/test_diy_fields.py` 十条）。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.0.exe`，1,137.7 MB，sha256 `D6556894EBAA7A0F6A60034C55454721A7AC1469172DB6D38A56C7D5216FCD46`（含字段标准化 + DIY 字段库；静默安装到 `D:\ygo_test_33` 验证 `/`（含「字段库」按钮）、`/api/diy_fields`、增删后已卸载清理）。

### 3.3.1（2026-12-07 19:40，切分修复）

- **修多效果切分把署名/风味行当效果块**：`header_knn.split_effects` 的 `CREDIT_RE` 原来只认「——DIY」「DIY by」，认不出 DIY 卡正文末尾的 `DoItYourself By 蚀日`、`ScriptBy增熵星`、`DoItYourself——神明也会陨落` 这类行，导致骨架条数被抬高、多效果对齐错位（例：11579815 切成 3 段、其中两段是署名）。现补上 `DoItYourself/Do It Yourself/Script by/作者/译：` 等模式，并在切分循环里对「去空白后」的块再做一次署名过滤（署名行常无空格，行首正则匹配不到原文那一行）。
- 影响面：`ypk520/520.cdb` 12,614 张里有 **5,581 张**正文带 `DoItYourself…` 署名行（标准库 `desc_norm` 为 0），过去每张至少多切出 1 个假效果块——这是骨架条数对齐噪声的主要来源。
- 新增 `tests/test_header_split.py` 三条回归（署名两种写法被剔除、正常①②保留），单测 **108 passed**。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.1.exe`，1,137.7 MB，sha256 `54B88B80D3F7F7C4C4627CDBAACD928DCE272D8528E6742681E84455DAC88C3B`；打包 exe 实测 `/health` 3.3.1、`/api/lua` ok=true stub=false sandbox=0。

### 3.3.2（2026-12-07 20:2x，切分+改名效果）

- 署名过滤再扩一档：`——DoItYourselfby千鸢彩花`、`--Luaby零衣`、`版权所属：520乐土`、`-MidJourney制图-` 这类行中署名（3.3.1 只覆盖行首）也会被剔除；空壳卡里残留的假效果块从 496 降到 419。
- 新增 **「卡名当作「X」使用」→ `EFFECT_CHANGE_CODE`** 模板（官方 145 张卡的标准写法）：解析出持续单卡效果，`SetType(EFFECT_TYPE_SINGLE)+EFFECT_FLAG_SINGLE_RANGE+SetCode(EFFECT_CHANGE_CODE)`，`SetRange` 按「场上·墓地 / 场上·手卡 / 墓地」推断，`SetValue` 用目标卡密（`SetValue(0x438087c)`）。语料 404 张含此写法、109 张能解析到真实卡密；「当作「X」卡使用」是字段，仍走 `_series_code`，不会误判。
- 全量冒烟（12,604 张）：成功 12,369（98.1%）、空壳 156、无效果 79、异常 0、沙盒失败 0；剩余空壳是长尾（单类 ≤4 张：融合/同调素材触发、超量素材转移、公开手卡、移动到其他怪兽区等）。
- 单测：**111 passed**（新增 `tests/test_change_code.py` 三条：改名效果、字段不误判、多效果卡混排）。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.2.exe`，1,137.7 MB，sha256 `3D017E2AE62C8D34DAAF82DAAC2CBF034CD381CF27A59E2316C0345DFDD93825`；打包 exe 实测 `/health` 3.3.2，改名卡 → `EFFECT_CHANGE_CODE + LOCATION_MZONE+LOCATION_GRAVE + SetValue(0x438087c)`，`stub=false sandbox=0`。

### 3.3.3（2026-12-07 20:15，并列条件）

用户反馈「并列的条件容易识别不出来」，定位到 `luaforge.split_conditions` 的老实现：每种条件句式只用 `re.search` 取第一处，`自己场上有怪兽存在或者对方场上有怪兽存在` 只留下后一个分支，`…并且自己墓地有卡的场合` 只留墓地分支。

- 改为 `re.finditer` 收集全部命中、按位置取不重叠（同起点取最长）；相邻命中之间含「或」→ 合并成一个 `(A or B)`，含「并且/且/以及/逗号」→ 作为独立条件（render 时按 `" and ".join` 组合）。
- 另外补齐正向条件句式（自己场上有怪兽/魔法·陷阱卡、自己/对方手卡有卡、自己/对方墓地有卡、对方场上有怪兽），并要求句式以 `(?:存在|的场合)` 收尾，避免把「自己场上有怪兽2只以上」误判成「有怪兽存在」。
- 单测：**117 passed**（新增 `tests/test_conditions.py` 六条：or 两分支、或 简写、并且、正反混排、数量句不误判、渲染后沙盒无报错）。
- 全量冒烟（12,604 张）：成功 12,369、空壳 156、无效果 79、异常 0、沙盒失败 0。数字与 3.3.2 一致是预期的——这次修的是**条件对不对**，不是空壳判决。
- 打包 exe 实测：`/health` 3.3.3；输入「自己场上有怪兽存在或者对方场上有怪兽存在的场合才能发动，自己抽1张。」→ 条件函数为 `(Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)>0 or Duel.GetFieldGroupCount(1-tp,LOCATION_MZONE,0)>0)`，`ok=true stub=false sandbox=0`。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.3.exe`，1,137.7 MB，sha256 `6F68856A0B8E44D38C48BE20275C125F28A532AC44BF217FDCF970CAE14D7F91`。

### 3.3.4（2026-12-07 20:4x，反馈覆盖两页）

用户指出「两个任务都要做反馈」：3.3.3 之前的反馈面板在 ② Lua 生成页内部，① 文本标准化页提交不了。

- 反馈面板移到两个视图之外（页签下方常驻），两页都能用；页面按当前所在页打包内容并切换措辞：
  - ① 页 → `mode="normalize"`：原文 + 「【中文】/【日本語】」标准文本 + 你改好的标准文本；
  - ② 页 → `mode="lua"`：效果文本 + 生成的 Lua + 你改好的 Lua。
- 后端 `FeedbackRequest` 增加 `mode`（缺省 `lua`，老记录兼容），`render_md` 每条加「任务：文本标准化 / Lua 生成」，标题行也带任务名；`docs/feedback.md` 同步。
- 单测：**118 passed**（`tests/test_feedback.py` 新增 normalize 任务标注与老记录缺省兼容一条）。
- 打包 exe 实测：`/health` 3.3.4；`/app.js` 含 `mode: "normalize"`、页面含「两页通用」；① 页式反馈（`mode=normalize` + 修正文本）提交 200，导出 md 含「任务：文本标准化」与 diff。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.4.exe`，1,137.7 MB，sha256 `F67CE4D21AC76D80872219F1DED8A8B3CC07B8F164F1CDD5A54EC773662CBF45`（含更新后的 `docs/tester_guide.md`、`docs/feedback.md`；doc 内的 3.3.4 小节随包版本可能比仓库晚一次构建）。

### 3.3.5（2026-12-07 20:5x，标准化保留原文）

用户反馈「现在标准化的效果很差」。定位：① 页「标准化文本」按钮走的是 `/api/generate`——检索重组（按词槽在官方语料里挑相近效果再拼句），输入一段完整效果文本时会被换成**另一张卡的内容**（实测 127 字替换、语义偏差）；`/api/normalize` 才是「只改术语/编号/语体、保留原文」的路径。

- 前端 `web/app.js`：① 页 `generate()` 改调 `/api/normalize {text, translate:true}`，渲染时 `engine="normalize"`；提示条给出「日文按官方句检索：命中 N/M 段，未命中的段请人工校对」；`web/styles.css` 加 `.badge.normalize`。
- 后端 `backend/server.py`：`NormalizeRequest` 加 `translate: bool = True`；`/api/normalize` 返回 `text_ja`、`ja_matched`、`ja_total`（标准化后按 ①②③ 分段检索官方日文）。
- 新模块 `ygoengine/ja_translate.py`：把中文按 `corpus.blocks` 切段，在官方双语语料里用 3-gram Jaccard 找最相近效果段，取官方日文段；整段不中再按句/逗号片段兜底（片段阈值 0.60，避免「破坏」错配成「召唤」）；常见「这个卡名的①②的效果1回合各能使用1次」总述句走固定映射。
- 单测：`tests/test_ja_translate.py` 六条（分段命中、总述句、未命中留空、无标记单效果、空文本）→ **123 passed**。
- 实测（本机源服务）：输入官方语体文本 185 字，输出保留原文、仅改「牌组→卡组、场上存在→场上有」等；日文 3/3 段命中；`/health` 3.3.5。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.5.exe`，1,137.7 MB，sha256 `7638D912CBC2BD45C287C5D9A68A5A4D1409D5E3A672F2EB52953DAC673F1660`（含 3.3.5 文档的最终重打版本）。本机已安装副本（`D:\YGO DIY Card Studio\`，原 3.3.2）已用该安装包静默升级，`/health` 3.3.5。

### 3.3.6（2026-12-07 21:4x，使用指南进应用）

用户「做进使用界面里」：使用指南不再只依赖开始菜单里的 `.md` 快捷方式，应用内可直接打开。

- 顶部右侧新增 **「使用指南」** 按钮；点击弹窗显示 `docs/user_guide.md` 的完整渲染（标题/列表/术语表都按 HTML 排版，可滚动，Esc 或点遮罩关闭）。
- 后端新增 `GET /api/guide`：`markdown_it` 把 `docs/user_guide.md` 渲染成 HTML（启用表格），按 mtime 缓存（改文档不用重启）；查找顺序 `config.DOCS_DIR`（exe 同级 `docs/`）→ PyInstaller `_MEIPASS/docs`；文件缺失时 404 并在弹窗里提示。
- 打包：`ygo-backend.spec` 加 `('docs','docs')` 与 `markdown_it`；`packaging/build_release.ps1` 把 `docs\*` 复制到 `dist\ygo-backend\docs\`，所以安装后改 `docs\user_guide.md` 即生效。
- 单测：`tests/test_guide.py` 四条（文件存在、HTML 含 h1/表格/h2 且无 script、缓存命中、DOCS_DIR 可配置）→ **127 passed**。
- 实测：源服务与打包 exe `/health` 3.3.6，`/api/guide` 返回 14,025 字符 HTML 且含 `<table>`，首页含 `guideBtn/guideModal`；本机安装副本已升级到 3.3.6（registry 3.3.6）。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.6.exe`，1,138.0 MB，sha256 `7CDF3EA600F6EC4F47AF48E35D04580D1498DBF1E4A36A0DBA157468A5E5081F`。
- **更新包**：`dist\installer\YGO-DIY-Update-3.3.6.exe`，约 45 MB；同一 AppId，装到已安装副本时会自动找回原目录，只替换 `ygo-backend.exe + _internal + docs`，**保留 models / refs / cards.cdb / 用户数据**。实测：3.3.5 完整版 → 更新包 → 3.3.6，模型与卡库保留，`/health` 3.3.6、应用内使用指南可用；全新机器只能装完整包（更新包不弹窗、静默模式不检查模型目录）。

### 3.3.7（2026-12-07 23:3x，或/或者按语境；清理旧包）

用户问「或还是或者在前后的匹配会有区别吗」，统计 `corpus_v2.db` 2,443 处后确认差异显著，R8 从「一律→或者」改为按语境分流：

- 条件/时点分句用「或者」（语料 81%），卡名引用并列用「或」（86%），`自己或对手` 固定「或」（72%），其余默认「或」（全库「或」占 75.6%）。
- 规则回放语料命中 **1,972/2,443 = 80.7%**；旧实现只有 24.4%，约 1,800 处会被改错。
- 单测新增 2 条语境断言 → **128 passed**；`docs/rules21_stats.md` 增「R8 语境分流」一节（含统计表）。
- 事故与恢复：用 PowerShell 5.1 `Set-Content -Encoding utf8` 覆盖 `backend/config.py` 与 `installer.iss`（无 BOM 的 UTF-8 被按 ANSI 解码 + 写入 BOM），两个文件损坏；从 `backup-ygo-20261207-0115` 恢复并补回 `DOCS_DIR / LOCAL_DATA_DIR / eff_v4b.gguf` 默认值，`tests` 128 条恢复通过。**教训：中文文件只用 write/edit 工具，不用 PowerShell 做替换。**
- 实测（打包 exe）：`/health` 3.3.7；条件句「…的场合或…的场合才能发动」→「…的场合或者…的场合」；「效果怪兽或者魔法卡」→「效果怪兽或魔法卡」；官方语体的「①：自己或者对方的…宣言时才能发动」保持「或者」。
- 产物：`dist\installer\YGO-DIY-Card-Studio-Setup-3.3.7.exe`，1,138.0 MB；sha256 见同目录 `YGO-DIY-Card-Studio-Setup-3.3.7.exe.sha256`。
- **更新包**：`dist\installer\YGO-DIY-Update-3.3.7.exe`，44.7 MB；sha256 见 `YGO-DIY-Update-3.3.7.exe.sha256`。本机安装副本（`D:\YGO DIY Card Studio\`）已由 3.3.6 静默升级到 3.3.7，模型（qwen 1.07 GB + eff_v4b 35 MB）与卡库保留，`/health` 3.3.7。
- 清理：删除 3.3.5 之前的 6 个完整安装包（6.67 GB）与已被取代的 3.3.6 setup/update（1.18 GB）；`dist\installer` 现只留 3.3.5（基线）、3.3.7 setup、3.3.7 update。

### 3.3.8（2026-12-08 00:2x，非效果行剥离 + 卡种示例）

用户「继续修」后按清单挑了两件低风险、当天能进包的改动：

- **非效果行剥离**（`luaforge._strip_notes`）：灵摆刻度行 `←9【灵摆】9→`、分区标记 `【怪兽效果】【怪兽描述】【灵摆效果】`、收集编号 `TD03-EN031`、水印行 `-NanoBanana制` 不再进入效果解析。之前这些行会被切段器当成「一段没有动作的效果」，在输出注释里留下一堆垃圾。
- **示例按卡种给**（`web/app.js`）：① 页示例按钮从固定 5 条改为按 `#f-kind` 卡种切换——怪兽/魔法/陷阱各 5 条，选卡种即换示例，降低测试者冷启动成本。
- **空壳分析结论**：全量 12,604 张仍是 156 张空壳（1.2%）。逐张回查正文后确认，**它们不是文本噪声**，而是「效果内的融合召唤/连接召唤/超量素材操作」等尚未支持的机制（融合召唤 92 张、连接/超量触发 23 张、持续型「只要这张卡存在」12 张、灵摆 9 张）。要再降空壳必须扩 `luaforge` 的动作编译层（素材校验），不是加正则能解决的；本次只做了噪声剥离，不虚报数字。
- 单测：`tests/test_luaforge.py` 新增 `test_strip_pendulum_scale_and_markers` → **129 passed**。
- 实测：全量冒烟 12,604 张，成功 12,369 / 空壳 156 / 无效果 79 / 异常 0 / 沙盒 0（与 3.3.7 持平，噪声剥离不改变成功率，只是输出更干净）。
- 打包版实测：`/health` 3.3.8、`corpus.cards=9747`、`lora.available=true (eff_v4b.gguf)`；`/app.js` 含 `EXAMPLES.spell`（卡种示例已进包）；灵摆文本 `←9【灵摆】9→ + ①` 走 `/api/lua` → `stub=false`（刻度行不再单独成段）。本机安装副本由 3.3.7 静默升级到 3.3.8，`models/eff_v4b.gguf` 与基座模型保留，装好的副本 `/health` 3.3.8。
- 构建防呆：`packaging/build_release.ps1` 新增第 0 步，比较 `installer.iss` 与 `installer_update.iss` 的 `MyAppVersion`，不一致直接报错（本次就出现过 Setup 3.3.8 + Update 3.3.7 的错位）。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.3.8.exe`，1,138.0 MB，sha256 `99E4C67C1DA1D66D17E1F3B6E622EE32B4FA4F67A504B48C5D6FCBB942E082EE`
  - `dist\installer\YGO-DIY-Update-3.3.8.exe`，44.7 MB，sha256 `753EF4989789A37299693DD52E24A755EA67816427EC6A296C58FDA6A6A974E6`

### 3.4.0（2026-12-08 09:5x，伤害动作 + 取对象建模）

用户确认「大规模更新改 3.4.0」后，本版把「缺发动时状态模型」这个核心短板补上第一层：

- **伤害动作**（`luaforge.ACTIONS["伤害"]`）：`Duel.Damage(1-tp,{amount},REASON_EFFECT)` + `CATEGORY_DAMAGE`，数字取自文本；全量冒烟空壳 156 → **136**。
- **取对象建模**（`luaforge.render`）：效果第一步动作属于 `SINGLE_OPS`（破坏/除外/送去墓地/加入手卡/解放/回到手卡/回到卡组/控制权/表示形式/攻击力/守备力）且该步文本前 60 字出现「以…为/作为对象」时，生成官方结构：
  - `tg{i}`：`chk==0` 只做可用性检查；`chk==1` 用 `Duel.SelectTarget` 锁对象并 `SetOperationInfo(...,tg,#tg,...)`
  - `op{i}`：`Duel.GetFirstTarget()` + `if not tg or not tg:IsRelateToEffect(e) then return end`，再执行单目标动作
  - 多步效果只锁第一步，后续步骤用 `Duel.BreakEffect()` 接原模板（不丢步骤）
- 覆盖实测：抽样 300 张含「对象」的卡，**152 张（50.7%）**生成 `SelectTarget`（第一版 26.0%）。
- 单测 **132 passed**；全量冒烟 12,604：ok 12,389 / stub 136 / no_effect 79 / 空壳文本 10 / 异常 0。
- 打包版实测：`/health` **3.4.0**；`/api/lua`「以对方场上1只怪兽为对象…破坏」→ 含 `SelectTarget`+`GetFirstTarget`+`IsRelateToEffect`，沙盒 0 问题；「以自己场上1只怪兽为对象…攻击力上升500」→ `EFFECT_UPDATE_ATTACK`+`SetValue(500)`。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.4.0.exe`，1,138.0 MB，sha256 `3AD5E2456DF8F4FF9741778B164B1CFCE5830FDB6A9B066C615561C7BD793F27`
  - `dist\installer\YGO-DIY-Update-3.4.0.exe`，44.7 MB，sha256 `5FED88E7E3AD0D3B40143DF884DE40828A4099D9E8FB80B34B71A0CB8C3FE497`
- 本机安装副本已静默升级 3.3.8 → 3.4.0（`%LOCALAPPDATA%\Programs\YGO DIY Card Studio`），模型与卡库保留。
- 仍未覆盖：特殊召唤取对象（`IsCanBeSpecialSummoned` 过滤）、多对象 `SelectTarget(1,n)`、对象句在动作之后的句式、多效果切分导致的取对象句丢失。

### 3.4.1（2026-12-08 16:0x，反馈导出改成单条）

用户报告：exe 版导出反馈 `.md` 时会把**全部历史反馈**一起打包，不便回传。

- 后端 `backend/feedback.py` 新增 `find(record_id)`；`GET /api/feedback/export` 增加 `?id=<反馈id>`：带 id 只导出这一条（不存在 404），不带 id 仍是全量（归档用）。
- 前端 `web/app.js`：提交成功后记下 `lastFeedbackId` 并只下载 `?id=` 对应的那一条；「提交这条反馈 / 导出这一条反馈」与右上角「导出反馈文件」都只导出最近提交的这一条（没提交过会提示先提交，不再一次性打包历史）。
- 单测 **134 passed**（新增 `tests/test_feedback.py` 两条：按 id 查找、单条渲染只含该条）。
- 三处实测：源码服务（8098）、打包版（8097）、安装副本（8099）——单条导出只含卡A、不含卡B且「记录条数：1」；不带 id 仍是 A+B；无效 id 404。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.4.1.exe`，1,138.0 MB，sha256 `AA51D3D2391D70D631E137E4CC3F7A48AE973B1E67EEAE9A9BF18968099CCD7C`
  - `dist\installer\YGO-DIY-Update-3.4.1.exe`，44.7 MB，sha256 `5870B7B6756A13B0BF66DD7384AF8176F940138CFAB369DE2E82CE22FA9D651F`
- 本机安装副本已静默升级 3.4.0 → 3.4.1（`%LOCALAPPDATA%\Programs\YGO DIY Card Studio`），模型（1,100.8 MB）与卡库保留，`/health` 3.4.1。

### 3.5.0（2026-12-08 20:3x，取对象 95.0%，修「否定句假生成」）

按「继续跑」推进 3.5.0，重点是多效果切分与动作覆盖：

- **新增取对象动作「装备」「无效」**：`Duel.Equip(tp,tg,e:GetHandler(),true)`；取对象场景没有 `ev`，用 `EFFECT_DISABLE` 而不是 `Duel.NegateEffect`。34300100（当作装备卡装备）与 95070010（怪兽效果无效）从空壳变成正确取对象脚本。
- **否定过滤**：动作词前 8 字含「不会 / 不能 / 不被 / 不受 / 无法」时不算动作，修掉「这张卡不会被战斗·效果破坏」被生成成「破坏」的假脚本。
- **标记切分尝试回滚**：按 ①②③ 先分段会让段间拼接才能解析的动作丢失（冒烟 12,414 → 12,377），已回滚；回滚后仍 12,377，确认减少来自否定过滤（正确性修正）。回滚原因写进 `ygoengine/rules.py` 的 docstring。
- 数字：300 张含「对象」卡 **285 张（95.0%）**；多对象 34/34；含「特殊召唤」的 206 张命中 197；全量冒烟 **12,377 生成 / 148 空壳 / 79 未识别 / 0 异常**（148 空壳里 39 张是「不会被破坏 / 不能特殊召唤」这类假生成被修正，抽查 7435529、10111197、11771720、15000091 全部是否定句）；单测 **138 passed**。
- 产物（2026-12-08 20:3x 构建）：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.0.exe`，1,138.0 MB，sha256 `6F4CD7BB310536140DC05A421F34BE033D93918062890D93C023C6DCF8DA8B04`
  - `dist\installer\YGO-DIY-Update-3.5.0.exe`，44.7 MB，sha256 `AF88E0AA1CA7196A7733761D0256EC51516A6712A9613B2BCCE5C8F02B92CA68`
- 打包 exe 实测：`/health` **3.5.0**；「效果无效」→ `SelectTarget` + `EFFECT_DISABLE`；「当作装备卡」→ `SelectTarget` + `Duel.Equip`；「不会被战斗·效果破坏」不再生成破坏，均 sandbox 0。
- 下一步（3.5.1）：抗性句建模（`EFFECT_INDESTRUCTABLE_EFFECT` / `EFFECT_CANNOT_BE_EFFECT_TARGET`）、「加入卡组」「选1个适用」动作。

### 3.5.6（2026-12-09 01:2x，对方选 + 回到持有者手卡）

空壳 111 → 103。

- `ygoengine/corpus.py` 的「回到手卡」正则扩到 `(?:回到|返回|弹回)(?:持有者)?手[卡牌]`，「回到持有者手卡」不再漏识别。
- `luaforge` 新增 `_opp_chooses`（「对方从那之中选／由对方选」）与 `_chooser_line`：该步骤的 `SelectMatchingCard(tp,…)` / `GetMatchingCard(tp,…)` 把选卡方改成 `1-tp`（由对方选），卡的位置参数不变；5 处 body 渲染统一走这个替换。
- 单测 **143 passed**；全量冒烟 **12,423 / 103 / 78 / 10、异常 0**（3.5.5 为 12,415/111，+8）。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.6.exe`，1,138.0 MB，sha256 `4C5C2CA8B43A8D9C924222A00863F9C7498A3E8D44D82E8B9B8C05BDDE62B6C2`
  - `dist\installer\YGO-DIY-Update-3.5.6.exe`，44.7 MB，sha256 `C35A0846F020053B972BA7297209BA0E8BDBD1BEB7DD41D4954E0349FD56E230`

### 3.5.5（2026-12-08 00:3x，取对象抗性）

空壳 115 → 111：新增「取对象抗性」——「以…为对象发动。这个回合，那些怪兽不会被战斗·效果破坏／不能作为效果的对象」。

- `luaforge._target_resist_of(text)`：只在「以…为对象」句上生效，识别三类抗性（不会成为效果对象 / 不会被破坏 / 不能作为攻击对象）；与 `_resist_of` 的区别是主语是对象，不是这张卡。
- `Effect.target_resist` + render 分支：生成 `s.tg`（`Duel.SelectTarget`，数量按「N只」取）与 `s.op`（`Duel.GetTargetCards()` 循环，给每张目标注册 `EFFECT_TYPE_SINGLE` 抗性，`RESET_EVENT+RESET_PHASE+PHASE_END`）；「自己场上」选 `tp,tp`，「对方场上」选 `tp,0`。
- 单测 **142 passed**；全量冒烟 **12,415 / 111 / 78 / 10、异常 0**（3.5.4 为 12,411/115）；`7435529 叛骨的命运` 已从空壳变为正常生成。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.5.exe`，1,138.0 MB，sha256 `D7719DA4C63FACD1DA8C1F10FB6AB3EF2CB1E43E1F9AC72112A49F69560E38AA`
  - `dist\installer\YGO-DIY-Update-3.5.5.exe`，44.7 MB，sha256 `B57968014B204C4C8056B3C9925E3C7E655568DD75B5B3F1B1AFEC5F1F4A1FF1`

### 3.5.4（2026-12-08 23:1x，种族/属性改变）

用户「继续修」：空壳里「那只怪兽变成鸟兽族·炎属性」这类**种族/属性改变**没有动作模板。

- `ygoengine/corpus.py` 的 `ACTIONS` 新增 `("改变种族属性", r"变成[^。；]{0,10}(族|属性)")`。
- `luaforge.py`：
  - 新增 `_transform_of(step)`：最长匹配 `RACES` / `ATTRS` 中文词，返回 `(RACE_*, ATTRIBUTE_*)`（取不到给空串）；
  - `ACTIONS["改变种族属性"]` 生成 `EFFECT_CHANGE_RACE` + `EFFECT_CHANGE_ATTRIBUTE`（`EFFECT_TYPE_SINGLE`，`SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)`）；
  - 取对象分支（`target_step` 的动作为「改变种族属性」）特判：对 `Duel.GetFirstTarget()` 注册两个持续效果，第二个只在解析出属性时生成。
- 数字：单测 **141 passed**；全量冒烟 **12,411 生成 / 115 空壳 / 78 未识别 / 10 空文本**（3.5.3 为 12,409/117）。
- 测试样例：`以对方场上1只表侧表示怪兽为对象才能发动。直到回合结束时，那只怪兽变成鸟兽族·炎属性。` → `EFFECT_CHANGE_RACE` + `RACE_WINGEDBEAST` + `EFFECT_CHANGE_ATTRIBUTE` + `ATTRIBUTE_FIRE`，sandbox 0。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.4.exe`，1,138.0 MB，sha256 `268FC228D2A2FA738DB20BF63F9C62A8A91E8A6682AEDCCF70F8A42FC9EFA408`
  - `dist\installer\YGO-DIY-Update-3.5.4.exe`，44.7 MB，sha256 `2C9A09DF825E7B6997CB86CBDA0D56562D18CCDB105D791EC8BF2D3ECA02FD00`
- 下一步：剩余 115 空壳里「选择以下效果」（`Duel.SelectOption` 分支，14 张）、「放置指示物」（需要 counter 编号表，25 张）。

### 3.5.3（2026-12-08 22:4x，超量素材取除 + 表示形式方向）

用户「继续修」：空壳里「取除/去除超量素材」「变成攻击/守备表示」两类动作一直没有模板。

- `ygoengine/corpus.py` 的 `ACTIONS` 新增 `("取除超量素材", r"(取除|去除)[^。；]{0,10}超量素材|超量素材[^。；]{0,10}(取除|去除)")`；「表示形式」正则扩为 `r"表示形式|转攻|转守|变成[^。；]{0,6}(攻击|守备)表示"`。
- `luaforge.py`：
  - `ACTIONS["取除超量素材"]` = `CATEGORY_REMOVE` + `Duel.RemoveOverlayCard(tp,1,1,REASON_EFFECT,REASON_EFFECT)`（作用于 `e:GetHandler()`）；
  - `ACTIONS["表示形式"]` 的 body 改成 `Duel.ChangePosition(g,{pos})`，新增 `_pos_of(step)`：步骤原文含「守备」→ `POS_FACEUP_DEFENSE`，否则 `POS_FACEUP_ATTACK`；`render` 的 checks 与四处 body 渲染都传 `pos=_pos_of(...)`。
- 踩坑：`_pos_of` 初版按 `str` 处理步骤，实际 `Step` 对象要读 `.raw`（否则 `TypeError: argument of type 'Step' is not iterable`）。
- 数字：单测 **140 passed**；全量冒烟 **12,409 生成 / 117 空壳 / 78 未识别 / 10 空文本**（3.5.2 为 12,389/136）。
- 抽查：`11601414` HY.4 风之律者 → `Duel.RemoveOverlayCard`；`11600090` 异邦岩峰 荧、`11602420` 无瑕的真我 昔涟 仍空壳（指示物 / 多效果类，未覆盖）。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.3.exe`，1,138.0 MB，sha256 `FF727CD3030BD790846DBFE1CED70C1AB156625FD3069BD025492FE4294FE9E9`
  - `dist\installer\YGO-DIY-Update-3.5.3.exe`，44.7 MB，sha256 `265A460E9F125451A3973ED714939A2179790A919FBA97A72D04D8A7A2C54986`
- 下一步：剩余 117 张空壳里「放置指示物」（需要 counter 编号，本地库没有 counter 表）、「选择以下效果」（需要 `Duel.SelectOption` 分支）、「移动到其他怪兽区」等。

### 3.5.2（2026-12-08 20:2x，装备/无效通用动作）

用户「继续修」：空壳里「装备」「效果无效」类效果一直没有可用的动作模板（3.5.0 只对「取对象 + 效果无效」做了局部处理）。

- `luaforge.SINGLE_OPS` 新增：
  - 「无效」：`Effect.CreateEffect(e:GetHandler())` + `EFFECT_TYPE_SINGLE` + `EFFECT_DISABLE`，与取对象段的 `SelectTarget`/`GetFirstTarget` 组合；
  - 「装备」：`Duel.IsExistingMatchingCard` + `Duel.SelectMatchingCard` + `Duel.Equip(tp,g:GetFirst(),e:GetHandler(),true)`。
- `ygoengine/corpus.py` 的 `ACTIONS` 增加「装备」（`当作装备卡|作为装备卡|装备给|当作装备`）。
- 否定句探测从「不会/不能/不被/不受」扩到含「无法」：`ygoengine/rules.py` 第 142 行，避免「无法破坏」被当成破坏动作。
- 数字：单测 **138 passed**；全量冒烟 **12,389 生成 / 136 空壳 / 79 未识别 / 0 异常**（与 3.5.1 持平：装备/无效新增的生成与否定句修正掉的假生成数量相当）。
- 真实卡实测（打包版 8077）：`10105660` 抗狼恐龙 → `Duel.Equip`；`600330` 你现在是金同志了、`600514` RAS·改变世界的Gt. → `EFFECT_DISABLE` + `SelectTarget`；均 `stub=false`、sandbox 0。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.2.exe`，1,138.0 MB，sha256 `776F249EBCBD32B27E21CDEE78C17F1780C2D908E35A625095C69920504B69F8`
  - `dist\installer\YGO-DIY-Update-3.5.2.exe`，44.7 MB，sha256 `F8E817DADBAD46F7E39B0211757E7A158283061976D130B261136D2D12D21C29`
- 本机安装：`Programs\YGO DIY Card Studio` 已静默升级 3.5.1 → 3.5.2，`/health` 3.5.2，模型保留；误装到 `Programs\YGO` 的副本已卸载；补回开始菜单快捷方式。
- 教训：`Start-Process -ArgumentList` 传 `"/DIR=$dir"` 且目录含空格时必须手动加引号（`'/DIR="' + $dir + '"'`），否则 Inno 会装到默认目录。

### 3.5.1（2026-12-08 20:0x，抗性句建模）

用户要求「识别到了问题就继续修」。本版把「不会被破坏 / 不会成为对象」这类**抗性句**从空壳变成真正的持续效果：

- `luaforge.py` 新增 `_resist_of(text)`：主语必须是「这张卡」（匹配前 20 字内含「这张卡」）才生成——「不会成为/不能作为…效果的对象」→ `EFFECT_CANNOT_BE_EFFECT_TARGET` + `aux.tgoval`；「不会/不能被…破坏」→ `EFFECT_INDESTRUCTABLE_EFFECT` + `1`；「不会被战斗」→ `EFFECT_INDESTRUCTABLE_BATTLE`；「不能作为攻击对象」→ `EFFECT_CANNOT_BE_BATTLE_TARGET` + `aux.imval1`。
- 抗性 Effect 以 `EFFECT_TYPE_SINGLE` + `EFFECT_FLAG_SINGLE_RANGE` + `SetRange(LOCATION_MZONE)` + `SetValue` 挂到卡上；`parse_effects` 把它插在最前面。
- 主语过滤实测：16323075（对象抗性+破坏抗性）两种都生成；7435529「那些怪兽不会被战斗·效果破坏」**不生成**（抗性是给取对象目标的，挂到这张卡上就错了）；10111197「这张卡不会被战斗破坏」生成破坏抗性。
- 数字：单测 **138 passed**；300 张含「对象」卡 **285 张（95.0%）**；全量冒烟 **12,389 生成 / 136 空壳 / 79 未识别 / 0 异常**（比 3.5.0 的 12,377/148 多 12 张抗性脚本；3.4.4 的 12,414 里有 39 张是否定句假生成，去掉后仍高于 3.4.4 的真实水平）。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.5.1.exe`，1,138.0 MB，sha256 `3FFC84C301180614305020F79A68D0B643CE2EC230A91202E4A6193C9B3898B9`
  - `dist\installer\YGO-DIY-Update-3.5.1.exe`，44.7 MB，sha256 `ED04860C33CB3E5AB005474B79BC597657C0F765CA4FD93A8117485AB4293AC5`
- 打包 exe 实测：`/health` **3.5.1**；「这张卡不会被战斗·效果破坏，也不会成为对方效果的对象」→ 返回 `e1` 抗性块（`EFFECT_CANNOT_BE_EFFECT_TARGET` + `EFFECT_INDESTRUCTABLE_EFFECT`），`stub=false`、sandbox 0 问题。
- 下一步：剩余 136 张空壳的动作类型（公开手卡、超量素材转移、移动到其他怪兽区、融合/同调素材触发等）。

### 3.4.4（2026-12-08 19:0x，取对象 93.7% + 两个动作词）

用户要求「剩下 6.7% 继续修」。本版处理了其中的可修部分：

- `ygoengine/rules.py` 解析时先剥离「以…为对象」声明再匹配动作，避免「除外状态」「无效化」里的动作词被误当成本段动作；声明可以单独成句，动作在下一句时自动拼到同一步。
- 对象数量/数值解析跟随声明：`2只` 这类多对象重新生效，`上升500` 不再退化成 `SetValue(1)`。
- 动作词表新增 **「回到墓地」「盖放」**（`ygoengine/corpus.py` 正则 + `luaforge` 模板 + `SINGLE_OPS`）：15000081（除外的卡回到墓地）、15006135（墓地魔陷盖放）从空壳变成正确取对象脚本。
- 实测：抽样 300 张含「对象」卡 **281 张（93.7%）**；全量冒烟 12,604 张：**12,414 生成（+25）、111 空壳（-25）、79 未识别、0 异常**；单测 **138 passed**。
- 剩余 19 张：对象动作是「无效/当作装备卡/加入卡组」（不在动作清单，需动作词表继续扩）、多效果切分（3.5.0）、对象句在动作之后。
- 产物（2026-12-08 18:3x 构建）：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.4.4.exe`，1,138.0 MB，sha256 `8B7F6300120B3E7D9F30CDF5E145AE8B2C1131D2F0FA12B2F56027D89666B5E8`
  - `dist\installer\YGO-DIY-Update-3.4.4.exe`，44.7 MB，sha256 `93C60193EC5780666A3968BBFAF4129EA87415C195CEC790104A880F10ADEA83`
- 打包 exe 实测：`/health` **3.4.4**；「以除外的自己的卡最多2张为对象…回到墓地」→ `SelectTarget` + `SendtoGrave`；「以自己的墓地1张魔陷为对象…盖放」→ `SelectTarget` + `Duel.SSet`，两例沙盒 0 问题。
- 本机安装副本已静默升级 3.4.3 → 3.4.4。

### 3.4.3（2026-12-08 18:5x，取对象覆盖 50.7% → 93.3%）

3.4.2 的取对象只认「第一步动作」，效果文本里对象句常落在费用/前置动作之后，覆盖停在 50.7%。本版改为**只锁「对象动作」那一步**：

- 前置步骤（丢弃手卡、无效、融合召唤等）先按普通模板执行；
- 对象动作之后的效果步骤继续追加，不再因为「不是第一步」而整段退回；
- 对象句兜底：效果原文里找不到「以…为对象」时，从整段原文找（仍要求对象句在动作句之前，且排除「以这张卡为对象的效果」被动句）。
- 实测：抽样 300 张含「对象」的卡，**280 张（93.3%）**生成结果带 `SelectTarget`（3.4.2 的 50.7%）；多对象 33/34、含「特殊召唤」194/206。
- 单测 **138 passed**；全量冒烟 12,604 张：**12,389 生成、136 空壳、79 未识别、0 异常**（与改前持平）。
- 剩余 20 张未命中：对象句在动作之后（5）、对象动作是通常召唤/直接攻击（3）、多效果切分（11）、首效果无步骤（1）。
- 产物（2026-12-08 18:09 构建）：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.4.3.exe`，1,138.0 MB，sha256 `C13DFBF9AD188C83CEBD67C105E2DCEEF8909C11ABA0400ACFAEC5063EE21B6F`
  - `dist\installer\YGO-DIY-Update-3.4.3.exe`，44.7 MB，sha256 `C0EFCBABF234F24BFFB2C2EA1708A91CC9EF8E94EC6AA3F9938F5972BC8CBC46`
- 打包 exe 实测：`/health` **3.4.3**；`/api/lua`「以对方场上的1只怪兽为对象才能发动。那只怪兽破坏。」→ `code` 含 `Duel.SelectTarget` + `Duel.GetFirstTarget` + `IsRelateToEffect`，`stub=false`、沙盒 0 问题。
- 本机安装副本已静默升级 3.4.2 → 3.4.3（`%LOCALAPPDATA%\Programs\YGO DIY Card Studio`），模型与卡库保留。

### 3.4.2（2026-12-08 16:4x，反馈导出=「这一次修改」）

用户追问「现在的输出是单卡的输出吗？改成单次修改的输出」：3.4.1 已按单条记录导出，但导出文件仍像「整卡上下文」。本版把语义收紧为**一次修改**：

- `backend/feedback.py` 新增 `_diff_stat(before, after)`：用 `difflib.ndiff` 统计「改了 N 行、删了 M 行」，无改动时写「无改动（与生成结果一致）」。
- `render_md`：文件头注明「本文件只包含『这一次修改』的反馈（不是整卡历史）」；每条标题追加「· 本次修改」；记录体新增 `- 本次修改：<统计>`（未填修改后内容时写「无（只反馈生成结果/问题）」）。
- `web/app.js`：新增 `lastSubmittedPayload` 快照；`submitFeedback` 成功后记录；「导出这一条反馈」若当前内容与快照不同（或有未提交的改动）就先把这次修改提交成新记录再导出，相同才直接 `?id=` 下载——**导出的永远是「这一次修改」**，不会带上历史。
- 单测 **136 passed**（新增 `tests/test_feedback.py` 两条：有修改含「本次修改 / 改了 / 修改差异」；无修改含「本次修改：无（只反馈生成结果/问题）」）。
- 三处实测（源码 8098 / 打包版 8097 / 安装副本 8099）：单条导出含卡A、不含卡B、「本次修改」「改了 N 行」与 diff 块齐全、「记录条数：1」；不带 id 仍全量；无效 id 404。
- 产物：
  - `dist\installer\YGO-DIY-Card-Studio-Setup-3.4.2.exe`，1,138.0 MB，sha256 `A08152E2BF774826B3895A81E0C00D69A59D8479400141C40C25930C0BB90562`
  - `dist\installer\YGO-DIY-Update-3.4.2.exe`，44.7 MB，sha256 `0A9CC78A80830DC7AA4BAAFBE934DCA8038512E95A3B7F61E6CDC84FF2439D90`
- 本机安装副本已静默升级 3.4.1 → 3.4.2，`/health` 3.4.2，模型（1,100.8 MB）与卡库保留。

## v1.0.1 公开测试安装包（2026-12-23，含模型完整包）

- 打包方式：沿用 `packaging/build_release.ps1`（PyInstaller `ygo-backend.spec` → 合并进 `dist/ygo-backend` 保留模型与卡库 → 冒烟测试 → Inno Setup `installer.iss` + `installer_update.iss`）。`MyAppVersion` 与后端 `APP_VERSION` 均为 `1.0.1`。
- 配置补充：`ygo-backend.spec` 新增 `ypk520/520-strings.conf` 数据文件及 `timing_rules`、`collect_submodules('ygoengine')` 隐藏导入，确保打包版的 DIY 系列码与规则解析和工作区一致。
- 完整包含模型：`models/qwen2.5-1.5b-instruct-q4_k_m.gguf`（1,117,320,736 B）与 LoRA 适配器 `models/eff_nw.gguf`（36,956,704 B）；更新包（约 46.5 MB）按既有规则不含模型，仅升级已装完整版。
- 产物与 SHA-256：
  - `dist/installer/YGO-DIY-Card-Studio-Setup-1.0.1.exe`（1,139.85 MB）：`01ae18d4f9fd3c3c37406e51da249a915dfb562e22d788fc7e6d99f1fe1b7968`（同名 `.sha256` 已生成）
  - `dist/installer/YGO-DIY-Update-1.0.1.exe`（46.45 MB）：`69e9057d8d25ef27873520a75c0bce133bfaeb7988795c58c06bbcfa0bd3061d`（同名 `.sha256` 已生成）
- 端到端验收（`out/_smoke_installer_v101.py`）：静默安装到含中文与空格的临时目录 rc=0 → 两个 GGUF 模型文件与卡库齐全 → 启动安装后的 `ygo-backend.exe`：`/health` 返回 `version=1.0.1`、基座模型 `ready=true`、`lora.available=true`（`eff_nw.gguf`）→ `/api/lua` 实测 20031890 生成 `Duel.CreateToken(tp,20001444)`（无 14821891）沙盒通过、60070014 命中 `0xb8f7` 并注册 4 个效果 → `header=True` 走通包内 LoRA 推理（`header_lora=True`）→ 静默卸载并恢复原 3.7 安装副本的卸载注册表，原目录未改动。

## v1.0.2 版本更新报告（2026-12-23，新前端 + 文本标准化护栏 + 反馈 v2）

- 打包方式：沿用 `packaging/build_release.ps1`（PyInstaller → 合并进 `dist/ygo-backend` 保留模型与卡库 → 全量单测门禁 → Inno Setup 完整包与增量包）。`installer.iss`、`installer_update.iss` 与后端 `APP_VERSION` 均为 `1.0.2`。独立副本另存为 `docs/release_notes_v1.0.2.md`，历代版本共用记录以本文件与 `CHANGELOG.md` 为准。

- 核心兼容性：`luaforge.py` 未改动（SHA256 `2d2e0c8d24a52c5a4d2d7392ada2ad26edf098fb76968f9e4085361923358413`），v2 开发集行为一致性基线保持 246/246（100%），520 全量保持 2,688/5,681（47.32%，生成侧运行错误 0）；基座模型与 `eff_nw.gguf` 未更换。

- 更新一 · 前端「秘术刻印工房」重构：深墨青灰底（`#141a1e`）配古铜金（`#d6b86c`），衬线铭牌标题与内联 SVG 图标（去 emoji）；双工序铭牌页签、卡文双线框、Lua 低饱和语法高亮（不影响复制纯文本）、弹窗与反馈折叠面板统一视觉；补弹窗 `Esc` 关闭与自动聚焦、页签 `aria-selected`、内联 favicon；移动端 390px 无横向溢出。仍为原生 HTML/CSS/JS，原接口、功能、快捷键与核心 ID 全部保留（原文件备份 `out/web_backup_20261223/`）。

- 更新二 · 文本标准化防误改护栏（`textnorm.py` / `textsim.py` / `official.py` / `backend/normalize_service.py`）：

  - 背景与效果：简体 OCG 官方库 `cards.cdb` 随机抽 4,000 句官方效果句，旧管线改动率 **26.12%** 且含真改坏句；加护栏后改动率降至 **10.43%**（剩余主要为「此卡→这张卡、手牌→手卡、１→1」等设计内对齐），「才才能」归零、同句重复插「才能发动」消除，二次运行幂等。

  - 具体修复：① 静态限制句（如「…存在的场合，这张卡不能攻击」）与官方「…时，以…为对象才能发动」逗号句式不再被误插「才能发动。」；② 修 `才可以发动` 拼出「才才能发动」（colloquial 预归一 + official MODAL 负向后顾）；③ 删掉误吞「让那个」的让字规则；④ 去「把」仅限句首（句中 279 处「把…破坏」保留，避免病句）；⑤ 同义压缩分档，S3/S4/S8/S9（「场上存在的」「这张卡在手卡存在」等官方常用式）只在超字数 `fit` 时启用；⑥ 补二次断句「才能发动，」→「才能发动。」、幂等句末句号、`[字段]`→「字段」、额外区/灵摆区术语；接口新增非阻断 `checks` 并在页面提示。

- 更新三 · 测试反馈文件 v2（`backend/feedback.py` / `server.py` / `web/app.js`，文档 `docs/feedback.md` 已同步）：

  - 修正 diff 口径：① 页人工修改量与人工 diff 改为「生成的标准中文 ↔ 测试者修改后的标准中文」，不再把日文段算进去；中文、日文独立用 `text` 代码块展示（不再用 `lua` 块）。

  - 双 diff 定位：新增「原文 → 生成中文的差异（规则改动一览）」与「生成中文 → 测试者修改后差异」分开呈现；附标准化上下文（字数与上限、命中规则、压缩编号、字段归一、日文检索命中、自检提示）。

  - 问题类型与导出细节：前端按页切换问题类型（标准化为 `over_edit`/`under_edit`/`term_style`/`ja_mismatch`/ok/other，Lua 页沿用原五项）并在切页间记忆所选；导出文件名加记录编号尾缀防同分钟重名；单条与批量导出说明文案各自准确。

  - 向后兼容：接口新增可选字段 `generated_cn`、`generated_ja`、`norm_info`；历史 JSONL 中拼接存储的「【中文】…【日本語】…」导出时自动拆回两段按 v2 渲染，旧字段载荷照常可用。

- 验证记录：`unittest discover -s tests` **408 tests OK**（含 5 个 luaforge 行为模块与新增护栏、反馈 v2 测试，打包门禁内亦通过）；隔离临时目录 TestClient 接口测试与真实 Edge Headless 浏览器测试通过（桌面/移动截图核查、标准化与 Lua 高亮、弹窗 Esc、问题类型切换记忆、反馈真实提交并下载 .md 内容断言），全程 0 条 console.error、0 个 HTTP ≥ 400。

- 产物与 SHA-256（`.sha256` 同名文件已生成；本机未执行 Inno 覆盖安装以免改动现有副本 AppId 卸载注册项，改为直接运行合并目录中的冻结 `ygo-backend.exe` 实测）：

  - `dist/installer/YGO-DIY-Card-Studio-Setup-1.0.2.exe`（1,195,233,300 bytes，1,139.88 MB）：`c3fd97108cc352e8527fcdec054d80922da70ec71491cdccd30394a81901666d`

  - `dist/installer/YGO-DIY-Update-1.0.2.exe`（48,725,437 bytes，46.46 MB）：`f00fd853c994fec9f03dba6f39cf05d2488ddc69210c38d41e4f57f73c0514f9`

- 打包后冻结程序实测（隔离端口 18096 与临时 `YGO_LOG_DIR`/`YGO_DATA_DIR`）：`/health` 返回 `version=1.0.2` 且模型 `ready=true`；`_internal/web` 三个文件与工作区逐字节一致，页面为新 UI；`/api/normalize` 护栏生效；示例句输出「对方怪兽攻击宣言时才能发动。那只怪兽破坏，自己抽1张。」；`/api/lua` 生成 `Duel.Destroy` 且沙盒报错为空；隔离目录提交并导出反馈 v2 Markdown 断言通过；开发者本机真实 `feedback.jsonl` 未改动。

- 已知边界：安装包内嵌的 `stable_release.md` 是打包时点拷贝（内含独立报告 `release_notes_v1.0.2.md` 但不含本追加段落的最终哈希表；精确哈希以同目录 `.sha256` 或仓库本文件为准）；离线脚本 `scripts/check_normalize.py` 内有一份旧复写管线未同步，不影响线上接口。
