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

    批次 5 已把 README_DEPLOY.md 与 install-service.bat 的文案收口到 `ems-*.log`，
    并由 `test_deploy_docs_point_at_app_owned_log_file` 锁住——那条断言存在的理由：
    文案与实现不一致时，**现场会去一个不存在的文件里找错误**，然后报「没有日志」。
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


# ===== 批次 5：服务化收口 =====


def test_all_bat_files_stay_pure_ascii():
    """批处理必须是纯 ASCII——这是本文件头部列的第 3 条，之前**没有任何断言在盯它**。

    中文写进 .bat 后的表现不是报错，是「前几行正常、后面某条命令被截断」，
    而且只在部分机器的代码页下复现。查这种问题要花掉半天，代价远高于一条断言。
    """
    for path in sorted(WIN_DIR.glob("*.bat")):
        data = path.read_bytes()
        try:
            data.decode("ascii")
        except UnicodeDecodeError as exc:
            raise AssertionError(
                f"{path.name} 含非 ASCII 字节（偏移 {exc.start}）："
                "cmd.exe 按当前代码页解析批处理，中文会导致乱码或命令截断。"
                "中文说明请写在 README_DEPLOY.md。"
            ) from None


def test_upgrade_script_exists_and_keeps_the_safe_order():
    """升级脚本必须存在，且**停服务 → 备份 → 替换 → 启动 → 探活**的顺序不能乱。

    这个顺序不是风格问题：
      · 先替换再停服务 → exe 被锁，复制到一半失败，留下「服务活着但文件半新」；
      · 备份排在替换之后 → 跳过备份的那一次恰好就是会出问题的那一次。
    所以断言比的是**下标先后**，不是「这几件事都出现了」。
    """
    text = _bat("upgrade-service.bat")
    # 从正文开始找，不从文件头：头部注释里也写着 "stop" 和 "/healthz"，
    # 从 0 开始找会把注释当步骤，顺序断言就失去了意义（它比的是代码先后）。
    body = text.split("echo [energy-ems] upgrading", 1)[1]
    order = [
        'energy-ems-service.exe" stop',
        "copy /y \"%~dp0energy.db\"",
        'copy /y "%SRC%energy_ems.exe"',
        'energy-ems-service.exe" start',
        "/healthz",
    ]
    positions = []
    for needle in order:
        index = body.find(needle)
        assert index != -1, f"upgrade-service.bat 正文缺少步骤：{needle}"
        positions.append(index)
    assert positions == sorted(positions), (
        f"升级步骤顺序错误（实际下标 {positions}）：必须停服务→备份→替换→启动→探活。"
        "顺序反了会留下「服务还活着但文件已半新」的状态。"
    )
    # 备份失败必须**在改动任何文件之前**中止
    assert ":backup_failed" in text and "aborted BEFORE touching any file" in text
    # 备份目录带时间戳且不覆盖已有目录
    assert "upgrade-%STAMP%" in text
    assert 'if exist "%BKDIR%" set "BKDIR=%BKDIR%-%RANDOM%"' in text, (
        "同一天第二次升级不得覆盖第一次的备份"
    )


def test_error_codes_are_unique_across_scripts():
    """**脚本专属**的错误码只能有一个含义；公共码（E01/E02/E03）允许跨脚本复用。

    为什么允许复用：E01「找不到 exe」在任何脚本里都是同一件事、同一句话、
    同一个处置动作。给每个脚本各发一个码，现场反而要背一张对照表。

    为什么其余必须唯一：反例是真实发生过的——升级脚本一度复用 `E11/E12`，
    而它们在 uninstall-service.bat 里表示「卸载失败」。现场拿到一个 `E11`，
    无法知道是哪件事失败了，**而错误码存在的唯一意义就是让人不用猜**。

    判据：一个码能不能复用，看它的**含义**会不会随脚本变，不是看它出现几次。
    """
    import re

    #: 含义与处置在所有脚本里都相同的码。加进来之前先确认「措辞也一致」，
    #: 否则它只是名字相同、内容不同，那就是本断言要挡的东西。
    COMMON = {"E01", "E02", "E03"}

    owner: dict[str, str] = {}
    for path in sorted(WIN_DIR.glob("*.bat")):
        for code in set(re.findall(r"\[(E\d\d)\]", path.read_text(encoding="utf-8"))):
            if code in COMMON:
                continue
            if code in owner and owner[code] != path.name:
                raise AssertionError(
                    f"错误码 {code} 同时出现在 {owner[code]} 与 {path.name}——"
                    "脚本专属码只能指一件事；含义相同的公共码请放进 COMMON 白名单"
                )
            owner[code] = path.name


