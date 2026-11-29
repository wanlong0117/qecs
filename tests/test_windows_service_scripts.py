"""Windows 服务化脚本契约：装得上、起得来、出错能查到、批处理保持纯 ASCII。

现场最容易出问题的不是脚本逻辑，而是三件事：
1. 脚本被放到别的目录 → 找不到 exe；所以每个 bat 第一步必须 `cd /d "%~dp0"` 并校验 exe；
2. 没有管理员权限 → 注册静默失败；必须先 `net session` 探测并以错误码退出；
3. 批处理里写中文 → cmd.exe 按当前代码页解析 UTF-8 字节，轻则乱码重则截断命令。
   因此所有 .bat 必须是纯 ASCII，中文说明只写在 README_DEPLOY.md。
"""
from __future__ import annotations

import re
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
    # 步骤用**正则**匹配而不是写死变量名。第一版写死了 `%~dp0energy.db`，
    # 修 shift 污染时把正文改成 `%HERE%` 就得跟着改这条断言——
    # 而「断言跟着实现改字面量」是最容易顺手放宽的一步（改成 `energy.db` 就再也
    # 看不出拷贝方向）。用 `[^"]*` 只吃掉路径前缀，保住了「copy /y 源 到 备份目录」
    # 这个结构本身。
    order: list[re.Pattern[str]] = [
        re.compile(r'"?energy-ems-service\.exe"?\s+stop'),
        re.compile(r'copy /y "[^"]*energy\.db"[^>\n]*>nul'),
        re.compile(r'copy /y "%SRC%energy_ems\.exe"'),
        re.compile(r'"?energy-ems-service\.exe"?\s+start'),
        re.compile(r"/healthz"),
    ]
    positions: list[int] = []
    for pattern in order:
        match = pattern.search(body)
        assert match is not None, f"upgrade-service.bat 正文缺少步骤：{pattern.pattern}"
        positions.append(match.start())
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


# ===== rc3：真机报告的三处服务化缺陷 =====
#
# 这两条都是**纯字符串/结构断言**，理由与 spec 那条（snap7/lib）相同：
# 缺陷只在 Windows 上跑才暴露，而 macOS 上跑不了的检查等于没有。
# 它们守的不是"逻辑对不对"，而是"那个字面量有没有被改回去"——
# 这两个缺陷的形态恰好就是「一处字面量写错」。


def _is_comment(line: str) -> bool:
    low = line.strip().lower()
    return low.startswith("rem") or low.startswith("::")


def _first_shift_index(lines: list[str]) -> int:
    """第一处 `shift` 的行号（0 起）；没有则 -1。"""
    for index, line in enumerate(lines):
        if line.strip().lower() == "shift":
            return index
    return -1


def test_upgrade_script_pins_its_own_path_before_shift():
    """`shift` 之后不得再出现裸 `%~dp0` / `%~f0`。

    cmd 的 `shift` 会把 `%0` 一起移走，之后 `%~dp0` 解析的是**最后一个参数**
    的盘符+路径。`upgrade-service.bat /quiet /src:D:\\qecs_rc2_new` 时它变成
    `D:\\src:D:\\`，于是第 69 行的 `if not exist "%~dp0energy-ems-service.exe"`
    必然失败 → 报 `[E02] not a service install`，而那个安装其实是好的。

    现场证据（Windows 上的截断探针，只跑参数解析 + 存在性检查）：

        不带参数：                  DP0=[D:\\qecs_rc2_svc\\]   → 通过
        /quiet /src:D:\\qecs_rc2_new： DP0=[D:\\src:D:\\]        → exit 1 [E02]

    这条断言不依赖平台，所以能在 macOS 的 CI 上守住这个只有 Windows 才暴露的缺陷。
    """
    lines = _bat("upgrade-service.bat").splitlines()
    shift_at = _first_shift_index(lines)
    assert shift_at != -1, "upgrade-service.bat 里找不到 shift，断言失去了意义"
    offenders: list[tuple[int, str]] = []
    for index, line in enumerate(lines[shift_at + 1:], start=shift_at + 2):
        if _is_comment(line):
            continue
        if "%~dp0" in line or "%~f0" in line:
            offenders.append((index, line.strip()))
    assert not offenders, (
        "shift 之后仍在用 %~dp0 / %~f0，此时它们已不再指向脚本目录"
        "（shift 会连 %0 一起移走，之后解析的是最后一个参数的路径）：\n"
        + "\n".join(f"  第 {lineno} 行: {text}" for lineno, text in offenders)
        + "\n请改用 shift 之前固定下来的 %HERE% / %SELF%。"
    )


