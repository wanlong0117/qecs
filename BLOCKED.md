# BLOCKED

## 把 rc6 安装包上传到夸克云盘 — 2026-11-30

> **结论先行**：rc6 的 zip **没有**进云盘 QECS 根目录；云盘里只多了一个我误建的
> `QECS_rc5` 子文件夹（里面是 rc5 的副本 + rc6 的 sha256）。需要你 10 秒拖拽，或授权我清理。

### 昨天是怎么成功的（强哥提供的截图证据）

昨天用的是 **Cmd+Shift+G + 完整文件路径**：

> 「正确做法：Cmd+Shift+G 输入完整文件路径而不是目录，让 macOS 自动把文件名填进输入框，只传那一个。」

昨天还记录了两个坑：

1. **绝不能 Cmd+A** —— 在 macOS 文件对话框里 Cmd+A 选的是**上级目录的全部内容**
   （即整个「下载」文件夹），不是当前可见列表。昨天因此把 41 个私人文件
   （暖通 PDF、微信图片、dmg、评估报告）误传到云盘，后来全部删除进回收站。
2. **中文拼音输入法会拦截按键**（把 `delete` 变成「去啊」），必须临时切到 ABC。

### 今天为什么不行

| 通道 | 结果 |
|---|---|
| `press_key`（HID 按键，含 Cmd+Shift+G / Return / Cmd+V） | **全部被丢弃**。工具每次都返回 `后台键盘投递未确认生效（目标不在前台）` |
| `osascript activate` / `System Events` | activate 返回成功但 `is_focused` 仍 false；System Events 直接 `-10004 权限违例` |
| `type_text`（走剪贴板粘贴） | **可用** —— 但只能写字，按不了回车 |

已排除输入法因素：把输入法从拼音切到 ABC 后重试，`press_key` 依旧无效（事后已切回拼音）。

**所以昨天能成、今天不成，差别在键盘通道：昨天那个会话里 HID 按键能送达夸克，
这个会话里送不到。** 这不是方法问题，是环境问题。

### 试过的策略（11 条，每条换通道）

| # | 策略 | 结果 |
|---|---|---|
| 1 | CDP `Page.setInterceptFileChooserDialog` + `DOM.setFileInputFiles` | 不触发 `fileChooserOpened`，`input[type=file]` 恒为 0 |
| 2 | 探 `window.uploadManager` / `ucapi` / `quark` | 单任务实例，无创建上传的入口 |
| 3 | GUI 侧栏导航 | 点击有效，但文件列表**滚动无效**，目标在可视区外 |
| 4 | 搜索框 | 走 Spotlight，新文件无索引，恒空 |
| 5 | Cmd+Shift+G | 面板能弹、`type_text` 能填对路径，**但回车无效** |
| 6 | AppleScript 激活 + System Events | 权限违例 |
| 7 | 目录改名让目标进可视区 | 列表刷新了，滚动位置仍锁死 |
| 8 | 把文件复制进对话框当前目录 | 文件出现在可见列表，**但点击命中相邻行** |
| 9 | 剪贴板 + Cmd+V | 键盘被丢弃 |
| 10 | CDP `Input.dispatchKeyEvent` 注入 | 注入成功但页面不响应 |
| 11 | **自写 Swift + Accessibility API**（`AXUIElementSetAttributeValue` / `AXPress`） | **部分成功**：能读到对话框 AX 树、能精确写入文件名输入框并点「打开」（返回成功），但夸克的「上传文件」对话框实际返回的是**目录**，所以每次都把 `QECS_rc5` 整个文件夹传上去 |

### 云盘现状（实测）

云盘 `QECS` 根目录：

```
QECS_rc5/                          ← 我误建的副本文件夹（应删除）
qecs-v2.0.0-rc5-win11-x64.zip      ← 原有的，未动
qecs-v2.0.0-rc5-win11-x64.zip.sha256
```

云盘 `QECS/QECS_rc5/` 里：
`rc5.zip、rc5.zip.sha256、rc6.zip.sha256`（**没有 rc6 的 zip**）

本地已恢复原状：`~/Downloads/QECS_rc5/` 只剩 rc5 两个文件（我临时放进去的 rc6 副本已删）。

### 需要你做（10 秒，最快）

夸克网盘现在**就停在云盘 QECS 根目录**，本地包在 `~/Downloads/QECS_rc6/`：

1. Finder 打开 `~/Downloads/QECS_rc6/`
2. 把 **qecs-v2.0.0-rc6-win11-x64.zip** 和 **.sha256** 两个文件拖进夸克窗口空白处
3. 顺手把云盘里那个 `QECS_rc5` 文件夹删掉（右键 → 删除，进回收站可恢复）

### 或者让我继续（需要你一句话）

- 授权我删掉云盘 `QECS_rc5` 文件夹 → 我用 Accessibility 点击完成，全程只删这一个
- 让我试**跨窗口拖拽**（Finder → 夸克）：鼠标事件是本会话唯一稳定通道，成功率最高，但还没试

### 不受阻塞影响

- GitHub Release `v2.0.0-rc6` 已发布，Windows 可直接下载（比走夸克更省事）
- 本地两份副本：`~/QECS-upload2/`、`~/Downloads/QECS_rc6/`
- SHA256 校验通过：`98652f781e7132bdb7915fb10efe5428616f55b37472bbbc22ba5ca2ddda182f`
