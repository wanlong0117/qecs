# qecs 看板拆分 · 交接说明

> 读这一页就能接手，不要重新探索代码库。

## 已完成（2026-11-30）

看板从单文件 159KB 拆成三件，**行为等价、零功能变更**：

| 文件 | 行数 | 大小 | 内容 |
|---|---|---|---|
| `dashboard/index.html` | 365 | 24.5KB | 仅 HTML 外壳 + `<link href="app.css">` + `<script src="app.js">` |
| `dashboard/app.css` | 482 | 32KB | 全部样式（原 `<style>` 块） |
| `dashboard/app.js` | 1885 | 106KB | 全部逻辑（原 `<script>` 块） |

原始单文件备份：`dashboard/index.html.bak-pre-split`（md5 `ffb5dab2e26fa9455ba71d6d2186e171`）。

## 为什么拆

单文件 2730 行 / 159KB，任何"改前端"都要整读整写，单会话累计到 60 万 token 后被服务端断流（`stream reading error: unexpected EOF`），客户端重试 4 次全挂。

拆完后按需读取：
- 只改样式 → 读 `app.css`（482 行）
- 只改某个 tab 的逻辑 → `grep -n` 定位后读 `app.js` 对应区间
- 只看页面结构 → 读 `index.html`（365 行）
- **不要再整读 app.js**（1885 行），先 `grep -n "function 名字"` 拿行号，再读 ±60 行。

## 连带改的地方（已改完，不用重做）

1. `tests/js/dashboard_units.cjs::extractScript()` — 跟随 `<script src>` 读外部文件，并拒绝外部 URL
2. `tests/jssource.py::script_text()` — 同上（所有文本侧守卫都走这里）
3. `tests/test_static_assets.py` — "无外链"改为禁外部 URL / 允许同目录相对引用，并校验被引用文件真实存在；i18n 与 API 断言改读 `_js()`
4. `tests/test_v020_mobile_guards.py` — `_stylesheet()` 读 `app.css`，`_function_body()` 读 `app.js`
5. `tests/test_review_v019.py`、`tests/test_low_priority_fixes.py`、`tests/test_v0110.py` — 改走 `jssource.script_text()`
6. `energy-ems.spec` — datas 新增 `dashboard/app.js`、`dashboard/app.css`（漏打 = 线上白屏）
7. `.github/workflows/build-windows.yml` — 发布包必需清单新增两个文件

## 验证方式

```bash
.venv/bin/python -m pytest -q                 # 全量
.venv/bin/python -m pytest -q tests/test_static_assets.py tests/test_v020_dashboard_b4.py
node tests/js/dashboard_units.cjs dashboard/index.html --units    # 前端行为观测
```

## ⚠️ 改动约束

- **不要**把 CSS 或 JS 塞回 index.html（会重新撑爆单文件）
- **不要**新增第二个 `<script>` 标签（`jssource.script_text()` 断言只有一个脚本块）
- **不要**改成 `<script defer>`（FOUC 防护依赖解析期同步执行）
- 新增前端资源文件 → 必须同时更新 `energy-ems.spec` 和 CI 必需清单，否则 Windows 打包白屏

## 待办（下一步要做的）

来源：`docs/qecs_review_report.md`、`docs/remediation_roadmap.md`、`tests/test_rc5_audit_fixes.py`

见下方 `PLAN.md`。
