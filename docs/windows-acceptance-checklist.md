# QECS v2.0.0 · Windows 真机验收清单（rc4 已测 → rc5 复验）

> 📌 **本文件是 rc4/rc5 时期的历史记录，留作参考。**
> 要验 **rc6 及之后（含 rc7）**，请看 **[`v2.1.0-acceptance-checklist.md`](./v2.1.0-acceptance-checklist.md)**——
> 那份把「界面/品牌验收」和「控制工作台五道安全闸」也纳入了，
> 而本文只覆盖安装/服务/升级链。

> 目标：走完本清单全绿 → 打 `v2.0.0`（不带 `-rc`）转正式版。
>
> **为什么必须真机跑**：`scripts/windows/*.bat` 至今**一次都没在 `cmd.exe` 里执行过**，
> 全部只有静态断言（纯 ASCII、步骤顺序、错误码唯一、提权透传退出码）。
> PyInstaller 不能交叉编译，macOS 上验证不了这条链路。
>
> 历史修复：rc3 修了 `shift` 毁 `%~dp0`（原症状 E02）与计划任务 255；
> **rc5 修了判停比较错 token 导致的 E31**（原症状：每次升级都失败且服务被留在停机状态）。

---

## rc4 实测结论（2026-11-29，Windows 11 Build 26200）

| # | 用例 | rc4 结果 |
|---|---|---|
| A | 全新安装 | ✅ 通过 |
| B | 卸载 | ✅ 通过 |
| C | 静默安装 | ✅ 通过（未踩到假 E06） |
| D | 升级 | ❌ **E31，脚本 bug** |
| E | 二次升级 | ❌ 同一个 E31 |
| F | 崩溃自愈 | ✅ 通过（强杀后 16 秒拉起） |
| G | 计划任务 | ✅ 通过（退出码 0，非 255） |
| H | Program Files | ⚠️ 判据错了（能装能跑，见 H 节） |

**根因**：`upgrade-service.bat` 判停时把 `sc query` 的第 3 个 token 与单词
`STOPPED` 比较。实际输出是 `STATE : 1  STOPPED`，第 3 个 token 是数字 `1`，
永远匹配不上 → **每次升级都报 E31**，且服务被留在停机状态。

**rc5 已修**（本仓库）：

1. 改为比较数字状态码 `1`（并保留英文名兜底）
2. 判停改为**轮询等待**（最多 10 次 × 2 秒），不再只等固定 3 秒
3. **E31 时自动重启服务**——原来文案说「什么都没变」，实际服务已被停掉
4. `/src:` 路径**剥掉引号**，支持 `C:\Program Files\...` 这类含空格路径

## rc5 只需复验这 4 项

rc4 已通过的 A/B/C/F/G **不必重跑**（rc5 没动它们的逻辑）。只验：

| # | 项 | 为什么必须重验 |
|---|---|---|
| **D** | 升级（用 rc5 包替换 rc4 安装） | E31 修复的直接验证 |
| **E** | 同日二次升级（备份不覆盖） | 上一轮没走到备份步骤 |
| **D2** | 版本号真的从旧版变成 `2.0.0-rc5` | rc4 那轮只有同版本包，没验过版本变化 |
| **I** | 自提权分支（双击 / 普通 cmd） | rc4 全程在管理员 cmd 里跑，`RunAs` 分支从未执行 |

> D2 的做法：先装 rc4，再升级到 rc5，看
> `(Get-Item ...\energy_ems.exe).VersionInfo.ProductVersion` 是否变成 `2.0.0-rc5`。
> 这正是 rc4 报告里「未验证项」的第一条。

---

## 0. 结果回填（rc5 复验时只填 D / E / D2 / I）

