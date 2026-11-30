# QECS 2.0.0-rc7 · Windows 部署验收清单

> 目标机器：Windows 11 x64。全程约 **40 分钟**（冒烟 5 分钟 + 界面 15 分钟 + 控制台 10 分钟 + 升级链 10 分钟）。
>
> **rc7 相对 rc6 只改了一行品牌文案**，所以本清单的重点不是"功能能不能用"（rc4/rc5/rc6 都验过），
> 而是三件事：
> 1. **品牌真的叫 QECS 了**（这次真机反馈的问题）
> 2. **「控制工作台」入口在不在**（用户反馈"控制板块没了"，实为误装旧包）
> 3. **升级链 D / E / D2 + 自提权 I**——这四项从 rc4 起就一直欠着没验

---

## 0. 结果回填表（边测边填，最后把这部分发我）

| # | 项目 | 风险 | 结果 | 备注 |
|---|---|---|---|---|
| **S** | 冒烟（启动 + 登录 + 品牌） | 中 | ☐ | rc7 核心 |
| **U** | 界面 7 页签 | 低 | ☐ | |
| **W** | 控制工作台（含 5 道安全闸） | **最高** | ☐ | 写 PLC 不可撤销 |
| **D** | 升级 rc6 → rc7 | **最高** | ☐ | 欠账最久 |
| **E** | 同日二次升级（备份不覆盖） | 中 | ☐ | 欠账 |
| **D2** | 版本号真的变了 | **高** | ☐ | 欠账 |
| **I** | 自提权（双击 / 普通 cmd） | **高** | ☐ | 欠账 |

---

## 1. 准备

### 1.1 两个包

| 用途 | 文件 |
|---|---|
| 新版（被测） | `qecs-v2.0.0-rc7-win11-x64.zip` |
| 旧版（升级测试用） | `qecs-v2.0.0-rc6-win11-x64.zip` |

### 1.2 校验（**不能省**，zip 半截下载是"起不来"的头号原因）

```powershell
Get-FileHash .\qecs-v2.0.0-rc7-win11-x64.zip -Algorithm SHA256
(Get-Item .\qecs-v2.0.0-rc7-win11-x64.zip).Length
```

**判据**

- ☐ SHA256 = `F43AE7C9C3C36798BDB4D4320DF4B5354345787C9502106C4D81F43AA55E021C`
- ☐ 字节数 = `44830643`

> 和 `.sha256` 文件**逐字符比对**，不要凭印象。

### 1.3 解压到两个独立目录

```powershell
mkdir D:\test\rc7, D:\test\rc6 -Force
Expand-Archive .\qecs-v2.0.0-rc7-win11-x64.zip -DestinationPath D:\test\rc7 -Force
Expand-Archive .\qecs-v2.0.0-rc6-win11-x64.zip -DestinationPath D:\test\rc6 -Force
```

### 1.4 把服务化脚本复制到 exe 同级（**不做这步，装机直接报 E01**）

```powershell
foreach ($d in @("D:\test\rc7", "D:\test\rc6")) {
    Copy-Item "$d\scripts\windows\*" $d -Force
}
# 三个关键文件都应返回 True
Test-Path D:\test\rc7\energy_ems.exe
Test-Path D:\test\rc7\WinSW.exe
Test-Path D:\test\rc7\energy-ems-service.xml
```

> 是**全部 7 个文件**，不是 README_DEPLOY 里写的 4 个——文档漏了 `upgrade-service.bat`，
> 而它同样要求跟 exe 同目录，否则升级报 `E02`。

---

## 2. 冒烟测试（S）——5 分钟

### S-1 双击启动

双击 `D:\test\rc7\energy_ems.exe`。

- ☐ 弹出黑色控制台窗口，**不闪退**
- ☐ 窗口里出现类似 `Uvicorn running on http://127.0.0.1:8000`

