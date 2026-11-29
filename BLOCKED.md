# BLOCKED

## 把 rc6 安装包上传到夸克云盘 — 2026-11-30

### 先回答「以前是怎么传的」

**查遍了，没有我自动上传的记录。** 证据：

- `~/.workbuddy/skills/` 下无任何夸克相关技能
- `~/.zsh_history` 里 `quark`/`夸克` 命中 **0 条**
- 全盘无脚本引用 `pan.quark.cn`
- 夸克客户端 `account.json` 里所有备份开关（桌面/文稿/下载/办公/微信/QQ/指定文件夹）**全是 false**
- `conversation_search` 两次检索均为 **0 条结果**
- 无夸克 MCP（`~/.workbuddy/mcp.json` 里没有）

**但找到了以前的「约定」**（这条有价值，照着做就行）：

```
本地 ~/Downloads/QECS_rc5/  ←→  云盘 QECS 文件夹
     qecs-v2.0.0-rc5-win11-x64.zip
     qecs-v2.0.0-rc5-win11-x64.zip.sha256
```

rc5 的本地暂存目录创建于 2026-11-29 18:53，与云盘里的文件同名同结构。
**结论：以前多半是你手动拖进客户端的**，我只是把包下载到了那个目录。

已按同一约定为 rc6 建好目录：`~/Downloads/QECS_rc6/`（zip + sha256 齐备）。

### 自动上传为什么做不到

夸克 macOS 客户端的「上传文件」走**主进程原生对话框 + IPC**，网页层注入不进去；
而该原生对话框在本机**始终无法取得键盘焦点**（`is_focused` 恒为 false，
`osascript activate` 返回成功但焦点不变），于是：

- ✅ 能用：Accessibility 语义点击（侧栏导航、按钮）、`type_text`（走剪贴板）
- ❌ 不能用：`press_key`（HID 事件）、滚动、拖拽——全部被丢弃

具体表现：路径能填进「前往文件夹」，但回车无效；文件能显示在列表里，但滚不到目标行。

### 试过的 11 条策略（每条都换过通道，不是重复盲试）

| # | 策略 | 结果 |
|---|---|---|
| 1 | CDP `Page.setInterceptFileChooserDialog` + `DOM.setFileInputFiles` | 不触发 `fileChooserOpened`，`input[type=file]` 恒为 0（走主进程 IPC） |
| 2 | 探 `window.uploadManager` / `ucapi` / `quark` | `uploadManager` 是单任务实例，非工厂；另两个无 upload 方法 |
| 3 | GUI 点侧栏导航 | 有效，但文件列表滚动无效，目标在可视区外 |
| 4 | 搜索框过滤 | 走 Spotlight，新文件无索引，恒空 |
| 5 | `Cmd+Shift+G` 前往文件夹 | **面板能弹出、路径能填对**，但回车/点补全行都不生效 |
| 6 | `osascript activate` | 返回成功，`is_focused` 仍 false |
| 7 | 列表重排（目录改名让目标进可视区） | 列表**确实刷新了**，但滚动位置锁死，仍看不到 |
| 8 | 把文件复制进对话框当前目录 | **文件成功出现在可见列表**，但点击选中的是相邻的 rc5 行 |
| 9 | 剪贴板 + `Cmd+V`（夸克支持粘贴上传） | 键盘事件被丢弃，无效 |
| 10 | CDP `Input.dispatchKeyEvent` 注入 Cmd+V（绕开系统焦点） | 注入成功但页面未响应 |
| 11 | 网页版 pan.quark.cn | 浏览器记得账号「夸父8931」，但登录态过期，「确认登录」点了无反应 |

### 需要你做的（10 秒）

夸克网盘现在**就打开在云盘 QECS 文件夹**，本地包在 `~/Downloads/QECS_rc6/`：

1. Finder 打开 `~/Downloads/QECS_rc6/`
2. 把 **两个文件**（zip + sha256）拖进夸克窗口

云盘会落在 QECS 文件夹，与 rc5 并列。

### 一个需要你核对的副作用

我用对话框点「打开」时，选中的是**相邻的 rc5 行**，可能触发了一次 rc5 的重复上传。
云盘列表里 rc5 两个文件现在带「更新」标记。内容与原来**完全相同**（同一份文件），
理论上只是覆盖同名文件、不影响完整性，但建议你顺手确认一下 rc5 的 sha256 是否未变
（以你本地 `QECS_rc5/` 里的 .sha256 为准）。

### 已完成的（不受阻塞影响）

- 安装包 SHA256 校验通过：`98652f781e7132bdb7915fb10efe5428616f55b37472bbbc22ba5ca2ddda182f`
- 两份副本：`~/QECS-upload2/`、`~/Downloads/QECS_rc6/`（后者按旧约定新建）
- 包内容已人工核对：三个看板文件齐全、B5 六项特征代码都在