| # | 用例 | 风险 | 结果 | 退出码 | 备注 |
|---|---|---|---|---|---|
| A | 全新安装（交互式） | 中 | ☐ | | |
| B | 卸载（数据保留） | 低 | ☐ | | |
| C | **静默安装** | **高** | ☐ | | rc4 已过，不用重跑 |
| D | **升级 rc4 → rc5** | **最高** | ☐ | | **E31 修复点** |
| E | 升级（同日第二次，备份不覆盖） | 中 | ☐ | | |
| F | 崩溃自愈（杀进程后自动拉起） | 中 | ☐ | | 7×24 的核心保障 |
| G | **计划任务（方案 B）** | **高** | ☐ | | rc4 已过，不用重跑 |
| H | 装到 `C:\Program Files\`（EMS_DATA_DIR） | 中 | ☐ | | |

> ⚠️ **服务名全局唯一**：`Energy EMS` 只允许存在一份。**每项之间必须先卸载前一项**，
> 否则 `install` 会覆盖另一个目录的注册，症状是「装好了但打开的是旧版本」。
> 清单已按此顺序排好，照顺序做即可。
>
> ⚠️ **提权：装会自己申请，卸不会。**
> `install-service.bat` / `install-autostart-task.bat` / `upgrade-service.bat` 会自弹 UAC；
> 但 **`uninstall-service.bat` 与 `uninstall-autostart-task.bat` 不自提权**，
> 必须用「以管理员身份运行」的 cmd，否则直接 `E03`。
> 建议**全程在一个管理员 cmd 里操作**，省得反复判断。

---

## 1. 准备

### 1.1 下载两个包（rc4 作为「旧版本」，rc5 作为「新版本」）

升级用例需要一个**真的旧版本**才能验证文件替换与版本号变化。用 rc4 作旧版、rc5 作新版：

```powershell
# 在 Windows 上，任意目录
$dst = "D:\test\pkg"
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Invoke-WebRequest -UseBasicParsing `
  "https://github.com/wanlong0117/qecs/releases/download/v2.0.0-rc4/qecs-v2.0.0-rc4-win11-x64.zip" `
  -OutFile "$dst\rc4.zip"
Invoke-WebRequest -UseBasicParsing `
  "https://github.com/wanlong0117/qecs/releases/download/v2.0.0-rc5/qecs-v2.0.0-rc5-win11-x64.zip" `
  -OutFile "$dst\rc5.zip"
```

若现场网络受限，用你那台 Mac 从夸克网盘 `QECS` 文件夹取 rc5 的 zip 与 `.sha256`，
rc4 从 GitHub Release 页面下载后拷过去。

### 1.2 校验（不能省，zip 半截下载是「起不来」的头号原因）

```powershell
cd D:\test\pkg
Get-FileHash rc5.zip -Algorithm SHA256 | Format-List
# 与 Release 页面 rc5 的 .sha256 文件逐字符比对（不要凭记忆）
```

### 1.3 解压到两个独立目录

```powershell
cd D:\test\pkg
Expand-Archive rc4.zip -DestinationPath D:\test\rc4 -Force
Expand-Archive rc5.zip -DestinationPath D:\test\rc5 -Force
dir D:\test\rc5
```

**期望看到**：`energy_ems.exe`、`_internal\`、`scripts\`、`README_DEPLOY.md`。

### 1.4 ⚠️ 把服务化脚本复制到 exe 同级（**这一步不做，A 直接报 E01**）

`install-service.bat` 会先 `cd /d "%~dp0"`，然后检查**自己所在目录**里有没有
`energy_ems.exe`。脚本原本住在 `scripts\windows\`，那里没有 exe → 报 `E01`。

```powershell
# 两个目录都要做
foreach ($d in @("D:\test\rc4", "D:\test\rc5")) {
    Copy-Item "$d\scripts\windows\*" $d -Force
    # 三个关键文件都该返回 True
    Test-Path "$d\energy_ems.exe"
    Test-Path "$d\WinSW.exe"
    Test-Path "$d\energy-ems-service.xml"
}
```

**为什么要复制全部 7 个文件而不是文档里说的 4 个**：
`README_DEPLOY.md` 只让复制 xml / install / uninstall / WinSW 四个，
**漏了 `upgrade-service.bat`**。升级脚本同样检查「自己所在目录」有没有
`energy-ems-service.exe`（该文件由 install 在当前目录创建），
所以它必须也待在 exe 同级，否则 D 会报 `E02 not a service install`。

> 这是本次准备清单时发现的文档缺口，不是你的操作问题。

---

## 2. 用例

> 每项都建议**截图取证**（服务列表 / 命令输出 / 目录结构），回填表里注明「已截图」。

### A. 全新安装（交互式）

**目的**：验证注册服务 → 启动 → 6 秒后探活这条主链路。

```cmd
cd /d D:\test\rc4
install-service.bat
```

**判据**

- ☐ 控制台出现 `[1/3] service registered.` → `[2/3] service started.` → `[3/3] probing ...` → `[OK]`

> **交互式安装会弹 UAC，并且输出打印在「提权后的新窗口」里**，
> 你原来的 cmd 窗口会**立刻**返回（脚本 `exit /b 0`，不等子进程）。
> 所以：**不要用原窗口的退出码判断成败**，看那个新弹出的窗口的 `[OK]`，
> 以及下面这些客观状态。静默模式（C）才用退出码。

- ☐ `services.msc` 里有 **Energy EMS**，状态「正在运行」
- ☐ 启动类型是**自动（延迟启动）**：

```cmd
sc qc energy-ems
```
  期望看到 `START_TYPE : 2   AUTO_START  (DELAYED)`

- ☐ 浏览器 `http://127.0.0.1:8000/` 能打开登录页
- ☐ 健康检查返回 200：

