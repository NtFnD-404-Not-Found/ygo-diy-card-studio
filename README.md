# YGO DIY 卡工坊（YGO DIY Card Studio）

面向《游戏王》DIY 卡作者的本地工具：把自然语言或口语化的效果描述，转成**贴近官方语体的中日双语标准卡面**，并进一步编译为 **ygopro / EDOPro Lua 脚本**、在沙盒与行为模拟中做对齐校验。

全程本地运行：后端 FastAPI + 本地 GGUF 小模型（Qwen2.5-1.5B，默认纯 CPU 推理）+ 规则引擎，前端为无框架、无 CDN 的静态页面，不依赖外网 API。

## 功能一览

- **文本标准化（秘术刻印工房）**：口语/自由文本 → 官方 NW 语体中日双语卡面；v1.0.2 起加入防误改护栏（官方 4,000 句抽检非预期改动率由 26.12% 降至 10.43%）。
- **效果头预测（LoRA + 规则展开）**：用微调后的 `eff_nw.gguf` 预测 SetType / SetCode / SetCategory 等效果头字段，动作步骤展开仍走可控规则引擎。
- **Lua 生成与沙盒校验**：规则编译为主、本地模型补全谓词为辅，结合 `lupa` Lua 运行时与 `luaparser` 做语法/沙盒校验。
- **行为一致性评测**：提供开发集行为基线与 520 民间卡池行为对照评测脚本（见「项目现状与指标」）。
- **反馈文件 v2**：生成可回溯的反馈 JSONL / Markdown（含双 diff 对比，兼容旧版 JSONL），方便测试者提交问题。

![文本标准化界面](docs/screenshots/standardize.png)
![Lua 工房界面](docs/screenshots/lua-forge.png)

## 项目现状与真实指标（不夸大版）

- 单元测试：`tests/` 共 24 个测试文件（中文卡库与 520 数据已随库附带，干净 clone 实测 `Ran 408 tests ... OK (skipped=1)`——**407 项直接执行通过**，仅 1 项依赖未附带的官方 `lua/repo` 脚本目录自动跳过（自备后 408 项全量运行））。
- 文本生成 v2 开发集行为基线：**246 / 246**。
- 520 民间卡池全量行为基线（`rules_v2_gongbu3_a`）：**2,688 / 5,681（47.32%）**，运行错误 0。
  - 也就是说：**目前仍有一半左右的复杂卡片行为无法做到与官方引擎完全一致**，本项目处于“能用的辅助工房 + 持续对齐的实验场”阶段，而非一键完美出卡的成品。
- Lua 生成核心 `luaforge.py` 保持稳定（发布版有固定 SHA256 校验基线）。

## 环境要求

- Windows 10 / 11（推荐；路径与环境变量逻辑按 Windows 编写）。
- Python 3.10（当前开发与测试环境为 Python 3.10.10；更新版本未逐一验证）。
- 可选：EDOPro / ygopro 运行环境（用于完整行为模拟与 32 位子进程对比；纯文本生成与 Lua 沙盒不强制依赖它跑通基础页面，但相关行为对比功能需要）。
- 磁盘：基座 GGUF 模型约 1.07 GB，建议预留 5 GB 以上空间。

## 快速开始（源码运行）

