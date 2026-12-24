#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 Linux / 信创（deb 系）安装包。

用法（在仓库根目录、Linux 上执行）::

    .venv/bin/python scripts/pack_deb.py            # 完整构建
    .venv/bin/python scripts/pack_deb.py --keep     # 保留 build_deb/ 中间目录便于排查
    # 一般不经直接调用，而是经统一入口：scripts/pack_all.py deb

流程：环境检查 → 清理 → PyInstaller(spec) → 组装 deb 目录树 → dpkg-deb 打包 → SM3 摘要

产物：``release/attendance-desktop_<版本>_<架构>.deb``（同目录另存 ``.sm3`` 摘要文件）

设计要点：

* 只在 Linux 执行：Windows 侧发布请用 ``pack_windows.py`` / ``一键打包.bat``。
* 版本号单一来源：从 ``installer.iss`` 的 ``AppVersion`` 读取，避免两处版本漂移。
* 架构由 ``dpkg --print-architecture`` 自动探测（amd64 / arm64 / loong64 均适用）。
* 用 ``dpkg-deb --build --root-owner-group`` 定属主为 root，不需要 fakeroot。
* glibc 基线由构建机决定：PyInstaller 会把构建机的 ``libpython`` / ``libstdc++`` /
  GTK-GLib 等动态库一并收进包内，这些库的符号版本就是产物的安装下限。实测在
  Deepin 25（glibc 2.38）上构建的包要求 ``GLIBC_2.38``，装不进麒麟 V10(2.23) /
  V10 SP1(2.31) / UOS 20(≈2.28)；可用的是 openEuler 24.03+ / Deepin 23+。
  要覆盖旧基线必须同时做两件事：① 在低 glibc 容器内构建（``python:3.11-slim-bullseye``
  = 2.31、``python:3.11-slim-buster`` = 2.28）；② 把 PySide6 降到 ≤ 6.7 ——
  PySide6 6.11 的 wheel 标签是 ``manylinux_2_34``，在 2.31/2.28 的容器里根本装不上。
  麒麟 V10 的 2.23 低于 Qt6 全家（≥2.28）的下限，需换 Qt5 技术栈才可能支持。
"""
from __future__ import annotations

import datetime
import email.utils
import glob
import gzip
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # 项目根（本脚本位于 scripts/ 下）
PUB = ROOT / "release"
SPEC = ROOT / "AttendanceDesktop.spec"
DIST_APP = ROOT / "dist" / "AttendanceDesktop"
BUILD_DIR = ROOT / "build_deb"

PKG = "attendance-desktop"          # Debian 包名：必须小写 ASCII
APP_TITLE = "工作考勤表"
LIB_DIR = f"/usr/lib/{PKG}"         # 程序本体安装位置（FHS：非 /opt 的本地包用 /usr/lib）
DEFAULT_VERSION = "1.0.0"
MAINTAINER = "柯一鸣 <193697875+baijiahei-code@users.noreply.github.com>"
HOMEPAGE = "https://github.com/baijiahei-code/AttendanceDesktop"

# DEP-5 的 Copyright 年份：首年固定，构建年份自动延伸（同年写 `2026`，跨年写 `2026-2027`）。
# ⇒ 「年份覆盖已发布版本」不需要每年手工改，构建时自动完成。
COPYRIGHT_START_YEAR = 2026
COPYRIGHT_HOLDER = "柯一鸣"

# 构建机找不到 CPython 自带 LICENSE 时的兑底（只给指引，不伪造条款原文）。
PYTHON_LICENSE_STUB = """本发行包内的 Python 运行时由 Python Software Foundation 以
PSF License Agreement 2.0 授权；其内嵌组件（OpenSSL、expat、zlib、libffi、libmpdec、
bzip2、liblzma、Zstandard、Unicode 数据等）各自保留原有许可，完整清单与
许可全文见 https://docs.python.org/3/license.html

