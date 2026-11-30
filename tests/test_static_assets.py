"""v2 看板与 Win11 打包静态校验：无外链/6 页签/CN-EN 双语/SVG 自绘、spec/bat/CI 产物。

rc5 起看板拆成 `index.html` + `app.js` + `app.css`（外壳只留 `<script src>` /
`<link href>`）。**"无外链"这条约束的语义不变**——它防的是工控机现场没外网，
不是防多文件：同目录相对路径不依赖任何外部服务，所以允许；`http(s)://`
与协议相对 `//` 仍然禁止。结构断言看 HTML，逻辑断言看 JS，两者分开读。
"""
from __future__ import annotations

import re
from pathlib import Path

import jssource
import main

SRC_ROOT = Path(main.__file__).resolve().parent
SIX_TABS = ("login", "dashboard", "config", "report", "manual", "events")
TAB_KEYS = ("tab_login", "tab_dashboard", "tab_config", "tab_report", "tab_manual", "tab_events")

#: 外部资源判定：http(s)、协议相对、以及任何绝对路径/上级目录跳出。
_REMOTE = re.compile(r"^\s*(?:[a-z][\w+.-]*:|//|/|\.\./)", re.I)


def _html() -> str:
    path = SRC_ROOT / "dashboard" / "index.html"
    assert path.is_file(), "看板外壳必须存在"
    return path.read_text(encoding="utf-8")


def _js() -> str:
    """看板逻辑源码：跟随 `<script src>` 读外部文件（rc5 起不再内联）。"""
    return jssource.script_text(SRC_ROOT / "dashboard" / "index.html")


def test_dashboard_has_no_external_links_or_chart_js(isolated_db):
    """Arrange/Act: 读取看板外壳与脚本。Assert: 无外部 URL / CDN / Chart.js。

    允许 `<script src="app.js">` / `<link href="app.css">` 这种**同目录相对**引用
    （拆文件后必需），但不允许任何 http(s)、协议相对、绝对路径、上级目录跳出。
    同时校验被引用的文件真实存在——否则线上就是一个 404 的空白页，
    而"无外链"这条断言会毫无察觉地全绿。
    """
    text = _html()
    for tag, attr in (("script", "src"), ("link", "href")):
        for ref in re.findall(rf"<{tag}[^>]*\b{attr}\s*=\s*\"([^\"]*)\"", text, re.I):
            assert not _REMOTE.match(ref), f"{tag} {attr} 不允许外部/越界引用: {ref!r}"
            assert (SRC_ROOT / "dashboard" / ref).is_file(), (
                f"<{tag} {attr}={ref!r}> 指向的文件不存在（打包会漏它）"
            )

    assert not re.search(r"https?://", text, re.I), "不得引用任何外部 URL"
    assert "chart.js" not in text.lower()
    assert "@import" not in text
    # 图表为内联 SVG 自绘（标记在 HTML，绘制函数在 JS）
    assert "<svg" in text and "lineChart" in text and "barChart" in text


def test_dashboard_has_six_tabs_and_bilingual_i18n(isolated_db):
    """Arrange/Act: 解析看板。Assert: 6 页签齐全、CN/EN 字典存在且 key 集合一致、页签文案双语覆盖。"""
    text = _html()
    for tab in SIX_TABS:
        assert f'data-tab="{tab}"' in text, f"缺页签 {tab}"
        assert f'id="tab-{tab}"' in text, f"缺页签区块 {tab}"

    # i18n 字典在 JS 里（拆文件后不在 HTML 外壳中）
    js = _js()
    zh_part = js.split("zh: {", 1)[1].split("en: {", 1)[0]
    en_part = js.split("en: {", 1)[1].split("};", 1)[0]
    zh_keys = set(re.findall(r"(\w+)\s*:\s*\"", zh_part))
    en_keys = set(re.findall(r"(\w+)\s*:\s*\"", en_part))
    assert zh_keys == en_keys, "CN/EN 字典 key 必须完全一致"
    for key in TAB_KEYS:
        assert key in zh_keys and key in en_keys

    # 页面实际引用的 data-i18n key 必须在两语种都存在
    used = set(re.findall(r'data-i18n(?:-ph)?="(\w+)"', text))
    assert used
    assert used.issubset(zh_keys) and used.issubset(en_keys)