> 如果闪退，日志里会出现 `Could not import module "main"`——那是 v0.1.7 的老 bug，rc7 不该有。

### S-2 健康检查

浏览器打开 `http://127.0.0.1:8000/healthz`

- ☐ HTTP 200
- ☐ `status` 为 **`ok`**
- ☐ `db.ok` 为 `true`
- ☐ `version` 为 `2.0.0`（**注意：所有 rc 版本都是这个值，不能用来判版本**）

```json
{"status":"ok","version":"2.0.0","uptime_sec":42,"db":{"ok":true,"last_reading_ts":null}}
```

> ⚠️ **如果 `status` 是 `degraded`，不一定坏了**。看 `db.stale`：
> - `db.stale = true` → 说明离上次读到数据超过 **15 分钟**。全新安装第一次启动、
>   或升级后带着旧库启动时会这样，**等一轮采集（模拟器 5 分钟一次）再刷新**即可。
> - `collector.running < collector.devices` → 采集任务掉了，这才是真的异常。

### S-3 登录 + 强制改密

打开 `http://127.0.0.1:8000/`，密码填 `ems2026`。

- ☐ 登录后**不会**进看板，而是出现「修改密码」卡片（默认密码下业务接口一律 403，这是刻意的）
- ☐ 填原密码 `ems2026` + 新密码（**至少 8 位**，且不能还是 `ems2026`）+ 确认新密码
  > 试一下填 7 位 → 应报「新密码至少 8 位」；填 `ems2026` → 应报「新密码不能与默认密码相同」
- ☐ 提交后提示「**密码已修改，请重新登录**」，并被**自动踢回登录页**
  > 这是设计行为，不是登录失败。改密会清掉当前会话。
- ☐ 用**新密码**重新登录 → 进入看板
- ☐ 刷新页面**不用**重新登录（会话 cookie 生效）
- ☐ 再开一个浏览器（或无痕窗口）用**旧密码** `ems2026` → 登录失败（旧口令确实失效了）

### S-4 品牌核对（**rc7 的核心，这次就是这里出的问题**）

| 位置 | 应显示 | 结果 |
|---|---|---|
| 浏览器标签页 | `QECS · 质量与能源管控系统` | ☐ |
| 侧栏顶部标题 | `QECS` / 质量与能源管控系统 | ☐ |
| **顶栏右侧副标题** | `QUALITY & ENERGY CONTROL SYSTEM` | ☐ |
| 侧栏最底部 | `v2.0.0 · MIT` | ☐ |

> ⚠️ **两个容易误判的点**：
> 1. 副标题显示成**大写**是正常的（CSS `text-transform: uppercase`）。源码里写的是
>    `Quality & Energy Control System`，显示大写只说明样式生效了。
> 2. **大屏模式（F11 全屏）和窄窗口下副标题会被隐藏**——那两个断点有意 `display: none`。
>    想验副标题请在**正常窗口**下看。
>
> 这一段只要看到任何地方写着 `Energy Management System` / `ENERGY MANAGEMENT SYSTEM`
> / `Energy EMS`，就是装错了包或包有问题，**立刻停下来告诉我**。

- ☐ 全页面 Ctrl+F 搜 `Energy Management` → **0 个结果**

### S-5 语言与主题

- ☐ 点右上角 `EN` 能切英文，再点回中文
- ☐ 点月亮/太阳图标能切深色/浅色
- ☐ 切到深色后**刷新页面**，主题保持（localStorage）

---

## 3. 界面逐页验收（U）

侧栏 7 个页签，逐个点开。因为是 simulate 模式，开箱就有 100 块电表 + 5 组冷却塔的数据。