```powershell
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/healthz).Content
```
  期望形如 `{"status":"ok","version":"2.0.0","uptime_sec":N,"db":{"ok":true,...}}`

> ⚠️ **`version` 会显示 `2.0.0`，不带 `-rc5`** —— 这不是装错了。
> `settings.py` 里 `APP_VERSION` 是硬编码 `"2.0.0"`，**所有 rc 版本都报同一个值**。
> 想确认装的是哪个 rc，只能看 exe 的文件版本（见 D 的判据）。

- ☐ 日志落在 **exe 同级**的 `logs\ems-YYYYMMDD.log`（不是 `service-*.log`，那个口径已废弃）
- ☐ `energy.db` 与 `config.json` 出现在 `D:\test\rc4\`

**失败处置**

| 现象 | 含义 | 动作 |
|---|---|---|
| `E01` | 1.4 没做，或脚本不在 exe 同级 | 回到 1.4 |
| `E02` | `WinSW.exe` 丢了 → 包不完整 | 重新解压 zip，不要现场下载 |
| `E05` | 注册失败 | 确认有 .NET Framework 4.6.1+ |
| `E06` + 日志 `unable to open database file` | 装到受保护目录 | 见 H |
| `E06` + 端口占用 | 8000 被别的程序占了 | `netstat -ano \| findstr :8000` |

---

### B. 卸载（数据必须保留）

> ⚠️ **`uninstall-service.bat` 不自提权**（和 `install-service.bat` 不一样）。
> 必须**右键「以管理员身份运行」cmd**，或在管理员 PowerShell 里执行，
> 否则直接报 `E03 Administrator privileges required`。

```cmd
cd /d D:\test\rc4
uninstall-service.bat
```

**判据**

- ☐ 输出 `[OK] service removed. Data (config.json / energy.db / logs) is kept.`
- ☐ `services.msc` 里 **Energy EMS 消失**
- ☐ `D:\test\rc4\energy.db`、`config.json`、`logs\` **仍在**
- ☐ `energy-ems-service.exe` 已被删除（脚本会 `del`），但 `energy-ems-service.xml`
  与 `WinSW.exe` **保留**——下次安装还要用

---

### C. 静默安装（**【rc3 修复点】**）

**目的**：验证 `/quiet` 的退出码能真实反映成败 —— 这是升级脚本回滚判断的依据。

```cmd
cd /d D:\test\rc4
install-service.bat /quiet
echo ExitCode=%ERRORLEVEL%
```

**判据**

- ☐ `ExitCode=0`
- ☐ 输出 `[OK] service installed and healthy.`
- ☐ 全程无交互弹窗（UAC 除外）
- ☐ `sc query energy-ems` 是 `RUNNING`

**⚠️ 这一项有个「假失败」陷阱，先知道再判**

`install-service.bat` 在交互模式下会 `timeout /t 6` 等服务起来再探活；
**`/quiet` 模式直接跳到探活，不等待**（源码里 `if defined QUIET goto :probe_quiet`
在 `timeout` 之前）。所以机器慢时可能：

```
[E06] /healthz did not return 200 (got: 0).
```

**退出码 1，但服务其实是好的。** 判据是：

```cmd
sc query energy-ems
```

- 若显示 `RUNNING` 且等 10 秒后 healthz 变 200 → **这是误报，记 `ExitCode=1(假E06)`，不算 C 失败**，
  但要记下来 —— 它会影响无人值守部署（脚本调用方会误判失败并回滚）。
- 若服务确实没起来 → **C 真失败**，按 E06 排查。

> 这条已确认为设计取舍（`/quiet` 的设计意图是「调用方自己探活」），
> 但如果现场确实踩到，就得改：把 `timeout` 移到 `:probe_quiet` 之前。

---

### D. 升级 rc4 → rc5（**E31 修复的直接验证**）

**目的**：验证判停逻辑已修复。rc4 时这一步 100% 报 `E31 (state: 1)`，服务被留在停机状态。

> **关键用法**：升级脚本必须在**旧安装目录**里运行，用 `/src:` 指向**新版本目录**。
> 在全新解压的新版本目录里直接跑 → 报 `E02 not a service install`（因为它找的是
> 本目录的 `energy-ems-service.exe`，新目录没有）。`README_DEPLOY.md` 写的
> 「在新版本目录里运行」这句是不准确的，以本清单为准。

先记下升级前的版本基线（后面要对比）：

```powershell
(Get-Item D:\test\rc4\energy_ems.exe).VersionInfo.ProductVersion   # 应显示 2.0.0-rc4
```

先把 rc4 的**修复版**脚本放进旧安装目录（这一步同时验证「替换脚本」）：

```cmd
copy /y D:\test\rc5\upgrade-service.bat D:\test\rc4\upgrade-service.bat
```

然后执行升级：

```cmd
cd /d D:\test\rc4
upgrade-service.bat /src:D:\test\rc5
```

**判据**

- ☐ 五步全过：`[1/5] service stopped.` → `[2/5] backed up to ...` → `[3/5] files replaced.`
  → `[4/5] service started.` → `[5/5] probing ...` → `[OK] upgrade finished and the service is healthy.`
- ☐ 备份目录 `D:\test\rc4\backup\upgrade-<yyyyMMdd-HHmmss>\` 里有 `energy.db` **和** `config.json`
- ☐ **版本真的换了**（升级的核心，容易只顾着看 `[OK]` 就放过）

> ⚠️ **不能用 `/healthz` 判版本**：它返回的 `version` 是 `settings.APP_VERSION` 硬编码
> 的 `"2.0.0"`，**所有 rc 版本都是这个值**。判版本必须看 exe 内嵌的文件版本：

```powershell
(Get-Item D:\test\rc4\energy_ems.exe).VersionInfo.ProductVersion
```
  期望 `2.0.0-rc5`（升级前是 `2.0.0-rc4`，升级前先记一次做对照）

- ☐ 交叉验证文件确实被替换：

```powershell
(Get-Item D:\test\rc4\energy_ems.exe).LastWriteTime
Get-FileHash D:\test\rc4\energy_ems.exe -Algorithm SHA256
Get-FileHash D:\test\rc5\energy_ems.exe -Algorithm SHA256
```
  两处 SHA256 应**完全一致**（说明新文件已就位），`LastWriteTime` 是**今天**
- ☐ 老数据还在：登录后能看到升级前的历史数据

**失败处置**

| 码 | 含义 | 关键点 |
|---|---|---|
| `E01` | `/src:` 指向的目录没有 `energy_ems.exe` | 检查路径拼写、末尾反斜杠无所谓（脚本会补） |
| `E02` | **本目录不是服务安装** | 你多半在 rc5（新版本）目录里跑了；改到旧安装目录 `D:\test\rc4` 里跑 |
| `E31` | 停不下来 | `sc query energy-ems` 看实际状态；服务 id 是 `energy-ems`，**不是** `energy-ems-service`（后者只是 WinSW 副本的文件名） |
| `E32` | 备份失败 | 磁盘空间 / `backup\` 目录权限。**此时一个文件都没动** |
| `E33` | 复制失败 | 多半是服务没真停，`energy_ems.exe` 还锁着。检查有没有**孤儿进程**（见 §3.1） |
| `E34` | 起不来 | 看 `logs\ems-*.log` 与 `Get-WinEvent -ProviderName energy-ems -MaxEvents 20` |
| `E35` | 起来了但探活失败 | 服务被刻意留着运行以便排查；回滚命令见输出 |

---

### E. 升级（同日第二次，备份不能互相覆盖）

```cmd
cd /d D:\test\rc4
upgrade-service.bat /src:D:\test\rc5
```

**判据**

- ☐ 又生成**第二个** `backup\upgrade-<时间戳>\` 目录
- ☐ **第一个备份目录还在，内容没被覆盖**（`dir D:\test\rc4\backup` 应有两个目录）
- ☐ 退出码 0

> 脚本用 PowerShell 取时间戳、且 `if exist "%BKDIR%" set "BKDIR=%BKDIR%-%RANDOM%"`
> 兜底同名。这条验的就是「同一天连升两次不丢第一次的备份」。

---

### F. 崩溃自愈（7×24 的核心保障）

**目的**：xml 里配了 `onfailure restart 15s/30s/60s` + `resetfailure 1h`，但**从没实测过**。

```powershell
# 1) 找到进程并强杀（模拟现场「程序自己崩了」）
$p = Get-Process energy_ems -ErrorAction SilentlyContinue
$p | Select-Object Id, StartTime
Stop-Process -Id $p.Id -Force