def test_dashboard_has_no_hardcoded_mock_data(isolated_db):
    """Arrange/Act: 读取看板 JS。Assert: 数据全部来自真实 /api，无 mock/fake 硬编码数据。"""
    text = _js().lower()
    for marker in ("mock", "fake_data", "dummy", "math.random"):
        assert marker not in text, f"看板不得含 mock 数据标记: {marker}"
    for endpoint in ("/api/latest", "/api/hourly", "/api/daily",
                     "/api/manual", "/api/report/export", "/api/mode"):
        assert endpoint in text, f"看板应读取真实 API: {endpoint}"
    # 周/月报表按 kind 动态拼接成 /api/weekly、/api/monthly，仍是真实 API
    assert '"/api/" + kind' in text, "周/月报表应经 /api/{kind} 读取真实数据"
    # 告警配置区（批次 4-4）的三个入口同样是真实 API
    for endpoint in ("/api/alert/rules", "/api/alert/state", "/api/alert/test"):
        assert endpoint in text, f"告警区应读取真实 API: {endpoint}"


def test_dashboard_alert_region_is_wired_and_shows_relative_heartbeat(isolated_db):
    """批次 4-4：告警配置区在「配置」页签内、四个入口都接线、心跳是相对量。

    这一区最容易犯的三种错，各自长什么样：
      · **加了按钮没接线**——点了没反应，控制台不报任何错，只有人点过才知道；
      · **心跳写成裸时间戳**——`1767229215` 要人自己减一次才知道是刚才还是十分钟前，
        而现场不会算，**偏偏那正是「看起来一切正常」的那段区间**；
      · **心跳定时器在离开页签时没停**——后台养一个没人看的 interval，
        表现是「切走很久回来，数字是旧的但还在跳」。
    """
    html = _html()  # ① 是结构断言
    js = _js()  # ②③④⑤ 是行为断言

    # ① 区域位置：必须在 tab-config 区块内（不新增第 7 个页签）
    config_start = html.index('id="tab-config"')
    next_section = html.find('<section class="tab"', config_start)
    region = html[config_start:next_section if next_section != -1 else len(html)]
    for node_id in ("alertRuleTable", "alertHeartbeat", "alertChannel", "alertBanner"):
        assert f'id="{node_id}"' in region, f"告警区的 {node_id} 必须落在「配置」页签内"

    # ② 四个入口都接到函数上（不是只画了按钮）
    for pair in (("alertRefresh", "loadAlertConfig"), ("alertTest", "testAlert"),
                 ("alertSave", "saveAlertRule"), ("alertNew", "buildAlertForm")):
        button_id, handler = pair
        # 用 [^\n]* 而不是 [^;]*：处理器体内可以有分号（`{ a(); b(); }`），
        # 按分号截断会把「接了线但写了两个语句」的按钮判成没接线——假红。
        assert re.search(rf'\$\("{button_id}"\)\.onclick\s*=[^\n]*{handler}', js), (
            f"{button_id} 没有接到 {handler} 上——按钮画了但点了没反应"
        )

    # ③ 心跳必须是相对量。判据落在**渲染函数体内 textContent 的右侧**，不看变量名：
    #    第一版写成「全文不得出现 last_evaluated_at」，而那是**后端字段名**，
    #    前端 state 里叫 alertLastEval —— 那条断言永远不会红（变异测试实测：改成
    #    裸时间戳后它照样通过）。一条不会红的断言比没有断言更坏，因为它占着位置。
    heart_match = re.search(r"function renderAlertHeartbeat\(\)\s*\{(.*?)\n\}", js, re.S)
    assert heart_match, "找不到 renderAlertHeartbeat 函数体"
    heart_body = heart_match.group(1)
    assigns = re.findall(r"textContent\s*=\s*([^;]+);", heart_body)
    assert assigns, "renderAlertHeartbeat 应该给 textContent 赋值"
    assert any("ageText" in expr for expr in assigns), (
        "心跳必须显示相对量（ageText：「12 秒前」），不能是裸时间戳——"
        "现场不会自己把 1767229215 换算成「刚刚」"
    )
    assert not any("alertLastEval" in expr for expr in assigns), (
        "textContent 不得直接写 alertLastEval：那是秒级时间戳，不是给人看的"
    )
    assert "fresh_seconds" in heart_body and "fresh_minutes" in heart_body, (
        "相对量要复用已有的 fresh_seconds / fresh_minutes，不要再造一套「N 秒前」文案"
    )

    # ④ 心跳定时器：config 分支启动，非 config 分支必须停
    # 参数表允许有第二参（路由加了 `opts`）。这里守的是"函数体里有没有那两个分支"，
    # 把签名写死会让一次纯签名的改动把这条守卫打成红——那不是它要检查的东西。
    switch_match = re.search(r"function switchTab\(name[^)]*\)\s*\{(.*?)\n\}", js, re.S)
    assert switch_match, "找不到 switchTab 函数体"
    switch_body = switch_match.group(1)
    assert "startAlertHeart()" in switch_body, "切到「配置」应启动心跳重算"
    assert "stopAlertHeart()" in switch_body, (
        "离开「配置」必须停掉心跳定时器，否则后台一直跑一个没人看的 interval"
    )
    # 条件与调用之间允许有别的语句（同一行内），否则「先起心跳再加载」这种
    # 完全正确的写法会被判成没接线。
    assert re.search(r'name === "config"\)[^\n]*loadAlertConfig\(\)', switch_body), (
        "切到「配置」应加载告警规则"
    )
    # ⑤ 告警区**不得**进自动刷新：那会冲掉用户填了一半的表单
    dash_branch = re.search(r'if \(name === "dashboard"\)\s*\{([^}]*)\}', switch_body)
    assert dash_branch is not None
    assert "loadAlertConfig" not in dash_branch.group(1), (
        "自动刷新不得覆盖告警配置区——那里有用户正在填、还没保存的表单"
    )


