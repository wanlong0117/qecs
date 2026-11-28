# 交接文档 · energy-ems v0.2.0

> 写给下一次接手的人（很可能是几小时后的你自己）。
> **本文所有数字都是我在这台 macOS 上实测的，不是推的。** 凡是我没验过的，都标了「未验证」。
>
> 生成时间：2026-11-28　源机器：macOS
>
> **HEAD 请自己看 `git log --oneline -1`，本文不写死 hash。**
> 写死的 hash 一定过期——本文第一次提交时它就从 `a23157c` 变成了 `6b824ba`，
> 而「提交文档」这个动作本身就会改 HEAD。

---

## 0. 一句话状态

**v0.2.0 的五个批次全部做完了，603 条测试全绿，375px 移动端已在浏览器里实测通过。**
剩下三件事都卡在「必须有 Windows」或「必须由你决定」上。

---

## 1. ⚠️ 先读这一节：你的代码还没进 GitHub

```
分支 feat/v0.2.0 ── 从未推送 ── 没有 upstream
比 origin/main 领先近 100 个 commit（其中十来条是 v0.2.0 的批次提交）
```

> 具体条数用 `git log --oneline origin/main..HEAD | wc -l`（PowerShell：
> `(git log --oneline origin/main..HEAD).Count`）自己数。**这里不写死数字**，
> 因为每提交一次它就变——本文第一次提交时就变了。

**这意味着：**

- 在这台 Windows 电脑上 `git clone` 仓库，**只会拿到 v0.1.10 的代码，v0.2.0 一行都不在**
- 全部 v0.2.0 的 commit 目前只存在于两处：这台 mac 的磁盘，和你手上那份桌面副本
- 桌面副本是完整 git 仓库（`git fsck` 无输出，HEAD 与源一致），**它是目前唯一的异地副本**

**所以在做任何其他事之前，先把分支推上去：**

```powershell
cd <你解压/拷贝出来的目录>
git remote -v                     # 应看到 origin 指向你的 GitHub 仓库
git log --oneline -1              # 应看到 docs(v0.2.0): 交接文档——...
git log --oneline origin/main..HEAD | measure -Line   # 应有一百以内但不为 0 的条数
git push -u origin feat/v0.2.0
```

**判据**：`git push` 成功且 `git branch -vv` 里出现 `[origin/feat/v0.2.0]`。
**不用记具体 hash**：你会看到的最新一条就是本文件那次提交（message 以 `docs(v0.2.0): 交接文档` 开头）。
**失败怎么办**：如果是网络问题，仓库配的 remote 是 `https://gh-proxy.com/https://github.com/...`（走代理）。
在国内网络下这个前缀通常是必须的，别去掉。

> 如果桌面副本在 U 盘/移动硬盘上，**先复制到本地磁盘再操作**。
> 直接在移动盘上跑 git 和 pytest 会慢到没法工作，而且 Windows 对 FAT32 的支持会让 git 报奇怪的错。

---

## 2. 我做完的和没做的（按证据强度分）

| 事项 | 状态 | 证据强度 |
|---|---|---|
| 批次 1~3（日志/v11/Token/告警/单位解耦） | 完成 | 603 条测试实测通过 |
| 批次 4-1~4-4（刷新/移动端/告警配置区） | 完成 | 同上 + 375px 浏览器实测 12 项 |
| 批次 5（Windows 服务化） | **代码完成，未在 Windows 跑过** | 只有静态断言 |
| 控件盒快照改机器生成 | 完成，摘掉最后一条 xfail | 机器输出与手抄表 20 条逐值一致 |
| Windows 真机验证 | **未做** | —— |
| `WINSW_SHA256` 填写 | **未做**（我拒绝编造哈希） | —— |
| CI 打包链路跑通 | **未做**（四个闭环缺口刚修，一次没跑） | —— |
| 三处分发渠道（桌面/NAS/夸克） | **未做** | —— |

---

## 3. 第一步：Windows 环境准备

### 3.1 装 Python

要 **3.11 或更高**，建议 3.12/3.13 x64。

```powershell
py -3.13 --version      # 或 python --version
```