# 2) 等 20 秒后看是否被拉起
Start-Sleep -Seconds 20
Get-Process energy_ems | Select-Object Id, StartTime
sc.exe query energy-ems
```

**判据**

- ☐ 20 秒内出现**新的 PID**（`StartTime` 是刚才那一刻）
- ☐ `sc query energy-ems` 回到 `RUNNING`
- ☐ healthz 恢复 200，且 `uptime_sec` 明显变小（证明是新进程）

> 若没被拉起：检查 `Get-WinEvent -ProviderName energy-ems -MaxEvents 20`。
> `onfailure` 只在**非 0 退出**时触发；用 `Stop-Process` 强杀是 `TerminateProcess`，
> 属非 0 退出，应当触发。

---

### G. 计划任务（方案 B，**【rc3 修复点】**）

**目的**：验证 `schtasks` 创建成功，且那个「`if (...)` 块内裸括号打断 cmd 解析、
脚本以 **255** 退出（而任务其实已注册成功）」的坑不再复现。

> ⚠️ 前置：**在管理员 cmd 里**执行（因为 `uninstall-service.bat` 不自提权）。
> 若当前不是管理员，先 `net session` 确认——报「拒绝访问」就是没提权。

```cmd
cd /d D:\test\rc4
net session >nul 2>&1 && echo [admin ok] || echo [NOT admin]
uninstall-service.bat
install-autostart-task.bat /quiet
echo ExitCode=%ERRORLEVEL%
```

> 用 `/quiet` 而不是交互式，原因有两个：
> 1. 交互式会弹 UAC 并在新窗口执行，**父窗口立刻 `exit /b 0`**，退出码永远是 0，测不出问题；
> 2. `/quiet` 走 `-Wait -PassThru`，父窗口的退出码就是子进程的真实退出码。
>
> 而且那个括号解析 bug 是**解析期**报错，无论走不走 `if` 分支都会触发，
> 所以 `/quiet` 一样能验到它。

**判据**

- ☐ 输出 `[admin ok]`
- ☐ `ExitCode=0` —— **不是 255**。255 就是括号 bug 复现了
- ☐ 任务确实存在且配置正确：

```cmd
schtasks /query /tn "Energy EMS" /v /fo LIST
```

  期望看到：`作为用户运行: SYSTEM`、`计划类型: 在启动时`、`延迟: 0:00:30`（或 `30` 秒）

- ☐ 任务被立即触发过一次，healthz 200

**补充（可选，验用户可见路径）**：单独跑一次交互式，确认能打印出那条说明：

```cmd
install-autostart-task.bat
```

- ☐ 提权后的窗口里出现 `[NOTE] A scheduled task is not a service: ...`
  （bug 复现时这条**不会**打印，而是直接以 255 消失）

- ☐ 任务被立即触发过一次，healthz 200
- ☐ 控制台打印了 `[NOTE] A scheduled task is not a service...` 那条说明（这也是括号 bug 的观测点：
  bug 复现时这条**不会**打印，而是直接 255）

**失败处置**

| 码 | 含义 |
|---|---|
| `E21` | `schtasks /create` 失败 → 检查「任务计划程序」服务是否在跑 |
| `E22` | 已注册但没能立即启动；下次开机会跑。**注册本身是成功的** |

**⚠️ 两个已知设计限制，验收时要知道（不是 bug）**

1. **任务名与服务的显示名都叫 `Energy EMS`**。两者同时存在时 `services.msc` 与
   「任务计划程序」里各有一个同名条目，容易看错。`uninstall-service.bat`
   **不会**删计划任务，`uninstall-autostart-task.bat` 也**不会**删服务 —— 切换方案时两个都要清。
2. 计划任务**没有崩溃自动拉起**，只有开机自启。7×24 现场应用方案 A。

---

### H. 装到 `C:\Program Files\`（EMS_DATA_DIR）

> 🔴 **本节判据已被真机推翻，正在重写。** rc4 实测：**安装直接成功**，
> 没有 E06、也没有「数据目录不可写」提示。原因是默认服务账号 `LocalSystem`
> 对 `C:\Program Files\` 有 **Full Control** ——「受保护目录不可写」这个前提
> 在默认账号下根本不成立，那条告警只有换成受限账号才会触发。
>
> **rc5 起本节改为**：只验「装到 Program Files 能正常跑」+「手动注入
> `EMS_DATA_DIR` 后数据确实落到 `%ProgramData%\EnergyEMS`」。
> 「不可写告警」不再作为验收项（它的存在价值降级为换账号时的兜底），
> 若将来要验，需专门用 `NetworkService` 账号跑一次。

先卸载（服务名唯一，**需管理员 cmd**）：

```cmd
D:\test\rc4\uninstall-service.bat
```

然后从 zip **重新解压一份干净副本**到受保护目录（不要直接复制 `D:\test\rc4\`，
那个目录里已经有 `energy.db` / `logs\` / `backup\`，会干扰本项判断）：

```powershell
$dst = "C:\Program Files\Energy EMS"
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Expand-Archive D:\test\pkg\rc4.zip -DestinationPath $dst -Force
Copy-Item "$dst\scripts\windows\*" $dst -Force      # 同样要搬到 exe 同级
cd $dst
.\install-service.bat
```

**第一步判据（rc5 起）：装到 Program Files 能正常跑**

- ☐ `install-service.bat` 报 `[OK]`（**不是** E06）
- ☐ 服务 `RUNNING`、healthz 200
- ☐ `energy.db` / `config.json` / `logs\` 生成在程序目录（默认 LocalSystem 有权限）
- ☐ 不需要任何额外配置

**第二步判据：注入 `EMS_DATA_DIR` 后数据确实改道**

⚠️ **那行 `<env>` 是嵌在一段中文说明的注释块里的，不能直接删 `<!--`**
（说明文字会变成非法 XML，服务直接起不来）。正确做法：**把这一行单独抠出来，
放到注释块外面的 `<logpath>` 之前**。

用记事本（管理员身份）打开 `energy-ems-service.xml`，
找到 `<logpath>%BASE%\logs</logpath>` 这一行，在它**上面**插入：

```xml
  <env name="EMS_DATA_DIR" value="%ProgramData%\EnergyEMS"/>