def test_upgrade_script_pins_here_and_self_before_the_first_shift():
    """`HERE` / `SELF` 必须在**第一个 shift 之前**赋值，且提权重入用 `%SELF%`。

    只检查「shift 之后没有裸 %~dp0」是不够的：把 `set "HERE=%~dp0"` 也挪到
    shift 之后，上一条断言依然绿，而 HERE 本身已经是脏的。

    提权重入那两行单独点名：`Start-Process -FilePath '%~f0'` 换成脏值时的表现
    不是报错，是**提权后什么都没发生**（启动了一个不存在的路径，UAC 弹窗后
    窗口一闪而过）——比报错难查一个量级。
    """
    lines = _bat("upgrade-service.bat").splitlines()
    shift_at = _first_shift_index(lines)
    assert shift_at != -1

    def _assignment_index(name: str) -> int:
        needle = f'set "{name}='
        for index, line in enumerate(lines):
            if needle in line and not _is_comment(line):
                return index
        return -1

    for name in ("HERE", "SELF"):
        at = _assignment_index(name)
        assert at != -1, f"upgrade-service.bat 没有固定 {name}（应在 shift 之前 set \"{name}=...\"）"
        assert at < shift_at, (
            f'{name} 的赋值在第 {at + 1} 行，晚于第一个 shift（第 {shift_at + 1} 行）。'
            f"shift 已经把 %0 移走，此时 %~dp0/%~f0 解析的是最后一个参数，"
            f"{name} 会是脏值。"
        )
    assert 'set "HERE=%~dp0"' in "\n".join(lines)
    assert 'set "SELF=%~f0"' in "\n".join(lines)

    elevation = [
        line for line in lines
        if "Start-Process" in line and not _is_comment(line)
    ]
    assert elevation, "找不到提权重入的 Start-Process 命令"
    for line in elevation:
        assert "'%SELF%'" in line, (
            "提权重入必须用 %SELF%（shift 之前固定下来的自身路径），"
            f"否则提权后重新进入的是一个被污染的路径：{line.strip()}"
        )
        assert "%~f0" not in line


def _unescaped_parens(line: str) -> bool:
    """行内剥掉 `^x` 转义后，是否仍残留 `(` 或 `)`。"""

    return bool(re.search(r"[()]", re.sub(r"\^.", "", line)))


def _paren_block_echo_offenders(text: str) -> list[tuple[int, str]]:
    """找出「括号块内部的 echo 行里含未转义括号」的位置。

    只扫**括号块内的 echo 行**，不扫全文：注释里出现括号是正常的，
    全文扫描会把说明文字当成违规（spec 那条断言第一版就是这么误报的）。
    块的开闭按「行尾是 `(` 就开一层、整行只剩 `)` 就关一层」判定——
    这是 cmd 自己的判据，`for ... do (` 与 `if ... (` 都吃这一条。
    """
    offenders: list[tuple[int, str]] = []
    depth = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if _is_comment(raw):
            continue
        if depth == 0:
            if stripped.endswith("("):
                depth += 1
            continue
        if stripped == ")":
            depth = max(0, depth - 1)
            continue
        if stripped.endswith("("):
            depth += 1
            continue
        if stripped.lower().startswith("echo") and _unescaped_parens(stripped):
            offenders.append((lineno, stripped))
    return offenders