def test_pyinstaller_spec_has_datas_and_hiddenimports(isolated_db):
    """Arrange/Act: 读取 spec。Assert: datas 含 schema.sql+看板三件、hiddenimports、onedir COLLECT。"""
    spec = (SRC_ROOT / "energy-ems.spec").read_text(encoding="utf-8")
    assert "schema.sql" in spec
    # 看板拆三件后缺一即白屏：HTML 能开，但脚本/样式 404 只打在控制台。
    for asset in ("dashboard/index.html", "dashboard/app.js", "dashboard/app.css"):
        assert asset in spec, f"spec 的 datas 漏了 {asset}（打包后表现为白屏）"
    assert "hiddenimports" in spec
    for dep in ("openpyxl", "reportlab", "serial"):
        assert dep in spec, f"hiddenimports 应含 {dep}"
    assert "COLLECT(" in spec and "exclude_binaries=True" in spec, "必须为 onedir 打包"


def test_build_bat_launches_onedir_exe(isolated_db):
    """Arrange/Act: 读取 bat。Assert: 双击启动 onedir exe 并设工作目录为 exe 所在。"""
    bat = (SRC_ROOT / "build_win11.bat").read_text(encoding="utf-8")
    assert "energy_ems.exe" in bat
    assert "cd /d" in bat
    assert re.search(r"start\s+\"Energy EMS\"", bat)
    assert "ERROR" in bat  # 有找不到 exe 的兜底提示