```

保存后重启服务：

```powershell
net stop energy-ems
net start energy-ems
```

- ☐ 服务 `RUNNING`
- ☐ `C:\ProgramData\EnergyEMS\` 下生成 `config.json` / `energy.db` / `logs\`
  （**程序目录里不再新增** `energy.db`）
- ☐ healthz 200
- ☐ **注释块没被破坏**：`[xml](Get-Content "C:\Program Files\Energy EMS\energy-ems-service.xml")`
  能解析通过（不报错）

> **「数据目录不可写」告警不再是验收项**。默认 `LocalSystem` 下它不会触发
> （实测 Program Files 可写）。要验它必须临时把服务账号换成 `NetworkService`，
> 这属于「换账号部署」场景，不阻塞本版发布。

**收尾**：卸载，把目录挪回 `D:\`，避免污染系统盘。

```cmd
cd /d "C:\Program Files\Energy EMS"
uninstall-service.bat
```

---

### I. 自提权分支（rc4 全程没验到）

**目的**：rc4 的所有用例都在管理员 cmd 里跑的，脚本第一步 `net session` 就通过了，
**`Start-Process -Verb RunAs` 这条分支一次都没执行**。这是现场最常见的路径
（用户双击），必须验。

**前置**：用**普通用户**登录（不在管理员组），或关闭「以管理员身份运行」。
确认当前不是管理员：

```cmd
net session >nul 2>&1 && echo [ADMIN - 无效，请换普通账号] || echo [OK 普通权限]
```

**I-1 交互式双击**

直接在资源管理器里**双击** `install-service.bat`（不要右键「以管理员身份运行」）。

- ☐ 弹出 UAC 授权框
- ☐ 同意后**新开一个窗口**跑完，出现 `[1/3]`…`[OK]`
- ☐ 原来那个窗口**立即关闭**（脚本 `exit /b 0`，不等子进程）→ 这是**预期行为**
- ☐ 服务正常注册并运行、healthz 200

> 判据看**客观状态**，不要看原窗口退出码——它必然是 0，不代表成功。

**I-2 静默提权（`-PassThru` 退出码透传）**

这是最容易出错的一处：`Start-Process -Wait` 单独用时返回的是 PowerShell
自己的退出码，不带 `-PassThru` 时**成功的安装会被报成失败**，
而升级脚本会据此回滚一个本来装好的版本。

```cmd
cd /d D:\test\rc5
install-service.bat /quiet
echo ExitCode=%ERRORLEVEL%
```

- ☐ `ExitCode=0`（**若为非 0 但服务其实是好的，就是透传 bug 复现了**）
- ☐ `sc query energy-ems` 是 `RUNNING`

**I-3 提权后的 `/src:` 仍能传对**

```cmd
cd /d D:\test\rc5
upgrade-service.bat /quiet /src:D:\test\rc4b
echo ExitCode=%ERRORLEVEL%
```

- ☐ `ExitCode=0`
- ☐ 备份目录生成，服务 RUNNING

> 这条验的是「提权重入时 `%SELF%` 与 `/src:%SRC%` 的拼接还对不对」。
> rc2 的 E02 就是从这类参数拼接里冒出来的。

---

## 3. 辅助：一键状态快照

任何时刻想看「现在到底什么状态」，跑这段（复制即用）：

```powershell
Write-Host "=== 服务 ===" -ForegroundColor Cyan
sc.exe query energy-ems
sc.exe qc energy-ems | Select-String "START_TYPE"