def test_echo_lines_inside_bracket_blocks_escape_parentheses():
    """`if (...)` 块内的 echo 不得含未转义的括号。

    `install-autostart-task.bat` 第 54 行原本是：

        echo        process. For 7x24 unattended site use install-service.bat (WinSW).

    cmd.exe **在解析阶段**就算括号，与分支是否执行无关：那个裸 `(` 把第 51 行的
    `if (` 提前闭合，下一行的 `)` 于是没有东西可闭合 → 语法错误、退出码 255。
    现场看到的是「脚本失败」，而任务其实**已经注册并已触发**——于是重跑或回滚
    一个本来装好的东西。

    探针复现（用户在 Windows 上做的）：`(WinSW).` → EXIT=255；`^(WinSW^).` → EXIT=0。

    反向对照：`install-service.bat` 里同一形态已经写成 `^(got: %CODE%^)`，
    所以这条断言在那个文件上是绿的。没有那个对照，本断言可以被实现成
    「凡块内 echo 都红」也照样通过。
    """
    inspected: dict[str, int] = {}
    for path in sorted(WIN_DIR.glob("*.bat")):
        text = path.read_text(encoding="utf-8")
        offenders = _paren_block_echo_offenders(text)
        inspected[path.name] = len(text.splitlines())
        assert not offenders, (
            f"{path.name} 的括号块内 echo 含未转义括号（cmd 在解析阶段就会闭合块，"
            "与分支是否执行无关）：\n"
            + "\n".join(f"  第 {lineno} 行: {text}" for lineno, text in offenders)
            + "\n请写成 ^(" + " / ^)"
        )
    # 断言确实扫到了文件（空 glob 会让上面的循环静默通过）
    assert inspected, "没有扫到任何 .bat 文件"


def test_autostart_note_keeps_its_parentheses_escaped():
    """点名的具体形态：`install-service.bat ^(WinSW^)` 那一句必须保持转义。

    上面的通用断言才是真正的守卫，这条是它的**证人**：通用断言一旦把
    扫描范围改窄（比如只扫 if 块却漏了 depth 计算），这条仍会红。
    没有它，通用断言可能变成一个永远为真的空转。
    """
    text = _bat("install-autostart-task.bat")
    assert "install-service.bat ^(WinSW^)" in text, (
        "这句提示里的括号必须转义为 ^(WinSW^)：裸括号会让 cmd 在解析阶段"
        "提前闭合 if 块，脚本退出码 255"
    )
    assert "install-service.bat (WinSW)" not in text, "不得退回未转义写法"


def test_deploy_doc_explains_the_orphan_process_state():
    """部署文档必须写清「服务 Stopped 但 healthz 200」= 有孤儿进程。

    这条对应 rc2 真机报告里最难自证的一种状态。现场看到的两个事实互相矛盾
    （`services.msc` 说停了、`/healthz` 说还活着），而日志里唯一线索是一行
    `[Errno 10048] bind failed`——它指向「端口被占」，但现场会读成
    「WinSW 的重启策略没生效」，于是去改 XML，改动方向从一开始就是错的。

    断言的是**归因与处置**同时在场，不是「文章里提到了孤独进程这个词」：
    只写「可能有孤儿」而不给 `taskkill` 与「卸载不清理孤儿」这两条，
    现场仍然会在原地打转。
    """
    doc = (SRC_ROOT / "README_DEPLOY.md").read_text(encoding="utf-8")
    assert "孤儿进程" in doc, "部署文档缺少「孤儿进程」这一节"
    section = doc.split("孤儿进程）", 1)[-1]
    # 归因：Stopped 只说明宿主没了
    assert "Stopped" in section and "healthz" in section
    assert "宿主" in section and "子进程" in section
    # 处置：先杀进程再启服务，顺序写死在文档里
    assert "taskkill /f /im energy_ems.exe" in section, (
        "必须给出可直接复制的 taskkill 命令，否则现场只能去翻进程管理器"
    )
    assert "tasklist" in section, "必须先让现场确认有没有孤儿，否则会盲目重启"
    # 两件最容易漏的事
    assert "SYSTEM" in section, "孤儿可能跑在 SYSTEM 会话下，普通权限杀不掉——必须写明"
    assert "不会" in section and "卸载" in section, (
        "必须写明卸载服务不会清理孤儿：卸完端口仍被占，重装时报端口占用"
    )
    # 连带后果：有孤儿时升级会报 E33，且 E33 的提示语会把人引去「起回旧版本」
    assert "E33" in section, (
        "必须写明「有孤儿时升级报 E33」：升级脚本按 sc query 的 STOPPED 判断服务已停，"
        "而孤儿占着 exe 导致 copy 失败——三个现象看着无关，根因同一个"
    )
    assert "copy" in section, "要把因果链写出来（覆盖被锁的 exe），只给结论现场仍会怀疑磁盘权限"