> ⚠️ 别用 Microsoft Store 版的 Python——它的路径在 `WindowsApps` 下，权限受限，
> PyInstaller 打出来的包会有莫名其妙的问题。用 python.org 的安装包，
> 安装时勾上 **Add python.exe to PATH**。

### 3.2 建虚拟环境并装依赖

```powershell
cd <项目目录>
py -3.13 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt      # 含运行时 + 测试依赖
```

> **打包时才需要** `pip install -r requirements-build.txt`（里面有 PyInstaller）。
> 日常跑测试不用装它，能省几分钟。

### 3.3 跑一遍测试确认地基是好的

```powershell
python -m pytest -q
```

**判据**：`603 passed`，零 failed / 零 xfailed / 零 skipped，耗时 15 秒左右。

**如果不是 603**：先别往下走，把实际数字和失败信息记下来。
这个数字是我在 macOS 上实测的；Windows 上如果有差异，最可能是路径分隔符或换行符导致，那种错会直接报出来，不会静默。

---

## 4. 三件必须做的事（按顺序，每件都有判据）

### 4.1 推送分支（见 §1，最优先）

### 4.2 填 `WINSW_SHA256`

`scripts/fetch_winsw.py` 里那个常量是**空字符串**。这是刻意的：写一个没核实过的哈希，
比不写更坏——它会让脚本看起来「已经配好了」，实际把校验换成了一个恒真的比较。

**空着时脚本会拒绝执行**（不是跳过校验，是 `SystemExit(1)`）。

操作：

```powershell
# 1) 临时绕过校验，手工下载一次（这一步会失败，正常）
#    脚本设计如此：未填哈希就拒绝下载。所以先手工拿文件：
#    浏览器打开 https://github.com/winsw/winsw/releases/tag/v2.12.0
#    下载 WinSW-x64.exe，放到 scripts\windows\WinSW.exe

# 2) 算哈希
python scripts/fetch_winsw.py --print-hash
# 输出形如：3f7a...（64 位小写十六进制）

# 3) 核对来源。至少做到：确认下载页面 URL 是 github.com/winsw/winsw 官方 release，
#    版本号与文件里的 WINSW_VERSION（v2.12.0）一致。
#    Windows 上还可以右键 exe → 属性 → 数字签名，看签发者。

# 4) 把哈希填进 scripts/fetch_winsw.py 的 WINSW_SHA256 常量（第 49 行附近）

# 5) 验证
python scripts/fetch_winsw.py --check
```

**判据**：`--check` 打印 `SHA-256 校验通过：WinSW.exe (v2.12.0)` 且退出码 0。

> **不要跳过第 3 步。** 这个哈希的全部意义是「确认拿到的二进制就是它应该有的那个」。
> 从非官方地址下载再自己算哈希，等于给一个陌生文件发身份证。

### 4.3 跑 CI 打包

```powershell
git push -u origin feat/v0.2.0        # 已完成的话跳过
```

**注意：推 `feat/v0.2.0` 不会触发构建。** workflow 的触发条件只有三种：

```yaml
on:
  workflow_dispatch:          # 手动触发 ← 用这个
  push:
    branches: [main, master]
    tags: ["v*"]              # 打 tag 也会触发
```

**第一次建议用 `workflow_dispatch`**，因为还没跑通过，不想污染 tag 历史：

1. 打开 GitHub → Actions → 左侧选 `Build Windows x64 (Win11 onedir)`
2. 右侧 `Run workflow` → 选分支 `feat/v0.2.0` → 绿色按钮
3. 等约 5-10 分钟

**判据**：全部 15 步绿，最后产出 `energy-ems-dev-<sha>-win11-x64.zip` + `.sha256`。

**这一步最可能挂在哪里**（按我的判断排序）：

| 步骤 | 风险 | 原因 |
|---|---|---|
| `Fetch and verify WinSW` | 高 | `WINSW_SHA256` 没填 → 直接 `SystemExit(1)`。**这是预期的第一次红** |
| `Assemble release folder` | 中 | 我新加了 `upgrade-service.bat` 与 `WinSW.exe` 到必查清单，路径拼错就 throw |
| `Verify package contents` | 中 | 新加的 `^scripts/windows/WinSW\.exe$` 用了 `^` 锚定，若组装阶段放错层级会红 |
| `Build onedir package` | 低 | spec 里 WinSW 是条件追加，文件在就会打进 `_internal/` |
| `Smoke test packaged exe` | 低 | 这一步要起 exe 打 `/healthz`，流程没动过 |

