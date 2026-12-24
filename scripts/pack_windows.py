# -*- coding: utf-8 -*-
r"""Windows 版构建实现（免安装目录 + Inno Setup 安装程序）。

使用前提：
  * 在仓库根目录执行：python scripts/pack_windows.py
    （一般不经直接调用，而是由统一入口 scripts/pack_all.py 分派）
  * 已建好 .venv 并 pip install -r requirements.txt（需含 pyinstaller）
  * 已安装 Inno Setup 6（默认自动探测，或用环境变量 ISCC 指定 ISCC.exe）

步骤：环境检查 → 清理 → PyInstaller(spec) → InnoSetup → 复制免安装版
      → 生成发行版附件（Setup exe + win64 zip）→ 清理 build。
产物输出到 release/ 目录（该目录被 .gitignore 忽略，不入库）。

⚠ PyInstaller 一律用「当前解释器 -m PyInstaller」调用，不用
  ``.venv\Scripts\pyinstaller.exe``：后者是 pip 生成的启动器，里面嵌的是「生成时的
  解释器绝对路径」，项目目录改名 / 换机器 / 拷贝 venv 后会报
  ``Fatal error in launcher: Unable to create process``（与代码无关）。
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # 项目根（本脚本位于 scripts/ 下）
PUB = ROOT / "release"
SPEC = ROOT / "AttendanceDesktop.spec"
ISS = ROOT / "installer.iss"


def read_iss(key: str, default: str) -> str:
    """读 installer.iss 里的一个标量字段（版本号 / 输出名只在那一处定义）。"""
    try:
        text = ISS.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return default
    m = re.search(rf"^\s*{key}\s*=\s*(.+?)\s*$", text, re.M)
    return m.group(1).strip() if m else default


APP_VERSION = read_iss("AppVersion", "1.0.0")
SETUP_EXE = ROOT / read_iss("OutputDir", "release") / f"{read_iss('OutputBaseFilename', '工作考勤表_安装程序')}.exe"

# —— 定位 ISCC.exe：环境变量 ISCC 优先，否则探测常见安装位置 ——
ISCC = Path(os.environ["ISCC"]) if os.environ.get("ISCC") else None
if ISCC is None or not ISCC.exists():
    ISCC = None
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        # Inno 默认装到 %LOCALAPPDATA%\Programs\Inno Setup 6
        Path(os.environ.get("LOCALAPPDATA", r"C:\Users\Public")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    for cand in candidates:
        if cand.exists():
            ISCC = cand
            break
if ISCC is None:
    print("[FATAL] ISCC.exe (Inno Setup 6) not found. Set env ISCC=path/to/ISCC.exe")
    sys.exit(1)

print("=" * 62)
print("  Attendance desktop - one-click build (Python driver)")
print("=" * 62)

# ⚠ 用 -m 调 PyInstaller（见模块 docstring：.venv\Scripts\pyinstaller.exe 的启动器里
#   嵌了旧路径，项目改名后必定挂）。这里先自检，缺了就给明确提示而不是一堆乱码报错。
#   也要检查运行时依赖：用「系统 Python」打包会静默漏掉只装在 .venv 里的包
#   （实测漏 gmssl → 双击报 ModuleNotFoundError）。
_missing = []
for _mod in ("PyInstaller", "PySide6", "openpyxl", "gmssl"):
    try:
        __import__(_mod)
    except ImportError:
        _missing.append(_mod)
if _missing:
    print(f"[FATAL] 当前解释器缺少依赖 {', '.join(_missing)}：{sys.executable}")
    print("        请用项目 venv 运行：.venv\\Scripts\\python.exe scripts\\pack_windows.py")
    print("        （或先执行 pip install -r requirements.txt）")
    sys.exit(1)
import PyInstaller
print(f"  [OK] {'PyInstaller':10s} -> {PyInstaller.__version__}  ({sys.executable} -m PyInstaller)")
for label, p in [("Spec", SPEC), ("ISCC", ISCC), ("InnoScript", ISS)]:
    if not p.exists():
        print(f"[FATAL] {label} not found: {p}")
        sys.exit(1)
    print(f"  [OK] {label:10s} -> {p}")

# —— 清理 ——
print("\n[0/4] Kill + Clean")
try:
    subprocess.run(["taskkill", "/F", "/IM", "AttendanceDesktop.exe"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
except Exception:
    pass
for d in [PUB / "AttendanceDesktop", ROOT / "build", ROOT / "dist"]:
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
        print(f"  Cleaned {d}")

# —— PyInstaller ——
print("\n[1/4] PyInstaller --noconfirm --clean AttendanceDesktop.spec")
r = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)],
                   cwd=str(ROOT), capture_output=True, text=True)
tail = [l for l in r.stdout.splitlines() if l.strip()][-6:]
for l in tail:
    print(" ", l)
print(f"  returncode={r.returncode}")
if r.returncode != 0:
    err_tail = [l for l in r.stderr.splitlines() if l.strip()][-12:]
    for l in err_tail:
        print("  STDERR:", l)
    sys.exit(1)

EXE = ROOT / "dist" / "AttendanceDesktop" / "AttendanceDesktop.exe"
if not EXE.exists():
    print(f"[FATAL] EXE not produced at {EXE}")
    sys.exit(1)
print(f"  Produced -> {EXE}  ({EXE.stat().st_size / 1024 / 1024:.2f} MB)")

# 许可：Qt Virtual Keyboard 是 GPL-3.0-only / 商业许可的 Qt 附加模块（非 LGPL），
# 本项目只用 Qt Widgets、未使用 QML/虚拟键盘；它若随包分发，整体就不能再按
# GPL-3.0-or-later 提供，还要承担 GPLv3 的源码提供义务。spec 已过滤，这里兜底再删。
_vk_left = [p for p in EXE.parent.rglob("*") if "virtualkeyboard" in p.name.lower()]
for _p in _vk_left:
    if _p.is_file():
        _p.unlink(missing_ok=True)
        print(f"  Removed GPL-only Qt Virtual Keyboard file: {_p.relative_to(EXE.parent)}")
for _d in (EXE.parent / "_internal" / "PySide6" / "plugins" / "platforminputcontexts",):
    if _d.is_dir() and not any(_d.iterdir()):
        _d.rmdir()

# 依赖核查后的裁剪校验：这些文件必须保留（主程序 / 中文界面 / 图标 / 平台插件依赖它们）。
# 裁剪清单见 AttendanceDesktop.spec 的 _QT_DROP_FILES。
_pyside = EXE.parent / "_internal" / "PySide6"
_required = [
    _pyside / "Qt6Core.dll", _pyside / "Qt6Gui.dll",
    _pyside / "Qt6Widgets.dll", _pyside / "Qt6Network.dll",
    _pyside / "plugins" / "platforms" / "qwindows.dll",
    _pyside / "plugins" / "imageformats" / "qico.dll",
    _pyside / "translations" / "qtbase_zh_CN.qm",
    _pyside / "translations" / "qt_zh_CN.qm",
    EXE.parent / "_internal" / "app" / "icon.ico",
]
_missing_qt = [str(p.relative_to(EXE.parent)) for p in _required if not p.is_file()]
if _missing_qt:
    print("[FATAL] 缺少运行所需文件：" + ", ".join(_missing_qt))
    sys.exit(1)
print("  [OK] required Qt files: Core/Gui/Widgets/Network + qwindows + qico + zh_CN 翻译")

# GPL 合规：分发二进制时随附许可全文（安装目录 / 免安装目录 / zip 都会带上这份）
lic = ROOT / "LICENSE"
if lic.exists():
    shutil.copy2(lic, EXE.parent / "LICENSE")
    print(f"  LICENSE  -> {EXE.parent / 'LICENSE'}")
else:
    print("  [warn] LICENSE not found; package will not include the license text")

# 第三方组件合规：PySide6/Qt（LGPL-3.0）、openpyxl（MIT）等随包分发，
# 必须附上组件清单、版权声明与许可全文（LGPL 要求“显著声明 + 附全文 + 可替换”）。
tpn = ROOT / "THIRD_PARTY_NOTICES.md"
if tpn.exists():
    shutil.copy2(tpn, EXE.parent / "THIRD_PARTY_NOTICES.md")
    print(f"  THIRD_PARTY_NOTICES -> {EXE.parent / 'THIRD_PARTY_NOTICES.md'}")
else:
    print("  [warn] THIRD_PARTY_NOTICES.md not found; bundle will lack third-party notices")

# Python 运行时许可：随 CPython 自带的 LICENSE.txt（Windows 包里 python*.dll / *.pyd 的授权；
# 文件内列有 PSF-2.0 及 bzip2 / libffi / Zstandard / Apache-2.0（OpenSSL 用）/ Tcl-Tk 等条款；
# CPython 其余内嵌组件见 THIRD_PARTY_NOTICES.md 的「CPython 内嵌组件」章节）。
_py_lic = None
for _cand in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE"):
    if _cand.is_file():
        _py_lic = _cand
        break
if _py_lic is not None:
    shutil.copy2(_py_lic, EXE.parent / "LICENSE.Python.txt")
    print(f"  LICENSE.Python.txt -> {EXE.parent / 'LICENSE.Python.txt'}")
else:
    print("  [warn] CPython LICENSE not found; bundle will lack LICENSE.Python.txt")

# 许可文件必须齐全（安装目录 / zip / Inno 安装包都从这里取）
for _req in ("LICENSE", "THIRD_PARTY_NOTICES.md", "LICENSE.Python.txt"):
    if not (EXE.parent / _req).is_file():
        print(f"[FATAL] 缺少许可文件：{_req}")
        sys.exit(1)
print("  [OK] license files: LICENSE / THIRD_PARTY_NOTICES.md / LICENSE.Python.txt")

# 冻结包内容校验：关键依赖必须真的进了 PYZ。
# 光看 PyInstaller 退出码 / 进程存活不够 —— 用错解释器时会静默漏包，
# 双击后只弹出「No module named 'gmssl'」，冒烟的 alive 却仍是 True。
from PyInstaller.archive.readers import ZlibArchiveReader
_raw = EXE.read_bytes()
_off = _raw.find(b"PYZ\0")
if _off < 0:
    print(f"[FATAL] 冻结包里找不到 PYZ 段：{EXE}")
    sys.exit(1)
_pyz = ZlibArchiveReader(str(EXE), start_offset=_off)
_missing_mods = [m for m in ("gmssl", "PySide6", "openpyxl", "app.gm") if m not in _pyz.toc]
if _missing_mods:
    print(f"[FATAL] 冻结包缺少模块：{', '.join(_missing_mods)}（检查是否用错解释器）")
    sys.exit(1)
print("  [OK] frozen modules: gmssl / PySide6 / openpyxl / app.gm")

# —— Inno Setup ——
print("\n[2/4] ISCC installer.iss")
# 用文件重定向读取输出，避免控制台代码页解码崩溃（ISCC 中文输出为 UTF-8）
out_txt = ROOT / "_iscc_out.tmp"
err_txt = ROOT / "_iscc_err.tmp"
# ⚠ 句柄必须显式关闭（with）：靠引用计数回收在异常路径 / 其它实现下会漏，
#    Windows 上还会让随后的 unlink 失败。
with open(out_txt, "wb") as _fo, open(err_txt, "wb") as _fe:
    r2 = subprocess.run([str(ISCC), str(ISS)], cwd=str(ROOT),
                        stdout=_fo, stderr=_fe)
print(f"  returncode={r2.returncode}")
if r2.returncode != 0:
    data = err_txt.read_bytes().decode("utf-8", "replace") if err_txt.exists() else ""
    for l in data.splitlines()[-8:]:
        print("  STDERR:", l)
    out_txt.unlink(missing_ok=True)
    err_txt.unlink(missing_ok=True)
    sys.exit(1)
data = out_txt.read_bytes().decode("utf-8", "replace") if out_txt.exists() else ""
for l in data.splitlines()[-5:]:
    print(" ", l)
out_txt.unlink(missing_ok=True)
err_txt.unlink(missing_ok=True)

# —— 复制免安装版 ——
print("\n[3/4] Copy dist/AttendanceDesktop -> release\\AttendanceDesktop")
PUB.mkdir(parents=True, exist_ok=True)
DST = PUB / "AttendanceDesktop"
if DST.exists():
    shutil.rmtree(DST)
shutil.copytree(ROOT / "dist" / "AttendanceDesktop", DST)

# —— 发行版附件（以前是发版时手工补的两步，现在一并做掉）——
#   * AttendanceDesktop-Setup-v<版本>.exe —— Inno 产物改成 ASCII 名（下载不易乱码）
#   * AttendanceDesktop-v<版本>-win64.zip —— 免安装目录，**含顶层目录**：解压后是
#     AttendanceDesktop\AttendanceDesktop.exe（与 GitHub 上的历史附件同一结构）
print("\n[4/4] Release assets (Setup exe + win64 zip)")
if not SETUP_EXE.exists():
    print(f"[FATAL] Inno 产物不存在：{SETUP_EXE}")
    sys.exit(1)
REL_SETUP = PUB / f"AttendanceDesktop-Setup-v{APP_VERSION}.exe"
shutil.copy2(SETUP_EXE, REL_SETUP)
print(f"  {REL_SETUP.name:42s} {REL_SETUP.stat().st_size / 1024 / 1024:8.2f} MB")

REL_ZIP = PUB / f"AttendanceDesktop-v{APP_VERSION}-win64.zip"
REL_ZIP.unlink(missing_ok=True)          # 目标已存在时 zipfile 会追加，必须先删
files = sorted(p for p in DST.rglob("*") if p.is_file())
with zipfile.ZipFile(REL_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
    for f in files:
        zf.write(f, arcname=f"{DST.name}/{f.relative_to(DST).as_posix()}")
with zipfile.ZipFile(REL_ZIP) as zf:
    n_entries = len(zf.namelist())
if n_entries != len(files):
    print(f"[FATAL] zip 条目数 {n_entries} != 目录文件数 {len(files)}")
    sys.exit(1)
print(f"  {REL_ZIP.name:42s} {REL_ZIP.stat().st_size / 1024 / 1024:8.2f} MB  ({n_entries} entries)")

# —— 清理 build 临时目录 ——
if (ROOT / "build").exists():
    shutil.rmtree(ROOT / "build", ignore_errors=True)

# —— 汇总产物目录 ——
print("\n" + "=" * 62)
print("  Published contents")
print("=" * 62)
for item in sorted(PUB.iterdir()):
    if item.is_dir():
        total_n = sum(1 for _ in item.rglob("*") if _.is_file())
        total_s = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
        print(f" [DIR] {item.name:30s}  {total_s / 1024 / 1024:8.2f} MB  files={total_n}")
    else:
        print(f" [EXE] {item.name:30s}  {item.stat().st_size / 1024 / 1024:8.2f} MB")

# —— 真实 EXE 启动验证 ——
# ⚠ 必须隔离数据目录并绕开单实例：否则会碰用户真实数据（%LOCALAPPDATA%\工作考勤表），
#   且用户正开着其它实例时新进程会唤醒旧实例后退出 0，误判成打包坏了或漏检真正崩溃。
print("\nSmoke: launch real published AttendanceDesktop.exe for 3s")
smoke_dir = tempfile.mkdtemp(prefix="att_smoke_")
smoke_env = os.environ.copy()
smoke_env["QT_QPA_PLATFORM"] = "offscreen"
smoke_env["ATT_ALLOW_MULTI"] = "1"
smoke_env["ATT_DATA_DIR"] = os.path.join(smoke_dir, "data")
proc = subprocess.Popen([str(DST / "AttendanceDesktop.exe")], cwd=str(DST), env=smoke_env)
time.sleep(3)
alive = (proc.poll() is None)
if alive:
    proc.terminate()
try:
    proc.wait(timeout=5)
except Exception:
    proc.kill()
shutil.rmtree(smoke_dir, ignore_errors=True)
print(f"  live 3s -> alive={alive}")
if not alive:
    print(f"[FATAL] 发布的可执行文件在启动后 3 秒内退出（退出码 {proc.returncode}）")
    sys.exit(1)

print("\nBuild successful, total 4 stages = 0 exit code.")
print(f"发行版附件：{REL_SETUP.name} / {REL_ZIP.name}")
