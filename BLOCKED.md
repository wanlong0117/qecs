# BLOCKED

## 把 rc6 安装包自动上传到夸克云盘 — 2026-11-30

### 卡在哪

夸克网盘 macOS 客户端的"上传文件"走**主进程原生文件对话框 + IPC**，网页层（CDP）注入不进去；
而那个原生对话框在本次会话中**始终无法获得前台焦点**，导致键盘与滚动事件全部被丢弃。

### 试过的策略（每条都换过路径，不是重复盲试）

| # | 策略 | 结果 |
|---|---|---|
| 1 | CDP `Page.setInterceptFileChooserDialog` + `DOM.setFileInputFiles` | 点击"上传文件"后**不产生 `Page.fileChooserOpened` 事件**（页面里 `input[type=file]` 恒为 0），说明走的是主进程 IPC，不是浏览器 file input |
| 2 | 探 `window.uploadManager` / `ucapi` / `quark` 找上传 API | `uploadManager` 是**单个上传任务实例**（有 id/size/进度），不是可创建新任务的工厂；`ucapi`/`quark` 无任何 upload 相关方法 |
| 3 | GUI 点击导航（侧栏"下载"/"主页"→找文件） | 侧栏点击**有效**（click 走 Accessibility 语义通道），但文件列表**滚动无效**，目标文件在可视区外无法选中 |
| 4 | 搜索框过滤（输入 qecs-v2.0.0-rc6） | 打开的是 Spotlight 搜索，刚复制的文件**尚无索引**，结果恒为空 |
| 5 | `Cmd+Shift+G`「前往文件夹」+ 输入完整路径 | **输入框成功填入正确路径**（已确认 value 正确、补全列表匹配），但**回车与点击补全行都不生效**，无法确认 |
| 6 | `osascript -e 'tell application "Quark" to activate'` | 命令返回成功，但 `get_app_state` 的 `is_focused` **仍为 false**，键盘事件继续被丢弃 |
| 7 | 改走网页版 pan.quark.cn（标准 `input[type=file]` 可注入） | 浏览器无夸克登录态，需人工扫码/登录，无法自动完成 |

### 根因

不是权限问题（辅助功能与屏幕录制均已授权），是**夸克主窗口在本机无法被激活到前台**：
`is_focused` 恒为 false。只有 Accessibility 语义点击能作用到控件，
任何"事件投递"类操作（键盘、滚动、拖拽）都被丢弃。

### 需要什么才能继续

- **人工操作 3 秒**：文件已在 `~/QECS-upload2/`，夸克网盘当前就打开在 **QECS 文件夹**，
  把 zip 拖进窗口即可；或点"上传文件"后在对话框选 `~/QECS-upload2/`。
- 或者：给我一个**夸克开放接口 / WebDAV 凭据**，走 API 上传（无需 GUI）。

### 已完成的（不受此阻塞影响）

- 安装包已下载并通过 SHA256 校验，与官方一致：
  `98652f781e7132bdb7915fb10efe5428616f55b37472bbbc22ba5ca2ddda182f`
- 位置：`~/QECS-upload2/qecs-v2.0.0-rc6-win11-x64.zip`（42.8MB）+ `.sha256`
- 备份位置：`~/Downloads/`（同一份拷贝，便于拖拽，可删）
