# 把 LoRA 装进桌面程序（v3.2 起的「AI 判断时点」）

## 结论

HF 的 LoRA 适配器**不能**直接放进安装包：它要 `torch` + `transformers`，这两个会被
PyInstaller 一起拖进来，安装包会从 1.1GB 涨到 5GB 以上（实测 `_internal` 5.08GB）。

可行的做法是转成 **GGUF 适配器**（`models/eff_v3b.gguf`，35MB），用包里本来就有的
llama.cpp（`llama-cpp-python`）在加载时套在 `models/qwen2.5-1.5b-instruct-q4_k_m.gguf`
上。安装包体积基本不变，LoRA 却能真正跑到用户机器上。

## 只让它预测「效果头」的原因

v3b 的训练目标是一段效果文本 → 一个效果块，实测它最稳的是**头部判断**
（SetType / SetCode / SetCategory）：在 78 个效果上 type 73.1%、code 71.8%、两者同时
65.4%。而 `luaforge` 的强项是动作展开（SetTarget / SetOperation 里的真实逻辑、检索、
过滤器），弱项恰恰是「这条效果属于哪种时点」。

所以产品里的用法是 **规则引擎写身体 + LoRA 判断时点**：

- `luaforge.render(..., header_gen=...)`：`header_gen(effect)` 返回
  `{"type","code","cat","range"}`，四者都过白名单（`EFFECT_TYPE_*` / `EVENT_*` /
  `CATEGORY_*` / `LOCATION_*`）才采用；预测失败或不合格时**保持规则结果**，所以这层是
  纯增强，不会把原本能用的脚本改坏。
- 前端 Lua 页勾选「AI 判断时点（LoRA）」才启用（默认关，省时间），返回体里带
  `header_lora: true`，页面显示「时点：LoRA」徽章。
- `usage.jsonl` 里多两个字段：`header_lora`（是否用了 LoRA）和 `engine`
  （`"rules"` / `"rules+lora_header"`），分发后能直接对比两种模式谁更好用。

## 重新生成 GGUF 适配器

```powershell
# 1) 拿 llama.cpp 源码（只要脚本，不用编译）
curl.exe -L -o out\llamacpp.zip https://codeload.github.com/ggerganov/llama.cpp/zip/refs/heads/master
Expand-Archive out\llamacpp.zip out\llamacpp -Force

# 2) 转（--base 必须给基座 HF 目录，否则不知道 LoRA 挂在哪层）
cd out\llamacpp\llama.cpp-master
D:\...\.venv\Scripts\python.exe convert_lora_to_gguf.py D:\...\lora_15b_eff_v3b `
    --base D:\...\models\Qwen2.5-1.5B-Instruct --outfile D:\...\models\eff_v3b.gguf --outtype f16

# 3) 验证（on/off 各跑一次，看输出是否变成官方写法、多久）
D:\...\.venv\Scripts\python.exe scripts\try_lora_gguf.py
D:\...\.venv\Scripts\python.exe scripts\try_lora_gguf.py --no-lora
```

`convert_lora_to_gguf.py` 依赖同目录的 `conversion/` 包，所以**必须在 llama.cpp 源码
目录里执行**，否则报 `ModuleNotFoundError: No module named 'conversion'`。

## 已知数字（本机 RTX 5070 Laptop + CPU 16 线程）

| 项目 | 值 |
|---|---|
| 适配器大小 | 35.2MB（f16，392 个张量） |
| 载入耗时 | 约 1.2s（热量化基座已在页缓存里） |
| 生成速度 | 14.8 tok/s（带 LoRA）、20.6 tok/s（不带） |
| 单条效果 | 约 5–20s（80–250 token） |
| 冒烟对比 | 带 LoRA 输出 `EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O` / `EVENT_SUMMON_SUCCESS` / `CATEGORY_TOHAND+CATEGORY_SEARCH`；不带 LoRA 输出 `EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O` / `EVENT_SPSUMMON_SUCCESS` 并一路生成数字垃圾 |

同一批 78 个效果、同一提示词下的效果头匹配（详见 `docs/effect_eval.md`）：

| 方案 | SetType | SetCode | 效果头 | Category | 单条耗时 |
|---|---|---|---|---|---|
| HF bf16（v3b 原版） | 73.1% | 71.8% | 65.4% | 61.5% | 约 1–2s（GPU） |
| **GGUF + q4_k_m（进包版本）** | 59.0% | 66.7% | **51.3%** | 61.5% | 5.6s（CPU） |
| 规则引擎自己判断 | 27.1% | 51.4% | 25.7% | 25.7% | 毫秒级 |

量化掉约 14 个点，但仍然接近规则引擎的两倍——这就是「默认关、可选开」的依据。

## 关闭方式

`YGO_LORA=0` 环境变量，或删掉 `models/eff_v3b.gguf`（`/health` 的 `lora.available`
会变 false，前端勾选后自动退回规则结果）。