1. 克隆仓库并创建虚拟环境：

   ```bash
   git clone https://github.com/NtFnD-404-Not-Found/ygo-diy-card-studio.git
   cd ygo-diy-card-studio
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   > `llama-cpp-python` 默认尝试源码构建（需本机有 C++ 编译器）；Windows 用户也可先安装官方/社区预编译 wheel 再装其余依赖。

2. 准备模型与外部数据文件（见下两节），放入对应目录或用环境变量指定路径。

3. 启动后端并托管前端：

   ```bash
   python run_backend.py
   ```

   浏览器打开 <http://127.0.0.1:8077> 即可使用；接口文档见 <http://127.0.0.1:8077/docs>。
   纯规则模式（不加载本地大模型）可设环境变量 `YGO_LLM=0` 后启动。

## 模型获取与放置

| 文件 | 默认放置位置 | 说明 |
|---|---|---|
| `qwen2.5-1.5b-instruct-q4_k_m.gguf` | `models/` | Qwen2.5-1.5B-Instruct 的 Q4_K_M 量化基座（约 1.07 GB）。可从 HuggingFace 上 Qwen 官方或社区 GGUF 仓库下载，或自行转换 |
| `eff_nw.gguf` | `models/` | 本项目微调的效果头 LoRA 适配器（约 35 MB）。开源首发时计划随 GitHub Release 提供；缺失时会自动降级为无适配器模式，也可设 `YGO_LORA=0` 关闭 |

常用环境变量（完整列表见 `backend/config.py`，均可覆盖）：

- `YGO_MODEL_PATH`：基座 GGUF 路径
- `YGO_LORA_PATH` / `YGO_LORA=0`：LoRA 适配器路径 / 关闭适配器
- `YGO_LLM=0`：完全关闭本地 LLM，仅跑规则引擎（排查环境时很有用）
- `YGO_N_GPU_LAYERS`：默认 `0`（纯 CPU）；有 NVIDIA GPU 且 llama-cpp-python 为 CUDA 版时可设为 `-1`
- `YGO_PORT`：默认 `8077`

## 数据文件说明（常用数据已随库附带）

以下 **7 个数据文件已随本仓库附带**（数据库均通过 SQLite 一致性备份导出，`PRAGMA quick_check` 校验通过）：

| 默认路径 | 体积 / 规模 | 说明 | 环境变量覆盖 |
|---|---|---|---|
| `cards.cdb` | 约 7.9 MB | 中文官方翻译卡数据库（卡名/效果文） | `YGO_CDB_CN` |
| `ygo_cards_standard.db` | 约 32.7 MB | 标准化文本与字段元数据库 | `YGO_META_DB` |
| `refs/ja-JP-cards.cdb` | 约 11.5 MB（15,250 条） | 日文卡数据库（后端默认 `YGO_CDB_JA` 路径） | `YGO_CDB_JA` |
| `refs/ja-md.jsonl` | 约 6.7 MB（14,355 行） | 日文语料 JSONL（供直接调用语料模块时优先读取） | — |
| `lua_corpus.db` | 约 45 MB（13,523 份脚本语料） | 参考脚本语料库（供相似卡检索 `refs`、Category 提示与 `reuse=True` 借参考谓词用） | 放根目录自动识别 |
| `ypk520/520.cdb` | 约 9.3 MB | 520 民间 DIY 卡池（**已获原作者许可收录，原作者保留解释权**） | 代码内默认路径 `ypk520/520.cdb` |
| `ypk520/520-strings.conf` | 约 29 KB | 520 自定义系列代号表（`!setname`） | 自动加载 |

> **语料开箱即用（已实测）**：按后端 `backend.config` 默认路径加载，可直接得到 **9,747 张卡、26,153 句中日效果对齐对、10,425 条触发器句对**。也就是说，clone 仓库后只要再下载/放入基座 GGUF 模型（见上一节），就能直接跑出完整的中日双语卡面；纯规则模式（`YGO_LLM=0`）甚至不需要模型文件。
>
> 关于 520 卡池：已获许可收录于此，**原作者保留对卡牌设定与文本的解释权**。若个别卡片作者对收录有异议，欢迎在仓库提交 Issue 联系调整或下架对应内容。

以下 1 项资源**未随仓库分发**（属于官方 Lua 代码脚本/扩展语料，不影响基础双语生成，按需自备）：

| 默认路径 | 用途 | 获取/指定方式 |
|---|---|---|

| `lua/repo/` | 本地官方 Lua 脚本目录（约 1.35 万份 `c*.lua`，引擎行为对照测试用） | 自备后放在项目根目录 `lua/repo/` |

## Windows 安装包打包（可选）

仓库提供 PyInstaller + Inno Setup 打包脚本（打包配置 `ygo-backend.spec`、安装脚本 `installer.iss` / `installer_update.iss`、一键脚本 `packaging/build_release.ps1`）：

```powershell
powershell -ExecutionPolicy Bypass -File packaging/build_release.ps1
```

打包前需按脚本提示把 `models/`、`docs/` 放到预期位置（卡库已随库附带）；产物输出在 `dist/`（体积约 1 GB 以上，主要因为内置了量化模型与运行环境）。生成的安装包历史版本说明见 `docs/stable_release.md` 与 `CHANGELOG.md`。

## 测试

```bash
python -m unittest discover -s tests
```

测试无需联网。由于中文卡库、元数据库与 520 数据已随仓库附带，干净 clone 下来即可执行绝大部分测试（实测 `Ran 408 tests ... OK (skipped=1)`，即 **407 项直接执行通过，仅 1 项自动跳过**）：

- 参考检索所需 `lua_corpus.db` 已随库附带；若被手动删除，`reuse=True` 与参考检索也会自动降级而不影响主流程生成；
- 1 个行为抽样候选池用例依赖 `lua/repo/` 官方脚本目录，自备后自动恢复运行。

守卫逻辑见 `tests/_data_guard.py`。

## 目录结构（开源版）

```
run_backend.py          后端启动入口（打包后即为 ygo-backend.exe）
backend/                FastAPI 服务、LLM 推理、效果头 LoRA、标准化与反馈接口
web/                    无框架前端（index.html / app.js / styles.css）
ygoengine/              规则解析、语料召回、中日句对齐与拼装
luaforge.py             效果文本 → Lua 的规则生成核心
lua_sandbox.py          lupa 沙盒执行与校验
textnorm.py, textfix.py 文本标准化与防误改护栏
text2lua.py             文本到 Lua 的高层编排入口
cardfmt.py              卡面格式化导出
ocgduel.py, behave_batch.py  行为模拟/对照评测接口
packaging/, *.iss, *.spec     Windows 安装包构建配置
scripts/                转换 GGUF、冒烟测试与覆盖率检查等工具脚本
tests/                  单元测试
docs/                   用户指南、测试指南、版本报告与截图
```

## 许可证与第三方声明

本项目代码采用 **GNU Affero General Public License v3.0（AGPL-3.0）**，全文见 [LICENSE](LICENSE)。

- 选用原因：本项目行为模拟对接的 ocgcore / EDOPro 采用 `AGPL-3.0-or-later`，AGPL-3.0 与其完全兼容，并保证网络服务形式的衍生修改同样开源。
- 第三方组件：基座模型 Qwen2.5-1.5B-Instruct 采用 Apache-2.0；llama.cpp 采用 MIT。卡片文本与官方脚本版权归 KONAMI 所有，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 贡献反馈

欢迎通过 Issue / Pull Request 提交文本标准化误改案例、Lua 编译失败样例或行为差异报告。也可以直接使用应用内的「反馈」面板提交问题（详见 [docs/feedback.md](docs/feedback.md)）；导出文件中的署名栏仅用于标识反馈来源（可选）。
