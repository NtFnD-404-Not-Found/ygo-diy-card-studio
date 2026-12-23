# 效果级评测（单效果生成 vs 官方脚本）

整卡评测（`eval_lora.py`）测的是「给整张卡的文本，写整份脚本」，而 v3 adapter 是按**单条效果**训练出来的
（`lora_data/effect_v3.jsonl`，10,788 条：卡名/种类/整体文本/本效果第 i 条 → 这一段效果的 Lua 块）。
用整卡提示去考 v3，模型会直接复述提示里的中文示例，测出来的语法/头匹配没有意义。
`eval_effect.py` 因此按训练口径逐效果生成：同一张卡拆成 N 条效果，每次只生成一条，再和官方的那一段比对。

## 口径

- 样本：`ypk520/520.cdb`（卡文）+ `ypk520/script`（官方脚本）。
- 只取「`header_knn.split_effects(文本)` 段数 == 官方 `Effect.CreateEffect…c:RegisterEffect` 块数」且段数 ≤ 4 的卡，
  保证第 i 段文本真的对应官方第 i 个效果块。
- 生成参数与卡片级评测一致：`max_new_tokens 256`。
- 指标（逐效果）：
  - `syntax_ok`：luaparser 能解析（生成被 `max_new_tokens` 截断时会把 `RegisterEffect(` 的右括号补上，否则会把截断误判成语法错）。
  - `type_match`：`SetType` 的 flags 集合是否等于官方。
  - `code_match`：`SetCode` 的 `EVENT_*` 集合是否等于官方。
  - `header_match`：上面两项都中。
  - `cat_match`：`SetCategory` 的 `CATEGORY_*` 是否等于官方。

复现：

```powershell
cd <PROJECT_ROOT>
cmd /c ".\.venv\Scripts\python.exe eval_effect.py --adapter lora_15b_eff_v3b --tag v3 --limit 25 --scan 600 --max-new-tokens 256 > effect_v3.log 2>&1"
```

结果写在 `bench_effect_<tag>.json`。

## 结果（同一批 25 张卡 / 78 个效果）

| 版本 | 语法 | SetType | SetCode | 效果头 | Category |
| --- | --- | --- | --- | --- | --- |
| v1（`lora_15b_lua_v1`，整卡训练） | 100.0% | 33.3% | 41.0% | 28.2% | 37.2% |
| v2（`lora_15b_lua_v2`，整卡训练） | 100.0% | 30.8% | 44.9% | 25.6% | 35.9% |
| v3（`lora_15b_eff_v3b`，单效果训练） | 100.0% | 73.1% | 71.8% | **65.4%** | 61.5% |
| v3c（`lora_15b_eff_v3c`，从 v3b 继续训 0.5 epoch、lr 2e-5） | 100.0% | 69.2% | 69.2% | 61.5% | 64.1% |
| v3b 的 **GGUF 适配器**（`models/eff_v3b.gguf`，q4_k_m 基座 + llama.cpp） | 100.0% | 59.0% | 66.7% | **51.3%** | 61.5% |
| **规则引擎**（`luaforge` 自己判断时点，70 个可渲染效果） | — | 27.1% | 51.4% | **25.7%** | 25.7% |

### 2026-12-07 重评（当前 `split_effects` 口径，74 个效果）

`header_knn.split_effects` 改过「此卡名 / 不视为」等分段规则后，同一批评测集从 78 个效果变成 74 个，旧表数字与新代码不同口径。用当前代码重跑后：

| 版本 | 语法 | SetType | SetCode | 效果头 | Category |
| --- | --- | --- | --- | --- | --- |
| v3b（`--tag v3now`） | 100.0% | 78.4% | 73.0% | **70.3%** | 63.5% |
| v4b（`--tag v4b`，MD 卡文 + bf16） | 100.0% | 75.7% | 71.6% | **68.9%** | 58.1% |
| v4q（4-bit QLoRA，520 卡文，已作废） | 100.0% | 55.1% | 65.4% | 44.9% | 38.5% |

**同基准重测（`--limit 100 --scan 2000`，222 个效果，2026-12-11）**——评测集比上表更大，不能与上表直接比较：

| 版本 | 语法 | type | code | 效果头 | Category |
| --- | --- | --- | --- | --- | --- |
| v7（旧默认） | 100% | 64.4% | 74.3% | **61.3%** | 53.6% |
| **nw（新默认，官方 OCG 简中）** | 100% | **73.4%** | **78.4%** | **71.2%** | **60.8%** |

- v4b 与 v3b 差 1–3 个效果（74 样本下不显著）；因训练文本合规要求（只用 MD 库、不用 520 文本），3.3.0 采用 v4b。
- 4-bit 混入的数据（v4q）明显掉点（44.9%），说明 4-bit 量化对这类头部判别任务有害；v4b 回到 bf16。