def test_github_actions_produces_win11_artifact(isolated_db):
    """Arrange/Act: 读取 workflow。Assert: windows-latest runner + PyInstaller + artifact 名含版本标识。"""
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    assert "runs-on: windows-latest" in yml
    assert "pyinstaller energy-ems.spec" in yml
    # 资产名必须含 tag：同一天发布多个补丁版本时不能再撞名（P2-5）
    # QECS 2.0 起产物改名 qecs-v<tag>-win11-x64.zip（README 的下载指引同步改了）
    assert 'qecs-$tag-win11-x64.zip' in yml
    assert "upload-artifact" in yml
    assert "artifact" in yml.lower()


def test_release_package_carries_licenses_and_checksum(isolated_db):
    """发布合规：zip 内必须有 Apache-2.0 许可、NOTICE 与第三方声明，且产出 SHA256 校验文件。"""
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    assert "licenses" in yml and "LICENSE" in yml
    # Apache-2.0 §4(d)：再分发时必须随附 NOTICE，缺了就是静默违规
    assert "^licenses/NOTICE$" in yml, "Apache-2.0 第 4 节 d 项要求随附 NOTICE，校验清单必须包含它"
    assert "THIRD_PARTY_NOTICES.md" in yml
    assert "Get-FileHash" in yml and ".sha256" in yml
    assert "release_notes.py" in yml, "Release 正文必须按 tag 生成，不再用通用说明"


def test_checksum_file_uses_lf_endings(isolated_db):
    """`.sha256` 必须 LF 结尾。

    Windows runner 上 `Set-Content` 会写成 CRLF，`sha256sum -c` / `shasum -c` 把行尾的
    `\\r` 当成文件名的一部分，去找一个叫 "xxx.zip\\r" 的文件并报 `FAILED open or read`。
    校验值本身是对的，但用户会以为包损坏（v0.1.6 的 release 资产就踩了这个坑）。
    """
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    # 行尾必须显式写 `n（LF），而不是交给 Set-Content 按平台补行尾
    assert "$hash  $zip`n" in yml, "校验值必须显式写 LF 行尾"
    assert "WriteAllText" in yml, "需用 WriteAllText 控制行尾，避免平台默认 CRLF"
    assert 'Set-Content "$zip.sha256"' not in yml, "Set-Content 在 Windows 上会写成 CRLF"
    # 还要有运行时自检：写成 CRLF 时 WriteAllText 不会报错，只有回读字节才能发现
    assert "ReadAllBytes" in yml and "-contains 13" in yml, "必须有 CR 自检，否则 CRLF 会静默通过"


def test_release_step_is_tag_gated_and_uses_ref_name(isolated_db):
    """Arrange/Act: 读取 workflow 原文。Assert: release 仅由 v* tag 门控、版本号取自 ref_name、无硬编码版本。"""
    # Arrange：以 utf-8 读入 workflow 全文
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")

    # Act & Assert：锁死四点契约，防止修复被回退
    # 1) step 级门控：只有打 v* tag 才发布，push 主干只产出 artifact
    assert "if: startsWith(github.ref, 'refs/tags/v')" in yml, "release 必须由 v* tag 门控"
    # 2) 版本号取自触发本次运行的 tag，不再硬编码
    assert "tag_name: ${{ github.ref_name }}" in yml, "tag_name 必须取 github.ref_name"
    # 3) 不得存在硬编码版本串（任一旧版本回退都要被拦下）
    assert "v0.1.0" not in yml, "workflow 不得硬编码 v0.1.0"
    assert "v1.0.0" not in yml, "workflow 不得硬编码 v1.0.0"
    # 4) 同一 tag 重跑时可覆盖已有 asset，避免发布失败
    assert "overwrite_files: true" in yml, "需允许覆盖同名 release asset"