Write-Host "=== 进程 ===" -ForegroundColor Cyan
Get-Process energy_ems -ErrorAction SilentlyContinue | Select-Object Id, StartTime, Path

Write-Host "=== 端口 8000 ===" -ForegroundColor Cyan
netstat -ano | Select-String ":8000"

Write-Host "=== /healthz ===" -ForegroundColor Cyan
try { (Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/healthz -TimeoutSec 5).Content }
catch { Write-Host "探测失败: $_" -ForegroundColor Red }

Write-Host "=== 计划任务 ===" -ForegroundColor Cyan
schtasks /query /tn "Energy EMS" 2>$null

Write-Host "=== 最近日志尾部 ===" -ForegroundColor Cyan
Get-ChildItem D:\test\rc4\logs\ems-*.log -ErrorAction SilentlyContinue |
  Sort-Object LastWriteTime | Select-Object -Last 1 |
  ForEach-Object { Get-Content $_.FullName -Tail 15 }
```

### 3.1 孤儿进程（`E33` 的根因，症状会骗人）

「服务显示已停止，但 `http://127.0.0.1:8000/` 还能打开」= 有孤儿进程占着旧 exe。
此时升级会报 `E33 复制失败`。清掉：

```powershell
Get-Process energy_ems -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
Get-Process energy_ems -ErrorAction SilentlyContinue   # 应为空
```

