"""对照官方中日文本的描写结构，找出系统性的语法差异，输出可执行的官方化规则建议。

数据：ygoengine.corpus.load_bilingual()（zh-CN 与 ja-JP 同卡同条目的句对）。
输出：控制台报告 + official_compare.md
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from ygoengine.corpus import load_bilingual

OUT = Path(__file__).with_name("official_compare.md")

JP_TRIG = re.compile(r"(時|場合|発動時|した時|する場合)(?:、|$)")
CN_TRIG = re.compile(r"(时|场合)(?:，|。|$)")
JP_MODAL = re.compile(r"(できる|する)(?:。|、|$)")
CN_MODAL = re.compile(r"(才能发动|可以发动|发动)")
TEMPLATES = {
    "次数限制": (re.compile(r"１ターンに１度|1ターンに1度|それぞれ１ターン"), re.compile(r"1回合各能使用1次|1回合只能使用1次|1回合1次")),
    "卡名限定": (re.compile(r"このカード名"), re.compile(r"这个卡名的")),
    "墓地": (re.compile(r"墓地へ"), re.compile(r"送去墓地|送去墓地的场合")),
    "手卡": (re.compile(r"手札に加え"), re.compile(r"加入手卡")),
    "抽卡": (re.compile(r"ドロー"), re.compile(r"抽")),
    "破坏": (re.compile(r"破壊"), re.compile(r"破坏")),
    "无效": (re.compile(r"無効"), re.compile(r"无效")),
}


def main() -> None:
    corpus = load_bilingual()
    pairs = [(d['ja'], d['cn']) for d in corpus.effects]
    print(f"句对 {len(pairs)}")

    ratios = [len(cn) / max(1, len(jp)) for jp, cn in pairs]
    ratios.sort()
    print(f"中/日 字数比：中位 {ratios[len(ratios)//2]:.2f}，p10 {ratios[int(len(ratios)*.1)]:.2f}，p90 {ratios[int(len(ratios)*.9)]:.2f}")

    jp_trig = sum(1 for jp, _ in pairs if JP_TRIG.search(jp)) / len(pairs)
    cn_trig = sum(1 for _, cn in pairs if CN_TRIG.search(cn)) / len(pairs)
    print(f"含条件句（時/場合）：日 {jp_trig:.1%} / 中 {cn_trig:.1%}")

    # 条件句位置：条件在主句之前？
    cond_first_jp = cond_first_cn = tot = 0
    for jp, cn in pairs:
        mj = JP_TRIG.search(jp)
        mc = CN_TRIG.search(cn)
        if mj and mc:
            tot += 1
            cond_first_jp += mj.start() < len(jp) * 0.5
            cond_first_cn += mc.start() < len(cn) * 0.5
    if tot:
        print(f"条件句位于前半句：日 {cond_first_jp/tot:.1%} / 中 {cond_first_cn/tot:.1%}（样本 {tot}）")

    print("\n=== 系统模板命中率（日 vs 中）===")
    for name, (rjp, rcn) in TEMPLATES.items():
        a = sum(1 for jp, _ in pairs if rjp.search(jp)) / len(pairs)
        b = sum(1 for _, cn in pairs if rcn.search(cn)) / len(pairs)
        print(f"{name:6s} 日 {a:6.1%}   中 {b:6.1%}")

    print("\n=== 中日标的对应（抽样人工看）===")
    for jp, cn in pairs[:12]:
        print(f"  JP: {jp[:60]}\n  CN: {cn[:60]}")

    # 结尾形式
    jp_end = Counter()
    cn_end = Counter()
    for jp, cn in pairs:
        jp_end[jp[-1:]] += 1
        cn_end[cn[-1:]] += 1
    print("\n日文结尾标点 top:", jp_end.most_common(5))
    print("中文结尾标点 top:", cn_end.most_common(5))

    # 允许/强制：できる vs する
    jp_can = sum(1 for jp, _ in pairs if jp.endswith("できる。") or jp.endswith("できる"))
    cn_can = sum(1 for _, cn in pairs if "才能发动" in cn or "可以发动" in cn)
    print(f"\n句尾「できる」{jp_can/len(pairs):.1%}；中文含「才能发动/可以发动」{cn_can/len(pairs):.1%}")

    md = [
        "# 官方中日文本结构对照",
        "",
        f"- 句对：{len(pairs)}",
        f"- 中/日字数比中位：{ratios[len(ratios)//2]:.2f}",
        f"- 条件句覆盖率：日 {jp_trig:.1%}，中 {cn_trig:.1%}",
        f"- 条件前置比例：日 {cond_first_jp/tot:.1%}，中 {cond_first_cn/tot:.1%}",
    ]
    for name, (rjp, rcn) in TEMPLATES.items():
        a = sum(1 for jp, _ in pairs if rjp.search(jp)) / len(pairs)
        b = sum(1 for _, cn in pairs if rcn.search(cn)) / len(pairs)
        md.append(f"- {name}：日 {a:.1%} / 中 {b:.1%}")
    md += ["", "## 样例", ""]
    for jp, cn in pairs[:20]:
        md += [f"- JP：{jp}", f"  CN：{cn}"]
    OUT.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\nwrote", OUT)


if __name__ == "__main__":
    main()