第三方组件总清单与其余许可文本见同目录的 THIRD_PARTY_NOTICES.md。
（构建机未找到 CPython 自带的 LICENSE 文件，故此处为指引版本。）
"""


def copyright_years(today: datetime.date | None = None) -> str:
    """DEP-5 推荐的年份写法：同年 `2026`，跨年 `2026-2027`（随构建年份自动延伸）。"""
    year = (today or datetime.date.today()).year
    last = max(COPYRIGHT_START_YEAR, year)
    if last == COPYRIGHT_START_YEAR:
        return str(last)
    return f"{COPYRIGHT_START_YEAR}-{last}"


def find_python_license() -> Path | None:
    """找构建解释器自带的 CPython LICENSE（Windows 版 LICENSE.txt / Debian copyright）。"""
    cands: list[Path] = []
    for base in dict.fromkeys([sys.base_prefix, sys.prefix]):
        cands += [Path(base) / "LICENSE.txt", Path(base) / "LICENSE"]
    # Debian / Ubuntu 的 CPython 把许可放在 /usr/share/doc/python3.X/copyright
    cands += [Path(p) for p in sorted(glob.glob("/usr/share/doc/python3.*/copyright"),
                                      reverse=True)]
    for p in cands:
        if p.is_file():
            return p
    return None

# Qt6 运行时依赖：Depends 只放"缺了必然起不来"的，可选的放 Recommends
# ⚠ libc6 单独拼（要带版本下限，见 build_machine_glibc_version），故不写在这里
DEPENDS_LIBS = ("libxcb-cursor0, libxkbcommon-x11-0, libgl1, libegl1, "
                "libfontconfig1, libdbus-1-3")
RECOMMENDS = ("libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, "
              "libxcb-xinerama0, libxcb-shape0, fonts-noto-cjk")

LAUNCHER = """#!/bin/sh
# {title} 启动器
# 部分信创桌面（Wayland 会话）下 Qt6 的 xcb 后端更稳；用户可用环境变量覆盖。
QT_QPA_PLATFORM="${{QT_QPA_PLATFORM:-xcb}}"
export QT_QPA_PLATFORM
exec {lib_dir}/AttendanceDesktop "$@"
"""

DESKTOP = """[Desktop Entry]
Type=Application
Version=1.0
Name={title}
Name[en_US]=Attendance Desktop
GenericName=考勤与工资核算
Comment=本地离线的月度考勤与工资核算工具
Comment[en_US]=Offline monthly attendance and payroll calculator
Exec=/usr/bin/{pkg}
Icon={pkg}
Terminal=false
Categories=Office;Finance;Calculator;
Keywords=考勤;工资;薪酬;attendance;payroll;salary;
StartupNotify=true
StartupWMClass=AttendanceDesktop
"""

POSTINST = """#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
"""

PRERM = """#!/bin/sh
# 卸载不删除用户数据（数据在 XDG_DATA_HOME/{title}，SM2 私钥在同目录 keys/）
set -e
exit 0
"""

# Debian 政策 §12.5：每个包必须附版权声明（用机器可读格式，许可全文引用系统自带副本）。
# ⚠ PyInstaller 产物里带 PySide6 / Qt / openpyxl 等第三方二进制，不能全部算作本项目所有：
#   单写一个 `Files: *` 会把 Qt 的 .so 也声明成「柯一鸣 + GPL」，与事实不符。
#   DEP-5 的规则是「后匹配的段落覆盖先匹配的」，所以把具体组件的段落放在 `Files: *` 之后。
COPYRIGHT = """Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: AttendanceDesktop
Source: {homepage}

Files: *
Copyright: {years} {holder}
License: GPL-3.0-or-later
 This program is free software: you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.
 .
 This program is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.
 .
 On Debian systems, the complete text of the GNU General Public License
 version 3 can be found in /usr/share/common-licenses/GPL-3.
 .
 中文说明（摘译，完整条款以 GPL v3 全文为准）：本程序是自由软件，你可以依据
 GPL 第 3 版或（由你选择）任何更新版本的规定重新发布和/或修改它；本程序不提供
 任何担保，包括适销性与特定用途适用性的默示担保。完整许可见上方系统路径，
 同目录亦附副本：LICENSE。
 .
 本段仅适用于本项目自行创建的文件（启动脚本用户可见部分、.desktop、图标、文档）
 以及下方未单独声明的文件。包内第三方组件见后续各段与 THIRD_PARTY_NOTICES.md。