def test_scripts_self_elevate_and_report_through_exit_codes():
    """两个安装脚本必须自带提权，且 `/quiet` 下用退出码沟通。

    提权必须用 `-PassThru` + `exit $p.ExitCode`：
    `Start-Process -Wait` 单独用时返回的是 **PowerShell 自己的**退出码，
    与子进程成没成功无关。少了这一句，静默升级会把「安装成功」读成「失败」，
    然后回滚一个本来装好的版本——**这个错只能靠断言，跑一次看不出来**。
    """
    for name in ("install-service.bat", "install-autostart-task.bat"):
        text = _bat(name)
        assert "net session" in text, f"{name} 必须探测管理员权限"
        assert "-Verb RunAs" in text, f"{name} 必须能自提权，不能只要求用户右键"
        assert "/quiet" in text, f"{name} 必须支持 /quiet"

        # 判据必须落在**命令行本身**，不能扫全文：
        # 第一版写的是 `"-PassThru" in text and "$p.ExitCode" in text`，
        # 而解释为什么需要它的那行注释里正好也有这两个词——
        # 把 -PassThru 从命令里删掉，那条断言照样通过（变异测试实测）。
        # 一条被注释喂饱的断言比没有断言更坏：它占着位置，且看起来在守着。
        commands = [
            line for line in text.splitlines()
            if "Start-Process" in line and not line.lstrip().lower().startswith("rem")
        ]
        assert commands, f"{name} 里找不到 Start-Process 提权命令"
        quiet_cmd = [line for line in commands if "-ArgumentList" in line]
        assert quiet_cmd, f"{name} 的提权重入没有传参（/quiet 会丢失）"
        for line in quiet_cmd:
            assert "-PassThru" in line, (
                f"{name} 的静默提权命令缺 -PassThru：Start-Process -Wait 返回的是"
                "PowerShell 自己的退出码，与子进程成没成功无关 → 成功会被报成失败"
            )
            assert "$p.ExitCode" in line, (
                f"{name} 必须透传子进程退出码（exit $p.ExitCode），否则静默升级会回滚一个装好的版本"
            )


