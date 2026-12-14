#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布前检查（打包前自动执行，也可手动运行）。

默认检查（快，几秒内）：
  1. 版本号一致性：installer.iss / harmony-app/package.json / AppScope/app.json5
  2. git diff --check（仓库存在且装了 git 时，检查空白字符错误）
  3. 最低工资数据一致性：python scripts/sync_minwage.py --check

可选：
  --full   额外运行 scripts/check_all.py（pyflakes / compileall / 冒烟测试 / 鸿蒙 npm test）

用法（仓库根目录）：
    .venv\\Scripts\\python.exe scripts\\preflight.py
    .venv\\Scripts\\python.exe scripts\\preflight.py --full
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def project_python() -> Path:
    cand = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return cand if cand.exists() else Path(sys.executable)


def read_versions() -> tuple[dict[str, str], list[str]]:
    """返回 (各文件版本号, 错误列表)。"""
    versions: dict[str, str] = {}
    errors: list[str] = []

    iss = ROOT / "installer.iss"
    if iss.exists():
        text = iss.read_text(encoding="utf-8-sig", errors="replace")
        m = re.search(r"^\s*AppVersion\s*=\s*([0-9][0-9A-Za-z.\-]*)", text, re.M)
        if m:
            versions["installer.iss"] = m.group(1)
        else:
            errors.append("installer.iss：找不到 AppVersion")
    else:
        errors.append("缺少 installer.iss")

    pkg = ROOT / "harmony-app" / "package.json"
    if pkg.exists():
        try:
            versions["harmony-app/package.json"] = str(json.loads(
                pkg.read_text(encoding="utf-8")).get("version", "")).strip()
            if not versions["harmony-app/package.json"]:
                errors.append("harmony-app/package.json：缺少 version")
        except Exception as ex:  # noqa: BLE001
            errors.append(f"harmony-app/package.json 解析失败：{ex}")
    else:
        errors.append("缺少 harmony-app/package.json")

    app_json5 = ROOT / "harmony-app" / "harmony" / "AppScope" / "app.json5"
    if app_json5.exists():
        text = app_json5.read_text(encoding="utf-8-sig", errors="replace")
        m = re.search(r'"versionName"\s*:\s*"([^"]+)"', text)
        if m:
            versions["AppScope/app.json5"] = m.group(1).strip()
        else:
            errors.append("AppScope/app.json5：找不到 versionName")
    else:
        errors.append("缺少 AppScope/app.json5")

    return versions, errors


def check_versions() -> list[str]:
    versions, errors = read_versions()
    if versions:
        uniq = sorted(set(v for v in versions.values() if v))
        if len(uniq) > 1:
            detail = "，".join(f"{k}={v}" for k, v in versions.items())
            errors.append(f"版本号不一致：{detail}")
        elif len(uniq) == 1:
            ver = uniq[0]
            if not re.fullmatch(r"\d+\.\d+\.\d+([.\-][0-9A-Za-z]+)*", ver):
                errors.append(f"版本号格式异常：{ver}")
    return errors


def check_git_diff() -> tuple[str, list[str]]:
    if not (ROOT / ".git").exists():
        return "SKIP（非 git 仓库）", []
    git = shutil.which("git")
    if not git:
        return "SKIP（未找到 git）", []
    r = subprocess.run([git, "diff", "--check"], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        out = "\n".join(x for x in (r.stdout + "\n" + r.stderr).splitlines() if x.strip())
        return "FAIL", [f"git diff --check 发现空白/冲突标记问题：\n{out[-2000:]}"]
    return "OK", []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="发布前检查")
    ap.add_argument("--full", action="store_true",
                    help="同时运行 scripts/check_all.py（含冒烟测试与鸿蒙单测）")
    args = ap.parse_args(argv)

    py = project_python()
    errors: list[str] = []

    print("=" * 62)
    print("  发布前检查（preflight）")
    print("=" * 62)

    # 1) 版本号
    ver_errors = check_versions()
    versions, _ = read_versions()
    if ver_errors:
        print(f"[FAIL] 版本号一致性：{'，'.join(f'{k}={v}' for k, v in versions.items())}")
        errors.extend(ver_errors)
    else:
        ver = next(iter(versions.values()), "?")
        print(f"[OK]   版本号一致：{ver}")

    # 2) git 空白检查
    state, git_errors = check_git_diff()
    print(f"[{state}] git diff --check")
    errors.extend(git_errors)

    # 3) 最低工资数据一致性
    print("[RUN]  最低工资数据校验（sync_minwage.py --check）")
    rc = subprocess.run([str(py), str(SCRIPTS / "sync_minwage.py"), "--check"],
                        cwd=str(ROOT)).returncode
    if rc != 0:
        errors.append(f"最低工资数据校验失败（退出码 {rc}）")
        print("[FAIL] 最低工资数据校验")
    else:
        print("[OK]   最低工资数据校验")

    # 4) 可选全量检查
    if args.full:
        print("[RUN]  全量检查（check_all.py）")
        rc = subprocess.run([str(py), str(SCRIPTS / "check_all.py")],
                            cwd=str(ROOT)).returncode
        if rc != 0:
            errors.append(f"全量检查失败（退出码 {rc}）")
            print("[FAIL] 全量检查")
        else:
            print("[OK]   全量检查")

    if errors:
        print("\n[FAIL] 发布前检查未通过：")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("\n[OK] 发布前检查全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