| # | 页签 | 操作 | 判据 | 结果 |
|---|---|---|---|---|
| U-1 | 看板 | 直接看 | KPI 卡有数字；小时电量折线有曲线；「最新读数」有记录；**没有**满屏 `NaN` / `undefined` | ☐ |
| U-2 | 配置 | 看设备列表 | 能看到 `模拟-注塑机01号(S7-1200)`、`模拟-空压机02号(S7-1500)`、100 个电表设备；点「点位试读」能返回数值 | ☐ |
| U-3 | 报表 | 选今天，导出 | 表格有数据；导出 CSV 能下载、Excel 打开中文不乱码 | ☐ |
| U-4 | 手动录入 | 选一个「机械排水量」点位，填 `12.5` 提交 | 提交成功，「最近录入」出现这条记录 | ☐ |
| U-5 | 事件日志 | 直接看 | 有记录；表头时间/级别/内容可读；**长文本不撑破表格** | ☐ |
| U-6 | 控制工作台 | 见第 4 节 | —— | ☐ |
| U-7 | 登录/登出 | 点右上「退出登录」再登进来 | 能正常登出；重新登录后回到看板 | ☐ |

**通用判据**（每个页签都看一眼）

- ☐ 中文没乱码（`æ` `???` 这类）
- ☐ 表格长设备名不把表格撑出容器
- ☐ 按钮 hover / 点击有反馈，没有"点了没反应"的按钮
- ☐ 浏览器控制台（F12）**没有红色报错**
  > 特别注意 `404` 的 `app.js` / `app.css`——那是打包漏文件的典型症状，
  > 表现是**页面能打开但全白**。

---

## 4. 控制工作台（W）——「以前的控制板块」在这

### W-1 找到入口（**这条直接对应"控制板块没了"的反馈**）

- ☐ 侧栏第 7 项是「**控制工作台**」
- ☐ 直接访问 `http://127.0.0.1:8000/#workbench` 也能到
- ☐ 页面里有三个子页签：**设备远程控制** / **批次质量与单品能耗** / **全厂告警状态**

> 访问 `http://127.0.0.1:8000/qecs.html` 会看到一个说明页（不是功能页），
> 上面有「直达 PLC 控制工作台」按钮——这是 rc4 起的设计，**不是 bug**。

### W-2 先查出 ID（表单要填设备 ID / 点位 ID）

登录状态下，浏览器直接打开：

```
http://127.0.0.1:8000/api/config/devices
http://127.0.0.1:8000/api/config/points
```

在返回的 JSON 里找名字，记下 `id`：

| 设备 / 点位 | 特征 |
|---|---|
| `模拟-注塑机01号(S7-1200)` | 设备，`is_controllable = 1` |
| `注塑机01-设定温度` | **可写**，f32，安全范围 **150 ~ 230** ℃ |
| `注塑机01-启停控制` | **可写**，bool，只能写 **0 或 1** |
| `注塑机01-模温` | **只读**（拿来测拒绝） |
| `模拟-空压机02号(S7-1500)` | 设备，`is_controllable = 1` |
| `空压机02-远程启停` | **可写**，bool |

记下来：

```
注塑机设备 ID = ______      设定温度点位 ID = ______
启停控制点位 ID = ______    只读模温点位 ID = ______
空压机设备 ID = ______      远程启停点位 ID = ______
```

### W-3 五道安全闸——**反向测试（每条都必须被拒绝）**

这是整个清单最重要的一节。写 PLC 是**不可撤销**的动作，闸门失效比功能缺失严重得多。

| # | 用例 | 填什么 | 期望结果 | 结果 |
|---|---|---|---|---|
| W-3a | 写**只读**点位 | 设备 ID = 注塑机，点位 ID = **模温**，值 `180` | 403，提示「目标点位为只读点位，禁止写入 (is_writable=0)」 | ☐ |
| W-3b | **超上限** | 设定温度，值 `300`（上限 230） | 400，提示「写入值 300.0 高于安全上限 230.0」 | ☐ |
| W-3c | **低于下限** | 设定温度，值 `100`（下限 150） | 400，提示「写入值 100.0 低于安全下限 150.0」 | ☐ |
| W-3d | **BOOL 填非 0/1** | 启停控制，值 `5` | 400，提示「BOOL 点位写入值仅支持 0 或 1」 | ☐ |
| W-3e | **设备不存在** | 设备 ID = `999999` | 404，提示「设备 id=999999 不存在」 | ☐ |
| W-3f | **点位不属于该设备** | 设备 = 空压机，点位 = 注塑机的设定温度 | 404，提示「点位 id=… 不存在或不属于设备 id=…」 | ☐ |

