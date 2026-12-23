"""DIY 字段编码表：未登记字段的询问、登记、复用。python tests/test_fieldmap.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fieldmap


def case(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    return cond


def main() -> int:
    ok = True
    tmp = Path(__file__).with_name("_field_codes_test.json")
    fieldmap.CODES_PATH = tmp
    if tmp.exists():
        tmp.unlink()

    ok &= case("规则已知的种族不打扰用户",
               fieldmap.scan_unknowns("从卡组把1只幻龙族怪兽加入手卡") == []
               and fieldmap.scan_unknowns("从卡组把1只电子界族怪兽加入手卡") == [])
    unk = fieldmap.scan_unknowns("从卡组把1只星灵族怪兽加入手卡")
    ok &= case("未登记种族被识别", len(unk) == 1 and unk[0]["kind"] == "race" and unk[0]["token"] == "星灵")
    ok &= case("登记后不再提示", fieldmap.save_code("race", "星灵族", "RACE_ILLUSION")[0]
               and fieldmap.scan_unknowns("从卡组把1只星灵族怪兽加入手卡") == [])
    ok &= case("带「族」与不带「族」都能解析", fieldmap.resolve("race", "星灵") == "RACE_ILLUSION"
               and fieldmap.resolve("race", "星灵族") == "RACE_ILLUSION")
    ok &= case("编码格式校验", not fieldmap.validate("race", "ILLUSION")[0]
               and fieldmap.validate("race", "RACE_ILLUSION")[0])
    ok &= case("属性同样生效", fieldmap.save_code("attribute", "神属性", "ATTRIBUTE_DIVINE")[0]
               and fieldmap.resolve("attribute", "神") == "ATTRIBUTE_DIVINE"
               and fieldmap.scan_unknowns("把1只神属性怪兽加入手卡") == [])
    ok &= case("规则已知的属性不打扰", fieldmap.scan_unknowns("把1只炎属性怪兽加入手卡") == [])
    ok &= case("未知字段类型拒绝", not fieldmap.save_code("nope", "x", "y")[0])
    ok &= case("「」里的卡名/系列不误报",
               fieldmap.scan_unknowns("把「青眼白龙」加入手卡") == []
               and fieldmap.scan_unknowns("把「英雄」加入手卡") == [])
    ok &= case("删除后重新提示", fieldmap.remove_code("race", "星灵") and
               len(fieldmap.scan_unknowns("从卡组把1只星灵族怪兽加入手卡")) == 1)

    if tmp.exists():
        tmp.unlink()
    print("\n结果：", "全部通过" if ok else "有失败")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
