# 语料基线：文本 → 生成脚本 vs 官方脚本

工具：`bench_corpus.py`（静态比对，不跑局）。
数据：`ypk520\520.cdb`（文本/datas）+ `ypk520\script`（官方 `c<id>.lua`）。

## 比什么

对每张卡，先把中文正文交给 `luaforge.parse_effects` / `render` 生成脚本，再把生成脚本和官方脚本都按 `e1、e2…` 抽成效果列表，逐效果比较：

- `type` —— `SetType` 里的触发/效果类型 token（`IGNITION / QUICK_O / TRIGGER_O / ACTIVATE / FIELD / CONTINUOUS / SINGLE` 等）集合是否一致
- `code` —— `SetCode` 里的 `EVENT_*` 集合是否一致
- `cat` —— `SetCategory` 的 token 集合是否一致
- `count` —— 效果个数是否一致
- `header_all` —— 每个效果 type+code 都中的卡
- `set_ok` —— 顺序无关的「(类型, 事件) 多重集」完全一致的卡（不算 category）

不计入：filter 谓词、`SetRange`、`SetTarget`、cost、操作块。

## 当前数字

### 全量官方子集（`--official-only`，10447 张 DIY 卡已跳过）

```
数据库 ypk520\520.cdb: 共 12614 张
有脚本且生成成功：1995 张（无脚本 159，生成异常 12，空效果 12）
效果数一致：581 (29.1%)
效果级 type 一致：1125/7174 (15.7%)
效果级 code 一致：1925/7174 (26.8%)
效果级 cat  一致：1496/7174 (20.9%)
每个效果 type+code 全中：78 (3.9%)
顺序无关的（类型,事件）多重集完全一致：80 (4.0%)
```

### 1500 张抽样（含 DIY，作对照）

| 口径 | 卡数 | count | type | code | cat | 全中 | set_ok |
|---|---|---|---|---|---|---|---|
| 含 DIY | 1500 | 28.6% | 13.3% | 24.4% | 20.5% | 1.7% | 1.9% |
| `--official-only` | 338 | 27.5% | 14.8% | 28.1% | — | 2.7% | — |

（含 DIY 时数字更差：DIY 包 600xxx 的脚本模板与官方不同。）

## 怎么读这些数字

1. **code（事件）27%、type 15.5%** 的差距说明：时点判断（`EVENT_SUMMON_SUCCESS`、`EVENT_TO_GRAVE`、`EVENT_CHAINING`…）比类型判断准，类型是主要短板。
2. **type 错因 top（对齐样本 522 张 / 1108 个效果，type 仅 33% 对）**：
   - `IGNITION → QUICK_O` 94：对方回合也能用的效果官方是 `QUICK_O`，生成器默认落 `IGNITION`
   - `IGNITION → SINGLE+TRIGGER_O` 87：`这张卡召唤成功时` 之类的时点没识别成触发器（历史 bug，已修，见下）
   - `ACTIVATE → IGNITION` 44、`ACTIVATE → FIELD+TRIGGER_O` 44：魔法/陷阱的发动类型判断
   - 其余：`IGNITION → CONTINUOUS+FIELD` 29、`IGNITION → IGNITION+SINGLE` 29、`ACTIVATE → ACTIVATE+SINGLE` 28 等
3. **count 只有 29%**：文本段落通常多于官方效果数（多段处理合并成一个效果、召唤手续/风味文本不算效果）。对齐统计：12013 张有脚本的卡里，段落数==效果数的仅 3594 张；只看「可建模效果」（有 `EVENT_` 码或 TRIGGER/IGNITION/QUICK/ACTIVATE 类型）时对齐 2800 张 / 6003 个效果对。

## 已修的生成器问题（都落到了代码里）

- **`luaforge._timing` 不认 `timing_rules`**：只查内置 `TIMINGS`（21 条），未命中就返回空 → 现在兜底调 `timing_rules.match(text)`。
- **时点句独立成句时被丢弃**（`ygoengine/rules.py` `parse`）：「这张卡召唤成功时才能发动。从卡组把…」按句号切块后，时点块里没有动作，`if steps:` 不成立 → 整块丢。加 `pending` 变量把时点带到下一块。
- **条件句被误判成时点**：非贪婪 `TIMING_RE` 先命中「…的场合」，把真正的「效果发动时」吃掉。改为取最后一个命中。
- **阶段类时点不进 `timing`**（`rules.py` 新增 `PHASE_RE`）：「自己·对方的主要阶段…才能发动」原来 `timing=None`，一律落成 `IGNITION`。现在识别阶段短语，并在 `TIMINGS` 里放在「主要阶段」之前：
  - 自己·对方的主要阶段 / 对方的主要阶段 / 对方的准备阶段 / 对方的结束阶段 → `EFFECT_TYPE_QUICK_O` + `EVENT_FREE_CHAIN`（语料里 292 个含「主要阶段」的段落，官方 76 个是 `QUICK_O/EVENT_FREE_CHAIN`，56 个是 `IGNITION`（自己主要阶段））
  - 效果：type 15.5% → 15.7%，code 27.0% → 26.8%，`header_all` 75 → 78，`set_ok` 76 → 80（小幅净正）
- **`bench_corpus.effects_of` 的正则漏了 `Effect.CreateEffect`**：原来只认 `Duel.` 前缀，导致生成侧的空结果被当成「0 个效果」比较，出现「271/271 全一致」的假象。

## 改前/改后对照

| 指标 | 改前 | 改后 |
|---|---|---|
| 效果数一致 | 581 (29.1%) | 581 (29.1%) |
| 效果级 type | 1110/7174 (15.5%) | 1125/7174 (15.7%) |
| 效果级 code | 1935/7174 (27.0%) | 1925/7174 (26.8%) |
| type+code 全中 | 75 (3.8%) | 78 (3.9%) |
| set_ok | 76 (3.8%) | 80 (4.0%) |

## 复现

```powershell
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe bench_corpus.py --official-only --limit 2000 --json bench_official.json
```