- 单效果任务下，v3 的效果头匹配 **65.4%**，是 v1（28.2%）的 2.3 倍、v2（25.6%）的 2.6 倍；SetType 从 ~32% 提到 73.1%，SetCode 从 ~43% 提到 71.8%。
- **继续训练没带来收益**：v3c 在同一批样本上 header 65.4%→61.5%、type 73.1%→69.2%、code 71.8%→69.2%（只有 Category 61.5%→64.1%）。
  训练 loss 0.132、338 步，说明同一份数据上再跑半轮只是在拟合得更狠，`SetType/SetCode` 的判别没有变好。**发布版仍用 v3b**，下一步要提升得动数据/提示，而不是加 epoch。
  复现：`train_lora.py --data lora_data/effect_v3.jsonl --out lora_15b_eff_v3c --epochs 0.5 --max-len 768 --bs 2 --accum 8 --lr 2e-5 --no-4bit --from-adapter lora_15b_eff_v3b`（`train_lora.py` 为此新增 `--from-adapter`：只载入已训 adapter 权重，优化器/调度器重新开始。）
- **量化代价约 14 个点**：把 v3b 转成 GGUF 后套在 q4_k_m 基座上，header 65.4%→51.3%、type 73.1%→59.0%、code 71.8%→66.7%（Category 不变，5.6 秒/效果）。这是能塞进安装包的版本（35MB，不需要 torch），代价可接受。
- **但仍然明显强于规则引擎**：同一批样本上 `luaforge` 自己的时点判断 header 只有 25.7%（type 27.1%、code 51.4%）。所以桌面版的「AI 判断时点」虽然默认关（慢），打开后确实更接近官方写法——这就是 3.2 把它做成可选的原因。
- 两个整卡 adapter 在单效果任务上几乎没差别（头匹配 28.2% / 25.6%），说明「整卡训练」学到的更多是整份脚本的骨架，而不是逐条效果的 `SetType`/`SetCode` 判断。
- 卡级（`eval_lora.py`，整卡脚本）在 30 个 id 上的效果头匹配只有 3% 上下，同一批卡的**单效果**却有 65%：
  说明"头匹配"的瓶颈不在单条效果的 `SetType`/`SetCode` 知识，而在多效果切分、效果编号与整卡编排。
  这也正是 v3 数据思路成立的理由——先保证单条效果写对。
- 剩余 34.6% 的错误集中在：触发条件判断（把「对方的主要阶段」写成 IGNITION）、`EVENT_*` 选错
  （把 `EVENT_TO_GRAVE` 写成 `EVENT_LEAVE_FIELD`）、以及少数把连续/永续效果写成单次效果。

## 错误构成（v3b，27/78 个效果头不对）

按 `bench_effect_v3.json` 逐条统计（`out/_err2.py` 的口径，可重跑）：

| 类型 | 条数 | 说明 |
|---|---|---|
| `SetCode` 整行缺失 | 11 | 生成块里没有 `SetCode(...)`，参考块是 `EVENT_FREE_CHAIN` / `EVENT_SPSUMMON_SUCCESS` / `EVENT_PHASE` |
| `SetType` 少 `EFFECT_TYPE_CONTINUOUS` | 4 | 生成 `EFFECT_TYPE_FIELD`，官方是 `EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD`（持续型场地效果） |
| 时点类型错 | 6 | 例如 `EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O` 写成官方 `EFFECT_TYPE_SINGLE`、`IGNITION` 写成 `QUICK_O` |
| 多写/少写事件 | 6 | `EVENT_PHASE` 对空、`EVENT_REMOVE` 对空、`EVENT_SPSUMMON_SUCCESS` 对空（与参考块的序号也有关） |

两点结论：

1. **主要错误是「漏写」而不是「写错」**——17 条里有 11 条是整行 `SetCode` 缺失、4 条是漏一个 flag。桌面版的 `lua_lora` 只在模型给出该字段时才覆盖规则结果，所以这类漏写在**产品里**会退回规则引擎的判断（规则 code 基线 52.9%），实际可用性比离线指标好。
2. **样本序号错配不是主因**：把生成块整体平移 ±1 后，只有 1 张卡 / 3 条效果能到 80% 以上匹配；v3 训练集与这 78 个效果的重叠是 0，所以 65.4% 是干净数字。

## 复现

```powershell
# HF 版（需要 torch，8GB 显存够 1.5B）
.\.venv\Scripts\python.exe eval_effect.py --adapter lora_15b_eff_v3b --tag v3 --limit 25 --scan 600

# GGUF 版（只要 llama.cpp，就是安装包里跑的那套）
.\.venv\Scripts\python.exe scripts\bench_effect_gguf.py --limit 25 --scan 600 --tag gguf_v3b --max-new-tokens 128

# 规则引擎自己的时点判断（对照基线）
.\.venv\Scripts\python.exe scripts\bench_rules_header.py
```

## 已知局限

- 样本只有 25 张卡 / 78 个效果，来自 `520.cdb` 前 600 行里能对齐的那批，偏好短文本卡；换更大的样本（`--scan 12614`）会慢很多。
- 官方脚本里有些效果块没有 `SetType`（用 `EFFECT_TYPE_*` 变量拼出来的），这类会被记成空集合，两侧都空时算一致，会略微高估。
- 只比 SetType/SetCode/SetCategory，不比 target/operation 的具体逻辑（那需要 duelcmp 的行为比对）。
