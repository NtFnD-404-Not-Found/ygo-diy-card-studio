"""QLoRA 微调：官方卡 Lua 生成 + 中日文本对齐，单卡 8 GB 显存可用。

用法：
  python train_lora.py --data lora_data/lua.jsonl --out lora_lua --epochs 1
  python train_lora.py --data lora_data/zh_style.jsonl --out lora_zh --epochs 2 --max-len 1024

要点：
- 4bit nf4 量化 + LoRA(r=16, alpha=32)，梯度检查点；
- 只对 assistant 部分算 loss（prompt 位置置 -100）；
- 按样本 weight 做带权采样（卡片越新权重越高，最多 5 倍差距由 weight 归一化控制）；
- chat template 用模型自带的（Qwen2.5 系列）。
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import torch
from datasets import Dataset
from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    Trainer,
    TrainingArguments,
)

DEFAULT_MODEL = "models/qwen2.5-coder-7b-instruct-q4_k_m.gguf"  # 仅作占位说明
HF_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"


def load_rows(path: Path, max_chars: int) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        it = json.loads(line)
        body = it["messages"][-1]["content"]
        if len(body) > max_chars:
            continue
        rows.append(it)
    return rows


class ChatCollator:
    def __init__(self, tokenizer, max_len: int):
        self.tok = tokenizer
        self.max_len = max_len

    def tokenize(self, it: dict) -> dict:
        """把一条样本 tokenize 成 input_ids / labels / attention_mask。"""
        msgs = it["messages"]
        prompt = self.tok.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True)
        full = prompt + msgs[-1]["content"] + self.tok.eos_token
        p_ids = self.tok(prompt, add_special_tokens=False)["input_ids"]
        f_ids = self.tok(full, add_special_tokens=False)["input_ids"][: self.max_len]
        n = min(len(p_ids), len(f_ids))
        return {
            "input_ids": f_ids,
            "labels": [-100] * n + f_ids[n:],
            "attention_mask": [1] * len(f_ids),
        }

    def __call__(self, batch: list[dict]) -> dict:
        return _pad([self.tokenize(it) for it in batch], self.tok.pad_token_id or self.tok.eos_token_id)


class PadCollator:
    """已经预 tokenize 过时用：只做 padding，不再调 tokenizer（CPU 开销几乎为 0）。"""

    def __init__(self, pad_id: int):
        self.pad = pad_id

    def __call__(self, batch: list[dict]) -> dict:
        return _pad(batch, self.pad)


def _pad(items: list[dict], pad: int) -> dict:
    m = max(len(x["input_ids"]) for x in items)
    input_ids = [x["input_ids"] + [pad] * (m - len(x["input_ids"])) for x in items]
    labels = [x["labels"] + [-100] * (m - len(x["labels"])) for x in items]
    attn = [x["attention_mask"] + [0] * (m - len(x["attention_mask"])) for x in items]
    return {
        "input_ids": torch.tensor(input_ids),
        "labels": torch.tensor(labels),
        "attention_mask": torch.tensor(attn),
    }


class WeightedTrainer(Trainer):
    def __init__(self, weights: list[float], *a, **kw):
        super().__init__(*a, **kw)
        w = torch.tensor(weights, dtype=torch.double)
        w = (w / w.mean()).clamp(max=4.0)  # 抑制极端权重，避免过热少数新卡
        self._weights = w

    def get_train_dataloader(self):
        from torch.utils.data import WeightedRandomSampler

        sampler = WeightedRandomSampler(self._weights, num_samples=len(self._weights), replacement=True)
        return torch.utils.data.DataLoader(
            self.train_dataset, batch_size=self._train_batch_size,
            sampler=sampler, collate_fn=self.data_collator,
            num_workers=self.args.dataloader_num_workers,
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--model", default=HF_MODEL)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--max-chars", type=int, default=6000)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--bs", type=int, default=1)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--limit", type=int, default=0, help="只取前 N 条，调试用")
    ap.add_argument("--no-4bit", action="store_true", help="不量化，直接 bf16 加载（小模型更稳）")
    ap.add_argument("--resume-from", default="")
    ap.add_argument(
        "--workers", type=int, default=0,
        help="dataloader 进程数。注意：Windows 上每个 worker 都会重新 import torch，"
             "本机页面文件不够，>0 会把系统推到提交内存上限（进程被系统杀掉、"
             "连 PowerShell 都起不来，报 0xC0000142）。默认 0。",
    )
    ap.add_argument(
        "--from-adapter", default="",
        help="从这个已训 adapter 继续训（只载入权重，优化器/调度器重新开始；"
             "想接着原学习率曲线跑请用 --resume-from <checkpoint 目录>）",
    )
    ap.add_argument(
        "--save-steps", type=int, default=500,
        help="每多少步存一次 checkpoint。本机内存会随运行时间增长导致降速，"
             "把它设小（如 150）配合 scripts\\train_chunked.ps1 分段续跑可以一直保持高速",
    )
    ap.add_argument(
        "--no-pretokenize", dest="pretokenize", action="store_false",
        help="不做预 tokenize（默认先一次性 tokenize 全部样本，训练时 dataloader 只做 padding。"
             "预 tokenize 让 GPU 不再等 CPU，本机实测从 ~8.6s/it 降到 ~5.5s/it）",
    )
    args = ap.parse_args()

    random.seed(7)
    rows = load_rows(args.data, args.max_chars)
    if args.limit:
        rows = rows[: args.limit]
    print(f"样本 {len(rows)} 条，最长 {max(len(r['messages'][-1]['content']) for r in rows)} 字符")

    tok = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    if args.no_4bit:
        model = AutoModelForCausalLM.from_pretrained(
            args.model, torch_dtype=torch.bfloat16, device_map={"": 0}, trust_remote_code=True,
        )
        model.enable_input_require_grads()
    else:
        quant = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True,
        )
        model = AutoModelForCausalLM.from_pretrained(
            args.model, quantization_config=quant, device_map={"": 0}, trust_remote_code=True,
        )
        model = prepare_model_for_kbit_training(model)
    model.gradient_checkpointing_enable()
    lora = LoraConfig(
        r=args.r, lora_alpha=args.r * 2, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    if args.from_adapter:
        model = PeftModel.from_pretrained(model, args.from_adapter, is_trainable=True)
        model.print_trainable_parameters()
    else:
        model = get_peft_model(model, lora)

    if args.pretokenize:
        chat = ChatCollator(tok, args.max_len)
        t0 = time.time()
        items = [chat.tokenize(r) for r in rows]
        n_tok = sum(len(x["input_ids"]) for x in items)
        print(f"预 tokenize {len(items)} 条（{n_tok} token，平均 {n_tok / len(items):.0f}），"
              f"用时 {time.time() - t0:.1f}s")
        ds = Dataset.from_list(items)
        collator = PadCollator(tok.pad_token_id or tok.eos_token_id)
    else:
        ds = Dataset.from_list(rows)
        collator = ChatCollator(tok, args.max_len)
    targs = TrainingArguments(
        output_dir=str(args.out), num_train_epochs=args.epochs,
        per_device_train_batch_size=args.bs, gradient_accumulation_steps=args.accum,
        learning_rate=args.lr, lr_scheduler_type="cosine", warmup_steps=50,
        logging_steps=10, save_steps=args.save_steps, save_total_limit=3,
        bf16=True, gradient_checkpointing=True, optim="adamw_torch",
        report_to=[], remove_unused_columns=False,
        dataloader_num_workers=args.workers,
    )
    trainer = WeightedTrainer(
        [float(r.get("weight", 40) or 40) for r in rows],
        model=model, args=targs, train_dataset=ds,
        data_collator=collator,
    )
    trainer.train(resume_from_checkpoint=(args.resume_from or None))
    trainer.save_model(str(args.out))
    tok.save_pretrained(str(args.out))
    print("saved ->", args.out)


if __name__ == "__main__":
    main()


