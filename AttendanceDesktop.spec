# -*- mode: python ; coding: utf-8 -*-
import os
import re
import sys

# —— Windows 可执行文件属性（公司 / 版权 / 产品名）——
# 版本号只从 installer.iss 的 AppVersion 读取，避免与安装程序漂移。
# 非 Windows 平台 PyInstaller 不写版本资源，保持 None。
_version = '1.0.0'
_spec_path = os.path.abspath(globals().get('SPEC', 'AttendanceDesktop.spec'))
_try_iss = os.path.join(os.path.dirname(_spec_path), 'installer.iss')
try:
    with open(_try_iss, encoding='utf-8-sig') as _f:
        _m = re.search(r'^\s*AppVersion\s*=\s*(.+?)\s*$', _f.read(), re.M)
    if _m:
        _version = _m.group(1)
except OSError:
    pass

_version_info = None
if sys.platform == 'win32':
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    _parts = [int(x) for x in re.findall(r'\d+', _version)][:4]
    _parts += [0] * (4 - len(_parts))
    _version_info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=tuple(_parts),
            prodvers=tuple(_parts),
            mask=0x3f,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo([
                StringTable('080404b0', [
                    StringStruct('CompanyName', '柯一鸣'),
                    StringStruct('FileDescription', '工作考勤表'),
                    StringStruct('FileVersion', _version),
                    StringStruct('InternalName', 'AttendanceDesktop'),
                    StringStruct('LegalCopyright', 'Copyright (C) 2026-present 柯一鸣'),
                    StringStruct('OriginalFilename', 'AttendanceDesktop.exe'),
                    StringStruct('ProductName', '工作考勤表'),
                    StringStruct('ProductVersion', _version),
                ]),
            ]),
            VarFileInfo([VarStruct('Translation', [2052, 1200])]),
        ],
    )


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('app/icon.ico', 'app')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# —— 依赖核查后的 Qt 裁剪 ——
# 应用只用 QtCore / QtGui / QtWidgets / QtNetwork（Qt Widgets + Fusion 样式），
# 图标只加载 app/icon.ico，界面只用中文；以下模块/插件/翻译均未使用，随包只会增大
# 体积与许可面，直接从产物 TOC 中过滤（Windows 与 Linux 共用本 spec）：
#   * Qt Virtual Keyboard：GPL-3.0-only / 商业许可（非 LGPL），必须剔除，否则整体
#     不能再按 GPL-3.0-or-later 分发，还要承担其源码提供义务；
#   * Qt Qml / QtQuick / QtQml* / QtPDF：纯 Widgets 应用用不到（Linux 的 Qt6Svg /
#     Qt6OpenGL 需保留给 Wayland/xcb 插件，Windows 侧一并剔除）；
#   * 未使用的插件：SVG 图标、GIF/JPEG/TIFF/WebP/PDF/SVG/TGA/ICNS/WBMP 图片格式、
#     TLS 后端、网络状态、TUIO/evdev 输入、EGLFS、direct2d、Windows11 样式
#     （main_window.py 强制 Fusion 样式，插件不生效）；
#   * Qt 自带翻译：只保留 zh_CN（qtbase_zh_CN / qt_zh_CN / qt_help_zh_CN）。
_QT_DROP_FILES = {
    # Qt 模块（Windows / Linux）
    'qt6qml.dll', 'qt6qmlmeta.dll', 'qt6qmlmodels.dll', 'qt6qmlworkerscript.dll',
    'qt6quick.dll', 'qt6pdf.dll', 'qt6pdfwidgets.dll',
    'libqt6qml.so.6', 'libqt6qmlmeta.so.6', 'libqt6qmlmodels.so.6',
    'libqt6qmlworkerscript.so.6', 'libqt6quick.so.6', 'libqt6pdf.so.6',
    'libqt6eglfsdeviceintegration.so.6', 'libqt6eglfskmssupport.so.6',
    # 未使用的插件
    'qsvgicon.dll', 'qgif.dll', 'qicns.dll', 'qjpeg.dll', 'qpdf.dll', 'qsvg.dll',
    'qtga.dll', 'qtiff.dll', 'qwbmp.dll', 'qwebp.dll', 'qdirect2d.dll',
    'qmodernwindowsstyle.dll', 'qtuiotouchplugin.dll', 'qnetworklistmanager.dll',
    'qcertonlybackend.dll', 'qopensslbackend.dll', 'qschannelbackend.dll',
    'libqsvgicon.so', 'libqgif.so', 'libqicns.so', 'libqjpeg.so', 'libqpdf.so',
    'libqsvg.so', 'libqtga.so', 'libqtiff.so', 'libqwbmp.so', 'libqwebp.so',
    'libqtuiotouchplugin.so', 'libqconnman.so', 'libqglib.so',
    'libqnetworkmanager.so', 'libqcertonlybackend.so', 'libqopensslbackend.so',
    'libqevdevkeyboardplugin.so', 'libqevdevmouseplugin.so',
    'libqevdevtabletplugin.so', 'libqevdevtouchplugin.so',
    'libqeglfs-emu-integration.so', 'libqeglfs-kms-egldevice-integration.so',
    'libqeglfs-x11-integration.so',
}
if sys.platform == 'win32':
    # Windows 没有 Wayland/xcb，Qt OpenGL / Svg 与软件 OpenGL（opengl32sw.dll，20MB）均用不到
    _QT_DROP_FILES |= {'qt6opengl.dll', 'opengl32sw.dll', 'qt6svg.dll'}
_QT_KEEP_TRANSLATIONS = {'qtbase_zh_cn.qm', 'qt_zh_cn.qm', 'qt_help_zh_cn.qm'}  # 与下方 lower() 匹配


def _qt_drop(path_name: str) -> bool:
    low = str(path_name).replace('\\', '/').lower()
    base = low.rsplit('/', 1)[-1]
    if 'virtualkeyboard' in low or base in _QT_DROP_FILES:
        return True
    if '/translations/' in low and base.endswith('.qm') and base not in _QT_KEEP_TRANSLATIONS:
        return True
    return False


a.binaries = [b for b in a.binaries if not _qt_drop(b[0])]
a.datas = [d for d in a.datas if not _qt_drop(d[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='AttendanceDesktop',
    icon='app/icon.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=_version_info,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AttendanceDesktop',
)
