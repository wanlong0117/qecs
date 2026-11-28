# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir 打包规格（Win11 x64，由 GitHub Actions windows-latest 执行）。

- datas：只读资源 schema.sql 与单文件看板 dashboard/index.html 放入 _MEIPASS；
- hiddenimports：openpyxl / reportlab / pyserial 及其子模块，保证随包可用；
- 可写数据（config.json / energy.db）由 settings.app_dir() 解析到 exe 同级目录。
"""
import os

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

datas = [
    ("schema.sql", "."),
    ("dashboard/index.html", "dashboard"),
    # /docs 的 Swagger UI 资源：纯内网工控机打不开 CDN，必须随包分发。
    # 目录结构要与 StaticFiles(directory=resource_dir()/dashboard) 的挂载点一致，
    # 即运行时 URL /vendor/swagger-ui/*.js 对应 _internal/dashboard/vendor/swagger-ui/*.js。
    ("dashboard/vendor/swagger-ui/swagger-ui-bundle.js", "dashboard/vendor/swagger-ui"),
    ("dashboard/vendor/swagger-ui/swagger-ui.css", "dashboard/vendor/swagger-ui"),
]

# WinSW.exe：Windows 服务宿主（MIT），由 scripts/fetch_winsw.py 下载并校验哈希。
# **仓库里不存二进制**，所以这是**条件追加**而不是固定项：
# PyInstaller 遇到不存在的 datas 源会直接报错，写死会让「本地只想打个包看看」
# 也失败，而那个失败信息（找不到 WinSW.exe）与打包本身毫无关系，很难查。
# 目标目录必须是 `scripts/windows`：安装脚本按相对路径找它，
# 包内路径变了，服务装得上但起不来。
_winsw = os.path.join("scripts", "windows", "WinSW.exe")
if os.path.isfile(_winsw):
    datas.append((_winsw, os.path.join("scripts", "windows")))
else:
    print(f"[spec] 未找到 {_winsw}，本次产物不含服务宿主；"
          "需要服务化打包时先跑 scripts/fetch_winsw.py")

hiddenimports = [
    "openpyxl",
    "openpyxl.cell",
    "openpyxl.styles",
    "openpyxl.workbook",
    "reportlab",
    "reportlab.lib",
    "reportlab.pdfbase",
    "reportlab.pdfbase.cidfonts",
    "reportlab.platypus",
    "serial",
    "pyserial",
]
hiddenimports.extend(collect_submodules("openpyxl"))
hiddenimports.extend(collect_submodules("reportlab"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pymodbus", "aiohttp", "sqlalchemy", "redis", "matplotlib", "numpy"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

_version_file = os.environ.get("EMS_VERSION_FILE", "build/version_info.txt")
if not os.path.exists(_version_file):
    _version_file = None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="energy_ems",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    # exe 版本资源：CI 用 scripts/make_version_info.py 按 tag 生成，本地缺失则跳过
    version=_version_file,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="energy_ems",
)