---

## 5. Windows 真机验证清单（这件事只有你能做）

**为什么必须做**：所有 `.bat` 我只在 macOS 上进过静态断言（纯 ASCII、步骤顺序、错误码唯一、提权命令含 `-PassThru`）。**一次都没在 cmd.exe 里执行过。** PyInstaller 不能交叉编译，mac 上打不出 Windows 包。

按这个顺序做，每步都有明确判据：

### 5.1 全新安装

```cmd
:: 解压 CI 产出的 zip 到某个目录，比如 D:\test\energy-ems
:: 然后双击（不用右键，脚本会自己提权）
scripts\windows\install-service.bat
```

**判据**：
- `services.msc` 里出现 `Energy EMS`，启动类型「自动（延迟启动）」
- 浏览器 `http://127.0.0.1:8000/` 能打开
- `logs\ems-YYYYMMDD.log` 有内容（**不是** `service-*.log`——那个口径已经废弃）

**可能踩的坑**：
- 若报 `E02 WinSW.exe not found` → 包不完整，`WinSW.exe` 没进 zip。回去看 CI 的 `Verify package contents` 是不是绿的
- 若报 `E06` 且日志里是 `unable to open database file` → 装到了 `C:\Program Files\` 下，见 §5.4

### 5.2 静默安装

```cmd
scripts\windows\install-service.bat /quiet
echo ExitCode=%ERRORLEVEL%
```

**判据**：`ExitCode=0`，且全程无任何交互弹窗（UAC 除外）。

**这条最容易出问题**：我专门用断言锁了「提权重入必须 `-PassThru` + `exit $p.ExitCode`」，
因为 `Start-Process -Wait` 单独用时返回的是 PowerShell 自己的退出码——不带 `-PassThru` 时，
成功的静默安装会被报成失败，然后升级脚本会回滚一个本来装好的版本。
**如果这里拿到非 0 但服务其实是好的，就是这个 bug 复现了**，告诉我。

### 5.3 升级

```cmd
:: 假设你另外解压了一份新版本到 D:\test\new
scripts\windows\upgrade-service.bat /src:D:\test\new
```

或者在新版本目录里直接跑（默认 `--src` 是脚本自己所在目录）：

```cmd
cd /d D:\test\new\scripts\windows
upgrade-service.bat
```

**判据**：
- 五步全过：停服务 → 备份 → 替换 → 启动 → 探活
- `backup\upgrade-<时间戳>\` 里有 `energy.db` 和 `config.json`
- 再跑一次**同一天**，应生成第二个不同名的目录（不能覆盖第一次的备份）

**可能踩的坑**：
- `E31`：`sc query energy-ems` 没到 STOPPED。注意服务 id 是 `energy-ems`，**不是** `energy-ems-service`（后者只是 WinSW 副本的文件名）
- `E33`：复制失败。多半是服务没真正停，`energy_ems.exe` 还锁着

### 5.4 装到 Program Files 的场景（最容易漏的一条）

```cmd
:: 1) 装到受保护目录
::    把整个包放到 C:\Program Files\Energy EMS\
:: 2) 先不设 EMS_DATA_DIR，故意让它失败，看提示对不对
scripts\windows\install-service.bat
```

**判据**：服务起不来，且 `logs\ems-*.log`（或 Windows 事件日志）里能看到
**「数据目录不可写：... 请改用 ... EMS_DATA_DIR ... ProgramData\EnergyEMS」** 这句提示。

> 这句提示是这次新加的（`main.py: _check_data_dir()`），**从没在 Windows 上触发过**。
> 它存在的理由：现场原来只能看到 `unable to open database file`，看不出是权限问题。

然后修好：

```cmd
:: 3) 编辑 scripts\windows\energy-ems-service.xml，取消这一行的注释：
::    <env name="EMS_DATA_DIR" value="%ProgramData%\EnergyEMS"/>
:: 4) 重启服务
net stop energy-ems && net start energy-ems
```

**判据**：服务起来，`C:\ProgramData\EnergyEMS\energy.db` 被创建。

> ⚠️ 验证一下**不要**把库放网络共享——服务账号是 LocalSystem，看不到映射盘。
> 这条我只写进了文档，没实测过。若你有共享盘，可以顺手验一下症状是不是
> 「手工双击能跑、装成服务就找不到库」。

### 5.5 卸载

```cmd
scripts\windows\uninstall-service.bat
```

**判据**：`services.msc` 里 `Energy EMS` 消失，`energy.db` 与 `logs\` **仍在**。

---

## 6. 已知陷阱（会咬人，且症状不像原因）

这一节是我这两天踩过的坑，按「症状 → 真因」写，因为症状会骗人。

### 6.1 「整档样式全失效」其实是页面没加载

在浏览器里测移动端布局时，如果拿到 `overflow-x: visible`、`min-width: 0px`、
`min-height: 0px` 这种全是初始值的结果，**先怀疑服务没起来**。
`Page.navigate` 到死掉的服务会落到 Chrome 的错误页，错误页的初始值恰好长这样。

`scripts/verify_layout_375.mjs` 已经内置自校验（查标题 / `#tabs` / 内联样式含 `.chartscroll`），
任一不符直接 ABORT。**别绕过那段自校验。**