def _label_block(text: str, start: str, end: str) -> str:
    """取 `start` 标签到 `end` 标签之间的正文。

    必须用**行首**标签定位。正文里 `goto :stop_failed` 这类跳转语句比
    `:stop_failed` 标签本身出现得更早，用 `text.split(":stop_failed")` 会切在
    跳转语句上，取到的块根本不含被断言的代码 —— 断言看起来通过，实际什么
    也没查住。这个脚本用的是 CRLF 行尾，所以 `$` 前要先吃掉 `\r`。
    """
    s = re.search(rf"^{re.escape(start)}\s*$", text, re.M)
    e = re.search(rf"^{re.escape(end)}\s*$", text, re.M)
    assert s is not None and e is not None, f"找不到标签 {start} / {end}"
    return text[s.start():e.start()]


def test_upgrade_compares_sc_state_code_not_the_word():
    r"""判停必须比 `sc query` 的**数字状态码**，不能比第 3 个 token。

    真机验收（Windows 11）暴露的 P0：`sc query` 的状态行是

        STATE              : 1  STOPPED

    按空白切分是 token1=STATE token2=: token3=1 token4=STOPPED。
    旧写法 `tokens=3` 取到的是数字 `1`，永远不可能等于字符串 `STOPPED`，
    于是**每一次升级都在 stop 成功之后报 E31**：

        [E31] Could not confirm the service stopped (state: 1).

    `(state: 1)` 就是铁证 —— sc 正常执行、输出正常，只是比较对象取错了位置。
    这不是某台机器的偶发问题，任何机器 100% 复现，而升级链本身是健康的：
    按本断言守住的修法打补丁后，真机连跑两次、五步全过、退出码 0。

    为什么断言这么写：只断言「有 STOPPED 字样」毫无意义 —— 旧代码里就有。
    必须断言**同时**存在数字码比较，且不再有 `tokens=3` 单独取值比单词。
    """
    text = _bat("upgrade-service.bat")
    body = _label_block(text, ":wait_stopped", ":stopped")
    assert 'if "%STATECODE%"=="1" goto :stopped' in body, (
        "必须比较数字状态码 1=STOPPED；只比单词 STOPPED 会让每次升级都报 E31"
    )
    assert re.search(r"tokens=3,4", body), (
        "必须同时取第 3、4 个 token（拿到 1 和 STOPPED），只取 tokens=3 得到的是数字"
    )
    assert not re.search(r"tokens=3(?!,)\s*%%\w+", body), (
        "旧写法 `tokens=3` 取到的是状态码而不是状态名，必须改掉"
    )
    assert re.search(r'/i\s+"%STATENAME%"=="STOPPED"', body), (
        "保留英文名兜底：万一 sc 输出格式变化，名字比较仍能命中"
    )


