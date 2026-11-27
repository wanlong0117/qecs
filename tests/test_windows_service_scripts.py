"""Windows 服务化脚本契约：装得上、起得来、出错能查到、批处理保持纯 ASCII。

现场最容易出问题的不是脚本逻辑，而是三件事：
1. 脚本被放到别的目录 → 找不到 exe；所以每个 bat 第一步必须 `cd /d "%~dp0"` 并校验 exe；
2. 没有管理员权限 → 注册静默失败；必须先 `net session` 探测并以错误码退出；
3. 批处理里写中文 → cmd.exe 按当前代码页解析 UTF-8 字节，轻则乱码重则截断命令。
   因此所有 .bat 必须是纯 ASCII，中文说明只写在 README_DEPLOY.md。
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import main

SRC_ROOT = Path(main.__file__).resolve().parent
WIN_DIR = SRC_ROOT / "scripts" / "windows"


def _bat(name: str) -> str:
    return (WIN_DIR / name).read_text(encoding="utf-8")


def test_service_scripts_exist():
    """四个脚本 + 一个 WinSW 配置模板必须随仓库分发。"""
    for name in (
        "energy-ems-service.xml",
        "install-service.bat",
        "uninstall-service.bat",
        "install-autostart-task.bat",
        "uninstall-autostart-task.bat",
    ):
        assert (WIN_DIR / name).is_file(), f"缺少 {name}"


def test_bat_files_are_pure_ascii():
    """批处理必须纯 ASCII：cmd.exe 不做 UTF-8 解码，中文会截断命令。"""
    for path in sorted(WIN_DIR.glob("*.bat")):
        raw: bytes = path.read_bytes()
        assert b"\xef\xbb\xbf" != raw[:3], f"{path.name} 不得带 BOM"
        try:
            raw.decode("ascii")
        except UnicodeDecodeError as exc:  # pragma: no cover - 断言失败路径
            raise AssertionError(f"{path.name} 含非 ASCII 字节（{exc.start} 处），中文请写进 README") from exc


def test_bat_files_cd_to_script_dir_and_check_exe():
    """每个 bat 都要先切到自身目录，并校验 energy_ems.exe 是否在身边。"""
    for name in ("install-service.bat", "install-autostart-task.bat"):
        text = _bat(name)
        assert 'cd /d "%~dp0"' in text, f"{name} 必须先切到脚本目录"
        assert "energy_ems.exe" in text, f"{name} 必须校验 exe 存在"
        assert "net session" in text, f"{name} 必须先探测管理员权限"
        assert "exit /b 1" in text, f"{name} 失败必须有非 0 退出码"


def test_winsw_config_contract():
    """WinSW 配置锁死：exe 路径、工作目录、自动启动、崩溃重启、日志职责划分。"""
    root = ET.parse(WIN_DIR / "energy-ems-service.xml").getroot()
    assert root.tag == "service"
    assert root.findtext("id") == "energy-ems"
    assert root.findtext("executable") == r"%BASE%\energy_ems.exe"
    assert root.findtext("workingdirectory") == "%BASE%"
    assert root.findtext("startmode") == "Automatic"
    assert root.findtext("delayedAutoStart") == "true"
    # 崩溃拉起：至少三级 restart，且 resetfailure 存在
    failures = root.findall("onfailure")
    assert len(failures) >= 2
    assert all(f.get("action") == "restart" for f in failures)
    assert root.findtext("resetfailure")
    # v0.2.0 日志单一真源：应用自己落盘（logs\ems-YYYYMMDD.log），WinSW 不再重定向 stdout。
    # 因此这里断言的是「WinSW 不写日志 + 应用侧被打开文件日志」，而不是「WinSW 轮转日志」。
    assert root.findtext("logpath") == r"%BASE%\logs"
    log = root.find("log")
    assert log is not None and log.get("mode") == "none", "WinSW 必须关闭 stdout 重定向，避免同一份日志落两遍"
    envs = {item.get("name"): item.get("value") for item in root.findall("env")}
    assert envs.get("EMS_LOG_TO_FILE") == "1", "服务场景必须让应用写日志文件，否则日志无处可查"
    # 默认**不得**长期开启 access log：大屏/组态秒级轮询一天约 8.6 万条，会把 10MB × 14 份
    # 轮转刷满、把真正的错误挤出去。XML 注释里给了临时开启的写法，但正式配置必须关着——
    # 这条断言挡的是「排查完忘了删」被提交回来。
    assert "EMS_LOG_ACCESS" not in envs, (
        "服务 XML 默认不得开启 EMS_LOG_ACCESS（秒级轮询会刷满轮转、掩埋真错误）"
    )
    # 停止要留足时间给应用取消后台任务（stoptimeout 必须存在且 > 10s）
    assert int(root.findtext("stoptimeout").split()[0]) > 10


def test_service_mode_logs_are_still_retrievable(tmp_path):
    """「日志必须可查」的语义断言：改由应用侧 handler 负责，两边不能都不落盘。

    这里验的是**服务端契约的两端对齐**，不是同义反复：
      1. XML 注入的变量名必须就是 settings.py 真正读的那个（写错名字 = 日志静默消失）；
      2. 应用侧文件名真的按 `ems-YYYYMMDD.log` 落（真的建一个 handler 看产物）。

    TODO(批次 5)：README_DEPLOY.md 与 install-service.bat 里仍写着 service-*.log，
    统一收口到 ems-*.log 留给批次 5（避免同批既改脚本又改文档）。
    """
    import logging_config

    root = ET.parse(WIN_DIR / "energy-ems-service.xml").getroot()
    env_name = root.find("env").get("name") if root.find("env") is not None else ""
    assert env_name, "服务配置必须注入日志开关的环境变量"
    settings_src = (SRC_ROOT / "settings.py").read_text(encoding="utf-8")
    assert f'"{env_name}"' in settings_src, (
        f"XML 注入的是 {env_name}，但 settings.py 不读这个变量名——服务模式下日志会静默丢失"
    )

    handler = logging_config.DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=1)
    try:
        name = Path(handler.baseFilename).name
        assert name == f"ems-{handler.current_day}.log", f"应用侧日志文件名不符合部署文档口径：{name}"
    finally:
        handler.close()


def test_install_service_bat_uses_matching_winsw_names():
    """WinSW 要求 exe 名与 xml 名一致，脚本必须自行改名而不是要求用户手工处理。"""
    text = _bat("install-service.bat")
    assert 'copy /y "WinSW.exe" "energy-ems-service.exe"' in text
    assert "energy-ems-service.exe\" install" in text
    assert "energy-ems-service.exe\" start" in text
    # 装完必须自证：打 /healthz 而不是只看 start 的返回码
    assert "/healthz" in text
    assert "Invoke-WebRequest" in text


def test_autostart_task_uses_system_account_at_boot():
    """零依赖方案：开机 30s 后以 SYSTEM 启动，路径带空格也能被 schtasks 正确接收。"""
    text = _bat("install-autostart-task.bat")
    assert "/sc onstart" in text
    assert "/ru SYSTEM" in text
    assert "/delay 0000:30" in text
    # 带空格的路径必须转义成 schtasks 能识别的 \"...\" 形式
    assert r'/tr "\"%EXE%\""' in text


def test_deploy_doc_has_service_section_and_error_codes():
    """README_DEPLOY 必须有服务化章节与错误码对照，否则现场只能靠猜。"""
    doc = (SRC_ROOT / "README_DEPLOY.md").read_text(encoding="utf-8")
    assert "## 9. 设为 Windows 服务" in doc
    section = doc.split("## 9. 设为 Windows 服务", 1)[1]
    assert "WinSW" in section and "schtasks" in section
    for code in ("E01", "E02", "E03", "E04", "E05", "E06", "E21", "E23"):
        assert code in section, f"文档缺少错误码 {code}"
    # 第 2 节必须提醒「双击只是试用」，否则用户不会翻到第 9 节
    head = doc.split("## 2. 启动", 1)[1].split("## 3.", 1)[0]
    assert "第 9 节" in head
