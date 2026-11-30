# 第三方依赖与许可 / Third-Party Notices

本项目自身以 [Apache License 2.0](LICENSE) 分发。运行与构建依赖以下开源组件，各组件版权归其作者所有，遵循各自许可证。

> Windows 二进制包（`energy-ems-*.zip`）会把这文件与 `LICENSE` 一起放在 `licenses/` 目录内，
> 与协议要求一致：**任何再分发都必须保留本文件、`LICENSE` 与 `NOTICE`**。

## 直接依赖

| 组件 | 版本约束 | 许可证 | 用途 |
|---|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | ==0.165.0 | MIT | HTTP 框架 |
| [Starlette](https://github.com/encode/starlette) | 随 FastAPI | BSD-3-Clause | ASGI 工具集 |
| [Uvicorn](https://github.com/encode/uvicorn) | ==0.54.0 | BSD-3-Clause | ASGI 服务器 |
| [Pydantic](https://github.com/pydantic/pydantic) | ==2.14.4 | MIT | 请求/响应校验 |
| [Click](https://github.com/pallets/click) | 随 Uvicorn | BSD-3-Clause | Uvicorn 命令行 |
| [idna](https://github.com/kjd/idna) | 随 httpx | BSD-3-Clause | 域名编码 |
| [openpyxl](https://foss.heptapod.net/openpyxl/openpyxl) | ==3.1.5 | MIT | Excel 导出 |
| [ReportLab](https://www.reportlab.com/opensource/) | ==5.1.1 | BSD-3-Clause | PDF 导出 |
| [pyserial](https://github.com/pyserial/pyserial) | ==3.5 | BSD-3-Clause | Modbus RTU 串口 |
| [python-snap7](https://github.com/gijzelaerr/python-snap7) | ==1.4.1 | MIT | 西门子 S7 协议的 Python 封装（QECS 2.0 新增） |
| [Snap7 Core Library (`snap7.dll`)](https://sourceforge.net/projects/snap7/) | 随包动态库 | **LGPL-3.0** | 西门子 S7 底层通信动态链接库（QECS 2.0 新增） |
| [PyInstaller](https://github.com/pyinstaller/pyinstaller) | ==6.22.3 | GPL-2.0-or-later **with bootloader exception** | Windows onedir 打包（仅构建期） |

## LGPL-3.0 动态链接库合规声明（Snap7）

> **这一节为什么必须存在**：本项目整体以 Apache-2.0 分发，但 `snap7.dll` 是 **LGPL-3.0**。
> LGPL 允许"动态链接 + 可自由替换"的用法，代价是**必须随分发保留本声明并给出源码获取途径**。
> 缺了这一节，分发二进制包就是许可证违规——而它在 CI 上是不会报错的。

本发行包包含未经修改的 **Snap7** 动态链接库文件（Windows 平台位于 `_internal/snap7/snap7.dll`），
该组件遵循 **GNU Lesser General Public License v3.0 (LGPL-3.0)** 许可协议：

1. **动态链接与自由替换**：本项目仅在运行时通过动态链接方式调用 `snap7.dll`，未将其静态编译进主程序。
   使用者可根据 LGPL-3.0 第 4 条款，自由使用自行编译或兼容版本的 `snap7.dll` 替换
   `_internal/snap7/snap7.dll`。
2. **对应源码获取**：Snap7 的完整开源代码及 LGPL-3.0 许可全文可从其官方仓库获取：
   <https://sourceforge.net/projects/snap7/>。
3. **主项目许可独立性**：在严格保持动态链接且保留本声明文件的前提下，本项目自身源码以
   Apache-2.0 许可证分发（Apache-2.0 与 LGPL-3.0 兼容，两者不构成衍生作品）。

> 补充：若现场不需要 S7 功能，可以不安装 `python-snap7`、也可以删除 `snap7.dll`。
> 此时 `siemens_s7.ensure_snap7_loaded()` 会抛 `S7Error` 并给出一条 pip 命令，
> **只有 S7 相关的采集/控制不可用，其余功能一切正常**——这是刻意的降级，
> 而不是让整个服务起不来。

## 随二进制分发的运行时

PyInstaller 产物内置以下运行时组件，同样需要在使用者文档中声明：

| 组件 | 许可证 | 说明 |
|---|---|---|
| Python 解释器 | PSF License 2.0 | 内置解释器与标准库，版权归 Python Software Foundation |
| OpenSSL / libcrypto | Apache-2.0 | Python `ssl` / `hashlib` 依赖的加密库（Windows 包内 `libcrypto-*.dll`） |
| SQLite | Public Domain | Python `sqlite3` 内置数据库引擎 |
| zlib / libffi / XZ | zlib / MIT / Public Domain | 标准库压缩与 FFI 依赖 |
| tzdata（若随包） | Apache-2.0 | 时区数据 |

## 随包静态资源

| 组件 | 版本 | 许可证 | 说明 |
|---|---|---|---|
| [Swagger UI](https://github.com/swagger-api/swagger-ui) | 5.17.14 | Apache-2.0 | `/docs` 接口文档页的前端资源，位于 `dashboard/vendor/swagger-ui/`。**为支持纯内网离线使用，按原样内置，未做修改**；其中内嵌 normalize.css（MIT）。 |
| [WinSW](https://github.com/winsw/winsw) | v2.12.0 | MIT | Windows 服务宿主，位于 `scripts/windows/WinSW.exe`。**未修改**，仅作为独立可执行文件随包分发，由 `install-service.bat` 调用。许可证全文见 `licenses/WinSW-LICENSE.txt`。 |

> Swagger UI 原文件头部保留其版权与许可声明；本项目未修改其源码，仅作为静态资源分发。
> 若需完整许可文本，见 <https://github.com/swagger-api/swagger-ui/blob/master/LICENSE>。

> **WinSW 的二进制不入仓库**：由 `scripts/fetch_winsw.py` 在打包前下载并用固定
> SHA-256 校验（版本与哈希常量必须同批更新）。断网环境可手工放入，脚本走
> 「已存在且哈希匹配则跳过」分支——**校验不会被跳过**。

## 说明

- 本项目**未使用** `pymodbus`，Modbus TCP / RTU-over-TCP / RTU 串口均为自研实现（`modbus.py`），
  不引入 GPL 代码。
- 本项目**未复制** MyEMS、OpenEMS、Emoncms 等 AGPL 项目的源代码；功能设计为独立实现。
- PDF 导出使用 ReportLab 内置 `STSong-Light` CID 字体，未内嵌任何商业字体文件。
- PyInstaller 的 bootloader exception 明确允许将打包产物以任意许可证分发；
  本项目产物按 Apache-2.0 分发。
- Apache-2.0 / MIT / BSD-3 均要求「保留版权声明与许可声明」，因此二进制包内的 `licenses/` 目录不可删除。

如发现遗漏或错误，请提交 issue 或邮件联系维护者。
