"""QECS 可选外置 AI 只读助手 Sidecar 模块。

管理本地 llama-server（CPU 推理）的自动探测、按需拉起、健康检查、串行限流、
空闲/手动释放内存与优雅关闭，并在问答时按需注入 QECS 实时只读厂区数据快照。

安全边界：
- 全部路由挂载 ``Depends(require_auth)``；受 ``auth.token_guard`` 保护（只读 Token 不可 POST）。
- 服务端硬编码锁定只读系统提示词，不接受客户端覆盖。
- 强制仅允许连接本机回环地址（127.0.0.1 / localhost / ::1）。
- 严格只读：不导入也不触发任何 PLC 控制/写入四道闸路径。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

import api_health
import db
import link
import settings
from auth import require_auth
from qms import qms_service
from schemas import ok

logger = logging.getLogger("qecs.ai_sidecar")

ALLOWED_LOCAL_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_MAX_LOG_BYTES: int = 5 * 1024 * 1024
VALID_SCOPES: frozenset[str] = frozenset(
    {"auto", "all", "alerts", "energy", "devices", "batches", "none"}
)

SYSTEM_PROMPT_READONLY: str = (
    "你是 QECS 工厂能源与质量管控系统的离线只读分析助手。"
    "你必须严格依据系统提供的真实厂区快照数据回答，数据中未包含的数值必须明确说明「当前数据中无此记录」，"
    "严禁编造或猜测任何读数、电费、良率或告警数字。"
    "你处于严格只读模式，严禁输出或诱导执行任何自动下发 PLC 写入、设备启停或配置篡改指令；"
    "排查建议仅供现场工程师人工确认后参考。"
)

ContextScope = Literal["auto", "all", "alerts", "energy", "devices", "batches", "none"]


def _resolve_runtime_dir() -> Path:
    """外置 ai_runtime 目录：优先 EMS_AI_DIR，其次 settings.app_dir()/ai_runtime。"""
    env_dir = (os.getenv("EMS_AI_DIR", "") or "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return settings.app_dir() / "ai_runtime"


def _clamp_int(raw: Any, default: int, lo: int, hi: int) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    if val < lo or val > hi:
        return default
    return val


def _clamp_float(raw: Any, default: float, lo: float, hi: float) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return default
    if val != val or val < lo or val > hi:  # NaN 或越界
        return default
    return val


@dataclass(frozen=True)
class AISidecarConfig:
    enabled: bool
    runtime_dir: Path
    server_exe: Path
    model_path: Path
    log_file: Path
    host: str = "127.0.0.1"
    port: int = 18081
    threads: int = 2
    ctx_size: int = 4096
    startup_timeout_sec: float = 30.0
    request_timeout_sec: float = 60.0
    idle_timeout_sec: float = 0.0
    max_log_bytes: int = DEFAULT_MAX_LOG_BYTES

    @property
    def base_url(self) -> str:
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host_part}:{self.port}"


def inspect_ai_runtime() -> tuple[Optional[AISidecarConfig], str]:
    """探测外置 ai_runtime 目录并返回 ``(config, reason)``。

    reason 取值：ready / not_installed / disabled / missing_engine /
    missing_model / invalid_model_path。
    """
    runtime_dir = _resolve_runtime_dir()
    if not runtime_dir.is_dir():
        return None, "not_installed"

    raw_cfg: dict[str, Any] = {}
    cfg_file = runtime_dir / "ai_config.json"
    if cfg_file.is_file():
        try:
            loaded = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw_cfg = loaded
            else:
                logger.warning("ai_config.json 顶层不是对象，将使用默认参数")
        except Exception as exc:
            logger.warning("读取 ai_config.json 失败，将使用默认参数: %s", exc)

    if raw_cfg.get("enabled") is False:
        return None, "disabled"

    exe_name = "llama-server.exe" if os.name == "nt" else "llama-server"
    server_exe = runtime_dir / "bin" / exe_name
    if not server_exe.is_file():
        logger.info("未找到推理引擎 %s，AI 模块保持禁用", server_exe)
        return None, "missing_engine"

    models_dir = runtime_dir / "models"
    model_name = str(raw_cfg.get("model_file") or "").strip()
    if model_name:
        if Path(model_name).is_absolute():
            logger.warning("拒绝绝对路径模型配置: %s", model_name)
            return None, "invalid_model_path"
        models_root = models_dir.resolve()
        candidate = (models_dir / model_name).resolve()
        if not candidate.is_relative_to(models_root) or candidate.suffix.lower() != ".gguf":
            logger.warning("拒绝非法模型路径配置: %s", model_name)
            return None, "invalid_model_path"
        model_path = candidate
    else:
        ggufs = sorted(models_dir.glob("*.gguf")) if models_dir.is_dir() else []
        model_path = ggufs[0] if ggufs else models_dir / "__missing__.gguf"

    if not model_path.is_file():
        logger.info("未在 %s 找到有效的 .gguf 模型，AI 模块保持禁用", models_dir)
        return None, "missing_model"

    raw_host = str(raw_cfg.get("host") or "127.0.0.1").strip()
    if raw_host not in ALLOWED_LOCAL_HOSTS:
        logger.warning("非本机回环地址 %s 被拒绝，已强制回退为 127.0.0.1", raw_host)
        host = "127.0.0.1"
    else:
        host = raw_host

    cpu_cnt = os.cpu_count() or 4
    default_threads = max(1, min(4, cpu_cnt // 2))
    raw_threads = _clamp_int(raw_cfg.get("threads"), 0, 0, 32)
    threads = raw_threads if raw_threads > 0 else default_threads

    return (
        AISidecarConfig(
            enabled=True,
            runtime_dir=runtime_dir,
            server_exe=server_exe,
            model_path=model_path,
            log_file=runtime_dir / "logs" / "llama-server.log",
            host=host,
            port=_clamp_int(raw_cfg.get("port"), 18081, 1024, 65535),
            threads=threads,
            ctx_size=_clamp_int(raw_cfg.get("ctx_size"), 4096, 512, 32768),
            startup_timeout_sec=_clamp_float(
                raw_cfg.get("startup_timeout_sec"), 30.0, 5.0, 300.0
            ),
            request_timeout_sec=_clamp_float(
                raw_cfg.get("request_timeout_sec"), 60.0, 5.0, 600.0
            ),
            idle_timeout_sec=_clamp_float(
                raw_cfg.get("idle_timeout_sec"), 0.0, 0.0, 86400.0
            ),
            max_log_bytes=_clamp_int(
                raw_cfg.get("max_log_bytes"),
                DEFAULT_MAX_LOG_BYTES,
                65536,
                104857600,
            ),
        ),
        "ready",
    )


def discover_ai_config() -> Optional[AISidecarConfig]:
    """兼容旧调用签名：仅返回有效 AISidecarConfig 或 None。"""
    cfg, _ = inspect_ai_runtime()
    return cfg


# ---------- QECS 只读厂区上下文构建 ----------

def _ctx_system() -> dict[str, Any]:
    snap, _ = api_health._snapshot(detailed=True)
    db_info = snap.get("db") or {}
    collector_info = snap.get("collector") or {}
    return {
        "status": snap.get("status", "unknown"),
        "version": snap.get("version", ""),
        "data_mode": snap.get("data_mode", "unknown"),
        "db_ok": bool(db_info.get("ok")),
        "db_stale": bool(db_info.get("stale", False)),
        "collector_running": int(collector_info.get("running") or 0),
        "collector_devices": int(collector_info.get("devices") or 0),
    }


def _ctx_alerts() -> dict[str, Any]:
    rows = db.query(
        "SELECT s.state, s.last_value, s.fire_count, s.updated_at, "
        "r.name AS rule_name, r.rule_type, r.severity "
        "FROM alert_state s JOIN alert_rule r ON r.id=s.rule_id "
        "WHERE s.state IN ('firing', 'resolved') "
        "ORDER BY s.updated_at DESC LIMIT 30"
    )
    items = [dict(r) for r in rows]
    firing = sum(1 for i in items if i.get("state") == "firing")
    resolved = sum(1 for i in items if i.get("state") == "resolved")
    freq: Counter[str] = Counter()
    for item in items:
        name = str(item.get("rule_name") or "未命名规则")
        freq[name] += max(1, int(item.get("fire_count") or 1))
    top_rules = [{"rule": k, "triggers": v} for k, v in freq.most_common(5)]
    recent = [
        {
            "rule": str(i.get("rule_name") or ""),
            "type": str(i.get("rule_type") or ""),
            "severity": str(i.get("severity") or ""),
            "state": str(i.get("state") or ""),
            "value": i.get("last_value"),
            "triggers": int(i.get("fire_count") or 0),
        }
        for i in items[:5]
    ]
    return {"firing": firing, "resolved": resolved, "top_rules": top_rules, "recent": recent}


def _ctx_energy(now: int) -> dict[str, Any]:
    today_start = settings.day_floor(now)
    yesterday_start = today_start - settings.SECONDS_PER_DAY
    sql = (
        "SELECT m.purpose AS purpose, SUM(d.energy_wh) AS energy_milli, "
        "SUM(d.cost_cent) AS cost_cent "
        "FROM daily d "
        "JOIN meter m ON m.id=d.meter_id "
        "JOIN energy_category c ON c.id=m.category_id "
        "WHERE d.day_start=? AND LOWER(c.unit)='kwh'"
        + db.demo_guard("m")
        + " GROUP BY m.purpose ORDER BY m.purpose"
    )
    today_rows = [dict(r) for r in db.query(sql, (int(today_start),))]
    yest_rows = [dict(r) for r in db.query(sql, (int(yesterday_start),))]

    def _sum_rows(rows: list[dict[str, Any]]) -> tuple[float, float, dict[str, float]]:
        by_purpose_milli: dict[str, int] = {}
        by_purpose_cent: dict[str, int] = {}
        for row in rows:
            purpose = str(row.get("purpose") or "other")
            by_purpose_milli[purpose] = by_purpose_milli.get(purpose, 0) + int(
                row.get("energy_milli") or 0
            )
            by_purpose_cent[purpose] = by_purpose_cent.get(purpose, 0) + int(
                row.get("cost_cent") or 0
            )

        # 若同时存在 total 总表与分项子表，总计以 total 为准，避免重复累加
        if "total" in by_purpose_milli and by_purpose_milli["total"] > 0:
            total_milli = by_purpose_milli["total"]
            total_cent = by_purpose_cent["total"]
        else:
            total_milli = sum(by_purpose_milli.values())
            total_cent = sum(by_purpose_cent.values())

        by_purpose_kwh = {
            k: round(v / float(settings.MILLI_PER_KWH), 2)
            for k, v in by_purpose_milli.items()
        }
        return (
            round(total_milli / float(settings.MILLI_PER_KWH), 2),
            round(total_cent / 100.0, 2),
            by_purpose_kwh,
        )

    today_kwh, today_yuan, today_by_purpose = _sum_rows(today_rows)
    yest_kwh, yest_yuan, _ = _sum_rows(yest_rows)
    delta_pct: float | None = None
    if yest_kwh > 0:
        delta_pct = round((today_kwh - yest_kwh) / yest_kwh * 100.0, 2)
    return {
        "today_kwh": today_kwh,
        "today_cost_yuan": today_yuan,
        "yesterday_kwh": yest_kwh,
        "yesterday_cost_yuan": yest_yuan,
        "delta_pct": delta_pct,
        "by_purpose_kwh": today_by_purpose,
    }


def _ctx_devices(now: int) -> dict[str, Any]:
    rows = db.query(
        "SELECT d.id, d.name, d.protocol, d.poll_interval, d.is_enabled, d.is_demo, "
        "d.last_ok_at, d.last_error, "
        "(SELECT MAX(rl.ts) FROM reading_latest rl JOIN point p ON p.id=rl.point_id "
        " WHERE p.device_id=d.id) AS last_data_at "
        "FROM device d ORDER BY d.id"
    )
    counts: Counter[str] = Counter()
    abnormal: list[dict[str, Any]] = []
    for row in rows:
        info = link.classify(dict(row), now)
        st = str(info.get("state") or "unknown")
        counts[st] += 1
        if st in ("offline", "never") and len(abnormal) < 6:
            abnormal.append(
                {
                    "name": str(info.get("name") or f"device-{info.get('device_id')}"),
                    "status": st,
                    "protocol": str(info.get("protocol") or ""),
                    "last_error": str(info.get("last_error") or "")[:80],
                }
            )
    return {
        "total": sum(counts.values()),
        "counts": dict(counts),
        "abnormal": abnormal,
    }


def _ctx_batches() -> dict[str, Any]:
    raw_batches = qms_service.list_batches(limit=6)
    items = [
        {
            "batch_no": str(b.get("batch_no") or ""),
            "product": str(b.get("product_name") or b.get("product_code") or ""),
            "status": str(b.get("status") or ""),
            "qualified_qty": int(b.get("qualified_qty") or 0),
            "actual_qty": int(b.get("actual_qty") or 0),
            "yield_rate_pct": b.get("yield_rate_pct"),
            "energy_kwh": b.get("energy_kwh"),
            "unit_energy_kwh": b.get("unit_energy_kwh"),
        }
        for b in raw_batches
    ]
    return {"count": len(items), "items": items}


def _format_context_text(sections: dict[str, Any], max_chars: int) -> str:
    lines: list[str] = []

    sys_s = sections.get("system")
    if isinstance(sys_s, dict) and "error" not in sys_s:
        lines.append(
            f"[系统] 版本={sys_s['version']} 模式={sys_s['data_mode']} "
            f"健康={sys_s['status']} DB正常={sys_s['db_ok']} 数据滞后={sys_s['db_stale']} "
            f"采集任务={sys_s['collector_running']}/{sys_s['collector_devices']}"
        )
    elif isinstance(sys_s, dict):
        lines.append("[系统] 暂不可用")

    alert_s = sections.get("alerts")
    if isinstance(alert_s, dict) and "error" not in alert_s:
        top_str = ", ".join(f"{r['rule']}({r['triggers']}次)" for r in alert_s["top_rules"]) or "无"
        lines.append(
            f"[告警] 触发中={alert_s['firing']} 已恢复={alert_s['resolved']} 高频规则={top_str}"
        )
        for item in alert_s["recent"][:4]:
            lines.append(
                f"  - {item['rule']} [{item['severity']}/{item['state']}] "
                f"类型={item['type']} 触发值={item['value']} 累计={item['triggers']}"
            )
    elif isinstance(alert_s, dict):
        lines.append("[告警] 暂不可用")

    energy_s = sections.get("energy")
    if isinstance(energy_s, dict) and "error" not in energy_s:
        delta = f"{energy_s['delta_pct']:+.2f}%" if energy_s["delta_pct"] is not None else "无可比基准"
        purpose_str = ", ".join(
            f"{k}:{v}kWh" for k, v in energy_s["by_purpose_kwh"].items()
        ) or "无分项"
        lines.append(
            f"[能耗] 今日={energy_s['today_kwh']}kWh(¥{energy_s['today_cost_yuan']}) "
            f"昨日={energy_s['yesterday_kwh']}kWh(¥{energy_s['yesterday_cost_yuan']}) "
            f"环比={delta} 分项=[{purpose_str}]"
        )
    elif isinstance(energy_s, dict):
        lines.append("[能耗] 暂不可用")

    dev_s = sections.get("devices")
    if isinstance(dev_s, dict) and "error" not in dev_s:
        cnt = dev_s["counts"]
        lines.append(
            f"[设备链路] 总数={dev_s['total']} 在线={cnt.get('online', 0)} "
            f"断线={cnt.get('offline', 0)} 从未连通={cnt.get('never', 0)} "
            f"停用={cnt.get('disabled', 0)} 人工={cnt.get('manual', 0)}"
        )
        for ab in dev_s["abnormal"]:
            err = f" ({ab['last_error']})" if ab["last_error"] else ""
            lines.append(f"  - 异常设备: {ab['name']} [{ab['status']}/{ab['protocol']}]{err}")
    elif isinstance(dev_s, dict):
        lines.append("[设备链路] 暂不可用")

    batch_s = sections.get("batches")
    if isinstance(batch_s, dict) and "error" not in batch_s:
        lines.append(f"[近期生产批次] 共{batch_s['count']}条")
        for b in batch_s["items"]:
            yr = f"{b['yield_rate_pct']}%" if b["yield_rate_pct"] is not None else "无"
            ek = f"{b['energy_kwh']}kWh" if b["energy_kwh"] is not None else "无"
            uk = f"{b['unit_energy_kwh']}kWh" if b["unit_energy_kwh"] is not None else "无"
            lines.append(
                f"  - {b['batch_no']} {b['product']} [{b['status']}] "
                f"合格/实产={b['qualified_qty']}/{b['actual_qty']} "
                f"良率={yr} 耗电={ek} 单品能耗={uk}"
            )
    elif isinstance(batch_s, dict):
        lines.append("[近期生产批次] 暂不可用")

    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        suffix = "\n...(已截断)"
        text = text[: max(0, max_chars - len(suffix))].rstrip() + suffix
    return text


def build_qecs_context(scope: str = "auto", max_chars: int = 1800) -> dict[str, Any]:
    """构建只读 QECS 厂区实时上下文快照，单块异常降级不影响整体。"""
    norm_scope = scope if scope in VALID_SCOPES else "auto"
    now = int(time.time())
    if norm_scope == "none":
        return {"scope": "none", "generated_at": now, "summary_text": "", "sections": {}}

    include_all = norm_scope in ("auto", "all")
    sections: dict[str, Any] = {}

    collectors: list[tuple[str, bool, Any]] = [
        ("system", True, _ctx_system),
        ("alerts", include_all or norm_scope == "alerts", _ctx_alerts),
        ("energy", include_all or norm_scope == "energy", lambda: _ctx_energy(now)),
        ("devices", include_all or norm_scope == "devices", lambda: _ctx_devices(now)),
        ("batches", include_all or norm_scope == "batches", _ctx_batches),
    ]
    for name, needed, fn in collectors:
        if not needed:
            continue
        try:
            sections[name] = fn()
        except Exception as exc:
            logger.warning("构建 AI 只读上下文 [%s] 失败: %s", name, exc)
            sections[name] = {"error": "unavailable"}

    return {
        "scope": norm_scope,
        "generated_at": now,
        "summary_text": _format_context_text(sections, max(200, int(max_chars))),
        "sections": sections,
    }


# ---------- Sidecar 生命周期管理 ----------

class LlamaSidecarManager:
    """管理 llama-server 生命周期：热探测、按需拉起、健康检查、串行限流、空闲回收与优雅关闭。"""

    def __init__(self) -> None:
        self.config: Optional[AISidecarConfig]
        self.reason: str
        self.config, self.reason = inspect_ai_runtime()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._log_fp: Any = None
        self._loop_locks: dict[int, asyncio.Lock] = {}
        self._loop_semaphores: dict[int, asyncio.Semaphore] = {}
        self._client: Optional[httpx.AsyncClient] = None
        self._client_loop_id: Optional[int] = None
        self._client_timeout_sec: float = 0.0
        self._idle_task: Optional[asyncio.Task[None]] = None
        self._busy: bool = False
        self._last_used_at: float = 0.0

    def _get_start_lock(self) -> asyncio.Lock:
        loop_id = id(asyncio.get_running_loop())
        lock = self._loop_locks.get(loop_id)
        if lock is None:
            self._loop_locks.clear()
            lock = asyncio.Lock()
            self._loop_locks[loop_id] = lock
        return lock

    def _get_infer_semaphore(self) -> asyncio.Semaphore:
        loop_id = id(asyncio.get_running_loop())
        sem = self._loop_semaphores.get(loop_id)
        if sem is None:
            self._loop_semaphores.clear()
            sem = asyncio.Semaphore(1)
            self._loop_semaphores[loop_id] = sem
        return sem

    def _get_client(self) -> httpx.AsyncClient:
        read_timeout = self.config.request_timeout_sec if self.config else 60.0
        try:
            loop_id: Optional[int] = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = None
        is_real_httpx = isinstance(self._client, httpx.AsyncClient)
        need_new = (
            self._client is None
            or self._client.is_closed
            or (
                is_real_httpx
                and (
                    (loop_id is not None and self._client_loop_id != loop_id)
                    or self._client_timeout_sec != read_timeout
                )
            )
        )
        if need_new:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=3.0,
                    read=read_timeout,
                    write=10.0,
                    pool=5.0,
                )
            )
            self._client_loop_id = loop_id
            self._client_timeout_sec = read_timeout
        return self._client

    def _cancel_idle_task(self) -> None:
        task = self._idle_task
        self._idle_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_idle_reap(self) -> None:
        self._cancel_idle_task()
        if not self.config or self.config.idle_timeout_sec <= 0 or not self._is_proc_alive():
            return
        delay = float(self.config.idle_timeout_sec)

        async def _timer() -> None:
            try:
                await asyncio.sleep(delay)
                await self.maybe_reap_idle()
            except asyncio.CancelledError:
                return

        try:
            self._idle_task = asyncio.create_task(_timer(), name="qecs-ai-idle-reap")
        except RuntimeError:
            self._idle_task = None

    @property
    def is_available(self) -> bool:
        return self.config is not None

    @property
    def is_busy(self) -> bool:
        return self._busy

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def refresh_config(self) -> Optional[AISidecarConfig]:
        """当子进程未运行时重新探测 ai_runtime 配置。"""
        if not self._is_proc_alive():
            self.config, self.reason = inspect_ai_runtime()
        return self.config

    async def _check_health(self) -> bool:
        if not self.config:
            return False
        try:
            resp = await self._get_client().get(f"{self.config.base_url}/health", timeout=2.0)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _rotate_log_if_needed(self) -> None:
        if not self.config:
            return
        log_file = self.config.log_file
        try:
            if log_file.is_file() and log_file.stat().st_size >= self.config.max_log_bytes:
                backup = log_file.with_name(log_file.name + ".1")
                log_file.replace(backup)
        except OSError as exc:
            logger.warning("轮转 llama-server 日志失败: %s", exc)

    async def ensure_running(self) -> None:
        """确保 llama-server 就绪；未启动或异常退出时按需拉起。"""
        self.refresh_config()
        if not self.config:
            raise HTTPException(
                status_code=503,
                detail=f"未安装或未就绪外置 ai_runtime 模块 ({self.reason})",
            )

        if self._is_proc_alive() and await self._check_health():
            self._last_used_at = time.monotonic()
            return

        async with self._get_start_lock():
            if self._is_proc_alive() and await self._check_health():
                self._last_used_at = time.monotonic()
                return

            await self._stop_process_sync_safe()
            self._spawn_process()

            deadline = time.monotonic() + self.config.startup_timeout_sec
            while time.monotonic() < deadline:
                if not self._is_proc_alive():
                    code = self._proc.returncode if self._proc else -1
                    await self._stop_process_sync_safe()
                    raise HTTPException(
                        status_code=503,
                        detail=(
                            f"本地模型进程启动失败 (exit={code})，"
                            "请检查 ai_runtime/logs/llama-server.log"
                        ),
                    )
                if await self._check_health():
                    self._last_used_at = time.monotonic()
                    self._schedule_idle_reap()
                    logger.info(
                        "llama-server 就绪: %s (%s)",
                        self.config.base_url,
                        self.config.model_path.name,
                    )
                    return
                await asyncio.sleep(0.5)

            await self._stop_process_sync_safe()
            raise HTTPException(
                status_code=504,
                detail="本地模型加载超时，请确认工控机空闲内存充足",
            )

    def _spawn_process(self) -> None:
        assert self.config is not None
        self.config.log_file.parent.mkdir(parents=True, exist_ok=True)
        self._rotate_log_if_needed()
        self._log_fp = open(self.config.log_file, "a", encoding="utf-8")

        cmd = [
            str(self.config.server_exe),
            "--model",
            str(self.config.model_path),
            "--host",
            self.config.host,
            "--port",
            str(self.config.port),
            "--threads",
            str(self.config.threads),
            "--ctx-size",
            str(self.config.ctx_size),
            "--n-gpu-layers",
            "0",
            "--parallel",
            "1",
        ]

        creationflags = 0
        if os.name == "nt":
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            )

        logger.info("拉起 llama-server: %s", " ".join(cmd))
        try:
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(self.config.runtime_dir),
                stdout=self._log_fp,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            if self._log_fp is not None:
                try:
                    self._log_fp.close()
                except Exception:
                    pass
                self._log_fp = None
            raise HTTPException(
                status_code=503,
                detail=f"无法拉起本地推理引擎: {exc}",
            ) from exc

    async def _stop_process_sync_safe(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    await asyncio.to_thread(self._proc.wait, 5.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    await asyncio.to_thread(self._proc.wait, 2.0)
            self._proc = None

        if self._log_fp is not None:
            try:
                self._log_fp.close()
            except Exception:
                pass
            self._log_fp = None

    async def maybe_reap_idle(self) -> bool:
        """若配置了 idle_timeout_sec 且空闲超时，则回收模型进程以释放工控机内存。"""
        if (
            not self.config
            or self.config.idle_timeout_sec <= 0
            or self._busy
            or not self._is_proc_alive()
            or self._last_used_at <= 0
        ):
            return False
        if time.monotonic() - self._last_used_at < self.config.idle_timeout_sec:
            return False
        async with self._get_start_lock():
            if (
                not self._busy
                and self._is_proc_alive()
                and self.config is not None
                and self.config.idle_timeout_sec > 0
                and time.monotonic() - self._last_used_at >= self.config.idle_timeout_sec
            ):
                logger.info("llama-server 空闲超时，自动释放内存")
                await self._stop_process_sync_safe()
                return True
        return False

    async def stop(self) -> bool:
        """手动停止 llama-server 进程释放内存（保留配置，下次问答自动拉起）。"""
        self._cancel_idle_task()
        async with self._get_start_lock():
            was_alive = self._is_proc_alive()
            await self._stop_process_sync_safe()
            return was_alive

    async def shutdown(self) -> None:
        self._cancel_idle_task()
        await self._stop_process_sync_safe()
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
        self._client_loop_id = None

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.2,
    ) -> AsyncIterator[bytes]:
        """流式转发到 llama-server /v1/chat/completions，带并发限流与上游错误封装。"""
        if not self._is_proc_alive():
            try:
                await self.ensure_running()
            except HTTPException as exc:
                err_payload = json.dumps({"error": str(exc.detail)}, ensure_ascii=False)
                yield f"data: {err_payload}\n\ndata: [DONE]\n\n".encode("utf-8")
                return
        assert self.config is not None

        payload = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }

        async with self._get_infer_semaphore():
            self._busy = True
            self._cancel_idle_task()
            self._last_used_at = time.monotonic()
            try:
                async with self._get_client().stream(
                    "POST",
                    f"{self.config.base_url}/v1/chat/completions",
                    json=payload,
                ) as resp:
                    if resp.status_code != 200:
                        err_text = (await resp.aread()).decode("utf-8", "ignore").strip()
                        err_payload = json.dumps(
                            {"error": f"模型服务返回异常 ({resp.status_code}): {err_text[:200]}"},
                            ensure_ascii=False,
                        )
                        yield f"data: {err_payload}\n\ndata: [DONE]\n\n".encode("utf-8")
                        return
                    async for chunk in resp.aiter_bytes():
                        yield chunk
            except httpx.HTTPError as exc:
                err_payload = json.dumps(
                    {"error": f"模型连接异常: {exc}"},
                    ensure_ascii=False,
                )
                yield f"data: {err_payload}\n\ndata: [DONE]\n\n".encode("utf-8")
            finally:
                self._busy = False
                self._last_used_at = time.monotonic()
                self._schedule_idle_reap()


sidecar = LlamaSidecarManager()
ai_router = APIRouter(
    prefix="/api/ai",
    tags=["ai-assistant"],
    dependencies=[Depends(require_auth)],
)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    prompt: str = Field(..., min_length=1, max_length=4000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=6)
    include_context: bool = True
    context_scope: ContextScope = "auto"
    max_tokens: int = Field(default=512, ge=32, le=2048)
    temperature: float = Field(default=0.2, ge=0.0, le=1.0)

    @field_validator("prompt")
    @classmethod
    def _prompt_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("提问内容不能为空白")
        return stripped


@ai_router.get("/status")
async def get_ai_status() -> dict[str, Any]:
    """供前端登录后探测是否展示 AI 只读助手入口及引擎状态。"""
    await sidecar.maybe_reap_idle()
    sidecar.refresh_config()
    if not sidecar.is_available or not sidecar.config:
        return ok(
            {
                "installed": False,
                "running": False,
                "busy": False,
                "model": None,
                "threads": None,
                "ctx_size": None,
                "idle_timeout_sec": 0.0,
                "reason": sidecar.reason,
            }
        )
    running = sidecar._is_proc_alive() and await sidecar._check_health()
    return ok(
        {
            "installed": True,
            "running": running,
            "busy": sidecar.is_busy,
            "model": sidecar.config.model_path.name,
            "threads": sidecar.config.threads,
            "ctx_size": sidecar.config.ctx_size,
            "idle_timeout_sec": sidecar.config.idle_timeout_sec,
            "reason": sidecar.reason,
        }
    )


@ai_router.get("/context")
async def get_ai_context(
    scope: ContextScope = Query(default="auto"),
) -> dict[str, Any]:
    """只读预览注入给 AI 助手的当前厂区实时数据摘要。"""
    return ok(build_qecs_context(scope=scope))


@ai_router.post("/stop")
async def stop_ai_sidecar() -> dict[str, Any]:
    """手动停止本地 llama-server 进程以释放工控机内存。"""
    stopped = await sidecar.stop()
    return ok({"stopped": stopped, "running": False})


@ai_router.post("/chat")
async def ai_chat_stream(req: ChatRequest) -> StreamingResponse:
    """流式只读问答接口：先确保引擎就绪再返回 SSE，避免流开始后才抛状态码异常。"""
    await sidecar.ensure_running()

    system_content = SYSTEM_PROMPT_READONLY
    if req.include_context and req.context_scope != "none":
        ctx = build_qecs_context(scope=req.context_scope)
        if ctx["summary_text"]:
            system_content = (
                f"{SYSTEM_PROMPT_READONLY}\n\n"
                f"以下是当前 QECS 厂区只读实时快照（仅作回答依据）：\n{ctx['summary_text']}"
            )

    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
    for turn in req.history[-6:]:
        text = turn.content.strip()
        if text:
            messages.append({"role": turn.role, "content": text})
    messages.append({"role": "user", "content": req.prompt.strip()})

    return StreamingResponse(
        sidecar.stream_chat(
            messages,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


QUICK_PRESETS: dict[str, dict[str, str]] = {
    "daily_report": {
        "title": "生成昨日能耗与告警日报",
        "scope": "all",
        "prompt": "请根据当前厂区只读实时快照，整理一份简明扼要的昨日能耗与当前告警日报（含异常点位、离线设备与优先排查建议）。",
    },
    "batch_compare": {
        "title": "对比同产品历史批次单耗异常",
        "scope": "batches",
        "prompt": "请分析近期生产批次的单位能耗与良率波动情况，指出单耗偏高的批次并给出只读排查建议。",
    },
}


class QuickInsightRequest(BaseModel):
    preset: Literal["daily_report", "batch_compare"]
    max_tokens: int = Field(default=768, ge=64, le=2048)


@ai_router.get("/presets")
async def list_ai_presets() -> dict[str, Any]:
    """返回 AI 只读助手内置的一键分析快捷指令列表。"""
    return ok({"presets": [{"id": k, **v} for k, v in QUICK_PRESETS.items()]})


@ai_router.post("/quick-insight")
async def ai_quick_insight(req: QuickInsightRequest) -> StreamingResponse:
    """一键触发预设只读分析问答（日报生成 / 批次单耗对比）。"""
    preset_cfg = QUICK_PRESETS[req.preset]
    chat_req = ChatRequest(
        prompt=preset_cfg["prompt"],
        include_context=True,
        context_scope=preset_cfg["scope"],  # type: ignore[arg-type]
        max_tokens=req.max_tokens,
    )
    return await ai_chat_stream(chat_req)
