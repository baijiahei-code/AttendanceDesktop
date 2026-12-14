#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一检查入口：桌面端静态检查 + 冒烟测试 + 最低工资数据一致性 + 鸿蒙单测。

任一步失败立即中止并返回非零退出码；全部通过输出汇总。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe scripts\\check_all.py
    .venv\\Scripts\\python.exe scripts\\check_all.py --skip-npm
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARMONY = ROOT / "harmony-app"


def project_python() -> Path:
    """优先使用项目 .venv 解释器（与打包脚本约定一致）。"""
    cand = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if cand.exists():
        return cand
    print(f"[WARN] 未找到项目 venv：{cand}，改用当前解释器 {sys.executable}")
    return Path(sys.executable)


def has_module(py: Path, module: str) -> bool:
    r = subprocess.run([str(py), "-c", f"import {module}"],
                       cwd=str(ROOT), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    return r.returncode == 0


def npm_test_cmd() -> list[str] | None:
    if os.name == "nt":
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            return None
        return ["cmd", "/c", npm, "test"] if npm.lower().endswith((".cmd", ".bat")) else [npm, "test"]
    npm = shutil.which("npm")
    return [npm, "test"] if npm else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="桌面版 + 鸿蒙端统一检查")
    ap.add_argument("--skip-npm", action="store_true", help="跳过鸿蒙 npm test")
    args = ap.parse_args(argv)

    py = project_python()
    steps: list[tuple[str, list[str], Path]] = []

    if has_module(py, "pyflakes"):
        steps.append(("pyflakes（app / scripts / main.py）",
                      [str(py), "-m", "pyflakes", "app", "scripts", "main.py"], ROOT))
    else:
        print("[SKIP] pyflakes 未安装（可执行 pip install pyflakes 后重试）")

    steps.append(("compileall（app / scripts / main.py）",
                  [str(py), "-m", "compileall", "-q", "app", "scripts", "main.py"], ROOT))
    steps.append(("桌面冒烟测试（scripts/smoke_test.py）",
                  [str(py), "scripts/smoke_test.py"], ROOT))
    steps.append(("最低工资数据校验（scripts/sync_minwage.py --check）",
                  [str(py), "scripts/sync_minwage.py", "--check"], ROOT))

    if not args.skip_npm:
        npm_cmd = npm_test_cmd()
        if npm_cmd is None:
            print("[FAIL] 找不到 npm：请安装 Node.js（含 npm）")
            return 1
        if not (HARMONY / "node_modules").exists():
            print("[FAIL] 缺少 harmony-app/node_modules：请先执行 cd harmony-app && npm install")
            return 1
        steps.append(("鸿蒙测试（harmony-app: npm test）", npm_cmd, HARMONY))

    print("=" * 66)
    print("  AttendanceDesktop 统一检查")
    print(f"  解释器：{py}")
    print(f"  仓库  ：{ROOT}")
    print("=" * 66, flush=True)

    passed: list[str] = []
    t_all = time.monotonic()
    for i, (name, cmd, cwd) in enumerate(steps, 1):
        print(f"\n[{i}/{len(steps)}] {name}", flush=True)
        t0 = time.monotonic()
        rc = subprocess.run(cmd, cwd=str(cwd)).returncode
        dt = time.monotonic() - t0
        if rc != 0:
            print(f"\n[FAIL] {name} 失败（退出码 {rc}，耗时 {dt:.1f}s）")
            return rc if rc > 0 else 1
        print(f"[OK] {name}（{dt:.1f}s）", flush=True)
        passed.append(name)

    print("\n" + "=" * 66)
    print(f"  全部检查通过：{len(passed)}/{len(steps)} 项，总耗时 {time.monotonic() - t_all:.1f}s")
    for name in passed:
        print(f"  [PASS] {name}")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
