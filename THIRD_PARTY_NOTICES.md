# 第三方组件与素材来源说明（草稿）

> 主仓库 LICENSE 已采用 **AGPL-3.0**（与下文 ocgcore / EDOPro 的 AGPL-3.0-or-later 兼容）。本文件说明各第三方组件、模型与素材的版权归属。

## 1. ocgcore / EDOPro（AGPL-3.0-or-later）
- 本项目的行为一致性测试与 32 位行为模拟子进程通过外部 `ocgcore`（EDOPro 内核）动态库与 EDOPro 运行时完成。
- 原开发目录中留存过来自 ocgcore / EDOPro 的参考 C++ 源文件（如 `ocg_field.cpp` 等），版权头标注 `SPDX-License-Identifier: AGPL-3.0-or-later`（作者含 Argon Sun、Edoardo Lolletti 等）。
- 本次开源导出**未包含**这些 C++ 参考源码与 `edopro/` 客户端压缩包。用户需自行获取 EDOPro / ocgcore，并遵守其 AGPL-3.0 许可证及再分发条款。
- 若后续将 ocgcore 代码直接编译进本仓库发布物，请确保整体许可证与 AGPL-3.0-or-later 兼容（推荐直接使用 AGPL-3.0）。

## 2. 模型：Qwen2.5-1.5B-Instruct（Apache-2.0）
- 基座模型：阿里巴巴通义千问 `Qwen/Qwen2.5-1.5B-Instruct`，采用 **Apache License 2.0**。
- 运行时模型为 GGUF 量化版本（`qwen2.5-1.5b-instruct-q4_k_m.gguf`），效果头预测使用基于该基座微调的 LoRA（导出为 `eff_nw.gguf`）。
- 再分发模型文件时须附带 Apache-2.0 许可证文本并注明来源。

## 3. llama.cpp / llama-cpp-python（MIT）
- 本地推理通过 `llama-cpp-python` 调用 `llama.cpp`（MIT License）。

- 根目录附带的 `strings.conf` 为 YGOPro / EDOPro 的系统文本与通用字段代号配置（不含卡片效果正文），用于解析时点/提示常量。

## 4. 游戏王卡片文本与官方脚本（版权归 KONAMI 所有）
- 本工具是面向 DIY 卡作者的文本标准化与 Lua 辅助生成工具。
- `cards.cdb`、日文卡库 `refs/ja-JP-cards.cdb`、`lua/repo` 官方脚本、以及官方语料库中的卡名与效果文，相关权利归 **KONAMI** 所有。
- 开源仓库与 Release **不分发**上述官方卡库、脚本全集与官方语料数据库，仅提供代码与数据格式/构建说明。

## 5. 民间 DIY 卡池（如 ypk520）
- 开发过程中参考过特定民间 DIY 卡池（`ypk520/520.cdb`）。其中卡面文字与创意归对应社区作者所有。
- 未经卡池作者明确授权，请勿将 `520.cdb` 或其派生语料公开上传至仓库或 Release。