### 6.2 `xfail` 会吞掉位置信息

默认报告里 `xfailed` 只给 marker 的 `reason`，**不给 assert 行、不给 traceback**。
所以「还红着但不知道红在哪」时，加 `--runxfail`：

```powershell
python -m pytest <file> --runxfail -q
```

### 6.3 `.gitignore` 里 `data/` 会把 `tests/data/` 一起吞掉

已经改成 `/data/`（带前导斜杠）。如果你以后加别的「某目录下的数据文件」，
注意这条：**没有前导斜杠的模式匹配任意层级**，而 `git add` 被忽略时是**静默跳过**的，
不会报错，只会让你以为提交了。

### 6.4 Windows 控制台是 cp1252，Python 打印中文会炸

`build-windows.yml` 里已经设了：

```yaml
env:
  PYTHONUTF8: "1"
  PYTHONIOENCODING: "utf-8"
```

本地跑脚本时如果遇到 `UnicodeEncodeError`，先在 PowerShell 里：
`$env:PYTHONUTF8="1"`。

### 6.5 `scripts/windows/*.bat` 必须是纯 ASCII

有断言守着（`test_all_bat_files_stay_pure_ascii`），但值得知道为什么：
cmd.exe 按当前代码页解析批处理，UTF-8 中文在部分机器上会导致**命令被截断**。
表现不是报错，是「前几行正常、后面某条命令莫名其妙没执行」。

**中文说明只能写在 `README_DEPLOY.md`。**

### 6.6 WinSW 的两份拷贝，只有一份有用

- `_internal/scripts/windows/WinSW.exe`（spec 打的，是双保险）
- `scripts/windows/WinSW.exe`（CI 组装阶段拷的，**这才是安装脚本读的那份**）

安装脚本是 `cd /d "%~dp0"` 后在自己目录找，读不到 `_internal`。
`Verify package contents` 里用 `^scripts/windows/WinSW\.exe$` 锚定顶层，就是为了不让前者冒充通过。

---

## 7. 完整待办清单（按优先级）

### P0 —— 不做就没法发布

- [ ] **推送 `feat/v0.2.0` 分支**（现在只有 2 份副本：这台 mac + 你的桌面）
- [ ] 填 `WINSW_SHA256`，并核对来源（§4.2）
- [ ] `workflow_dispatch` 跑一次 CI，修掉它暴露的问题（§4.3）
- [ ] Windows 真机走完 §5 的五项

### P1 —— 发布前应该做