---

## 4. 会骗人的症状（先看这张，能省一小时）

| 症状 | 不是这个原因 | 真正原因 |
|---|---|---|
| `E01` 找不到 `energy_ems.exe` | 包不完整 | 脚本没放在 exe 同级（1.4 没做） |
| `E02 not a service install` | 没安装过 | 在**新版本**目录里跑升级；应到**旧安装目录**跑 |
| `/quiet` 返回 `E06` 但服务是好的 | 真失败 | `/quiet` 跳过 6 秒等待，探活太早 |
| `E33` 复制失败 | 权限不足 | 孤儿进程锁着 exe |
| 服务「已停止」但网页能开 | 服务没崩 | 孤儿进程 |
| 页面样式全失效 | 前端崩了 | 静态资源没加载（404），不是 CSS 问题 |
| 装好后打开是旧版本 | 升级没生效 | 两个目录各装了一份同名服务，互相覆盖 |
| `/healthz` 的 `version` 是 `2.0.0` 而不是 `2.0.0-rc4` | 装错了版本 | 正常现象。`APP_VERSION` 硬编码，**所有 rc 都报 `2.0.0`**；判版本看 exe 文件属性 |
| `schtasks` 脚本退出 255 | 注册失败 | `if (...)` 块里的裸括号把 cmd 解析打断；任务其实已注册成功 |

