#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最低工资数据维护与一致性检查。

默认（同步）：
  1. 校验 divisions / wage_table / county_wages 数据一致性；
  2. 重新生成 harmony-app/core/minwage.data.ts；
  3. 把 harmony-app/core/*.ts 同步到鸿蒙工程 ets/core/；
  4. 再次校验生成物与文档/测试里的数量是否一致。

只检查不改文件：
    python scripts/sync_minwage.py --check

用法（仓库根目录）：
    .venv\\Scripts\\python.exe scripts/sync_minwage.py
    .venv\\Scripts\\python.exe scripts/sync_minwage.py --check
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HARMONY = ROOT / "harmony-app"
CORE_DIR = HARMONY / "core"
ETS_CORE_DIR = HARMONY / "harmony" / "entry" / "src" / "main" / "ets" / "core"
EXPORT_SCRIPT = HARMONY / "scripts" / "export_minwage.py"
GENERATED_TS = CORE_DIR / "minwage.data.ts"

# 文档里的「341 个地级 + 2866 个县区 / 341 地级 + 2866 县区」
_COUNT_TEXT_RE = re.compile(r"(\d+)\s*(?:个)?地级\s*\+\s*(\d+)\s*(?:个)?县区")
_DOC_FILES = [
    ROOT / "README.md",
    ROOT / "ARCHITECTURE.md",
    HARMONY / "README.md",
]


def _load_export_module():
    if not EXPORT_SCRIPT.exists():
        raise FileNotFoundError(f"找不到导出脚本：{EXPORT_SCRIPT}")
    spec = importlib.util.spec_from_file_location("export_minwage_nt", EXPORT_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载导出脚本：{EXPORT_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm_newlines(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n")


def _line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def validate() -> tuple[list[str], dict[str, int]]:
    """校验数据表、生成物、同步副本与文档/测试数量；返回 (错误列表, 统计)。"""
    from app import wages
    from app.divisions import DIVISIONS
    from app.wage_table import PROVINCE_TIERS, PROVINCES

    errors: list[str] = []

    # ---- 1. 名录 / 档位 / 县区覆盖 ----
    if list(PROVINCES) != list(wages.PROVINCES):
        errors.append("wage_table.PROVINCES 与 wages.PROVINCES 不一致")
    if set(DIVISIONS) != set(PROVINCES):
        only_d = sorted(set(DIVISIONS) - set(PROVINCES))
        only_p = sorted(set(PROVINCES) - set(DIVISIONS))
        errors.append(f"divisions 与 PROVINCES 省份集合不一致：仅 divisions={only_d} 仅 PROVINCES={only_p}")

    city_count = 0
    county_count = 0
    override_count = 0
    for p in PROVINCES:
        div_cities = list(DIVISIONS.get(p, {}).keys())
        tier_cities: list[str] = []
        for _month, _hour, cities in PROVINCE_TIERS.get(p, []):
            tier_cities.extend(cities)
        if len(tier_cities) != len(set(tier_cities)):
            errors.append(f"{p}：PROVINCE_TIERS 中城市重复")
        if set(tier_cities) != set(div_cities):
            errors.append(
                f"{p}：档位表城市与 divisions 不一致 "
                f"（仅档位表={sorted(set(tier_cities) - set(div_cities))}，"
                f"仅名录={sorted(set(div_cities) - set(tier_cities))}）")
        if list(wages.get_regions(p)) != tier_cities:
            errors.append(f"{p}：wages.get_regions 顺序与 PROVINCE_TIERS 不一致")
        city_count += len(div_cities)
        for c in div_cities:
            base = wages.get(p, c)
            if base is None:
                errors.append(f"{p}/{c}：缺少地级市标准")
            counties = wages.get_counties(p, c)
            county_count += len(counties)
            for x in counties:
                v = wages.get(p, c, x)
                if v is None:
                    errors.append(f"{p}/{c}/{x}：缺少县区标准")
            for x, v in wages.COUNTY_WAGES.get(p, {}).get(c, {}).items():
                override_count += 1
                if x not in counties:
                    errors.append(f"{p}/{c}/{x}：COUNTY_WAGES 条目不在 divisions 名录中")
                elif v == base:
                    errors.append(f"{p}/{c}/{x}：差异表不应记录与市档相同的值 {v}")

    stats = {"provinces": len(PROVINCES), "cities": city_count,
             "counties": county_count, "overrides": override_count}

    # ---- 2. 鸿蒙生成物是否最新 ----
    try:
        mod = _load_export_module()
        expected_ts = _norm_newlines(mod.build_ts())
    except Exception as ex:  # noqa: BLE001
        errors.append(f"加载导出脚本失败：{ex}")
        expected_ts = None
    if expected_ts is not None:
        if not GENERATED_TS.exists():
            errors.append(f"缺少生成文件：{GENERATED_TS.relative_to(ROOT)}")
        else:
            actual_ts = _norm_newlines(GENERATED_TS.read_text(encoding="utf-8"))
            if actual_ts != expected_ts:
                errors.append(
                    "harmony-app/core/minwage.data.ts 已过期：请运行 "
                    "python scripts/sync_minwage.py")

    # ---- 3. core → 鸿蒙 ets/core 是否已同步 ----
    if CORE_DIR.exists():
        if not ETS_CORE_DIR.exists():
            errors.append(f"缺少鸿蒙 core 目录：{ETS_CORE_DIR.relative_to(ROOT)}")
        else:
            for src in sorted(CORE_DIR.glob("*.ts")):
                dst = ETS_CORE_DIR / src.name
                if not dst.exists():
                    errors.append(f"鸿蒙 core 缺少 {src.name}：请运行 python scripts/sync_minwage.py")
                    continue
                a = src.read_text(encoding="utf-8")
                b = dst.read_text(encoding="utf-8")
                if a != b:
                    # 仅换行差异不算过期
                    if _norm_newlines(a) != _norm_newlines(b):
                        errors.append(
                            f"鸿蒙 core/{src.name} 与 ets/core 不一致：请运行 python scripts/sync_minwage.py")

    # ---- 4. 文档 / 测试硬编码数量 ----
    for doc in _DOC_FILES:
        if not doc.exists():
            continue
        text = doc.read_text(encoding="utf-8")
        matches = list(_COUNT_TEXT_RE.finditer(text))
        if not matches:
            errors.append(f"{doc.relative_to(ROOT)}：找不到「N 地级 + N 县区」数量说明")
            continue
        for m in matches:
            got = (int(m.group(1)), int(m.group(2)))
            if got != (city_count, county_count):
                errors.append(
                    f"{doc.relative_to(ROOT)}:{_line_no(text, m.start())} 数量过时："
                    f"{got[0]} 地级 + {got[1]} 县区，应为 {city_count} + {county_count}")

    smoke = ROOT / "scripts" / "smoke_test.py"
    if smoke.exists():
        text = smoke.read_text(encoding="utf-8")
        m = re.search(
            r"for p in _wg\.PROVINCES for c in _wg\.get_cities\(p\)\)\s*==\s*(\d+)",
            text)
        if not m:
            errors.append("scripts/smoke_test.py：找不到县区数量断言")
        elif int(m.group(1)) != county_count:
            errors.append(
                f"scripts/smoke_test.py 县区数量断言为 {m.group(1)}，应为 {county_count}")

    ts_test = HARMONY / "tests" / "minwage.test.ts"
    if ts_test.exists():
        text = ts_test.read_text(encoding="utf-8")
        for label, pat, expect in [
            ("MIN_WAGE_ROWS", r"MIN_WAGE_ROWS\.length\)\.toBe\((\d+)\)", city_count),
            ("MIN_WAGE_COUNTY_ROWS", r"MIN_WAGE_COUNTY_ROWS\.length\)\.toBe\((\d+)\)", county_count),
        ]:
            m = re.search(pat, text)
            if not m:
                errors.append(f"harmony-app/tests/minwage.test.ts：找不到 {label} 数量断言")
            elif int(m.group(1)) != expect:
                errors.append(
                    f"harmony-app/tests/minwage.test.ts {label} 断言为 {m.group(1)}，应为 {expect}")

    return errors, stats


def sync_core_files() -> list[str]:
    """把 harmony-app/core/*.ts 复制到鸿蒙工程 ets/core（与 sync_core.ps1 等价）。"""
    if not CORE_DIR.exists():
        raise FileNotFoundError(f"找不到鸿蒙 core 目录：{CORE_DIR}")
    ETS_CORE_DIR.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for src in sorted(CORE_DIR.glob("*.ts")):
        dst = ETS_CORE_DIR / src.name
        shutil.copy2(src, dst)
        copied.append(src.name)
    return copied


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="最低工资数据校验 / 导出 / 同步鸿蒙 core")
    ap.add_argument("--check", action="store_true",
                    help="只做校验，不重新生成/写入任何文件")
    args = ap.parse_args(argv)

    if not args.check:
        # 先校验源数据（生成物过期这时不算致命，重新生成后刷新）
        pre_errors, _stats = validate()
        # 仅数据源错误时中止；生成物/文档过期继续执行生成，末尾再校验
        fatal_keywords = ("divisions", "PROVINCE_TIERS", "wages.", "COUNTY_WAGES",
                          "缺少地级市标准", "缺少县区标准", "档位表", "名录")
        fatal = [e for e in pre_errors if any(k in e for k in fatal_keywords)]
        if fatal:
            print("[FAIL] 源数据校验失败：")
            for e in fatal:
                print(f"  - {e}")
            return 1

        print(f"[sync] 重新导出 {GENERATED_TS.relative_to(ROOT)} ...")
        rc = subprocess.run([sys.executable, str(EXPORT_SCRIPT)], cwd=str(ROOT)).returncode
        if rc != 0:
            print(f"[FAIL] export_minwage.py 退出码 {rc}")
            return rc

        copied = sync_core_files()
        print(f"[sync] 已同步 core/*.ts 到 ets/core：{', '.join(copied)}")

    errors, stats = validate()
    if errors:
        print("[FAIL] 最低工资数据校验失败：")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(
        f"[OK] 最低工资数据一致：{stats['provinces']} 省 / {stats['cities']} 市 / "
        f"{stats['counties']} 县区（差异覆盖 {stats['overrides']} 项）；"
        "生成物、鸿蒙副本与文档/测试数量一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