def test_workflow_actions_are_pinned_to_commit_sha(isolated_db):
    """供应链：workflow 里每个 uses 都必须按 40 位 commit SHA 固定，并保留 `# vX` 可读注释。

    发布 job 持有 contents: write，若引用可移动的 tag（如 actions/checkout@v4），
    上游一旦重打 tag，未经审阅的代码即可拿到本仓库写权限。Dependabot 能识别这种写法
    并自动提升级 PR，因此固定 SHA 不牺牲可维护性。
    """
    # Arrange：收齐三个 workflow 原文
    workflow_dir = SRC_ROOT / ".github" / "workflows"
    files = sorted(workflow_dir.glob("*.yml"))
    assert files, "必须存在 workflow 文件"

    pinned = re.compile(r"^uses:\s*([\w.-]+/[\w./-]+)@([0-9a-f]{40})\s*(#\s*v\S+)?\s*$")

    # Act & Assert：逐行核对，任何一个 tag 引用都要被拦下
    for path in files:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if not stripped.startswith("uses:"):
                continue
            match = pinned.match(stripped)
            assert match, f"{path.name}:{lineno} 未按 commit SHA 固定: {stripped}"
            assert match.group(3), f"{path.name}:{lineno} 缺少 `# vX` 注释，后续无法判断版本: {stripped}"


def test_package_verifier_handles_pyinstaller_onedir_layout(isolated_db):
    """发布包清单校验必须认 PyInstaller 6 的 onedir 布局（数据文件在 `_internal/`）。

    实测 v0.1.3 的 zip：`energy_ems.exe` 在根，而 `schema.sql`、`dashboard/index.html`
    在 `_internal/` 下。此前校验写死根路径，第一次跑就必然失败。
    同时确认依赖自带的 `*.dist-info/licenses/LICENSE` 不能冒充我们的项目许可。
    """
    import re as _re

    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    block = yml.split("$required = @(", 1)[1].split(")", 1)[0]
    patterns = _re.findall(r"'([^']+)'", block)
    assert patterns, "校验步骤必须列出必需条目"

    def missing(entries: list[str]) -> list[str]:
        return [
            pattern for pattern in patterns
            if not any(_re.search(pattern, entry) for entry in entries)
        ]

    # PyInstaller 6 onedir：exe 在根，资源在 _internal/
    onedir_new = [
        "energy_ems.exe",
        "_internal/schema.sql",
        "_internal/dashboard/index.html",
        "_internal/dashboard/app.js",
        "_internal/dashboard/app.css",
        "licenses/LICENSE",
        "licenses/NOTICE",
        "licenses/THIRD_PARTY_NOTICES.md",
        "build_win11.bat",
    ]
    assert missing(onedir_new) == [], f"onedir 布局应全部通过：{missing(onedir_new)}"

    # 老布局（资源平铺在根）也要继续认
    onedir_old = [
        "energy_ems.exe",
        "schema.sql",
        "dashboard/index.html",
        "dashboard/app.js",
        "dashboard/app.css",
        "licenses/LICENSE",
        "licenses/NOTICE",
        "licenses/THIRD_PARTY_NOTICES.md",
    ]
    assert missing(onedir_old) == [], f"平铺布局应全部通过：{missing(onedir_old)}"

    # 依赖自带的许可不能替代我们的顶层 licenses/
    fake = [
        "energy_ems.exe",
        "_internal/schema.sql",
        "_internal/dashboard/index.html",
        "_internal/pydantic-2.14.4.dist-info/licenses/LICENSE",
    ]
    lacking = missing(fake)
    assert any(pattern.startswith("^licenses/LICENSE") for pattern in lacking), \
        "缺少顶层许可必须被拦下，不能靠 dist-info 里的 LICENSE 蒙过去"
    assert any("THIRD_PARTY" in pattern for pattern in lacking), "第三方声明缺失也要被拦下"


