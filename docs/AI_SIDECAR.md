# QECS 可选外置 AI 只读助手部署指南

QECS 内置了轻量级外置 AI Sidecar 胶水层（`ai_sidecar.py`），支持在纯离线工控机（CPU 环境）按需挂载本地 `llama.cpp`（`llama-server`）与 GGUF 小模型。**主发行包不含任何模型权重或推理二进制**，未放入 `ai_runtime` 时界面自动隐藏入口，对既有采集、告警与 PLC 控制四道闸零影响。

## 1. 目录与文件放置

将 `ai_runtime/` 放在可写数据目录（`energy_ems.exe` 同级目录，或环境变量 `EMS_DATA_DIR` 指定目录；也可用 `EMS_AI_DIR` 单独指定路径）：

```text
ai_runtime/
├── ai_config.json          # 运行参数配置
├── bin/
│   ├── llama-server.exe    # Windows x64 CPU 预编译二进制（Linux/macOS 为 llama-server）
│   └── *.dll               # 同目录配套动态库
├── models/
│   └── Qwen3-0.6B-Q4_K_M.gguf   # 任意单个 .gguf 量化模型
└── logs/
    └── llama-server.log    # 运行日志（超过 5MB 自动轮转为 .log.1）
```

1. 引擎下载：前往 [ggml-org/llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases) 下载对应平台的 CPU 预编译包，解压其中的 `llama-server.exe` 与同目录配套 `.dll` 到 `ai_runtime/bin/`。
2. 推荐轻量模型（放入 `ai_runtime/models/`）：
   - `Qwen3-0.6B-Q4_K_M.gguf`（约 397 MB，低配工控机首选）
   - `Qwen3-1.7B-Q4_K_M.gguf`（约 1.28 GB，分析质量更佳）
3. 离线工控机杀软提示：建议将 `ai_runtime\bin\llama-server.exe` 加入杀毒软件白名单。

## 2. 配置项说明（`ai_runtime/ai_config.json`）

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `enabled` | `true` | 设为 `false` 时彻底禁用 AI 入口 |
| `host` | `"127.0.0.1"` | 仅允许本机回环（`127.0.0.1` / `localhost` / `::1`），非回环值会被强制回退 |
| `port` | `18081` | 本地转发端口（范围 `1024..65535`） |
| `model_file` | `""` | 留空自动选用 `models/` 下首个 `.gguf`；填写时仅允许相对文件名，禁止路径穿越 |
| `threads` | `0` | `0` 表示自动取 `min(4, CPU核数 // 2)`，范围 `1..32` |
| `ctx_size` | `4096` | 上下文窗口长度（范围 `512..32768`） |
| `startup_timeout_sec` | `30` | 首次拉起加载模型超时秒数（`5..300`） |
| `request_timeout_sec` | `60` | 单次问答流式读取超时秒数（`5..600`） |
| `idle_timeout_sec` | `600` | 空闲自动释放模型内存秒数（`0` 表示不自动释放） |

## 3. 安全与只读边界

- **统一鉴权**：`/api/ai/*` 全部挂载 `Depends(require_auth)`；未登录返回 401，未改默认密码返回 403，只读 Bearer Token 访问 `POST /api/ai/chat` 或 `POST /api/ai/stop` 会被 `token_guard` 拦为 405。
- **系统提示词服务端锁定**：客户端无法传入或覆盖 `system_prompt`，防止提示词注入绕过只读约束。
- **严禁写控制**：`ai_sidecar.py` 不导入也不调用 `control` / `modbus` / `siemens_s7`，仅通过只读查询组装系统健康、告警摘要、今昨能耗、设备链路与近期批次快照。
- **车间大屏静默**：当页面处于 `data-board="1"` 大屏模式时，AI 浮动入口与抽屉自动隐藏。

## 4. API 清单

- `GET /api/ai/status`：探测外置引擎安装与运行状态（`{ok, data: {installed, running, busy, model, threads, ctx_size, idle_timeout_sec, reason}}`）。
- `GET /api/ai/context?scope=auto`：只读预览当前注入给 AI 助手的厂区实时快照（`scope` 支持 `auto|all|alerts|energy|devices|batches|none`）。
- `POST /api/ai/chat`：流式只读问答（SSE `text/event-stream`，按需懒拉起 `llama-server`）。
- `POST /api/ai/stop`：手动停止本地 `llama-server` 释放内存（下次提问时自动重新拉起）。

## 5. 常见排查

- 登录后看不到「AI 只读助手」按钮：查看 `GET /api/ai/status` 返回的 `reason` 字段（`not_installed` / `disabled` / `missing_engine` / `missing_model` / `invalid_model_path`）。
- 首次提问报 `503` 或 `504`：检查 `ai_runtime/logs/llama-server.log`，确认工控机可用内存满足模型大小，或适当增大 `startup_timeout_sec`。