- [ ] 打 `v0.2.0` tag，产正式包（tag 会触发 CI 的 Release 流程）
- [ ] 三处分发渠道铺开（桌面 / NAS / 夸克）——计划里定了「等 0.2.0 一次性全铺」
- [ ] `docs/v0.2.0-architecture.md` 与 `docs/v0.2.0-plan-draft.md` 两个未提交改动：
      **这是架构师的工作成果，我没碰**。内容是 §7.1 通则与 plan-draft 的措辞修正。
      你可以 `git diff docs/` 看一遍再决定提不提

### P2 —— 下一个版本（0.2.1 / 0.2.2）

- [ ] **0.2.1**：DL/T 645-2007 驱动 + `drivers/` 注册表 + 设备点位 Excel 批量导入。
      **前置条件：必须有真表可实测**（型号 + 表号 + 通讯参数）
- [ ] **0.2.2**：多能源真计量（水/气：单位、单价、停机阈值、报表口径），需 schema v12
- [ ] **0.2.2**：图表宽度公式在两个断点处不连续（860、1100 两个缩放断崖）。
      判据：`w(v)` 在两处的左右极限之比 ≤ 1.05

### P3 —— 技术债，不影响功能

- [ ] `_parent_classes` 返回 `[]` 同时表示「没有父级 div」和「解析失败」，
      两个原因共用一个符号。正解是 `None` vs `[]`，但要改调用方
- [ ] `_track_count` 非数字 repeat 目前的行为需要一次完整调用点清点（`grep -n` 数全再改契约）

---

## 8. 常用命令速查（Windows）

```powershell
# 跑全部测试
python -m pytest -q

# 跑单个文件（改移动端守卫时用）
python -m pytest tests/test_v020_mobile_guards.py -q

# 看 xfail 的真实失败位置
python -m pytest tests/test_v020_mobile_guards.py --runxfail -q

# 只看测试名（确认条数）
python -m pytest --collect-only -q tests/test_v020_mobile_guards.py

# 起服务
python -m uvicorn main:app --host 127.0.0.1 --port 8000

# 重新生成控件盒快照（改了基础区 CSS 之后）
python scripts/gen_control_box_snapshot.py --write

# 校验快照没被人手改过
python scripts/gen_control_box_snapshot.py --check

# 375px 真实渲染验收（需要本机 Chrome，服务要先起来）
node scripts/verify_layout_375.mjs
#   找不到 Chrome 时：$env:EMS_CHROME="C:\Program Files\Google\Chrome\Application\chrome.exe"

# WinSW 校验
python scripts/fetch_winsw.py --check
```

---

## 9. 关键文件地图

| 文件 | 是什么 |
|---|---|
| `dashboard/index.html` | 单文件看板（1949 行）。CSS 在 `<style>` 里，三档断点：1100 / 860 / 560 |
| `tests/test_v020_mobile_guards.py` | 4-3 的 8 条移动端守卫，全绿，零 xfail |
| `tests/data/control_box_snapshot.json` | 控件盒黄金快照，**机器生成，别手改** |
| `scripts/gen_control_box_snapshot.py` | 上面那份的生成器 |
| `scripts/verify_layout_375.mjs` | 浏览器实测验收（pytest 抓不到的那层） |
| `scripts/fetch_winsw.py` | WinSW 下载与哈希校验（`WINSW_SHA256` 待填） |
| `scripts/windows/upgrade-service.bat` | 本次新增的升级通道 |
| `scripts/windows/energy-ems-service.xml` | WinSW 服务定义（`EMS_DATA_DIR` 以注释形式保留） |
| `.github/workflows/build-windows.yml` | 打包 + 发布（15 步，触发条件见 §4.3） |
| `CHANGELOG.md` | 0.2.0 的完整变更 + 验证进度 + 待办 |
| `docs/v0.2.0-architecture.md` | 设计文档，4122 行，§7.1 是通则库 |

---

## 10. 最后一句

**这份代码里最值钱的不是功能，是断言。** 本轮我写了两条空壳断言（一条被解释性注释喂饱、
一条字段名写错），都是靠「改坏代码看它红不红」抓出来的，不是靠读。

所以你要改任何东西之前，先问一句：**改坏了，哪条断言会红？**
答不上来，那条改动就没有守卫，改完只能靠运气。