- ☐ 五条**全部被拒绝**，且每条的报错文案跟期望一致
- ☐ 被拒绝的操作**没有**在「远程控制指令审计记录」里留下 SUCCESS

### W-4 只读 Token 不能写（第 5 道闸，server 端）

> **注意**：界面上**没有**签发 Token 的入口，只有 API（`POST /api/token`）。
> 最省事的办法是在已登录的浏览器里用 F12 控制台发一次请求（同源，自动带 cookie）。

**第一步：签发**。在 `http://127.0.0.1:8000/` 的 F12 Console 里执行：

```js
fetch('/api/token', {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({label: 'test-readonly'})
}).then(r => r.json()).then(d => console.log(d.token))
```

- ☐ 控制台打印出以 `ems_` 开头的字符串（**明文只出现这一次**，复制下来）
- ☐ 若返回拒绝，先确认已改掉默认密码（默认密码状态下签发一律拒绝）

**第二步：拿它去写**。PowerShell：

```powershell
$t = "ems_粘贴刚才那串"
try {
  Invoke-WebRequest -Method Post -Uri "http://127.0.0.1:8000/api/control/write" `
    -Headers @{ Authorization = "Bearer $t" } `
    -ContentType "application/json" `
    -Body '{"device_id":1,"point_id":1,"value":200,"operator":"test"}'
} catch {
  "HTTP " + [int]$_.Exception.Response.StatusCode
}
```

- ☐ 输出 **`HTTP 405`**（不是 403、更不是 200）
  > 只读凭据被服务端硬限制为 GET，对 `/write` 的 POST 直接 405。这是刻意设计。

- ☐ 用同一个 Token `GET /api/config/devices` 能正常读（说明 Token 本身是好的，只是不能写）

### W-5 正向写入（must succeed）

simulate 模式下写入是模拟的，回读值 = 目标值，状态 `SUCCESS`。

| # | 填什么 | 期望 | 结果 |
|---|---|---|---|
| W-5a | 注塑机 + 设定温度 + `200` + 操作员 `张工` | 提示成功，**回读值 200**，状态 `SUCCESS` | ☐ |
| W-5b | 注塑机 + 启停控制 + `1` | 成功，回读 `1` | ☐ |
| W-5c | 空压机 + 远程启停 + `1` | 成功 | ☐ |

- ☐ 每次都在「**远程控制指令审计记录**」里新增一条，含：时间、设备、点位、目标值、**回读值**、操作员、状态
- ☐ 点「刷新审计」能刷出最新记录

### W-6 批次质量（开启 → 回溯 → 删除保护）

| 操作 | 判据 | 结果 |
|---|---|---|
| 填批次号 `B20261130-01`、产品编码 `PROD-01`、计划产量 `500`，点「开启新生产批次」 | 创建成功 | ☐ |
| 再到「批次工艺参数曲线回溯」选这个批次 | 能画出曲线（注塑机模温/锁模力）；无数据时给**教学式空状态**而不是只写"暂无数据" | ☐ |
| 试着删掉**正在进行**的批次 | 400，提示「批次 … 仍在生产中（RUNNING），请先结束批次再删除」 | ☐ |
| 结束批次后再删 | 成功 | ☐ |

### W-7 全厂告警

- ☐ 告警列表能显示当前活跃告警（模拟器会周期性制造超限，比如锁模力）
- ☐ 有「控制/批次 CSV 归档清理」入口，能点

---

## 5. 欠账四项（D / E / D2 / I）——从 rc4 起一直没验

> 这一节必须在**管理员之外的普通权限**下开始（I 需要），中途会弹 UAC。
> **服务名全局唯一**（`Energy EMS`），每项之间先卸载，否则会"装好了但打开的是旧版"。

### D. 升级 rc6 → rc7

**关键**：升级脚本在**旧安装目录**里跑，用 `/src:` 指向**新版本目录**。
在新目录里跑会报 `E02 not a service install`。

```cmd
:: 1) 先把新版的升级脚本复制到旧目录（顺便验"替换脚本"）
copy /y D:\test\rc7\upgrade-service.bat D:\test\rc6\upgrade-service.bat

