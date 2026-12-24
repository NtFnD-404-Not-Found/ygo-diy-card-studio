# 第三方组件与素材来源说明

> 主仓库 LICENSE 已采用 **AGPL-3.0**（与下文 ocgcore / EDOPro 的 AGPL-3.0-or-later 兼容）。本文件说明各第三方组件、模型与素材的版权归属。

## 1. ocgcore / EDOPro（AGPL-3.0-or-later）
- 本项目的行为一致性测试与 32 位行为模拟子进程通过外部 `ocgcore`（EDOPro 内核）动态库与 EDOPro 运行时完成。
- 本仓库**未包含** ocgcore / EDOPro 的 C++ 参考源码与 `edopro/` 客户端压缩包。用户需自行获取 EDOPro / ocgcore，并遵守其 AGPL-3.0 许可证及再分发条款。

## 2. 模型：Qwen2.5-1.5B-Instruct（Apache-2.0）
- 基座模型：阿里巴巴通义千问 `Qwen/Qwen2.5-1.5B-Instruct`，采用 **Apache License 2.0**。
- 运行时模型为 GGUF 量化版本（`qwen2.5-1.5b-instruct-q4_k_m.gguf`），效果头预测使用基于该基座微调的 LoRA（导出为 `eff_nw.gguf`）。
- 再分发模型文件时须附带 Apache-2.0 许可证文本并注明来源。

## 3. llama.cpp / llama-cpp-python（MIT）
- 本地推理通过 `llama-cpp-python` 调用 `llama.cpp`（MIT License）。
- 根目录附带的 `strings.conf` 为 YGOPro / EDOPro 的系统文本与通用字段代号配置（不含卡片效果正文），用于解析时点/提示常量。

## 4. 卡片文本数据与官方 Lua 脚本
- 根目录附带的 `cards.cdb`（及由中文卡文整理生成的 `ygo_cards_standard.db`）包含游戏王**官方中文翻译**文本，项目方确认其可随本项目随附使用。
- 随仓库附带的 `refs/ja-JP-cards.cdb` 与 `refs/ja-md.jsonl` 为日文卡文语料源，已确认可随本项目随库上传使用。上述卡面文本相关权利归原权利人所有。
- 官方 Lua **代码脚本**目录 `lua/repo/`（约 1.35 万份 `c*.lua`）属于代码素材而非卡文翻译，**未随本仓库分发**；有行为对照评测需求的用户可自行从合法渠道获取后放入对应目录。
- 参考语料库 `lua_corpus.db`（由官方卡片脚本整理的结构化语料，仅用于相似卡检索与参考对照）已随本仓库附带，相关脚本版权归原作者及对应权利方所有。
- `ygo_cards_standard.db` 同时用于本项目文本标准化与元数据查询。

## 5. 民间 DIY 卡池：ypk520（已获许可收录）
- 仓库随附 `ypk520/520.cdb` 与 `ypk520/520-strings.conf`，为 **520 民间 DIY 卡池**内容。
- **许可与权属声明：该卡池相关素材已获原作者/卡池方许可收录于本仓库；原作者保留解释权（对卡牌创意、设定与卡面文本的最终解释归原作者所有）。**
- 如有个别卡片作者希望调整署名信息或对收录条目有异议，请通过本仓库 Issues 联系，维护者将核实并及时调整或下架对应内容。