def test_readme_deploy_covers_mode_switch_backup_vcredist(isolated_db):
    """Arrange/Act: 读取部署说明。Assert: 覆盖启动/模式切换/备份/VC++ 运行库。"""
    readme = (SRC_ROOT / "README_DEPLOY.md").read_text(encoding="utf-8")
    lowered = readme.lower()
    assert "simulate" in lowered and "live" in lowered
    assert any(k in lowered for k in ("backup", "备份", ".db"))
    assert any(k in lowered for k in ("vc_redist", "vc++", "visual c++", "运行库"))


def test_workflow_smoke_tests_packaged_exe(isolated_db):
    """Arrange/Act: 读取构建工作流。Assert: 打包后必须真跑 exe 打 /healthz。

    v0.1.7 的教训：只做「压缩包里有 exe」的静态校验，编译绿灯却双击闪退
    （uvicorn 找不到 main 模块）。构建流程必须包含一次真实启动验证。
    """
    yml = (SRC_ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    assert "Smoke test packaged exe" in yml, "缺少 exe 实跑冒烟步骤"
    assert "/healthz" in yml, "冒烟步骤必须真的请求 /healthz"
    assert "Start-Process" in yml, "冒烟步骤必须实际启动 exe"
    assert "HasExited" in yml and "ExitCode" in yml, "必须捕获「启动即退出」并把退出码带进报错"


def test_docs_use_local_swagger_assets(isolated_db):
    """`/docs` 必须完全离线：不能出现 CDN 域名，且本地资源确实存在且非空。

    工控机现场通常断网，`get_swagger_ui_html` 默认的 jsdelivr 地址会让文档页变成
    空白——这与「解压即用、零外部依赖」的定位直接冲突。
    """
    source = (SRC_ROOT / "main.py").read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net" not in source, "main.py 不得引用 CDN"
    assert "/vendor/swagger-ui/swagger-ui-bundle.js" in source
    assert "/vendor/swagger-ui/swagger-ui.css" in source
    # favicon 也走本地/占位，否则仍是一条第必然失败的外部请求
    assert "swagger_favicon_url" in source

    for name, min_size in (("swagger-ui-bundle.js", 500_000), ("swagger-ui.css", 50_000)):
        path = SRC_ROOT / "dashboard" / "vendor" / "swagger-ui" / name
        assert path.is_file(), f"缺少本地 Swagger 资源 {name}"
        assert path.stat().st_size >= min_size, f"{name} 疑似下载不完整（{path.stat().st_size} 字节）"

    spec = (SRC_ROOT / "energy-ems.spec").read_text(encoding="utf-8")
    assert "dashboard/vendor/swagger-ui" in spec, "PyInstaller 必须把离线文档资源打进包"


def test_docs_response_points_to_local_assets(isolated_db):
    """真正渲染出来的 HTML 里也必须是本地地址（改参数不等于改行为）。"""
    import main
    from helpers import run

    response = run(main.swagger_docs())
    body = response.body.decode("utf-8")
    assert "/vendor/swagger-ui/swagger-ui-bundle.js" in body
    assert "/vendor/swagger-ui/swagger-ui.css" in body
    assert "cdn.jsdelivr.net" not in body


def test_app_version_matches_changelog_top_entry(isolated_db):
    """`settings.APP_VERSION` 必须与 CHANGELOG 顶部那个版本号一致。

    为什么需要这条：这两个地方是**分别手改**的，很容易只改一处。
    而漂移的后果不是报错，是**两个都自称正确的版本**：
      · `APP_VERSION` 进 `/openapi.json` 的 `version`、也进看板与日志；
      · git tag 进 exe 文件属性（CI 用 `make_version_info.py --version <tag>` 生成）。
    现场排查时如果这一个是 `2.0.0`、那一个是 `0.2.0`，就不知道该信哪个，
    而「不知道该信哪个」比「版本号写错了」更难处理。

    这条**不校验 tag**：本地没有 tag 时无从比较，而 CI 里 `APP_VERSION`
    与 tag 的一致性由发布流程保证（tag 是从同一个提交打的）。这里只守住
    仓库内两个手写处不打架——那是唯一能在本地发现的部分。
    """
    import re as _re

    import settings

    changelog = (SRC_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # 顶部第一个 `## [x.y.z]` 就是当前版本；后面的历史条目不算。
    match = _re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, _re.MULTILINE)
    assert match, "CHANGELOG 顶部找不到形如 `## [2.0.0]` 的版本标题"
    top = match.group(1)
    assert settings.APP_VERSION == top, (
        f"版本号不一致：settings.APP_VERSION={settings.APP_VERSION!r}，"
        f"CHANGELOG 顶部={top!r}。\n"
        "两处必须同批改——它们分别进 API 的 version 字段与 exe 文件属性，"
        "漂移后现场会看到两个都自称正确的版本号。"
    )


def test_reduced_motion_media_query_disables_animations_and_transitions():
    """B5-1：`dashboard/app.css` 必须响应 `prefers-reduced-motion: reduce` 并停掉动效。"""
    import re as _re

    css = (SRC_ROOT / "dashboard" / "app.css").read_text(encoding="utf-8")
    css_no_comments = _re.sub(r"/\*.*?\*/", "", css, flags=_re.S)
    m = _re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{", css_no_comments)
    assert m, "dashboard/app.css 缺少 `@media (prefers-reduced-motion: reduce)` 规则块"
    depth = 0
    end = m.end() - 1
    for idx in range(m.end() - 1, len(css_no_comments)):
        ch = css_no_comments[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = idx
                break
    block = css_no_comments[m.end():end]
    assert "animation: none" in block, "prefers-reduced-motion 块内未停用 animation"
    assert "transition: none" in block, "prefers-reduced-motion 块内未停用 transition"


def test_table_empty_states_are_instructional_and_bilingual():
    """B5-2：表格空态不得退回硬编码「暂无…」，须通过 emptyRow + 中英双语指引下一步操作。"""
    import re as _re

    js = (SRC_ROOT / "dashboard" / "app.js").read_text(encoding="utf-8")
    for bare in ("暂无控制记录", "暂无批次记录", "当前无活跃告警状态"):
        assert bare not in js, f"dashboard/app.js 仍残留硬编码纯文字空态：{bare}"
    assert "function emptyRow(" in js
    # 所有 emptyRow(...) 引用的 key 必须同时存在于 I18N.zh 与 I18N.en
    zh_m = _re.search(r"zh:\s*\{(.*?)\n  \},", js, flags=_re.S)
    en_m = _re.search(r"en:\s*\{(.*?)\n  \}\n\};", js, flags=_re.S)
    assert zh_m and en_m, "无法定位 I18N.zh / I18N.en 块"
    zh_keys = set(_re.findall(r'(\w+)\s*:\s*"', zh_m.group(1)))
    en_keys = set(_re.findall(r'(\w+)\s*:\s*"', en_m.group(1)))
    assert zh_keys == en_keys, f"I18N.zh 与 I18N.en key 不一致：{zh_keys ^ en_keys}"
    for key in (
        "empty_ctrl_title", "empty_ctrl_hint",
        "empty_batch_title", "empty_batch_hint",
        "empty_alert_state_title", "empty_alert_state_hint",
        "alert_no_rules", "alert_no_rules_hint",
        "empty_latest_title", "empty_latest_hint",
        "empty_cfg_title", "empty_cfg_hint",
        "empty_report_title", "empty_report_hint",
        "empty_manual_title", "empty_manual_hint",
        "empty_events_title", "empty_events_hint",
    ):
        assert key in zh_keys, f"缺少双语空态 key：{key}"


def test_no_side_tab_thick_border_left():
    """B5-3：清 side-tab AI-tell，样式表不得再使用左侧粗色条（border-left >= 2px）。"""
    import re as _re

    css = (SRC_ROOT / "dashboard" / "app.css").read_text(encoding="utf-8")
    css_no_comments = _re.sub(r"/\*.*?\*/", "", css, flags=_re.S)
    hits = _re.findall(r"border-left\s*:\s*[2-9]\d*px[^;]*", css_no_comments)
    assert not hits, f"dashboard/app.css 仍存在左侧粗色条：{hits}"


def test_board_mode_has_burn_in_pixel_shift():
    """B5-4：大屏模式须包含低频 1px 防烧屏微移，且仅作用于 data-board=\"1\"。"""
    css = (SRC_ROOT / "dashboard" / "app.css").read_text(encoding="utf-8")
    assert "@keyframes board-shift" in css
    assert 'html[data-board="1"] .app' in css
    assert "board-shift" in css and "steps(1)" in css


def test_tables_wrap_long_names_without_overflow():
    """B5-5：表格必须启用 table-layout: fixed 与 overflow-wrap: anywhere，防止超长中文名称撑破表格。"""
    import re as _re

    css = (SRC_ROOT / "dashboard" / "app.css").read_text(encoding="utf-8")
    css_no_comments = _re.sub(r"/\*.*?\*/", "", css, flags=_re.S)
    assert _re.search(r"table\s*\{[^}]*table-layout\s*:\s*fixed", css_no_comments)
    assert _re.search(r"th,\s*td\s*\{[^}]*overflow-wrap\s*:\s*anywhere", css_no_comments)
    assert _re.search(r"#tab-workbench\s+table\s*\{[^}]*table-layout\s*:\s*fixed", css_no_comments)
    assert _re.search(
        r"#tab-workbench\s+th,\s*#tab-workbench\s+td\s*\{[^}]*overflow-wrap\s*:\s*anywhere",
        css_no_comments,
    )


def test_button_four_states_and_wcag_aa_contrast():
    """B5-6：主按钮须具备 hover/focus-visible/active/disabled 四态，且 6 组主配色满足 WCAG AA (>= 4.5:1)。"""
    import re as _re

    css = (SRC_ROOT / "dashboard" / "app.css").read_text(encoding="utf-8")
    css_no_comments = _re.sub(r"/\*.*?\*/", "", css, flags=_re.S)
    assert "button.primary:hover" in css_no_comments
    assert _re.search(r"button:focus-visible\s*\{[^}]*outline\s*:", css_no_comments)
    assert "button:active" in css_no_comments
    assert _re.search(r":disabled\s*\{[^}]*cursor\s*:\s*not-allowed", css_no_comments)

    def _lum(hex_c: str) -> float:
        h = hex_c.lstrip("#")
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def _cr(a: str, b: str) -> float:
        la, lb = _lum(a), _lum(b)
        return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)

    def _tokens(block: str) -> dict[str, str]:
        return dict(_re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})", block))

    root_m = _re.search(r":root\s*\{([^}]*)\}", css_no_comments)
    dark_m = _re.search(r'html\[data-theme="dark"\]\s*\{([^}]*)\}', css_no_comments)
    assert root_m and dark_m
    light = _tokens(root_m.group(1))
    dark = _tokens(dark_m.group(1))

    for theme_name, tok in (("light", light), ("dark", dark)):
        for fg_k, bg_k in (
            ("--ink", "--bg"),
            ("--ink-2", "--surface"),
            ("--muted", "--surface"),
            ("--on-brand", "--brand"),
            ("--on-err", "--err"),
        ):
            ratio = _cr(tok[fg_k], tok[bg_k])
            assert ratio >= 4.5, f"{theme_name} {fg_k}({tok[fg_k]}) on {bg_k}({tok[bg_k]}) = {ratio:.2f}:1 < 4.5:1"
    # light #fff on --ok
    assert _cr("#ffffff", light["--ok"]) >= 4.5
