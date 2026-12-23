# 游戏王卡片标准库 `ygo_cards_standard.db`

由 MCPro（萌卡 / MyCard，决斗暗网）官方卡库整理成的单一 SQLite 文件，含 15,250 张卡的结构化记录、卡包/发售日、以及按"新旧"加权的效果术语统计。

- 生成脚本：`build_db.py`（可重跑，幂等）
- 原始卡库：`cards.cdb`（`mycard/ygopro-database`，master `91d9215`，2026-11-26）
- 规模：15,250 卡 / 487 卡包 / 37 术语 / 500 高频句式 / 32.7 MB

---

## 一、翻译版本：选定 `zh-CN`

同一份 cdb 有 11 个语言目录，ID 完全对齐（都是 15,250 张），差别只在译名与卡文措辞。四个候选实测：

| 版本 | 卡名 / 卡文用词 | 结论 |
|---|---|---|
| **zh-CN（采用）** | 青眼白龙 /「卡组」「才能发动」 | MC 客户端与 YGOMobile 的默认显示，社区检索习惯一致，15,250 全覆盖 |
| zh-SC | 青眼白龙 /「牌组」「仅可发动」「此卡名」 | 科乐美官方简中（大陆实卡）译名，更"标准"，但与 zh-CN 存在 10,164 个卡名、15,030 条卡文逐字不同 |
| ja-JP | 青眼の白龍 / 原文 | 裁定基准，中文阅读不直观 |
| en-US | Blue-Eyes White Dragon | TCG 英文，卡文最长（均 312 字符），中文场景用不上 |

选 zh-CN 的理由：你后续大概率用中文提问/检索，而"卡组""才能发动"这类词是中文玩家与工具的通用写法；官方简中（zh-SC）虽然术语规范，但「牌组」「仅可发动」在社区检索里命中率低。若哪天要切官方译名，重跑脚本并改 `CDB` 指向 `locales/zh-SC/cards.cdb` 即可，表结构不变。

`cards.name_ja` / `cards.name_en` 保留日文原名与英文名，作为对照列。

---

## 二、表结构

### `cards` — 每张卡一条

| 字段 | 说明 |
|---|---|
| `id` | 卡密（8 位） |
| `name` / `name_ja` / `name_en` | 中文名 / 日文原名 / 英文名 |
| `type_code` / `type_text` | 类型位掩码 / 可读类型，如 `怪兽/效果/调整`、`魔法/速攻` |
| `race_code` / `race_text` | 种族，如 `龙`、`电子界` |
| `attribute_code` / `attribute_text` | 属性，如 `光`、`暗` |
| `level` / `atk` / `def` | 等级·阶级·连接数 / 攻击力 / 守备力（`-1` 表示不适用） |
| `ot` / `ot_text` | 可用范围位掩码 / `OCG`、`TCG`、`DIY`、`SC` |
| `alias` | 异画或同名马甲指向的卡密，非 0 即异画（669 张） |
| `setcode` / `series` | 系列位掩码 / 中文系列名，如 `青眼`、`幻兽`（`strings.conf !setname` 解析，可多值） |
| `pack_code` / `pack_name` / `release_date` | 首次收录卡包编号 / 卡包名 / 发售日 |
| `weight` / `weight_basis` | 新旧权重 0–100 / 依据（`date` 或 `undated`） |
| `desc_raw` | 原始卡文（保留换行与①②③） |
| `desc_norm` | 归一化卡文（统一换行、压缩空白） |
| `summary` | 规则化摘要，如 `怪兽/效果/调整｜1段效果｜卡名1回合1次｜检索+特殊召唤+效果无效` |
| `eff_segments` | 效果段数（①②③ 计数） |
| `once_per_turn` | 0 无 / 1 一回合一次 / 2 卡名一回合一次 |
| `text_len` | 卡文长度 |
| `tags` | 逗号分隔的术语标签 |
| `source_locale` | 恒为 `zh-CN` |

### 其它表

- `packs`：`pack_code, pack_name, release_date, n_cards, weight`（包自身权重同样按发售日算）
- `terms`：`term, n_cards, w_sum, example_id`——37 个动作/限制术语，`w_sum` 是按卡权重加权的出现量，用来判断"当前环境里什么动作最常见"
- `phrases`：`phrase, n_cards, w_sum`——把卡文切成短句、数字归一成 `N` 后的高频句式（前 500），`w_sum` 越高说明这种写法越"当代"
- `meta`：构建信息、权重公式、口径说明
- `cards_fts`：FTS5 **trigram** 全文索引（`name` + `desc_norm`），支持中文子串检索，≥3 字可直接 `MATCH`