Files: usr/lib/{pkg}/_internal/*
Copyright: various third-party authors (see THIRD_PARTY_NOTICES.md)
License: third-party-mixed
 该目录由 PyInstaller 收集而来，内容为第三方运行时与数据（Qt/PySide6、CPython、
 GTK/GLib 依赖链、X11/XCB、ICU、Kerberos、OpenSSL、zlib、FreeType、libpng、libjpeg、
 PCRE2、HarfBuzz、zstd、xz、bzip2、brotli 等），不是本项目的作品，本项目不对其
 主张版权。下面与文末按组件/许可族列出主要段落及许可全文；仍未单列的文件按各自
 上游许可执行，版权行与全文见 usr/share/doc/{pkg}/THIRD_PARTY_NOTICES.md。

Files: usr/lib/{pkg}/_internal/app/*
Copyright: {years} {holder}
License: GPL-3.0-or-later
 本项目自己的 Python 包（app/）与图标，条款同第一段（GPL-3.0-or-later）。

Files: usr/lib/{pkg}/AttendanceDesktop
Copyright: {years} {holder}; PyInstaller Development Team; and the authors of the bundled libraries
License: GPL-3.0-or-later
 该可执行文件由本项目源码 + PyInstaller 引导器（GPL-2.0-or-later 及其允许打包
 异许可程序的特别例外）构建；其中还内嵌了第三方库的编译字节码（如 openpyxl、
 et_xmlfile、gmssl），其版权与许可全文见 THIRD_PARTY_NOTICES.md。GPL 全文见
 /usr/share/common-licenses/GPL-3 与同目录 LICENSE。

Files: usr/lib/{pkg}/_internal/libQt6*
       usr/lib/{pkg}/_internal/libpyside6*
       usr/lib/{pkg}/_internal/libshiboken6*
       usr/lib/{pkg}/_internal/PySide6/*
       usr/lib/{pkg}/_internal/shiboken6/*
Copyright: The Qt Company Ltd. and contributors
License: LGPL-3.0-only
 随包的 Qt 6 库与 PySide6 / shiboken6 绑定（未修改），本项目按 LGPL v3 使用。
 .
 许可全文、组件清单与「如何替换/重新链接」见
 /usr/share/doc/{pkg}/THIRD_PARTY_NOTICES.md；系统内 GPL/LGPL 全文分别在
 /usr/share/common-licenses/GPL-3 与 /usr/share/common-licenses/LGPL-3。

Files: usr/lib/{pkg}/_internal/libicu*
       usr/lib/{pkg}/_internal/PySide6/Qt/lib/libicu*
Copyright: Unicode, Inc. and contributors
License: Unicode-3.0
 ICU 库（Qt 的依赖）；完整条款见本文件下方 License: Unicode-3.0 段（与
 https://www.unicode.org/license.txt 一致）。

Files: usr/lib/{pkg}/_internal/libpython3*
       usr/lib/{pkg}/_internal/base_library.zip
       usr/lib/{pkg}/_internal/python3*/*
       usr/lib/{pkg}/_internal/python3*.dll
       usr/lib/{pkg}/_internal/python*.dll
       usr/lib/{pkg}/_internal/*.pyd
Copyright: Python Software Foundation and contributors
License: PSF-2.0
 CPython 运行时及其标准库扩展。完整条款见同目录的 LICENSE.Python.txt；
 CPython 内嵌的 OpenSSL、expat、zlib、libmpdec、Unicode 数据等组件见同目录
 THIRD_PARTY_NOTICES.md 的「CPython 内嵌组件」章节（§1.2 与附录 E.3 全文）。

Files: usr/lib/{pkg}/_internal/libssl.so*
       usr/lib/{pkg}/_internal/libcrypto.so*
       usr/lib/{pkg}/_internal/libssl-*.dll
       usr/lib/{pkg}/_internal/libcrypto-*.dll
Copyright: The OpenSSL Project Authors
License: Apache-2.0
 OpenSSL 3.x；完整条款（Apache-2.0 全文）见 /usr/share/common-licenses/Apache-2.0、
 同目录 LICENSE.Python.txt 或 https://www.openssl.org/source/license.html

Files: usr/lib/{pkg}/_internal/libgtk-3.so*
       usr/lib/{pkg}/_internal/libgdk-3.so*
       usr/lib/{pkg}/_internal/libgdk_pixbuf-2.0.so*
       usr/lib/{pkg}/_internal/libglib-2.0.so*
       usr/lib/{pkg}/_internal/libgobject-2.0.so*
       usr/lib/{pkg}/_internal/libgio-2.0.so*
       usr/lib/{pkg}/_internal/libgmodule-2.0.so*
       usr/lib/{pkg}/_internal/libgthread-2.0.so*
       usr/lib/{pkg}/_internal/libatk-1.0.so*
       usr/lib/{pkg}/_internal/libatk-bridge-2.0.so*
       usr/lib/{pkg}/_internal/libatspi.so*
       usr/lib/{pkg}/_internal/libcairo.so*
       usr/lib/{pkg}/_internal/libcairo-gobject.so*
       usr/lib/{pkg}/_internal/libpango-1.0.so*
       usr/lib/{pkg}/_internal/libpangocairo-1.0.so*
       usr/lib/{pkg}/_internal/libpangoft2-1.0.so*
       usr/lib/{pkg}/_internal/libepoxy.so*
       usr/lib/{pkg}/_internal/libgcrypt.so*
       usr/lib/{pkg}/_internal/libgpg-error.so*
Copyright: The GTK, GLib, ATK, Pango, Cairo and Libgcrypt teams
License: LGPL-2.1-or-later
 GTK3 主题插件（libqgtk3.so）连带引入的依赖链。GNU LGPL v2.1 全文见
 /usr/share/common-licenses/LGPL-2.1；cairo 亦可用 MPL-1.1（系统 common-licenses
 中有 MPL-1.1）；其它依赖（Kerberos 等 MIT 库、freetype、libpng、libjpeg、zstd 等）
 见文末对应的 Files / License 段与 THIRD_PARTY_NOTICES.md。

Files: usr/lib/{pkg}/_internal/libX*
       usr/lib/{pkg}/_internal/libxcb*
       usr/lib/{pkg}/_internal/libxkbcommon*
Copyright: The X.Org Foundation, the XCB authors and contributors
License: MIT
 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:
 .
 The above copyright notice and this permission notice shall be included in
 all copies or substantial portions of the Software.
 .
 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 THE SOFTWARE.
 .
 X11 / XCB / xkbcommon 运行时库（MIT）；具体版权行见各上游项目 COPYING 与
 THIRD_PARTY_NOTICES.md。

Files: usr/lib/{pkg}/_internal/libstdc++.so*
       usr/lib/{pkg}/_internal/libgcc_s.so*
       usr/lib/{pkg}/_internal/libatomic.so*
Copyright: Free Software Foundation, Inc.
License: GPL-3.0-or-later with GCC exception
 GCC 运行时库（GCC Runtime Library Exception 3.1）；例外条款见 libstdc++ 随附的
 COPYING.RUNTIME（https://gcc.gnu.org/onlinedocs/libstdc++/manual/license.html）。

Files: usr/lib/{pkg}/_internal/Cryptodome/*
Copyright: PyCryptodome contributors
License: BSD-2-Clause
 The source code of PyCryptodome is partially in the public domain and
 partially released under the BSD 2-Clause license.
 .
 Redistribution and use in source and binary forms, with or without
 modification, are permitted provided that the following conditions are met:
 1. Redistributions of source code must retain the above copyright notice,
    this list of conditions and the following disclaimer.
 2. Redistributions in binary form must reproduce the above copyright notice,
    this list of conditions and the following disclaimer in the documentation
    and/or other materials provided with the distribution.
 .
 THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
 DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
 FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
 SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
 CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
 OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 .
 完整文本（含 Public Domain 部分）见 usr/share/doc/{pkg}/THIRD_PARTY_NOTICES.md。
"""

# 依赖链涉及的许可族全文与按库的 Files 段（由 Qt/Python 官方文本整理，随仓库保存）
COPYRIGHT_EXTRA = ROOT / "scripts" / "deb_copyright_extra.txt"

# Debian 政策 §12.7：每个包必须附变更记录（native 包用 changelog.gz）
CHANGELOG = """{pkg} ({version}) unstable; urgency=medium

  * 首个 Linux / 信创（deb 系）版本
  * 敏感配置在 Windows 用 DPAPI、在信创平台用国密 SM2 / SM4 / HMAC-SM3
    加密（GB/T 32918 / 32907 / 32905）
  * 数据目录遵循 XDG 规范；打包 .desktop 入口与 hicolor 图标

 -- {maintainer}  {date}
"""


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    print("  $ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def read_version() -> str:
    """从 installer.iss 读 AppVersion（与 Windows 侧发布同源）。"""
    iss = ROOT / "installer.iss"
    if iss.exists():
        text = iss.read_text(encoding="utf-8-sig", errors="replace")
        m = re.search(r"^\s*AppVersion\s*=\s*([0-9][0-9A-Za-z.\-]*)", text, re.M)
        if m:
            return m.group(1)
    print(f"  [warn] 未能从 installer.iss 读到版本号，回退 {DEFAULT_VERSION}")
    return DEFAULT_VERSION


def dpkg_arch() -> str:
    """探测目标架构（决定 deb 的 Architecture 字段）。"""
    try:
        out = subprocess.run(["dpkg", "--print-architecture"],
                             capture_output=True, text=True, check=True)
        return out.stdout.strip() or "amd64"
    except Exception:
        return "amd64"


def control_text(version: str, arch: str, installed_kb: int) -> str:
    glibc = build_machine_glibc_version()
    # libc6 带版本下限：产物是为构建机 glibc 打的，基线更低的系统应在安装时就被拒绝
    libc6 = f"libc6 (>= {glibc})" if glibc else "libc6"
    return f"""Package: {PKG}
Version: {version}
Section: utils
Priority: optional
Architecture: {arch}
Depends: {libc6}, {DEPENDS_LIBS}
Recommends: {RECOMMENDS}
Installed-Size: {installed_kb}
Maintainer: {MAINTAINER}
Homepage: {HOMEPAGE}
Description: {APP_TITLE} - 本地离线的月度考勤与工资核算桌面工具
 完全离线运行的 Linux 桌面工具：录入每日考勤状态与加班小时，按内置公式核算
 应发工资、社保公积金、个税与实发工资，并导出 Excel 报表。
 .
 数据保存在用户数据目录下的「{APP_TITLE}」文件夹，按月份一个 JSON 文件。
 敏感配置（API 凭据）在 Windows 平台使用 DPAPI，在信创平台使用国密算法
 SM2 / SM4 / HMAC-SM3 加密（GM/T 0009 顺序的 SM2 密文 + SM4-CBC + 先加密后 MAC）。
"""


def _prune(directory: Path, keep: set) -> int:
    """删除目录中不在白名单里的普通文件，返回释放的字节数。"""
    freed = 0
    if not directory.is_dir():
        return freed
    for f in directory.iterdir():
        if f.is_file() and f.name not in keep:
            freed += f.stat().st_size
            f.unlink()
    return freed


def _remove_all(directory: Path) -> int:
    """删除目录下所有普通文件，返回释放的字节数（目录留着由调用方按需删）。"""
    freed = 0
    if not directory.is_dir():
        return freed
    for f in directory.iterdir():
        if f.is_file():
            freed += f.stat().st_size
            f.unlink()
    return freed


def _dedupe_root_libs(lib: Path) -> int:
    """删除 _internal 根下与 PySide6/Qt/lib（或 PySide6/、shiboken6/）重复的库副本。

    实测两份字节一致（同大小）。PySide6 绑定的 DT_RPATH 指向 $ORIGIN/Qt/lib 等，
    插件 RUNPATH 指向 $ORIGIN/../../lib，启动器再把 LD_LIBRARY_PATH 指向 _internal，
    因此保留 PySide6/Qt/lib、PySide6/、shiboken6/ 中的副本、删掉根下重复项即可。
    只有同名且大小相同的副本才删，避免误删不同版本。
    """
    freed = 0
    internal = lib / "_internal"
    pairs = [
        (internal, internal / "PySide6" / "Qt" / "lib", ("libQt6", "libicu")),
        (internal, internal / "PySide6", ("libpyside6",)),
        (internal, internal / "shiboken6", ("libshiboken6",)),
    ]
    for src_dir, keep_dir, prefixes in pairs:
        if not keep_dir.is_dir():
            continue
        for f in list(src_dir.iterdir()):
            if not f.is_file() or not f.name.startswith(prefixes):
                continue
            twin = keep_dir / f.name
            if twin.is_file() and twin.stat().st_size == f.stat().st_size:
                freed += f.stat().st_size
                f.unlink()
    return freed


def trim_bundle(lib: Path) -> int:
    """裁剪运行时中确定无用的部分，返回释放的字节数。

    依赖核查结论：应用只用 QtCore / QtGui / QtWidgets / QtNetwork（Qt Widgets +
    Fusion 样式），图标只加载 `app/icon.ico`，界面只有中文。据此删掉：
      * 未使用的 Qt 模块与插件（见 `AttendanceDesktop.spec` 的 `_QT_DROP_FILES`；
        spec 已先过滤一轮，这里对 Linux 插件目录再兜底）与非 zh_CN 翻译；
      * **Qt Virtual Keyboard**（GPL-3.0-only / 商业许可，非 LGPL；随包会令整体不能
        按 GPL-3.0-or-later 分发）；
      * `_internal/` 根下与 `PySide6/Qt/lib`（或 PySide6/、shiboken6/）重复的库副本。
    有意保留：GTK 主题插件（连带 libgtk-3 约 15 MB，删了界面会退化成 Fusion 自绘样式，
    不值得为体积牺牲观感）；Wayland / xcb 插件及其依赖（含 Qt6OpenGL / Qt6Svg）；
    输入法插件（compose / ibus）与 ico 图标插件。
    """
    internal = lib / "_internal"
    qt = internal / "PySide6" / "Qt"
    # 界面只有中文：Qt 自带 60+ 语言包，每个几百 KB
    freed = _prune(qt / "translations",
                   {"qt_zh_CN.qm", "qtbase_zh_CN.qm", "qt_help_zh_CN.qm"})
    # 桌面只需 X11(xcb) / Wayland / 离屏（离屏供 scripts/verify_deb.sh 用）
    freed += _prune(qt / "plugins" / "platforms",
                    {"libqxcb.so", "libqwayland.so", "libqwayland-egl.so",
                     "libqwayland-generic.so", "libqoffscreen.so", "libqminimal.so"})
    # 依赖核查：未使用的插件（应用不需要 SVG/GIF/JPEG/TIFF/WebP/PDF 图片格式、TLS、
    # 网络状态、evdev/TUIO 输入、EGLFS；输入法只留 compose / ibus，图标插件只留 ico）
    plugins = qt / "plugins"
    freed += _prune(plugins / "imageformats", {"libqico.so"})
    freed += _prune(plugins / "platforminputcontexts",
                    {"libcomposeplatforminputcontextplugin.so",
                     "libibusplatforminputcontextplugin.so"})
    for unused in ("iconengines", "generic", "networkinformation", "tls",
                   "egldeviceintegrations"):
        d = plugins / unused
        freed += _remove_all(d)
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    # 未使用的 Qt 附加模块（spec 已先过滤，这里对 Linux 端再兜底删一次；
    # 注意保留 Qt6OpenGL / Qt6Svg —— Wayland/xcb 插件依赖它们）
    for prefix in ("libqt6qml", "libqt6quick", "libqt6pdf", "libqt6eglfs"):
        for d in (qt / "lib", internal):
            if not d.is_dir():
                continue
            for f in list(d.iterdir()):
                if f.is_file() and f.name.lower().startswith(prefix):
                    freed += f.stat().st_size
                    f.unlink()
    # 许可（GPL 合规）：删掉 Qt Virtual Keyboard 的全部副本
    # （spec 已过滤，这里对可能的副本再兜底一次）
    for f in list(internal.rglob("*")):
        if f.is_file() and "virtualkeyboard" in f.name.lower():
            freed += f.stat().st_size
            f.unlink()
    pic = plugins / "platforminputcontexts"
    if pic.is_dir() and not any(pic.iterdir()):
        pic.rmdir()
    # 去重：根目录副本 → 仅当 PySide6/Qt/lib 等处确实存在同名同尺寸副本时删除
    freed += _dedupe_root_libs(lib)
    return freed


def normalize_perms(root: Path) -> None:
    """规范权限：目录 755、可执行文件 755、其余文件 644。

    构建机 umask 常为 002，``shutil.copytree`` 会把源目录的 775/664 一并带出，
    结果是组可写 —— 既违反 Debian 惯例（lintian 报 ``non-standard-dir-perm``
    / ``non-standard-file-perm``），安全审计也把组可写目录当风险点。
    """
    for p in [root, *root.rglob("*")]:
        try:
            if p.is_symlink():
                continue
            if p.is_dir():
                p.chmod(0o755)
            else:
                p.chmod(0o755 if p.stat().st_mode & 0o100 else 0o644)
        except OSError:
            pass


def assemble(deb_root: Path, version: str, arch: str) -> None:
    """组装 deb 目录树。"""
    if deb_root.exists():
        shutil.rmtree(deb_root)
    lib = deb_root / LIB_DIR.lstrip("/")
    lib.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(DIST_APP, lib)
    (lib / "AttendanceDesktop").chmod(0o755)

    freed = trim_bundle(lib)
    if freed:
        print(f"  已裁剪运行时冗余：{freed / 1024 / 1024:.1f} MB")

    # 启动器
    bin_dir = deb_root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = bin_dir / PKG
    launcher.write_text(LAUNCHER.format(title=APP_TITLE, lib_dir=LIB_DIR),
                        encoding="utf-8")
    launcher.chmod(0o755)

    # 桌面入口
    apps = deb_root / "usr" / "share" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / f"{PKG}.desktop").write_text(
        DESKTOP.format(title=APP_TITLE, pkg=PKG), encoding="utf-8")

    # 图标（hicolor 256x256；app/icon.png 由 app/icon.ico 转换而来）
    icon_src = ROOT / "app" / "icon.png"
    if icon_src.exists():
        icons = deb_root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
        icons.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon_src, icons / f"{PKG}.png")
    else:
        print("  [warn] 缺少 app/icon.png，deb 将不带图标")

    # Debian 政策要求：每个包必须附版权声明（§12.5）与变更记录（§12.7）
    doc = deb_root / "usr" / "share" / "doc" / PKG
    doc.mkdir(parents=True, exist_ok=True)
    copyright_text = COPYRIGHT.format(homepage=HOMEPAGE, pkg=PKG,
                                     years=copyright_years(), holder=COPYRIGHT_HOLDER)
    if COPYRIGHT_EXTRA.exists():
        copyright_text = (copyright_text.rstrip("\n") + "\n\n" +
                          COPYRIGHT_EXTRA.read_text(encoding="utf-8").replace("{pkg}", PKG))
    else:
        print("  [warn] 缺少 scripts/deb_copyright_extra.txt，copyright 将不含依赖链许可全文")
    (doc / "copyright").write_text(copyright_text, encoding="utf-8")
    # GPL 全文副本（THIRD_PARTY_NOTICES.md 与 copyright 均引用同目录的 LICENSE）
    lic = ROOT / "LICENSE"
    if lic.exists():
        shutil.copy2(lic, doc / "LICENSE")
    else:
        print("  [warn] 缺少 LICENSE，deb 文档目录将不含 GPL 全文副本")
    # 第三方组件（PySide6/Qt 等）的声明与许可全文：LGPL 要求显著声明 + 附全文
    notices = ROOT / "THIRD_PARTY_NOTICES.md"
    if not notices.exists():
        print("[FATAL] 缺少 THIRD_PARTY_NOTICES.md，无法随包附带第三方许可声明")
        raise SystemExit(1)
    shutil.copy2(notices, doc / "THIRD_PARTY_NOTICES.md")
    # CPython 的 LICENSE（PSF-2.0 及随包内嵌组件的条款；其余内嵌组件见 THIRD_PARTY_NOTICES.md）
    py_lic = find_python_license()
    if py_lic is not None:
        shutil.copy2(py_lic, doc / "LICENSE.Python.txt")
        print(f"  CPython LICENSE -> {doc / 'LICENSE.Python.txt'}  (源: {py_lic})")
    else:
        (doc / "LICENSE.Python.txt").write_text(PYTHON_LICENSE_STUB, encoding="utf-8")
        print("  [warn] 未找到 CPython LICENSE，写入指引版本")
    (doc / "changelog.gz").write_bytes(gzip.compress(
        CHANGELOG.format(pkg=PKG, version=version, maintainer=MAINTAINER,
                         date=email.utils.formatdate(localtime=True)).encode("utf-8"),
        mtime=0))

    # 权限规范化（主文件树此刻已写完；DEBIAN/ 里的脚本稍后各自 chmod，
    # control 的权限由 dpkg-deb 自行规范化）
    normalize_perms(deb_root)

    # DEBIAN 控制信息（Installed-Size 需在内容定稿后统计）
    ctl = deb_root / "DEBIAN"
    ctl.mkdir(parents=True, exist_ok=True)
    installed_kb = sum(f.stat().st_size for f in deb_root.rglob("*") if f.is_file()) // 1024
    control = ctl / "control"
    control.write_text(control_text(version, arch, installed_kb), encoding="utf-8")
    control.chmod(0o644)
    for name, body in (("postinst", POSTINST), ("prerm", PRERM.format(title=APP_TITLE))):
        f = ctl / name
        f.write_text(body, encoding="utf-8")
        f.chmod(0o755)
    print(f"  deb 树就绪：{deb_root}（Installed-Size {installed_kb} KB）")


def sm3_of(path: Path) -> tuple[str, str] | None:
    """算 SM3 摘要（GB/T 32905），返回 ``(hex, 实现名)``；失败返回 None。

    优先用系统 OpenSSL 的 C 实现：实测 76MB 的 deb 用纯 Python gmssl 要跑
    4 分半（89% CPU 空转）完全不可用；OpenSSL 3.x 原生支持 SM3，且
    ``echo -n abc | openssl dgst -sm3`` 与 GB/T 32905 标准向量逐位一致。
    """
    if shutil.which("openssl"):
        try:
            out = subprocess.run(["openssl", "dgst", "-sm3", str(path)],
                                 capture_output=True, text=True, check=True)
            m = re.search(r"=\s*([0-9a-fA-F]{64})", out.stdout)
            if m:
                return m.group(1).lower(), "openssl"
        except Exception:
            pass
    try:
        sys.path.insert(0, str(ROOT))
        from app import gm
        print("  [warn] openssl 不可用，回退纯 Python SM3（大文件会很慢）")
        return gm.sm3_hex(path.read_bytes()), "gmssl-python"
    except Exception as ex:
        print(f"  [warn] 无法计算 SM3 摘要：{ex}")
        return None


def build_machine_glibc() -> str:
    """构建机 glibc 版本（形如 "glibc 2.38"；决定产物的最低可安装基线）。"""
    try:
        return os.confstr("CS_GNU_LIBC_VERSION") or "未知"
    except (AttributeError, ValueError, OSError):
        return "未知"


def build_machine_glibc_version() -> str:
    """只取版本号（如 "2.38"）；探测失败返回空串。

    PyInstaller 会把构建机的 ``libpython`` / ``libstdc++`` 等一并打进产物，所以产物的
    glibc 需求就等于构建机版本。把它写进包的依赖声明后，基线更低的系统会在
    安装时直接报依赖不满足，而不是装完运行才崩。
    """
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", build_machine_glibc())
    return m.group(1) if m else ""


def main() -> int:
    if not sys.platform.startswith("linux"):
        print("[FATAL] 本脚本只在 Linux 上运行；Windows 请用 pack_windows.py / 一键打包.bat")
        return 1
    if not SPEC.exists():
        print(f"[FATAL] 找不到 spec：{SPEC}")
        return 1
    try:
        import PyInstaller          # 仅用于探测可用性 + 打印版本
    except ImportError:
        print("[FATAL] 当前解释器没有 PyInstaller；请 pip install -r requirements.txt")
        return 1
    if not shutil.which("dpkg-deb"):
        print("[FATAL] 找不到 dpkg-deb（请确认这是 deb 系发行版）")
        return 1

    version, arch = read_version(), dpkg_arch()
    glibc = build_machine_glibc()
    print("=" * 62)
    print(f"  {APP_TITLE} · Linux deb 构建")
    print(f"  版本 {version} / 架构 {arch} / Python {sys.version.split()[0]}")
    print(f"  PyInstaller {PyInstaller.__version__}")
    print(f"  构建机 glibc：{glibc}")
    print("=" * 62)
    if re.search(r"2\.(3[5-9]|[4-9]\d)", glibc):
        print("  ⚠ 构建机 glibc 较新：产物的最低基线就是本机，**无法安装到**")
        print("     麒麟 V10 SP1(2.31) / UOS 20(2.28) 等旧系统。")
        print("     如需覆盖旧基线，必须**同时**做两件事（只换构建容器是无效的）：")
        print("       ① 在更低 glibc 的容器内构建（bullseye=2.31 / buster=2.28）；")
        print("       ② 把 PySide6 降到 ≤ 6.7（6.11 的 wheel 标签是 manylinux_2_34）。")

    print("\n[1/4] 清理")
    for d in (ROOT / "build", ROOT / "dist", BUILD_DIR):
        if d.exists():
            shutil.rmtree(d)
            print(f"  已删 {d}")

    print("\n[2/4] PyInstaller")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)])
    if not (DIST_APP / "AttendanceDesktop").exists():
        print(f"[FATAL] 打包产物不存在：{DIST_APP / 'AttendanceDesktop'}")
        return 1

    print("\n[3/4] 组装 deb")
    PUB.mkdir(parents=True, exist_ok=True)
    deb_root = BUILD_DIR / f"{PKG}_{version}_{arch}"
    assemble(deb_root, version, arch)

    deb_out = PUB / f"{PKG}_{version}_{arch}.deb"
    print("\n[4/4] dpkg-deb 打包")
    try:
        run(["dpkg-deb", "--build", "--root-owner-group", str(deb_root), str(deb_out)])
    except subprocess.CalledProcessError:
        # 老版 dpkg-deb 不支持 --root-owner-group 时回退
        print("  [warn] --root-owner-group 不受支持，改用基础 --build")
        run(["dpkg-deb", "--build", str(deb_root), str(deb_out)])

    size_mb = deb_out.stat().st_size / 1024 / 1024
    print(f"\n✅ 产物：{deb_out}（{size_mb:.2f} MB）")
    got = sm3_of(deb_out)
    if got:
        digest, impl = got
        (deb_out.parent / (deb_out.name + ".sm3")).write_text(
            f"{digest}  {deb_out.name}\n", encoding="utf-8")
        print(f"   SM3 摘要（{impl}）：{digest}")
    if "--keep" in sys.argv:
        print(f"   中间目录保留：{BUILD_DIR}")
    else:
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
        print(f"   已清理中间目录 {BUILD_DIR}（加 --keep 可保留）")
    print(f"   验证：bash scripts/verify_deb.sh '{deb_out}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