---

## 5. 全绿之后

把回填表发我，我执行：

1. CHANGELOG 去掉「预发布」字样，服务化一行改 ✅ 并写入真机实测证据
2. 打 `v2.0.0` tag → CI 自动建正式 Release
3. 把 rc4 那版包换成正式版，同步到夸克网盘 `QECS`

**任何一项红**，把该步的截图 + 完整控制台输出发我，我改脚本后重发 rc5。

---

## 附：本次清单准备时发现的 4 处问题（不影响验收，但应修）

1. `README_DEPLOY.md` §9 步骤 2 只让复制 4 个文件，**漏了 `upgrade-service.bat`**，
   按文档操作会导致升级时脚本找不到。
2. `README_DEPLOY.md` 说「在解压出来的新版本目录里运行升级」，
   实际必须**在旧安装目录**运行（脚本注释与 `E02` 文案都是这个语义）。
3. `README_DEPLOY.md` 说 WinSW.exe 「约 1MB」，实际 **18MB**（18,243,033 字节）；
   且包内有两份完全相同的副本（`scripts\windows\` 与 `_internal\scripts\windows\`，
   SHA256 均为 `05b82d46…`），各 18MB —— 包体积 84% 是这重复的 36MB。
4. **`APP_VERSION` 硬编码 `"2.0.0"`，rc 版本无法通过 API 区分。**
   `/healthz` 与 OpenAPI 的 `version` 字段在 rc1~rc4 完全相同，
   只有 exe 的文件版本资源是真实 tag（`2.0.0-rc4`）。
   运维在预发布阶段排查「现场到底装的哪个 rc」时会失去唯一可靠的接口信号。
   建议改为从 `build/version_info.txt` 或环境变量注入。

