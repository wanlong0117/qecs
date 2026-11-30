# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir 打包规格（Win11 x64，由 GitHub Actions windows-latest 执行）。

- datas：只读资源 schema.sql、看板 dashboard/（index.html 外壳 + app.js + app.css
  三件，缺一白屏）、Swagger UI、许可证文本放入 _MEIPASS；
- binaries：snap7.dll（QECS 2.0 的西门子 S7 依赖，LGPL-3.0，动态链接）；
- hiddenimports：openpyxl / reportlab / pyserial / snap7 及其子模块，保证随包可用；
- 可写数据（config.json / energy.db）由 settings.app_dir() 解析到 exe 同级目录。
"""
import importlib.util
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

datas = [
    ("schema.sql", "."),
    ("dashboard/index.html", "dashboard"),
    # rc5 起看板拆成三件：index.html（外壳）+ app.js + app.css。
    # 外壳里是 `<script src="app.js">` / `<link href="app.css">`，
    # 漏打这两个文件的表现是「页面能打开、但全白且没有任何报错」——
    # 因为 HTML 正常返回、静态资源 404 只打在控制台。**必须单独列，不能靠通配。**
    ("dashboard/app.js", "dashboard"),
    ("dashboard/report_tree.js", "dashboard"),
    ("dashboard/app.css", "dashboard"),
    # QECS 2.0 工作台。**单独列出来而不是靠目录通配**：
    # 漏了它的表现是「/api/control 正常、点进工作台 404」，
    # 而 404 会被误当成权限问题查半天。
    ("dashboard/qecs.html", "dashboard"),
    # ISA-101 现代 HMI / SCADA 组态前端资源
    ("dashboard/scada/scada.css", "dashboard/scada"),
    ("dashboard/scada/ahu_svg.js", "dashboard/scada"),
    ("dashboard/scada/maps_svg.js", "dashboard/scada"),
    ("dashboard/scada/templates_hvac_plant.js", "dashboard/scada"),
    ("dashboard/scada/templates_power_water.js", "dashboard/scada"),
    ("dashboard/scada/scada.js", "dashboard/scada"),
    ("dashboard/scada/assets/ah_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/ahu_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/air_compressor_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/chiller_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/cooling_tower_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/exhaust_scrubber_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/gas_station_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/heat_pump_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/mau_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/power_dist_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/pump_station_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/pure_water_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/safety_monitor_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/ups_generator_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/vacuum_pump_3d.jpg", "dashboard/scada/assets"),
    ("dashboard/scada/assets/wastewater_3d.jpg", "dashboard/scada/assets"),
    # /docs 的 Swagger UI 资源：纯内网工控机打不开 CDN，必须随包分发。
    # 目录结构要与 StaticFiles(directory=resource_dir()/dashboard) 的挂载点一致，
    # 即运行时 URL /vendor/swagger-ui/*.js 对应 _internal/dashboard/vendor/swagger-ui/*.js。
    ("dashboard/vendor/swagger-ui/swagger-ui-bundle.js", "dashboard/vendor/swagger-ui"),
    ("dashboard/vendor/swagger-ui/swagger-ui.css", "dashboard/vendor/swagger-ui"),
]

# ---- snap7.dll（QECS 2.0） ----
# python-snap7 是纯 Python 封装，真正干活的是 LGPL-3.0 的 snap7.dll。
# 它不在 wheel 的固定路径上：有的版本放在 snap7/lib/，有的直接放包根，
# 也允许现场把自编译的 dll 放到 vendor/ 覆盖。所以按候选列表逐个找，找到即用。
# **找不到时只警告不抛异常**：与 WinSW 同样的理由——没装 snap7 的环境
# 仍然应该能打出一个「除 S7 外一切正常」的包，而不是整个打包失败。
# 但 CI 里有一条断言要求它必须在，所以发布包不会静默缺它。
#
# ⚠️ 目标目录必须是 `snap7/lib`，**不能是 `snap7`**：
# python-snap7 的 `snap7.common._find_in_package()` 写死了
# `Path(snap7 包目录) / "lib" / <lib名>`。打进 `_internal/snap7/snap7.dll` 时它找不到，
# 而这个失败**不只影响连接**——`error_text()` 把错误码翻成人话时也要 `load_library`，
# 于是任何一次读失败都会抛
# 「can't find snap7 shared library. This probably means you are installing
#   python-snap7 from source」，
# 把真实原因（如 DB 不存在时的 `CPU : Item not available`）完全盖掉，
# 现场会照着这句话去重装包。
# 这条缺陷只有真打包 + 真连接才暴露，macOS 上源码运行永远看不见，所以
# `tests/test_packaging_spec.py` 用**字符串断言**守住它（不依赖平台）。
binaries = []
_snap7_candidates = [Path("vendor") / "snap7.dll", Path("vendor") / "win64" / "snap7.dll"]
_spec = importlib.util.find_spec("snap7") if importlib.util.find_spec else None
if _spec and _spec.origin:
    _pkg = Path(_spec.origin).resolve().parent
    _snap7_candidates.extend([_pkg / "lib" / "snap7.dll", _pkg / "snap7.dll"])
for _cand in _snap7_candidates:
    if _cand.is_file():
        binaries.append((str(_cand), "snap7/lib"))
        break
else:
    print("[spec] 未找到 snap7.dll，本次产物不含 S7 通信；"
          "需要时 pip install python-snap7 或把 dll 放到 vendor/snap7.dll")

# WinSW.exe：Windows 服务宿主（MIT），由 scripts/fetch_winsw.py 下载并校验哈希。
# **仓库里不存二进制**（已 gitignore），所以这是**条件追加**而不是固定项：
# PyInstaller 遇到不存在的 datas 源会直接报错，写死会让「本地只想打个包看看」
# 也失败，而那个失败信息（找不到 WinSW.exe）与打包本身毫无关系，很难查。
#
# ⚠️ 这一份落在 `_internal/scripts/windows/`，而 `install-service.bat` 是 `cd /d "%~dp0"`
# 后在**自己所在目录**找 WinSW.exe —— 所以它**读不到这里**。
# 实际交付给现场的那一份来自 CI 组装阶段的 `Copy-Item scripts/windows/*`（落 dist/scripts/windows/）。
# 保留这一行是双保险：万一将来有人把整个 onedir 目录当发布物（不走 assemble），
# 文件至少还在包里；但**不要以为它生效**。CI 里那条
# 「发布目录缺少 WinSW.exe 就 throw」的断言守的才是真路径。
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
    # QECS 2.0：S7 与新增模块。snap7 是纯 Python 包，其子模块由 importlib 动态取，
    # PyInstaller 的静态分析看不到，必须显式列出——漏了它源码能跑、包里一碰 S7 就 ImportError。
    "snap7",
    "snap7.client",
    "snap7.common",
    # 只有 `snap7/types.py`，**没有** `snap7/type.py`。曾经这里写着 "snap7.type"，
    # 那是与「snap7.type 模块存在」同一个错误认知的产物：每次打包都多一条
    # `hidden import not found` 警告，训练人忽略打包警告——警告一多，
    # 真正缺模块的那次就看不见了。dll 走 binaries，不需要 hiddenimport。
    "snap7.types",
    "snap7.util",
    "siemens_s7",
    "collector_s7_bridge",
    "control",
    "api_control",
    "qms",
    "api_qms",
    "api_scada",
    "api_phase4",
    "simulator_s7_addon",
    "simulator_scada_addon",
    "archive",
    "fk_graph",
    # 可选外置 AI 只读助手 Sidecar（外置 ai_runtime 目录不打入主包，仅打入 Python 胶水层）
    "ai_sidecar",
    "httpx",
    "httpcore",
    "h11",
    "anyio",
]
hiddenimports.extend(collect_submodules("openpyxl"))
hiddenimports.extend(collect_submodules("reportlab"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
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