:: 2) 记录升级前版本
powershell -c "(Get-Item D:\test\rc6\energy_ems.exe).VersionInfo.ProductVersion"

:: 3) 在旧目录里执行升级
cd /d D:\test\rc6
upgrade-service.bat /src:D:\test\rc7
echo ExitCode=%ERRORLEVEL%
```

**判据**

- ☐ 五步全过：`[1/5] service stopped` → `[2/5] backed up` → `[3/5] files replaced`
  → `[4/5] service started` → `[5/5] probing` → `[OK] upgrade finished and the service is healthy`
- ☐ `ExitCode=0`
- ☐ 备份目录 `D:\test\rc6\backup\upgrade-<时间戳>\` 里同时有 `energy.db` **和** `config.json`
- ☐ 登录后能看到升级前的历史数据

**失败码对照**

| 码 | 含义 | 先查这个 |
|---|---|---|
| `E01` | `/src:` 目录里没有 `energy_ems.exe` | 路径拼错 |
| `E02` | **本目录不是服务安装** | 你在新目录里跑了，改到旧目录 |
| `E31` | 停不下来 | `sc query energy-ems`（服务 id 是 `energy-ems`，不是 `energy-ems-service`） |
| `E32` | 备份失败 | 磁盘空间 / `backup\` 权限。**此时一个文件都没动** |
| `E33` | 复制失败 | 服务没真停，`energy_ems.exe` 还被锁——查**孤儿进程** |
| `E34` | 起不来 | `logs\ems-*.log`、`Get-WinEvent -ProviderName energy-ems -MaxEvents 20` |
| `E35` | 起来了但探活失败 | 服务被故意留着，回滚命令看输出 |

### D2. 版本号真的变了（**最容易漏，别只看 `[OK]`**）

```powershell
powershell -c "(Get-Item D:\test\rc6\energy_ems.exe).VersionInfo.ProductVersion"
```

- ☐ 升级前是 `2.0.0-rc6`，升级后变成 **`2.0.0-rc7`**

> ⚠️ **不能用 `/healthz` 判版本**：它返回的 `version` 是硬编码的 `"2.0.0"`，
> **所有 rc 版本都是这个值**。必须看 exe 内嵌版本。

交叉验证文件真被替换：

```powershell
(Get-Item D:\test\rc6\energy_ems.exe).LastWriteTime      # 应是今天
(Get-FileHash D:\test\rc6\energy_ems.exe -Algorithm SHA256).Hash
(Get-FileHash D:\test\rc7\energy_ems.exe -Algorithm SHA256).Hash   # 两个应完全一致
```

- ☐ 两个 SHA256 一致
- ☐ **升级后打开看板，顶栏副标题还是 `QUALITY & ENERGY CONTROL SYSTEM`**
  （这条把 D2 和品牌验收连起来了——旧包的 exe 配上新包的静态资源不会出现这种情况，
  但反过来"D2 版本对了、界面还是旧的"很有可能是静态资源没被替换，值得确认）

### E. 同日第二次升级（备份不能互相覆盖）

```cmd
cd /d D:\test\rc6
upgrade-service.bat /src:D:\test\rc7
```

- ☐ 又生成**第二个** `backup\upgrade-<时间戳>\`
- ☐ **第一个备份目录还在、内容没被覆盖**（`dir D:\test\rc6\backup` 应有两个目录）
- ☐ `ExitCode=0`

### I. 自提权（双击 / 普通 cmd）

**前置**：确认当前不是管理员。

```cmd
net session >nul 2>&1 && echo [ADMIN-无效，换普通账号] || echo [OK 普通权限]
```

**I-1 双击安装**

资源管理器里**双击** `install-service.bat`（不要右键"以管理员身份运行"）。

- ☐ 弹 UAC 授权框
- ☐ 同意后**新开一个窗口**跑完，出现 `[1/3]`…`[OK]`
- ☐ **原来那个窗口立即关闭**（脚本 `exit /b 0`，不等子进程）——这是**预期行为**，不是崩溃
- ☐ 服务注册成功并 RUNNING，`/healthz` 200

> 判据看**客观状态**（服务列表、healthz），不要看原窗口退出码——它必然是 0，不代表成功。

**I-2 静默提权退出码透传**

```cmd
cd /d D:\test\rc7
install-service.bat /quiet
echo ExitCode=%ERRORLEVEL%
```

- ☐ `ExitCode=0`
- ☐ `sc query energy-ems` 是 `RUNNING`

> 若 ExitCode 非 0 但服务其实是好的 → 就是 `-PassThru` 退出码透传 bug 复现了。
> 这个 bug 会让升级脚本回滚一个本来装好的版本，**必须报我**。

**I-3 提权后 `/src:` 仍传得对**

```cmd
cd /d D:\test\rc7
upgrade-service.bat /quiet /src:D:\test\rc6
echo ExitCode=%ERRORLEVEL%
```

- ☐ `ExitCode=0`
- ☐ 备份目录生成，服务 RUNNING

---

## 6. 会骗人的症状（先看这张，能省一小时）

| 看到的现象 | 真实原因 |
|---|---|
| 服务显示「已停止」，但 `http://127.0.0.1:8000/` 还能打开 | **孤儿进程**。`Get-Process energy_ems` 看是不是有个没被服务管理的进程还在跑 |
| `/healthz` 的 version 是 `2.0.0`，看不出是哪个 rc | 正常，它是硬编码的。要看 exe 文件版本 |
| 顶栏副标题不显示 | 大屏模式或窄窗口下有意隐藏。用正常窗口看 |
| 装了新版，打开还是旧界面 | 服务名全局唯一，旧服务没卸干净，`install` 覆盖了另一个目录的注册 |
| 页面能打开但**全白** | `app.js` / `app.css` 404。F12 控制台能看到。打包漏文件 |
| 双击 bat 窗口一闪就没 | 自提权分支的正常行为（`exit /b 0`）。看 UAC 后新开的那个窗口 |
| 卸载报 `E03` | **卸载脚本不自提权**，必须用管理员 cmd |
| 登录后所有业务接口 403 | 还在用默认密码 `ems2026`，服务端强制改密 |

### 一键状态快照（任何时候都能跑）

```powershell
sc query energy-ems
Get-Process energy_ems -ErrorAction SilentlyContinue | Select-Object Id, StartTime
(Get-Item D:\test\rc6\energy_ems.exe).VersionInfo.ProductVersion
try { (Invoke-WebRequest http://127.0.0.1:8000/healthz -UseBasicParsing).Content } catch { "healthz 不可达" }
dir D:\test\rc6\backup
Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object State, OwningProcess
```

---

## 7. 全绿之后

把第 0 节的回填表填好发我，我会：
1. 把结果写进 `docs/windows-acceptance-checklist.md`（这份清单的前身）
2. 把 D/E/D2/I 从"未验证"降级
3. 如果全过，rc7 就可以转正式版 `v2.0.0`

**任何一项红，先别自己改，把截图和 `ExitCode` 发我。**