---

## 三、新旧权重口径

```
weight = 100 × 0.5 ^ (距发售日的月数 / 24)     下限 3
```

即**半衰期 24 个月**：两年前 50，四年前 25，八年前 6 左右；今年发的卡 90+。参考日 `2026-12-03`。

- 发售日取该卡**最早一次收录**的卡包日期（初版优先，前瞻包 Sneak Peek / 观战包 Participation 排到后面，避免把促销日当发售日）。
- `weight_basis = date` 共 14,035 张；`undated` 共 1,215 张（YGOPRODeck 无收录或收录包无日期，多为动画卡、日文先行、未发售），统一给中性 **40**，不参与强加权，可用 `weight_basis` 过滤。

**关于"按卡包编号分类"**：`cards.cdb` 里其实**没有卡包字段**——`setcode` 是系列/主题位掩码（如青眼白龙 `0xDD` = 青眼），不是卡包号；15,250 张里有 6,787 张 `setcode=0`。所以卡包编号改成从 YGOPRODeck 的 TCG 收录记录补：`cardinfo.php` 给每张卡收录过的包号（如 `MAMS-EN001`），`cardsets.php` 给包号对应的发售日，取最早的那次。487 个包、14,035 张卡拿到了"卡包 + 日期"，剩余 1,215 张退回系列分类。

**已知偏差**：TCG 发售日比 OCG 晚数月到数年（如 1203 日版 2023-10、英文版 2024-02），所以权重绝对值偏低，但**排序基本不变**，用于"谁更新的文本更重要"够用；ISO 出期的包（如 `IMPH` 2027-01）会直接顶到 100。

---

## 四、常用查询

```sql
-- 1. 查卡
SELECT id, name, type_text, atk, def, release_date, weight, summary
FROM cards WHERE name LIKE '%青眼%' ORDER BY weight DESC LIMIT 20;

-- 2. 全文检索（trigram，≥3 字）
SELECT c.name, c.weight FROM cards_fts f JOIN cards c ON c.id = f.rowid
WHERE cards_fts MATCH '效果无效' AND c.weight >= 50 ORDER BY c.weight DESC LIMIT 20;

-- 3. 按卡包看某包收了什么、包有多新
SELECT c.name, c.weight FROM cards c JOIN packs p USING(pack_code)
WHERE p.pack_code = 'MAMS' ORDER BY c.id;

-- 4. 术语的"当代占比"：加权出现量 / 卡数，越高说明越属于新文本常用写法
SELECT term, n_cards, ROUND(w_sum) AS w, ROUND(w_sum / n_cards, 1) AS avg_w
FROM terms ORDER BY w DESC LIMIT 15;

-- 5. 近三年卡的典型动作（只看 date 且权重 ≥ 50 的卡）
SELECT term, n_cards FROM terms ORDER BY w_sum DESC;

-- 6. 年代分布
SELECT substr(release_date,1,4) AS y, COUNT(*) FROM cards
WHERE release_date IS NOT NULL GROUP BY y ORDER BY y DESC;
```

Python 侧：

```python
import sqlite3
db = sqlite3.connect("ygo_cards_standard.db")
db.row_factory = sqlite3.Row
for r in db.execute("select name, weight, summary from cards where weight > 90 order by weight desc limit 10"):
    print(r["name"], r["weight"], r["summary"])
```

---

## 五、局限

1. **中文卡文是固定文本**，摘要靠正则抽取标签，不理解语义；`summary` 是"关键词摘要"，不是自然语言总结。要真正的语义摘要得另外接模型批量跑 `desc_norm`。
2. 类型/种族/属性用位运算解码，`0x100` 段的冷门标志位（如 `TRAPMONSTER`）没有单独命名。
3. 异画（669 张）与同名马甲会重复出现在 `cards` 里，做统计前建议 `WHERE alias = 0`，或按 `name` 去重。
4. 发售日只有 TCG 口径，日文先行卡（如 1,215 张 `undated`）拿不到日期。
5. 卡包名是英文（YGOPRODeck 原始名），没有中文包名映射。
