# 换设备训练 / 训练包说明

这个包只含「训练所需的最小文件」，不含模型权重（模型当场下载即可）。

## 目录

```
train_lora.py           训练脚本（LoRA / QLoRA）
build_lora_data.py      从卡库重建训练数据（需要 ygo_cards_standard.db、refs/ja-JP-cards.cdb、lua/repo/）
lora_data/lua_v2.jsonl  主训练集：3,782 条「卡名+种类+中文+日文 → 真实 lua」，脚本 1500–5000 字符
lora_data/lua.jsonl     全集：13,523 条（含长脚本，按需自己筛）
requirements-train.txt  依赖
```

## 三种换设备方式

### A. 另一台 Windows / Linux 机器（有 N 卡）

```bash
python -m venv .venv && .venv/Scripts/activate      # Linux: source .venv/bin/activate
pip install -r requirements-train.txt
# 按显卡装 torch：
#   RTX 40/50 系：pip install torch --index-url https://download.pytorch.org/whl/cu128
#   RTX 30 系：   pip install torch --index-url https://download.pytorch.org/whl/cu121
```

下载模型（魔搭，国内快）：

```python
from modelscope import snapshot_download
snapshot_download("Qwen/Qwen2.5-1.5B-Instruct", cache_dir="models")
snapshot_download("Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", cache_dir="models")  # 7B 可用
```

训练（1.5B，bf16，8 GB 显存可跑）：

```bash
python train_lora.py --data lora_data/lua_v2.jsonl \
  --model models/Qwen2.5-1.5B-Instruct --out lora_out \
  --epochs 2 --max-len 3072 --bs 1 --accum 8 --lr 1e-4 --no-4bit
```

训练 7B（16 GB 显存以上，走 4bit）：

```bash
python train_lora.py --data lora_data/lua_v2.jsonl \
  --model models/Qwen2.5-Coder-7B-Instruct --out lora_7b \
  --epochs 2 --max-len 2048 --bs 1 --accum 8 --lr 1e-4
```

### B. 租云卡（AutoDL / 蓝耘 / 矩池云等）

1. 选镜像：PyTorch 2.4+ / CUDA 12.1（4090 24G 或 A100 40G）；
2. 上传 `train_bundle.zip`，解压到 `/root/autodl-tmp/`；
3. `pip install -r requirements-train.txt`（torch 镜像通常已装好）；
4. 同上面的训练命令，把 `--model` 指向下载好的模型目录；
5. 训练完把 `lora_out/`（约 74 MB）下载回来。

成本参考：4090 24G 约 1.5–2 元/小时，7B QLoRA 2 epoch 约 3–5 小时 → 10 元以内。

### C. Colab / Kaggle（免费，有额度限制）

- T4 16 GB 只能跑 1.5B 或 7B 的 512 token 短序列；
- 免费时段有限（Colab 约 4 小时/次），7B 长序列大概率跑不完。

## 训练完怎么用

- 直接推理：`peft.PeftModel.from_pretrained(base, "lora_out")`；
- 给 llama.cpp 用：`python convert_lora_to_gguf.py lora_out --base models/Qwen2.5-1.5B-Instruct --outfile lora.gguf`，再 `llama-cli -m base.gguf --lora lora.gguf`；
- 本项目里：`eval_lora.py` 改 `ADAPTER` 指向新目录即可复测同一批 100 张卡。

## 注意

- `train_lora.py` 只对 assistant 段计算 loss（prompt 部分置 -100）；
- 数据里每条带 `weight`，采样器按权重放大但上限 4 倍，避免新卡被过度重复；
- 显存不够时优先降 `--max-len`，不要降 `--accum`（等效 batch 会变）；
- 如果报 `warmup_ratio` 不认识，说明 transformers≥5，脚本已用 `warmup_steps`。
