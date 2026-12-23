# YGO DIY 卡后端（本地模型 + 规则混合）

一个可独立运行的后端 + 自带前端页面：输入一句中文效果描述，返回**中日双语标准卡面**。规则解析负责快路径，本地 Qwen2.5-1.5B 负责兜底。

```
POST /api/generate  {"query": "这张卡特殊召唤时破坏对方1张卡", "engine": "auto", "card": {...}}
                 →  {"card_cn": "...", "card_ja": "...", "sources": [...]}
```

## 目录

```
run_backend.py          入口（打包后即 ygo-backend.exe）
backend/
  config.py             路径/端口/模型参数（全部可用环境变量覆盖）
  llm.py                llama.cpp 推理 + JSON 抽取 + 状态统计
  server.py             FastAPI 路由、引擎选择、两道输出校验、静态前端挂载
web/
  index.html            前端页面（无框架、无 CDN）
  styles.css
  app.js
ygoengine/
  corpus.py             中日双语语料（句级对齐）
  rules.py              规则解析 + 口语归一化 + 卡面字段抽取
  compose.py            打分召回、槽位替换、卡面拼装
models/qwen2.5-1.5b-instruct-q4_k_m.gguf   （1.04 GB，CPU 推理）
tests/test_api.py       冒烟测试
dist/ygo-backend/       打包产物（exe + _internal + 数据 + 模型）
```

## 前端

后端直接托管 `web/`，打开 <http://127.0.0.1:8077> 就是页面，不需要单独起前端服务、不依赖外网。

- 左边：效果描述 + 示例一键填入 + 卡面字段（卡名/种类/属性/种族/等级/ATK/DEF）+ 引擎选择
- 右边：中文卡、日文卡两张卡面 + 出处折叠面板（每句来自哪张卡、改了哪个槽位）+ 复制/复制双语
- 顶部状态条显示模型是否加载、语料句数；生成时实时显示耗时
- 最近 10 条生成记录存 `localStorage`，点一下就回填重生成
- `Ctrl+Enter` 直接生成

支持 URL 参数直接出图，便于分享与自动化：

```
http://127.0.0.1:8077/?q=这张卡特殊召唤成功时，破坏对方场上的1张卡&engine=rules
```

## 运行

```bash
# 源码运行
.venv\Scripts\python.exe run_backend.py

# 打包版
dist\ygo-backend\start.bat
```

打开 http://127.0.0.1:8077 是前端页面，/docs 是自动生成的 Swagger 接口文档。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 语料/模型状态、加载耗时、调用次数 |
| GET | `/api/info` | 动作词表、卡种/属性/种族枚举、默认卡面 |
| POST | `/api/parse` | 只解析槽位，不生成 |
| POST | `/api/generate` | 生成中日双语卡面 + 每句出处 |
| POST | `/api/lua` | 把效果文本编译成 ygopro Lua，并跑沙盒校验（返回 code / ok / sandbox / refs / warnings；`reuse` 可从最近邻真实脚本借被佐证的谓词，`llm: true` 时规则判不出的步骤由本地模型补 filter，同样要过「纯谓词 + 逐段佐证」校验） |
| POST | `/api/fields` | 只做字段识别：卡名/种类/等级/属性/种族/攻守 + 每个效果的动作/对象/数量/筛选/代价/条件 |

`engine` 三个取值：

- `auto`（默认）：**规则优先**，规则完全解析不出动作时才调模型；模型结果还要过校验。
- `rules`：只用规则，约 100–300 ms。
- `llm`：强制走模型（约 6–10 s）；模型不可信且规则能解析时自动回退，并在 `note` 里说明。

`card` 可选字段：`name/name_ja/kind/attr/race/level/atk/def`。查询里写「四星光属性龙族、攻击力1800」这类描述，规则会自己抽出来填进卡面。

## 为什么"规则优先"

实测 Qwen2.5-1.5B（Q4_K_M）在槽位抽取上还不够稳：会漏「；」分隔的第二个效果、把示例答案照抄、凭空补出「墓地」这类位置。所以做了三件事：

1. **规则优先**：规则能解析就不调模型，速度快、结果确定。
2. **两道校验**：模型给出的 `actions` 必须能在原文里找到对应关键词；`targets` 里的位置（墓地/卡组/手卡/额外/场上）原文没提就判为编造。
3. **结构对齐**：模型只给槽位、不给原句，用规则解析把 `raw` 补回去，检索时才有字面相似度可用。

不通过校验就回退规则，并在响应 `note` 里写明原因——不会悄悄给错结果。

## 性能（本机 Ryzen 9 9955HX / 16 线程 CPU，未用 GPU）