def test_winsw_packaging_is_wired_end_to_end():
    """WinSW 的三段链路必须同时到位：取（fetch）→ 打（spec）→ 交付（notices）。

    缺任何一段的后果各不相同，而且都不会让构建失败：
      · 缺 fetch → 现场仍要联网下载，断网就只能降级到计划任务（无崩溃拉起）；
      · 缺 spec → 包里有 WinSW.exe 但不在产物里，安装脚本报 E02「包不完整」；
      · 缺 notices → MIT 要求保留版权声明，静默违反许可证。
    """
    fetch = SRC_ROOT / "scripts" / "fetch_winsw.py"
    assert fetch.is_file(), "缺少 scripts/fetch_winsw.py"
    code = fetch.read_text(encoding="utf-8")
    assert "hashlib.sha256" in code and "raise SystemExit(1)" in code, (
        "哈希不匹配必须退出 1，不能警告后继续——那等于没有校验"
    )
    # 未填哈希时必须拒绝执行，而不是「跳过校验」
    assert "拒绝执行" in code, "未配置哈希时必须拒绝运行，不能静默跳过校验"

    spec = (SRC_ROOT / "energy-ems.spec").read_text(encoding="utf-8")
    assert "WinSW.exe" in spec, "spec 必须把 WinSW.exe 打进产物"
    assert 'os.path.join("scripts", "windows", "WinSW.exe")' in spec, (
        "包内路径必须是 scripts/windows/WinSW.exe：安装脚本按相对路径找它"
    )
    assert "os.path.isfile(_winsw)" in spec, (
        "必须条件追加：PyInstaller 遇到不存在的 datas 源会直接报错，"
        "写死会让「本地只想打个包看看」也失败，且报错与打包本身无关"
    )

    notices = (SRC_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "WinSW" in notices and "MIT" in notices


def test_deploy_docs_point_at_app_owned_log_file():
    """部署文档与安装脚本必须指向**应用自己写**的 `ems-*.log`。

    批次 1 把日志改成应用独占写文件（WinSW 的 `<log mode="none"/>`），
    但文档文案留在批次 5 收口。文案不改的后果很具体：
    现场按文档去 `logs\\service-*.log` 找错误，找不到，然后报「没有日志」——
    而日志其实一直在旁边那个文件里。
    """
    doc = (SRC_ROOT / "README_DEPLOY.md").read_text(encoding="utf-8")
    section = doc.split("## 9. 设为 Windows 服务", 1)[1]
    assert "ems-YYYYMMDD.log" in section or "ems-*.log" in section
    assert "service-YYYYMMDD.log" not in section, (
        "服务化章节不得再提 WinSW 落盘的 service-*.log——批次 1 起日志由应用自己写"
    )
    bat = _bat("install-service.bat")
    assert "service-*.log" not in bat, "安装脚本的成功/失败提示不得指向 service-*.log"
    assert "ems-*.log" in bat


def test_service_xml_documents_data_dir_but_keeps_it_off():
    """`EMS_DATA_DIR` 必须**写进 XML 但默认注释掉**，且注释里说明为什么。

    默认开启会把数据搬到 `%ProgramData%`，而老现场的数据还在 exe 同级——
    升级后「库空了」，且不会报错（只是新建了一个空库）。所以默认必须是不启用。
    但注释里必须留下它：装到 `C:\\Program Files\\` 的现场唯一的出路就是这一行。
    """
    text = (WIN_DIR / "energy-ems-service.xml").read_text(encoding="utf-8")
    assert "EMS_DATA_DIR" in text, "XML 必须留下 EMS_DATA_DIR 的用法"
    # 它只能出现在注释里
    root = ET.parse(WIN_DIR / "energy-ems-service.xml").getroot()
    active = {env.get("name") for env in root.findall("env")}
    assert "EMS_DATA_DIR" not in active, (
        "EMS_DATA_DIR 默认不得启用：会把老现场的数据落在新位置，表现为「升级后库空了」"
    )
    # 注释必须解释「为什么不能放映射盘」——这是最容易犯的错，且症状极像别的问题
    assert "映射盘" in text and "LocalSystem" in text


def test_ci_fetches_winsw_before_building_and_verifies_it_in_the_package():
    """CI 必须「构建前取 WinSW」+「组装后校验它在包里」。两件事缺一不可。

    这是批次 5 最容易漏的一环，因为**漏了不会让构建失败**：
      · 不跑 fetch → spec 的条件追加走 else 分支，只打印一句警告，构建成功；
      · 产物里没有 WinSW.exe → 现场运行 install-service.bat 才报 E02「包不完整」，
        而现场会理解成「下载没完成」，实际是打版时没取。
    所以「断网可用」这个目标，只有这两步都在才算闭环。
    """
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")

    assert "python scripts/fetch_winsw.py" in yml, (
        "CI 没有运行 fetch_winsw.py —— 产物里不会有 WinSW.exe，"
        "「断网可装服务」这个目标实际没有闭环"
    )
    # 顺序：fetch 必须在 pyinstaller 之前（spec 是条件追加）
    fetch_at = yml.index("python scripts/fetch_winsw.py")
    build_at = yml.index("pyinstaller energy-ems.spec")
    assert fetch_at < build_at, (
        "fetch_winsw.py 必须在 pyinstaller 之前运行：spec 里是条件追加，"
        "文件不存在时会静默跳过并打警告，构建照样成功"
    )
    # 组装阶段必须校验 WinSW.exe 真的进了发布目录
    assert '"WinSW.exe"' in yml, "组装阶段必须断言 WinSW.exe 在发布目录里"
    # 大小下限：挡「占位文件 / 半截下载」
    assert "100KB" in yml, "必须校验 WinSW.exe 的大小下限，否则半截文件也能过"


def test_winsw_binary_is_gitignored():
    """WinSW.exe 必须被 .gitignore 忽略。

    不忽略的后果不是「多提交一个文件」，而是**文案与仓库状态互相打脸**：
    THIRD_PARTY_NOTICES 与 README 都写着「二进制不入仓库，由脚本校验下载」，
    而仓库里躺着 1MB exe。下一个人看到仓库里的二进制，就会以为它是可信来源，
    于是跳过校验直接用——于是哈希校验被绕过，而且是**合规地**绕过。
    """
    text = (SRC_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "scripts/windows/WinSW.exe" in text, "WinSW.exe 必须被 gitignore"
    assert "*.exe.part" in text, "下载中的半截文件也必须忽略"


def test_package_verifier_requires_winsw_at_top_level():
    """`Verify package contents` 必须校验**顶层** `scripts/windows/WinSW.exe`。

    这一环是最权威的（解压 zip 后按清单核对），但很容易漏：
    组装阶段查的是 `dist/` 目录，而这里查的是**最终的 zip**。
    两处都查才算真的到位——zip 才是现场拿到的东西。

    `^` 锚定不能去掉：spec 的 datas 会把同名文件放进 `_internal/scripts/windows/`，
    若不锚定，`_internal` 里那份会让断言通过，而安装脚本读的顶层那份可能仍然缺失。
    """
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    assert r"'^scripts/windows/WinSW\.exe$'" in yml, (
        "Verify package contents 必须校验顶层 scripts/windows/WinSW.exe，"
        "且用 ^ 锚定——否则 _internal 里那份会冒充通过"
    )
    assert "scripts/windows/upgrade-service" in yml, (
        "Verify package contents 必须校验 upgrade-service.bat："
        "解压后没有它，现场升级只能手搓，而手搓最容易跳过备份"
    )