def test_upgrade_waits_for_stop_in_a_loop():
    """判停不能只等一次固定的 3 秒。

    服务 `stop` 之后可能停在 STOP_PENDING(3)，忙机器上 3 秒不够。
    那一刻去 copy 会撞上被锁的 exe，现场表现为后面的 E33。
    重试上限必须有限，否则服务卡死时脚本永不返回。
    """
    text = _bat("upgrade-service.bat")
    body = _label_block(text, ":wait_stopped", ":stopped")
    assert re.search(r"set /a STOP_WAIT\+=1", body), "必须有重试计数器"
    limit_match = re.search(r"if %STOP_WAIT% GEQ (\d+) goto :stop_failed", body)
    assert limit_match is not None, (
        "重试必须有上限，否则服务卡在 STOP_PENDING 时脚本永不返回"
    )
    limit = int(limit_match.group(1))
    assert 3 <= limit <= 30, f"重试上限 {limit} 次（每次 2 秒）不合理"
    # 循环里 echo 带未转义括号会重演 255 那个坑
    for line in body.splitlines():
        if line.strip().lower().startswith("echo") and "(" in line:
            raise AssertionError(f"循环里的 echo 不能带裸括号：{line.strip()}")


def test_upgrade_restarts_service_when_stop_cannot_be_confirmed():
    """E31 必须把服务拉回来。

    服务是被本脚本停掉的。旧分支声称什么都没变 —— 文件确实没动，但服务
    已经停了，**一次失败的升级就是一次停机**，而那句话让现场以为什么都
    没发生，不会去检查服务状态。此时一个文件都没改，正确终态是旧版本继续跑。
    """
    text = _bat("upgrade-service.bat")
    block = _label_block(text, ":stop_failed", ":backup_failed")
    # 必须区分「真的执行 start」和「只在 echo 里提示 start」：
    # 变体测试里把执行行删掉、只留提示语，原先的 `in block` 断言仍然通过。
    executes_start = [
        line
        for line in block.splitlines()
        if 'energy-ems-service.exe" start' in line
        and not line.strip().lower().startswith(("echo", "rem", ":"))
    ]
    assert executes_start, (
        "E31 分支必须真的执行 start，否则失败升级会把现场留在停机状态"
        "（只在 echo 里提示不算）"
    )
    assert "WARNING" in block or "manually" in block, (
        "重启失败时必须告诉现场怎么手动启动"
    )
    # 只看 echo 行：注释里复述旧文案是允许的（那是解释为什么改）
    echoed = [
        line for line in block.splitlines() if line.strip().lower().startswith("echo")
    ]
    assert not any("Nothing was changed by this script" in line for line in echoed), (
        "不能在面向现场的提示里说「什么都没变」：服务已经被这个脚本停掉了"
    )


def test_upgrade_strips_quotes_from_src_argument():
    r"""`/src:"D:\new"` 的引号必须在解析阶段剥掉。

    给含空格的路径加引号是运维的本能。`%~1` 只在**整个参数**被引号包住时
    才剥引号，而 `/src:"..."` 的引号是拼接在里面的，会原样留在 SRC 里，
    后面 `if not exist "%SRC%energy_ems.exe"` 就展开成
    `if not exist ""D:
ew"\energy_ems.exe"` —— 不是干净的 E01，
    而是一句原始 cmd 语法错误，**整条批处理当场终止**（调用方后续步骤全死）。
    """
    text = _bat("upgrade-service.bat")
    args_block = text.split(":args_done", 1)[1].split("rem --- UAC", 1)[0]
    assert re.search(r'set "SRC=%SRC:"=%"', args_block), (
        "必须在 args_done 后剥掉引号，否则带引号的 /src: 会引发 raw cmd 语法错误"
    )
    # 去引号必须在补尾反斜杠之前：先补 `\` 再去引号会留下 `"\` 这种残片
    strip_at = args_block.index('set "SRC=%SRC:"=%"')
    slash_at = args_block.index('if not "%SRC:~-1%"=="\\"')
    assert strip_at < slash_at, "去引号必须在补尾反斜杠之前"