| 路径 | 延迟 |
|---|---|
| 规则 / auto（规则命中） | 80–310 ms |
| 模型首次调用 | 6.0–6.6 s |
| 模型后续调用 | 4.5–10 s（取决于输出长度） |
| 冷启动（语料 + 模型加载） | 约 2.2 s（模型 0.75 s + 语料 1.4 s） |

GPU 没启用：本机是 RTX 5070（Blackwell sm_120），llama-cpp-python 的预编译 CUDA 轮子只到 cu124，跑不了；要上 GPU 得自己用 CUDA 12.8 编译 llama.cpp，或换 llama.cpp 官方新版本二进制。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `YGO_HOST` / `YGO_PORT` | 127.0.0.1 / 8077 | 监听地址 |
| `YGO_MODEL_PATH` | models/qwen2.5-1.5b-instruct-q4_k_m.gguf | 换模型只改这里 |
| `YGO_N_CTX` | 2048 | 上下文 |
| `YGO_N_THREADS` | CPU 核数/2 | CPU 线程 |
| `YGO_N_GPU_LAYERS` | 0 | 有可用 GPU 后端时设 -1 全放显存 |
| `YGO_LLM` | 1 | 设 0 彻底关模型，只走规则 |
| `YGO_CDB_CN` / `YGO_CDB_JA` / `YGO_META_DB` | 同目录数据文件 | 数据路径 |

## 打包

```bash
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --name ygo-backend ^
  --collect-all llama_cpp --collect-submodules uvicorn ^
  --add-data "web;web" --hidden-import backend.server --hidden-import ygoengine run_backend.py
```

产物 `dist/ygo-backend/` 需要和这些外部文件放在一起（已用硬链接放好，不占额外空间）：

```
ygo-backend.exe
_internal/                     运行时依赖 + web/ 前端静态文件（含 llama.dll / ggml*.dll）
cards.cdb  refs/ja-JP-cards.cdb  ygo_cards_standard.db
models/qwen2.5-1.5b-instruct-q4_k_m.gguf
start.bat
```

exe 启动时按自身目录找数据，所以整个文件夹可以直接拷到别的机器（目标机需 VC++ 运行库）。

## 已知限制

- 单条请求串行执行（llama.cpp 一个实例一把锁），并发时会排队；前端做批量时请一条一条发。
- 模型只在规则失败时兜底，覆盖率取决于规则词表；词表在 `ygoengine/corpus.py` 的 `ACTIONS` 与 `rules.py` 的 `SYNONYMS`。
- 卡面字段（卡名/等级/攻守）目前靠正则抽取，写「等级7、攻击力2500」这种能认，写成「七星」还认不了。
- 生成结果不做规则合法性校验（不会判断"这张卡"当时在墓地还是场上）。


## /api/codes（DIY 字段编码表）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/codes` | 返回 `{race, attribute, types, series}` 四张表 |
| POST | `/api/codes` | 请求体 `{kind, token, code}`，校验编码格式后落盘到 `field_codes.json` |
| DELETE | `/api/codes/{kind}/{token}` | 删除一条登记 |

`/api/fields` 的返回值新增 `unknowns: [{kind, label, token, where, hint}]`，前端据此弹出「这些字段还没登记」的输入条。

`/api/lua` 的请求体新增 `id`（默认 99900001），响应新增 `id` 与 `filename`，脚本头部会写 `-- 卡密：<id>（另存为 c<id>.lua）`。

打包时记得加 `--add-data "field_codes.json;."` 与 `--hidden-import fieldmap`（否则 exe 里取不到用户表）。


## 前端两个视图

- `/` 默认打开「① 效果描述」：只调 `/api/generate`，不需要卡密。
- 切到「② Lua 脚本」才显示卡密与字段编码确认条，只调 `/api/lua` 与 `/api/codes`。
- `?view=lua&q=...` 可直接进入 Lua 视图并生成；`?view=desc&q=...` 同理。


## 安装包

`dist/installer/YGO-DIY-Card-Studio-Setup-2.2.exe` 由 `installer.iss` + Inno Setup 6.7.3 生成：

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss /O"dist\installer"
```

重新打安装包前要先把 `dist\ygo-backend` 的数据文件补齐（PyInstaller 重建会清空）：`cards.cdb`、`refs/ja-JP-cards.cdb`、`ygo_cards_standard.db`、`models/*.gguf` 用硬链接，`start.bat` 用 ASCII 重写。


## 下载 Lua 文件

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/lua/file` | 与 `/api/lua` 同请求体，直接返回附件 `c<卡密>.lua`（`text/plain; charset=utf-8`） |
