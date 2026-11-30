"""SCADA HMI 仿真扩展（simulate 模式专用，幂等预置五栋五层与 8 大类暖通冷热源物理联动）。

功能：
1. 幂等创建「QECS 制造园区 -> A/B/C/D/F 栋 -> B1/1F/2F/3F/RF 五层」空间树与默认园区总览布局（全部 is_demo=1）；
2. 保留 A栋 2F 标杆空调机组 `A-AHU-203`（24 个标准语义点位 + 近 1 小时 20 点历史 Sparkline + 2 条示范活动告警）；
3. 跨 A/B/C/D/F 五栋补齐 8 大类暖通冷热源标杆设备（冰机/水泵换热站/空调箱/洁净AHU/新风机组/冷却塔/空气源热泵/排风洗涤塔）；
4. 幂等预置 4 个分级演示账号（L0~L3，口令 qecs1234）；
5. `tick_scada_simulation()` 读取各设备当前控制设定值，按热力学与流体惯性模型平滑更新全部监测反馈点。
"""
from __future__ import annotations

import json
import random
import sqlite3
import time
from typing import Any

import auth
import db
from settings import QUALITY_OK

BUILDINGS_SCADA: tuple[tuple[str, str, int], ...] = (
    ("A", "A栋", 1),
    ("B", "B栋", 2),
    ("C", "C栋", 3),
    ("D", "D栋", 4),
    ("F", "F栋", 5),
)

FLOORS_SCADA: tuple[tuple[str, str, int], ...] = (
    ("B1", "地下室", 0),
    ("1F", "1楼", 1),
    ("2F", "2楼", 2),
    ("3F", "3楼", 3),
    ("RF", "楼顶", 4),
)

DEFAULT_SITE_NODES_LAYOUT: dict[str, dict[str, float]] = {
    "A": {"pos_x": 22.0, "pos_y": 32.0},
    "B": {"pos_x": 52.0, "pos_y": 28.0},
    "C": {"pos_x": 80.0, "pos_y": 32.0},
    "D": {"pos_x": 34.0, "pos_y": 70.0},
    "F": {"pos_x": 68.0, "pos_y": 70.0},
}

# 16 个监测反馈点位定义：(semantic_role, 显示名, data_type, unit, decimals, init_val, min_val, max_val)
AHU_MONITOR_SPECS: tuple[tuple[str, str, str, str, int, float, float | None, float | None], ...] = (
    ("supply_temp", "A-AHU-203-送风温度", "f32", "℃", 1, 21.8, 5.0, 40.0),
    ("supply_rh", "A-AHU-203-送风湿度", "f32", "%", 1, 48.5, 10.0, 95.0),
    ("return_temp", "A-AHU-203-回风温度", "f32", "℃", 1, 25.2, 5.0, 45.0),
    ("return_rh", "A-AHU-203-回风湿度", "f32", "%", 1, 53.0, 10.0, 95.0),
    ("room_dp", "A-AHU-203-房间压差", "f32", "Pa", 1, 18.5, -20.0, 60.0),
    ("sf_run", "A-AHU-203-送风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("sf_fault", "A-AHU-203-送风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("sf_remote", "A-AHU-203-送风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("sf_freq_fb", "A-AHU-203-送风机频率反馈", "f32", "Hz", 1, 42.0, 0.0, 55.0),
    ("rf_run", "A-AHU-203-回风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("rf_fault", "A-AHU-203-回风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("rf_remote", "A-AHU-203-回风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("rf_freq_fb", "A-AHU-203-回风机频率反馈", "f32", "Hz", 1, 36.0, 0.0, 55.0),
    ("cw_valve_fb", "A-AHU-203-冷水阀开度反馈", "f32", "%", 1, 46.0, 0.0, 100.0),
    ("hepa_dp", "A-AHU-203-高效过滤器压差", "f32", "Pa", 1, 245.0, 0.0, 500.0),
    ("freeze_alarm", "A-AHU-203-防冻开关报警", "bool", "", 0, 0.0, 0.0, 1.0),
)

# 8 个远程控制点位定义：
# (semantic_role, 显示名, data_type, unit, decimals, init_val, write_min, write_max, min_level, is_critical, mode_role)
AHU_CONTROL_SPECS: tuple[
    tuple[str, str, str, str, int, float, float, float, int, int, str], ...
] = (
    ("sf_cmd", "A-AHU-203-送风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "sf_remote"),
    ("sf_freq_sp", "A-AHU-203-送风机频率设定", "f32", "Hz", 1, 42.0, 0.0, 50.0, 2, 0, "sf_remote"),
    ("rf_cmd", "A-AHU-203-回风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "rf_remote"),
    ("rf_freq_sp", "A-AHU-203-回风机频率设定", "f32", "Hz", 1, 36.0, 0.0, 50.0, 2, 0, "rf_remote"),
    ("cw_valve_sp", "A-AHU-203-冷水阀开度设定", "f32", "%", 1, 46.0, 0.0, 100.0, 3, 1, "sf_remote"),
    ("temp_sp", "A-AHU-203-送风温度设定", "f32", "℃", 1, 22.0, 16.0, 28.0, 2, 0, "sf_remote"),
    ("rh_sp", "A-AHU-203-送风湿度设定", "f32", "%", 1, 50.0, 35.0, 65.0, 2, 0, "sf_remote"),
    ("mode_auto", "A-AHU-203-手自动模式切换", "bool", "", 0, 1.0, 0.0, 1.0, 3, 1, "sf_remote"),
)

# 其余 7 大类暖通冷热源设备标准点位模板（标签自动拼接 `{device_name}-{label}`）
MonitorSpec = tuple[str, str, str, str, int, float, float | None, float | None]
ControlSpec = tuple[str, str, str, str, int, float, float, float, int, int, str]

CHILLER_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("run", "运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("load_pct", "电流负载率", "f32", "%", 1, 68.0, 0.0, 110.0),
    ("power_kw", "主机实时功率", "f32", "kW", 1, 185.0, 0.0, 500.0),
    ("chw_supply_t", "冷冻水出水温度", "f32", "℃", 1, 7.2, 2.0, 25.0),
    ("chw_return_t", "冷冻水回水温度", "f32", "℃", 1, 12.1, 4.0, 30.0),
    ("cw_supply_t", "冷却水进水温度", "f32", "℃", 1, 30.5, 15.0, 45.0),
    ("cw_return_t", "冷却水出水温度", "f32", "℃", 1, 35.2, 18.0, 50.0),
    ("chw_flow_sw", "冷冻水流开关", "bool", "", 0, 1.0, 0.0, 1.0),
    ("cw_flow_sw", "冷却水流开关", "bool", "", 0, 1.0, 0.0, 1.0),
    ("evap_press", "蒸发器压力", "f32", "MPa", 2, 0.36, 0.1, 1.0),
    ("cond_press", "冷凝器压力", "f32", "MPa", 2, 0.92, 0.3, 2.0),
    ("cop", "实时能效COP", "f32", "", 2, 5.4, 0.0, 10.0),
)

CHILLER_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("start_stop_cmd", "主机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "remote"),
    ("chw_temp_sp", "冷冻水出水温度设定", "f32", "℃", 1, 7.0, 5.0, 12.0, 2, 0, "remote"),
    ("demand_limit_sp", "最大需量限载设定", "f32", "%", 1, 85.0, 40.0, 100.0, 3, 0, "remote"),
    ("group_mode", "群控联锁模式", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "remote"),
)

PUMP_STATION_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("pump_1_run", "1#水泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("pump_2_run", "2#水泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("pump_3_run", "3#备用泵运行", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fault", "泵组综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("freq_fb", "变频器频率反馈", "f32", "Hz", 1, 43.5, 0.0, 55.0),
    ("inlet_press", "集水器入口压力", "f32", "MPa", 2, 0.22, 0.0, 1.2),
    ("outlet_press", "分水器出口压力", "f32", "MPa", 2, 0.54, 0.0, 1.5),
    ("diff_press", "供回水压差", "f32", "MPa", 2, 0.32, 0.0, 1.0),
    ("flow_rate", "瞬时流量", "f32", "m³/h", 1, 245.0, 0.0, 600.0),
    ("sec_supply_t", "二次侧供水温度", "f32", "℃", 1, 8.1, 2.0, 25.0),
    ("sec_return_t", "二次侧回水温度", "f32", "℃", 1, 13.0, 4.0, 30.0),
)

PUMP_STATION_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("pump_cmd", "泵组启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "remote"),
    ("freq_sp", "水泵频率设定", "f32", "Hz", 1, 44.0, 20.0, 50.0, 2, 0, "remote"),
    ("press_sp", "供回水压差设定", "f32", "MPa", 2, 0.32, 0.2, 0.6, 2, 0, "remote"),
    ("auto_rotate", "自动轮换模式", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "remote"),
)

AH_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("supply_temp", "送风温度", "f32", "℃", 1, 22.6, 5.0, 40.0),
    ("return_temp", "回风温度", "f32", "℃", 1, 25.4, 5.0, 45.0),
    ("fan_run", "风机运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_fault", "风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fan_remote", "风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_freq_fb", "风机频率反馈", "f32", "Hz", 1, 38.0, 0.0, 55.0),
    ("valve_fb", "表冷阀开度反馈", "f32", "%", 1, 42.0, 0.0, 100.0),
    ("filter_dp", "过滤器压差", "f32", "Pa", 1, 118.0, 0.0, 400.0),
)

AH_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("fan_cmd", "风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "fan_remote"),
    ("fan_freq_sp", "风机频率设定", "f32", "Hz", 1, 38.0, 0.0, 50.0, 2, 0, "fan_remote"),
    ("valve_cmd", "水阀开度设定", "f32", "%", 1, 42.0, 0.0, 100.0, 3, 0, "fan_remote"),
    ("temp_sp", "送风温度设定", "f32", "℃", 1, 22.5, 16.0, 28.0, 2, 0, "fan_remote"),
    ("mode_auto", "手自动模式切换", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "fan_remote"),
)

MAU_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("outdoor_temp", "室外新风温度", "f32", "℃", 1, 31.2, -15.0, 50.0),
    ("outdoor_rh", "室外新风湿度", "f32", "%", 1, 68.0, 5.0, 100.0),
    ("dew_temp", "表冷露点温度", "f32", "℃", 1, 13.2, 4.0, 28.0),
    ("supply_temp", "送风温度", "f32", "℃", 1, 20.4, 5.0, 40.0),
    ("supply_rh", "送风湿度", "f32", "%", 1, 46.5, 10.0, 95.0),
    ("oa_damper_fb", "新风阀开到位", "bool", "", 0, 1.0, 0.0, 1.0),
    ("f1_dp", "初效过滤压差", "f32", "Pa", 1, 65.0, 0.0, 300.0),
    ("f2_dp", "中效过滤压差", "f32", "Pa", 1, 132.0, 0.0, 400.0),
    ("f3_dp", "亚高效过滤压差", "f32", "Pa", 1, 215.0, 0.0, 500.0),
    ("fan_run", "送风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_fault", "送风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fan_remote", "送风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_freq_fb", "送风机频率反馈", "f32", "Hz", 1, 44.0, 0.0, 55.0),
    ("precool_fb", "预冷水阀反馈", "f32", "%", 1, 58.0, 0.0, 100.0),
    ("reheat_fb", "再热水阀反馈", "f32", "%", 1, 22.0, 0.0, 100.0),
    ("hum_fb", "加湿阀开度反馈", "f32", "%", 1, 15.0, 0.0, 100.0),
)

MAU_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("oa_damper_cmd", "新风电动阀指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "fan_remote"),
    ("fan_cmd", "送风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "fan_remote"),
    ("fan_freq_sp", "送风机频率设定", "f32", "Hz", 1, 44.0, 0.0, 50.0, 2, 0, "fan_remote"),
    ("dew_temp_sp", "露点温度设定", "f32", "℃", 1, 13.0, 10.0, 18.0, 2, 0, "fan_remote"),
    ("supply_temp_sp", "送风温度设定", "f32", "℃", 1, 20.5, 16.0, 26.0, 2, 0, "fan_remote"),
    ("mode_auto", "手自动模式切换", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "fan_remote"),
)

COOLING_TOWER_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("fan_run", "塔顶风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_fault", "风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fan_remote", "风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_freq_fb", "风机频率反馈", "f32", "Hz", 1, 39.0, 0.0, 55.0),
    ("inlet_temp", "进塔水温", "f32", "℃", 1, 35.2, 15.0, 50.0),
    ("outlet_temp", "出塔水温", "f32", "℃", 1, 30.4, 15.0, 45.0),
    ("basin_lvl", "集水盘液位", "f32", "%", 1, 78.0, 0.0, 100.0),
    ("cond_us", "循环水电导率", "f32", "μS/cm", 1, 620.0, 0.0, 2500.0),
    ("inlet_valve_fb", "进水电动阀反馈", "bool", "", 0, 1.0, 0.0, 1.0),
    ("freeze_heater_run", "防冻电伴热运行", "bool", "", 0, 0.0, 0.0, 1.0),
)

COOLING_TOWER_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("fan_cmd", "风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "fan_remote"),
    ("fan_freq_sp", "风机频率设定", "f32", "Hz", 1, 39.0, 0.0, 50.0, 2, 0, "fan_remote"),
    ("outlet_temp_sp", "出塔水温设定", "f32", "℃", 1, 30.0, 24.0, 34.0, 2, 0, "fan_remote"),
    ("blowdown_valve_cmd", "排污阀控制", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "fan_remote"),
    ("makeup_valve_cmd", "补水阀控制", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "fan_remote"),
)

HEAT_PUMP_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("run", "主机运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "主机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("defrost_state", "除霜状态", "bool", "", 0, 0.0, 0.0, 1.0),
    ("hw_supply_t", "热水出水温度", "f32", "℃", 1, 51.8, 15.0, 70.0),
    ("hw_return_t", "热水回水温度", "f32", "℃", 1, 46.2, 15.0, 65.0),
    ("tank_temp", "保温水箱温度", "f32", "℃", 1, 52.5, 15.0, 70.0),
    ("tank_level", "水箱液位", "f32", "%", 1, 82.0, 0.0, 100.0),
    ("ambient_temp", "室外环境温度", "f32", "℃", 1, 18.5, -20.0, 45.0),
    ("power_kw", "主机实时功率", "f32", "kW", 1, 34.2, 0.0, 120.0),
)

HEAT_PUMP_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("start_stop_cmd", "主机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("work_mode", "制冷/制热模式", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("tank_temp_sp", "水箱目标温度设定", "f32", "℃", 1, 52.0, 35.0, 60.0, 2, 0, "remote"),
    ("circ_pump_cmd", "循环水泵指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("makeup_valve_cmd", "水箱补水阀指令", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "remote"),
)

EXHAUST_SCRUBBER_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("fan_run", "排风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_fault", "排风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fan_remote", "排风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fan_freq_fb", "排风机频率反馈", "f32", "Hz", 1, 41.0, 0.0, 55.0),
    ("duct_press", "风管负压", "f32", "Pa", 1, -185.0, -500.0, 50.0),
    ("tower_dp", "洗涤塔压损", "f32", "Pa", 1, 320.0, 0.0, 800.0),
    ("circ_pump_run", "喷淋循环泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("sump_lvl", "洗涤塔液位", "f32", "%", 1, 72.0, 0.0, 100.0),
    ("ph_val", "循环液pH值", "f32", "pH", 2, 7.4, 0.0, 14.0),
    ("voc_val", "排放VOC浓度", "f32", "mg/m³", 1, 18.5, 0.0, 200.0),
)

EXHAUST_SCRUBBER_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("fan_cmd", "排风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "fan_remote"),
    ("fan_freq_sp", "排风机频率设定", "f32", "Hz", 1, 41.0, 0.0, 50.0, 2, 0, "fan_remote"),
    ("duct_press_sp", "风管负压设定", "f32", "Pa", 1, -180.0, -350.0, -50.0, 2, 0, "fan_remote"),
    ("circ_pump_cmd", "循环泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "fan_remote"),
    ("dosing_cmd", "加药泵控制指令", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "fan_remote"),
    ("lead_lag_mode", "主备轮换模式", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "fan_remote"),
)

AIR_COMPRESSOR_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("run", "运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("load_state", "加卸载状态", "u16", "", 0, 1.0, 0.0, 2.0),
    ("discharge_press", "排气压力", "f32", "MPa", 2, 0.74, 0.0, 1.2),
    ("discharge_temp", "排气温度", "f32", "℃", 1, 81.5, 20.0, 120.0),
    ("header_press", "母管压力", "f32", "MPa", 2, 0.72, 0.0, 1.2),
    ("current_a", "主机电流", "f32", "A", 1, 142.0, 0.0, 300.0),
    ("power_kw", "实时功率", "f32", "kW", 1, 78.5, 0.0, 200.0),
    ("oil_filter_dp", "油滤压差", "f32", "MPa", 2, 0.08, 0.0, 0.5),
    ("air_filter_dp", "空滤压差", "f32", "MPa", 2, 0.04, 0.0, 0.5),
    ("sep_dp", "油分压差", "f32", "MPa", 2, 0.12, 0.0, 0.5),
    ("dryer_dew_t", "冷干机露点", "f32", "℃", 1, 3.4, -20.0, 30.0),
)

AIR_COMPRESSOR_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("start_stop_cmd", "空压机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "remote"),
    ("load_unload_cmd", "手动加卸载指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("load_press_sp", "加载压力设定", "f32", "MPa", 2, 0.68, 0.55, 0.75, 3, 0, "remote"),
    ("unload_press_sp", "卸载压力设定", "f32", "MPa", 2, 0.80, 0.75, 0.90, 3, 0, "remote"),
    ("lead_lag_mode", "主备联控模式", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "remote"),
)

VACUUM_PUMP_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("run", "运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("header_vac", "母管真空度", "f32", "kPa", 1, -82.5, -101.0, 0.0),
    ("pump_temp", "泵体温度", "f32", "℃", 1, 64.0, 15.0, 110.0),
    ("current_a", "运行电流", "f32", "A", 1, 26.4, 0.0, 100.0),
    ("power_kw", "实时功率", "f32", "kW", 1, 14.2, 0.0, 60.0),
    ("oil_or_water_lvl", "油/液位", "f32", "%", 1, 84.0, 0.0, 100.0),
    ("inlet_valve_fb", "进气阀反馈", "bool", "", 0, 1.0, 0.0, 1.0),
)

VACUUM_PUMP_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("start_stop_cmd", "真空泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("inlet_valve_cmd", "进气阀控制指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("vac_start_sp", "启泵真空度设定", "f32", "kPa", 1, -75.0, -95.0, -60.0, 3, 0, "remote"),
    ("vac_stop_sp", "停泵真空度设定", "f32", "kPa", 1, -88.0, -98.0, -75.0, 3, 0, "remote"),
    ("auto_rotate", "自动轮换模式", "bool", "", 0, 1.0, 0.0, 1.0, 3, 0, "remote"),
)

GAS_STATION_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("run", "运行状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("n2_purity", "氮气纯度", "f32", "%", 2, 99.94, 95.0, 100.0),
    ("o2_ppm", "残氧含量", "f32", "ppm", 1, 600.0, 0.0, 50000.0),
    ("dew_temp", "露点温度", "f32", "℃", 1, -42.5, -70.0, 20.0),
    ("header_press", "供气母管压力", "f32", "MPa", 2, 0.62, 0.0, 1.0),
    ("flow_nm3h", "瞬时产气流量", "f32", "Nm³/h", 1, 185.0, 0.0, 500.0),
    ("tank_lvl", "储罐液位", "f32", "%", 1, 76.0, 0.0, 100.0),
    ("tower_state", "吸附塔切换状态", "bool", "", 0, 1.0, 0.0, 1.0),
)

GAS_STATION_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("start_stop_cmd", "制氮机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("purity_low_sp", "纯度下限设定", "f32", "%", 2, 99.9, 99.0, 99.99, 3, 0, "remote"),
    ("press_sp", "供气压力设定", "f32", "MPa", 2, 0.62, 0.4, 0.8, 3, 0, "remote"),
    ("vent_valve_cmd", "排空阀控制", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "remote"),
)

PURE_WATER_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("raw_tank_lvl", "原水箱液位", "f32", "%", 1, 78.0, 0.0, 100.0),
    ("pure_tank_lvl", "纯水箱液位", "f32", "%", 1, 85.0, 0.0, 100.0),
    ("ro_in_press", "RO进水压力", "f32", "MPa", 2, 1.15, 0.0, 2.0),
    ("ro_out_press", "RO浓水压力", "f32", "MPa", 2, 0.92, 0.0, 2.0),
    ("ro_dp", "RO膜压差", "f32", "MPa", 2, 0.23, 0.0, 1.0),
    ("cond_us", "产水电导率", "f32", "μS/cm", 2, 1.4, 0.0, 50.0),
    ("res_mohm", "EDI电阻率", "f32", "MΩ·cm", 1, 16.8, 0.0, 18.2),
    ("prod_flow", "产水流量", "f32", "m³/h", 1, 18.5, 0.0, 50.0),
    ("conc_flow", "浓水流量", "f32", "m³/h", 1, 4.2, 0.0, 20.0),
    ("raw_pump_run", "原水泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("hp_pump_run", "高压泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("supply_pump_run", "供水泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("uv_run", "UV杀菌运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
)

PURE_WATER_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("sys_mode", "系统运行模式", "u16", "", 0, 1.0, 0.0, 2.0, 2, 0, "remote"),
    ("raw_pump_cmd", "原水泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("hp_pump_cmd", "高压泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "remote"),
    ("supply_pump_cmd", "供水泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("flush_valve_cmd", "冲洗阀控制指令", "bool", "", 0, 0.0, 0.0, 1.0, 3, 0, "remote"),
    ("cond_alarm_sp", "电导率报警上限", "f32", "μS/cm", 1, 5.0, 0.5, 10.0, 3, 0, "remote"),
)

WASTEWATER_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("eq_tank_lvl", "调节池液位", "f32", "%", 1, 62.0, 0.0, 100.0),
    ("eff_tank_lvl", "排放池液位", "f32", "%", 1, 48.0, 0.0, 100.0),
    ("ph_val", "出水pH值", "f32", "pH", 2, 7.25, 0.0, 14.0),
    ("orp_mv", "氧化还原电位ORP", "f32", "mV", 1, 265.0, -500.0, 1000.0),
    ("cod_mgl", "出水COD浓度", "f32", "mg/L", 1, 38.0, 0.0, 500.0),
    ("nh3n_mgl", "出水氨氮浓度", "f32", "mg/L", 1, 2.4, 0.0, 50.0),
    ("eff_flow", "排放流量", "f32", "m³/h", 1, 14.6, 0.0, 100.0),
    ("lift_pump_run", "提升泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("blower_run", "曝气风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("mixer_run", "搅拌机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("dosing_pump_run", "加药泵运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("discharge_valve_fb", "排放电动阀反馈", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fault", "综合故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
)

WASTEWATER_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("lift_pump_cmd", "提升泵启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("blower_cmd", "曝气风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("mixer_cmd", "搅拌机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
    ("dosing_freq_sp", "加药泵频率设定", "f32", "Hz", 1, 28.0, 0.0, 50.0, 3, 0, "remote"),
    ("discharge_valve_cmd", "排放阀控制指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "remote"),
    ("ph_low_sp", "pH下限设定", "f32", "pH", 1, 6.5, 6.0, 7.0, 3, 0, "remote"),
    ("ph_high_sp", "pH上限设定", "f32", "pH", 1, 8.5, 7.5, 9.0, 3, 0, "remote"),
)

SAFETY_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("fire_tank_lvl", "消防水箱液位", "f32", "%", 1, 94.0, 0.0, 100.0),
    ("sprinkler_press", "喷淋管网压力", "f32", "MPa", 2, 0.78, 0.0, 1.6),
    ("hydrant_press", "消火栓管网压力", "f32", "MPa", 2, 0.82, 0.0, 1.6),
    ("fire_pump_run", "消防泵运行状态", "bool", "", 0, 0.0, 0.0, 1.0),
    ("fire_pump_auto", "消防泵自动巡检", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fire_pump_fault", "消防泵故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("leak_zone_alarm", "漏液报警状态", "bool", "", 0, 0.0, 0.0, 1.0),
    ("gas_lel_pct", "可燃气体浓度", "f32", "%LEL", 1, 0.4, 0.0, 100.0),
    ("gas_toxic_ppm", "有毒气体浓度", "f32", "ppm", 1, 0.2, 0.0, 50.0),
)

POWER_DIST_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("breaker_state", "主断路器状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("trip_fault", "跳闸故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("u_ab", "AB线电压", "f32", "V", 1, 401.2, 300.0, 460.0),
    ("u_bc", "BC线电压", "f32", "V", 1, 400.8, 300.0, 460.0),
    ("u_ca", "CA线电压", "f32", "V", 1, 401.5, 300.0, 460.0),
    ("i_a", "A相电流", "f32", "A", 1, 485.0, 0.0, 1600.0),
    ("i_b", "B相电流", "f32", "A", 1, 492.0, 0.0, 1600.0),
    ("i_c", "C相电流", "f32", "A", 1, 478.0, 0.0, 1600.0),
    ("p_kw", "总有功功率", "f32", "kW", 1, 326.5, 0.0, 1200.0),
    ("pf", "总功率因数", "f32", "", 2, 0.96, 0.0, 1.0),
    ("tx_temp_a", "A相绕组温度", "f32", "℃", 1, 64.2, 10.0, 150.0),
    ("tx_temp_b", "B相绕组温度", "f32", "℃", 1, 66.8, 10.0, 150.0),
    ("tx_temp_c", "C相绕组温度", "f32", "℃", 1, 63.5, 10.0, 150.0),
    ("busbar_temp", "母排温度", "f32", "℃", 1, 48.5, 10.0, 120.0),
    ("tx_fan_run", "冷却风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
)

POWER_DIST_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("tx_fan_cmd", "冷却风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "remote"),
)

UPS_GENERATOR_MONITOR_SPECS: tuple[MonitorSpec, ...] = (
    ("ups_mode", "UPS运行模式", "u16", "", 0, 1.0, 1.0, 3.0),
    ("load_pct", "UPS负载率", "f32", "%", 1, 46.5, 0.0, 110.0),
    ("power_kw", "输出功率", "f32", "kW", 1, 55.8, 0.0, 200.0),
    ("batt_soc", "蓄电池SOC", "f32", "%", 1, 99.0, 0.0, 100.0),
    ("batt_volt", "蓄电池电压", "f32", "V", 1, 538.4, 400.0, 600.0),
    ("batt_temp", "电池环境温度", "f32", "℃", 1, 24.6, 0.0, 60.0),
    ("bypass_alarm", "旁路切换告警", "bool", "", 0, 0.0, 0.0, 1.0),
    ("gen_run", "柴发运行状态", "bool", "", 0, 0.0, 0.0, 1.0),
    ("gen_fault", "柴发故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("gen_auto", "柴发自动就绪", "bool", "", 0, 1.0, 0.0, 1.0),
    ("fuel_lvl", "日用油箱液位", "f32", "%", 1, 88.0, 0.0, 100.0),
    ("coolant_temp", "冷却液温度", "f32", "℃", 1, 32.0, 0.0, 110.0),
    ("ats_pos", "ATS双电源位置", "bool", "", 0, 1.0, 0.0, 1.0),
    ("remote", "远程控制状态", "bool", "", 0, 1.0, 0.0, 1.0),
)

UPS_GENERATOR_CONTROL_SPECS: tuple[ControlSpec, ...] = (
    ("gen_test_cmd", "柴发空载试机指令", "bool", "", 0, 0.0, 0.0, 1.0, 3, 1, "remote"),
)

EQUIPMENT_SPECS: dict[str, tuple[tuple[MonitorSpec, ...], tuple[ControlSpec, ...]]] = {
    "chiller": (CHILLER_MONITOR_SPECS, CHILLER_CONTROL_SPECS),
    "pump_station": (PUMP_STATION_MONITOR_SPECS, PUMP_STATION_CONTROL_SPECS),
    "ah": (AH_MONITOR_SPECS, AH_CONTROL_SPECS),
    "mau": (MAU_MONITOR_SPECS, MAU_CONTROL_SPECS),
    "cooling_tower": (COOLING_TOWER_MONITOR_SPECS, COOLING_TOWER_CONTROL_SPECS),
    "heat_pump": (HEAT_PUMP_MONITOR_SPECS, HEAT_PUMP_CONTROL_SPECS),
    "exhaust_scrubber": (EXHAUST_SCRUBBER_MONITOR_SPECS, EXHAUST_SCRUBBER_CONTROL_SPECS),
    "air_compressor": (AIR_COMPRESSOR_MONITOR_SPECS, AIR_COMPRESSOR_CONTROL_SPECS),
    "vacuum_pump": (VACUUM_PUMP_MONITOR_SPECS, VACUUM_PUMP_CONTROL_SPECS),
    "gas_station": (GAS_STATION_MONITOR_SPECS, GAS_STATION_CONTROL_SPECS),
    "pure_water": (PURE_WATER_MONITOR_SPECS, PURE_WATER_CONTROL_SPECS),
    "wastewater": (WASTEWATER_MONITOR_SPECS, WASTEWATER_CONTROL_SPECS),
    "safety_monitor": (SAFETY_MONITOR_SPECS, ()),
    "power_dist": (POWER_DIST_MONITOR_SPECS, POWER_DIST_CONTROL_SPECS),
    "ups_generator": (UPS_GENERATOR_MONITOR_SPECS, UPS_GENERATOR_CONTROL_SPECS),
}

# Phase 2 跨五栋 16 台新增标杆设备（不含已有的 A-AHU-203）
PHASE2_DEVICES_SPECS: tuple[tuple[str, str, str, str, str, float, float, str], ...] = (
    ("A-CH-101", "A", "B1", "chiller", "chiller_v1", 30.0, 42.0, "A栋B1离心式冷水机组（1#冰机）"),
    ("A-PUMP-101", "A", "B1", "pump_station", "pump_station_v1", 68.0, 44.0, "A栋B1水泵组与板换站"),
    ("A-AH-101", "A", "1F", "ah", "ah_v1", 44.0, 48.0, "A栋1F生产车间空调箱"),
    ("A-MAU-201", "A", "2F", "mau", "mau_v1", 74.0, 42.0, "A栋2F洁净新风机组"),
    ("A-AH-301", "A", "3F", "ah", "ah_v1", 48.0, 46.0, "A栋3F工艺区空调箱"),
    ("A-CT-01", "A", "RF", "cooling_tower", "cooling_tower_v1", 26.0, 44.0, "A栋楼顶闭式冷却塔"),
    ("A-HP-01", "A", "RF", "heat_pump", "heat_pump_v1", 54.0, 46.0, "A栋楼顶空气源热泵机组"),
    ("A-EXH-01", "A", "RF", "exhaust_scrubber", "exhaust_scrubber_v1", 80.0, 44.0, "A栋楼顶排风机与废气洗涤塔"),
    ("B-CH-101", "B", "B1", "chiller", "chiller_v1", 36.0, 44.0, "B栋B1冷水机组"),
    ("B-AHU-201", "B", "2F", "ahu", "ahu_v1", 48.0, 46.0, "B栋2F洁净空调组合机组"),
    ("C-MAU-201", "C", "2F", "mau", "mau_v1", 52.0, 44.0, "C栋2F新风机组"),
    ("C-CT-01", "C", "RF", "cooling_tower", "cooling_tower_v1", 44.0, 46.0, "C栋楼顶冷却塔"),
    ("D-AH-101", "D", "1F", "ah", "ah_v1", 46.0, 48.0, "D栋1F空调箱"),
    ("D-HP-01", "D", "RF", "heat_pump", "heat_pump_v1", 52.0, 46.0, "D栋楼顶空气源热泵"),
    ("F-PUMP-101", "F", "B1", "pump_station", "pump_station_v1", 48.0, 44.0, "F栋B1水泵组与换热站"),
    ("F-EXH-01", "F", "RF", "exhaust_scrubber", "exhaust_scrubber_v1", 54.0, 46.0, "F栋楼顶排风机与废气洗涤塔"),
)

# Phase 3.1 跨五栋 16 台动力/水务/配电标杆设备（补齐全部 16 大类）
# (name, building_code, floor_no, equipment_type, template_id, pos_x, pos_y, remark, is_controllable)
PHASE3_DEVICES_SPECS: tuple[tuple[str, str, str, str, str, float, float, str, int], ...] = (
    ("A-AC-101", "A", "1F", "air_compressor", "air_compressor_v1", 62.0, 34.0, "A栋1F螺杆空压机（1#主机）", 1),
    ("B-AC-101", "B", "1F", "air_compressor", "air_compressor_v1", 62.0, 34.0, "B栋1F螺杆空压机", 1),
    ("A-VP-101", "A", "B1", "vacuum_pump", "vacuum_pump_v1", 82.0, 74.0, "A栋B1干式真空泵组", 1),
    ("C-VP-101", "C", "B1", "vacuum_pump", "vacuum_pump_v1", 78.0, 70.0, "C栋B1真空泵组", 1),
    ("A-N2-101", "A", "1F", "gas_station", "gas_station_v1", 84.0, 34.0, "A栋1F PSA制氮机与气体站", 1),
    ("D-N2-101", "D", "1F", "gas_station", "gas_station_v1", 84.0, 34.0, "D栋1F制氮机与气体站", 1),
    ("A-PW-101", "A", "B1", "pure_water", "pure_water_v1", 26.0, 74.0, "A栋B1 RO/EDI纯水系统", 1),
    ("B-PW-101", "B", "B1", "pure_water", "pure_water_v1", 28.0, 72.0, "B栋B1 RO/EDI纯水系统", 1),
    ("A-WWT-101", "A", "B1", "wastewater", "wastewater_v1", 54.0, 74.0, "A栋B1污水处理站(WWT)", 1),
    ("F-WWT-101", "F", "B1", "wastewater", "wastewater_v1", 54.0, 72.0, "F栋B1污水处理站(WWT)", 1),
    ("A-SAFE-B1", "A", "B1", "safety_monitor", "safety_monitor_v1", 86.0, 26.0, "A栋B1消防水务与漏液/气体安全监测（只监不控）", 0),
    ("A-SAFE-2F", "A", "2F", "safety_monitor", "safety_monitor_v1", 20.0, 74.0, "A栋2F洁净区漏液与气体安全监测（只监不控）", 0),
    ("A-TX-101", "A", "1F", "power_dist", "power_dist_v1", 22.0, 34.0, "A栋1F 10kV/0.4kV干式变压器与配电柜", 1),
    ("C-TX-101", "C", "1F", "power_dist", "power_dist_v1", 24.0, 36.0, "C栋1F干式变压器与配电柜", 1),
    ("A-UPS-101", "A", "1F", "ups_generator", "ups_generator_v1", 42.0, 34.0, "A栋1F UPS与柴油发电机组", 1),
    ("D-UPS-101", "D", "1F", "ups_generator", "ups_generator_v1", 42.0, 34.0, "D栋1F UPS与柴油发电机组", 1),
)

DEMO_USERS: tuple[tuple[str, str, int], ...] = (
    ("viewer", "大屏只读", 0),
    ("inspector", "值班巡检", 1),
    ("operator", "中控操作员", 2),
    ("engineer", "工艺工程师", 3),
)

DEMO_USER_PASSWORD: str = "qecs1234"


def _ensure_site_node(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE building_code='SITE' AND parent_id IS NULL LIMIT 1"
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
        "VALUES ('QECS 制造园区', NULL, 'area', 0, 1, 1, 'SITE', '')"
    )
    return int(cur.lastrowid or 0)


def _ensure_site_overview_view(conn: sqlite3.Connection, site_id: int) -> None:
    row = conn.execute("SELECT id FROM scada_view WHERE code='site_overview' LIMIT 1").fetchone()
    if row is not None:
        return
    layout = json.dumps({"nodes": DEFAULT_SITE_NODES_LAYOUT}, ensure_ascii=False)
    conn.execute(
        "INSERT INTO scada_view (code, name, view_type, node_id, layout_json, is_demo) "
        "VALUES ('site_overview', '园区总览', 'site_overview', ?, ?, 1)",
        (site_id, layout),
    )


def _ensure_building_node(conn: sqlite3.Connection, site_id: int, code: str, name: str, sort_order: int) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE parent_id=? AND building_code=? AND floor_no='' LIMIT 1",
        (site_id, code),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
        "VALUES (?, ?, 'building', ?, 1, 1, ?, '')",
        (name, site_id, sort_order, code),
    )
    return int(cur.lastrowid or 0)


def _ensure_floor_node(
    conn: sqlite3.Connection,
    building_id: int,
    building_code: str,
    floor_no: str,
    remark: str,
    sort_order: int,
) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE parent_id=? AND floor_no=? LIMIT 1",
        (building_id, floor_no),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node "
        "(name, parent_id, kind, sort_order, is_active, is_demo, remark, building_code, floor_no) "
        "VALUES (?, ?, 'floor', ?, 1, 1, ?, ?, ?)",
        (floor_no, building_id, sort_order, remark, building_code, floor_no),
    )
    return int(cur.lastrowid or 0)


def _ensure_ahu_device(conn: sqlite3.Connection, building_id: int, floor_id: int) -> int:
    row = conn.execute("SELECT id, pos_x, pos_y FROM device WHERE name='A-AHU-203' LIMIT 1").fetchone()
    if row is not None:
        dev_id = int(row["id"])
        px = float(row["pos_x"] or 0.0)
        py = float(row["pos_y"] or 0.0)
        if px == 0.0 and py == 0.0:
            px, py = 42.0, 45.0
        conn.execute(
            "UPDATE device SET node_id=?, building_node_id=?, floor_node_id=?, "
            "equipment_type='ahu', template_id='ahu_v1', protocol='simulate', "
            "is_controllable=1, is_enabled=1, pos_x=?, pos_y=? "
            "WHERE id=?",
            (floor_id, building_id, floor_id, px, py, dev_id),
        )
        return dev_id
    now = int(time.time())
    cur = conn.execute(
        "INSERT INTO device "
        "(name, node_id, protocol, host, port, timeout_ms, retry, poll_interval, "
        " is_enabled, is_demo, last_ok_at, remark, is_controllable, "
        " equipment_type, building_node_id, floor_node_id, template_id, pos_x, pos_y) "
        "VALUES ('A-AHU-203', ?, 'simulate', '127.0.0.1', 502, 3000, 2, 10, "
        " 1, 1, ?, 'A栋2F洁净空调组合机组（SCADA示范设备）', 1, "
        " 'ahu', ?, ?, 'ahu_v1', 42.0, 45.0)",
        (floor_id, now, building_id, floor_id),
    )
    return int(cur.lastrowid or 0)


def _ensure_scada_device(
    conn: sqlite3.Connection,
    *,
    name: str,
    building_id: int,
    floor_id: int,
    equipment_type: str,
    template_id: str,
    pos_x: float,
    pos_y: float,
    remark: str,
    is_controllable: int = 1,
) -> int:
    ctrl_flag = 1 if int(is_controllable) else 0
    row = conn.execute("SELECT id, pos_x, pos_y FROM device WHERE name=? LIMIT 1", (name,)).fetchone()
    if row is not None:
        dev_id = int(row["id"])
        px = float(row["pos_x"] or 0.0)
        py = float(row["pos_y"] or 0.0)
        if px == 0.0 and py == 0.0:
            px, py = pos_x, pos_y
        conn.execute(
            "UPDATE device SET node_id=?, building_node_id=?, floor_node_id=?, "
            "equipment_type=?, template_id=?, protocol='simulate', "
            "is_controllable=?, is_enabled=1, pos_x=?, pos_y=? "
            "WHERE id=?",
            (floor_id, building_id, floor_id, equipment_type, template_id, ctrl_flag, px, py, dev_id),
        )
        return dev_id
    now = int(time.time())
    cur = conn.execute(
        "INSERT INTO device "
        "(name, node_id, protocol, host, port, timeout_ms, retry, poll_interval, "
        " is_enabled, is_demo, last_ok_at, remark, is_controllable, "
        " equipment_type, building_node_id, floor_node_id, template_id, pos_x, pos_y) "
        "VALUES (?, ?, 'simulate', '127.0.0.1', 502, 3000, 2, 10, "
        " 1, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (name, floor_id, now, remark, ctrl_flag, equipment_type, building_id, floor_id, template_id, pos_x, pos_y),
    )
    return int(cur.lastrowid or 0)


def _ensure_scada_point(
    conn: sqlite3.Connection,
    device_id: int,
    reg_offset: int,
    *,
    name: str,
    semantic_role: str,
    data_type: str,
    unit: str,
    display_decimals: int,
    min_val: float | None = None,
    max_val: float | None = None,
    is_writable: int = 0,
    write_min_val: float | None = None,
    write_max_val: float | None = None,
    min_write_level: int = 2,
    is_critical_control: int = 0,
    mode_point_id: int | None = None,
) -> int:
    row = conn.execute(
        "SELECT id FROM point WHERE device_id=? AND semantic_role=? LIMIT 1",
        (device_id, semantic_role),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    reg_count = 1 if data_type == "bool" else 2
    cur = conn.execute(
        "INSERT INTO point "
        "(name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, byte_order, "
        " scale, offset_const, min_val, max_val, unit, point_role, is_enabled, is_demo, "
        " area_code, db_number, bit_offset, is_writable, write_min_val, write_max_val, "
        " semantic_role, display_decimals, mode_point_id, min_write_level, is_critical_control) "
        "VALUES (?, ?, 1, 3, ?, ?, ?, 'ABCD', 1, 0, ?, ?, ?, 'telemetry', 1, 1, "
        " 'DB', 10, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name, device_id, reg_offset, reg_count, data_type,
            min_val, max_val, unit,
            is_writable, write_min_val, write_max_val,
            semantic_role, display_decimals, mode_point_id, min_write_level, is_critical_control,
        ),
    )
    return int(cur.lastrowid or 0)


def _seed_ahu_history_if_empty(
    conn: sqlite3.Connection,
    points: dict[str, int],
    init_values: dict[str, float],
    rng: random.Random,
) -> None:
    """若 A-AHU-203 尚无历史读数，写入近 1 小时 20 个间隔 3 分钟的平滑采样点。"""
    probe_pid = points["supply_temp"]
    exists = conn.execute(
        "SELECT 1 FROM reading WHERE point_id=? LIMIT 1", (probe_pid,)
    ).fetchone()
    if exists is not None:
        return

    now = int(time.time())
    steps = 20
    step_sec = 180
    rows: list[tuple[int, int, float, int]] = []
    latest_rows: list[tuple[int, int, float, int]] = []

    for i in range(steps):
        ts = now - (steps - 1 - i) * step_sec
        wave = (i - steps + 1) / float(steps)
        for role, pid in points.items():
            base = init_values[role]
            if role == "supply_temp":
                val = round(base + 0.45 * wave + rng.uniform(-0.18, 0.18), 2)
            elif role == "supply_rh":
                val = round(base - 0.8 * wave + rng.uniform(-0.5, 0.5), 2)
            elif role == "return_temp":
                val = round(base + 0.35 * wave + rng.uniform(-0.15, 0.15), 2)
            elif role == "return_rh":
                val = round(base - 0.6 * wave + rng.uniform(-0.5, 0.5), 2)
            elif role == "room_dp":
                val = round(base + rng.uniform(-0.4, 0.4), 2)
            elif role == "sf_freq_fb":
                val = round(base + rng.uniform(-0.3, 0.3), 2)
            elif role == "rf_freq_fb":
                val = round(base + rng.uniform(-0.3, 0.3), 2)
            elif role == "cw_valve_fb":
                val = round(max(0.0, min(100.0, base + 1.5 * wave + rng.uniform(-0.8, 0.8))), 2)
            elif role == "hepa_dp":
                val = round(max(242.0, min(252.0, base + rng.uniform(-2.5, 3.0))), 2)
            else:
                val = float(base)
            rows.append((pid, ts, val, QUALITY_OK))
            if i == steps - 1:
                latest_rows.append((pid, ts, val, QUALITY_OK))

    conn.executemany(
        "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
        rows,
    )
    conn.executemany(
        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
        "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
        "WHERE excluded.ts >= reading_latest.ts",
        latest_rows,
    )


def _seed_generic_history_if_empty(
    conn: sqlite3.Connection,
    points: dict[str, int],
    init_values: dict[str, float],
    bool_roles: set[str],
    writable_roles: set[str],
    rng: random.Random,
    steps: int = 16,
) -> None:
    """为新增 7 类设备（及 B-AHU-201）写入近 1 小时平滑历史 Sparkline 采样点。"""
    if not points:
        return
    probe_pid = next(iter(points.values()))
    exists = conn.execute(
        "SELECT 1 FROM reading WHERE point_id=? LIMIT 1", (probe_pid,)
    ).fetchone()
    if exists is not None:
        return

    now = int(time.time())
    step_sec = max(120, 3600 // steps)
    rows: list[tuple[int, int, float, int]] = []
    latest_rows: list[tuple[int, int, float, int]] = []

    for i in range(steps):
        ts = now - (steps - 1 - i) * step_sec
        wave = (i - steps + 1) / float(steps)
        for role, pid in points.items():
            base = float(init_values[role])
            if role in bool_roles or role in writable_roles:
                val = base
            else:
                jitter_scale = max(0.02, abs(base) * 0.015)
                if abs(base) <= 1.5:
                    jitter_scale = 0.015
                val = round(base + jitter_scale * 0.8 * wave + rng.uniform(-jitter_scale, jitter_scale), 2)
            rows.append((pid, ts, val, QUALITY_OK))
            if i == steps - 1:
                latest_rows.append((pid, ts, val, QUALITY_OK))

    conn.executemany(
        "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
        rows,
    )
    conn.executemany(
        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
        "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
        "WHERE excluded.ts >= reading_latest.ts",
        latest_rows,
    )


def _ensure_demo_alarms(conn: sqlite3.Connection, points: dict[str, int]) -> None:
    """幂等预置 2 条 A-AHU-203 示范活动告警（UNACK），供前端底部警报条展示与 ACK 测试。"""
    now = int(time.time())
    specs = (
        (
            "power_anomaly",
            "A-AHU-203 高效过滤器压差偏高预警",
            points["hepa_dp"],
            "warn",
            "高效过滤器压差 248.5 Pa，接近 250 Pa 更换预警线",
            now - 900,
        ),
        (
            "power_anomaly",
            "A-AHU-203 洁净室送风湿度轻微波动",
            points["supply_rh"],
            "info",
            "送风相对湿度 51.8%，请关注表冷除湿工况",
            now - 420,
        ),
    )
    for rule_type, name, point_id, severity, snapshot, fired_at in specs:
        rule_row = conn.execute(
            "SELECT id FROM alert_rule WHERE rule_type=? AND point_id=? LIMIT 1",
            (rule_type, point_id),
        ).fetchone()
        if rule_row is not None:
            rule_id = int(rule_row["id"])
        else:
            cur = conn.execute(
                "INSERT INTO alert_rule "
                "(rule_type, name, point_id, severity, window_sec, min_occurrences, "
                " suppress_sec, notify_recovery, is_enabled, is_demo, remark, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 600, 1, 1800, 1, 1, 1, 'SCADA 示范活动告警', ?, ?)",
                (rule_type, name, point_id, severity, now, now),
            )
            rule_id = int(cur.lastrowid or 0)

        target_key = f"point:{point_id}"
        state_row = conn.execute(
            "SELECT id FROM alert_state WHERE rule_id=? AND target_key=? LIMIT 1",
            (rule_id, target_key),
        ).fetchone()
        if state_row is None:
            conn.execute(
                "INSERT INTO alert_state "
                "(rule_id, target_key, state, first_fired_at, last_fired_at, "
                " fire_count, last_value, updated_at, ack_status) "
                "VALUES (?, ?, 'firing', ?, ?, 1, ?, ?, 'UNACK')",
                (rule_id, target_key, fired_at, now, snapshot, now),
            )


def _ensure_demo_users(conn: sqlite3.Connection) -> None:
    """幂等预置 4 个分级演示账号（仅当 user_account 中不存在该用户名时创建）。"""
    missing: list[tuple[str, str, int]] = []
    for username, display_name, level in DEMO_USERS:
        exists = conn.execute(
            "SELECT 1 FROM user_account WHERE username=? LIMIT 1", (username,)
        ).fetchone()
        if exists is None:
            missing.append((username, display_name, level))
    if not missing:
        return
    for username, display_name, level in missing:
        pw_hash = auth.hash_password(DEMO_USER_PASSWORD)
        conn.execute(
            "INSERT OR IGNORE INTO user_account (username, password_hash, display_name, level, is_enabled) "
            "VALUES (?, ?, ?, ?, 1)",
            (username, pw_hash, display_name, level),
        )


def _provision_typed_device(
    conn: sqlite3.Connection,
    *,
    name: str,
    building_id: int,
    floor_id: int,
    equipment_type: str,
    template_id: str,
    pos_x: float,
    pos_y: float,
    remark: str,
    rng: random.Random,
    is_controllable: int = 1,
) -> dict[str, Any]:
    dev_id = _ensure_scada_device(
        conn,
        name=name,
        building_id=building_id,
        floor_id=floor_id,
        equipment_type=equipment_type,
        template_id=template_id,
        pos_x=pos_x,
        pos_y=pos_y,
        remark=remark,
        is_controllable=is_controllable,
    )
    if equipment_type == "ahu":
        mon_specs = tuple(
            (r, f"{name}-{lbl.split('A-AHU-203-')[-1]}", dt, u, dec, iv, mn, mx)
            for r, lbl, dt, u, dec, iv, mn, mx in AHU_MONITOR_SPECS
        )
        ctrl_specs = tuple(
            (r, f"{name}-{lbl.split('A-AHU-203-')[-1]}", dt, u, dec, iv, wmn, wmx, lvl, crit, mr)
            for r, lbl, dt, u, dec, iv, wmn, wmx, lvl, crit, mr in AHU_CONTROL_SPECS
        )
    else:
        raw_mon, raw_ctrl = EQUIPMENT_SPECS[equipment_type]
        mon_specs = tuple(
            (r, f"{name}-{lbl}", dt, u, dec, iv, mn, mx)
            for r, lbl, dt, u, dec, iv, mn, mx in raw_mon
        )
        ctrl_specs = tuple(
            (r, f"{name}-{lbl}", dt, u, dec, iv, wmn, wmx, lvl, crit, mr)
            for r, lbl, dt, u, dec, iv, wmn, wmx, lvl, crit, mr in raw_ctrl
        )

    points: dict[str, int] = {}
    init_values: dict[str, float] = {}
    bool_roles: set[str] = set()
    writable_roles: set[str] = set()
    reg_offset = 0

    for role, p_name, dtype, unit, decimals, init_val, min_v, max_v in mon_specs:
        pid = _ensure_scada_point(
            conn, dev_id, reg_offset,
            name=p_name, semantic_role=role, data_type=dtype, unit=unit,
            display_decimals=decimals, min_val=min_v, max_val=max_v,
            is_writable=0,
        )
        points[role] = pid
        init_values[role] = init_val
        if dtype == "bool":
            bool_roles.add(role)
        reg_offset += 2

    for (
        role, p_name, dtype, unit, decimals, init_val,
        w_min, w_max, min_level, is_crit, mode_role,
    ) in ctrl_specs:
        pid = _ensure_scada_point(
            conn, dev_id, reg_offset,
            name=p_name, semantic_role=role, data_type=dtype, unit=unit,
            display_decimals=decimals, min_val=w_min, max_val=w_max,
            is_writable=1, write_min_val=w_min, write_max_val=w_max,
            min_write_level=min_level, is_critical_control=is_crit,
            mode_point_id=points.get(mode_role),
        )
        points[role] = pid
        init_values[role] = init_val
        writable_roles.add(role)
        if dtype == "bool":
            bool_roles.add(role)
        reg_offset += 2

    _seed_generic_history_if_empty(conn, points, init_values, bool_roles, writable_roles, rng, steps=16)
    return {
        "device_id": dev_id,
        "name": name,
        "equipment_type": equipment_type,
        "points": points,
        "init_values": init_values,
    }


def ensure_scada_baseline(
    conn: sqlite3.Connection | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """幂等预置五栋五层空间树、园区默认布局、8 类暖通冷热源标杆设备、示范告警与演示账号。"""
    r = rng or random.Random(20261130)

    def _run(c: sqlite3.Connection) -> dict[str, Any]:
        site_id = _ensure_site_node(c)
        _ensure_site_overview_view(c, site_id)
        buildings: dict[str, int] = {}
        floors: dict[str, dict[str, int]] = {}
        for code, b_name, b_sort in BUILDINGS_SCADA:
            b_id = _ensure_building_node(c, site_id, code, b_name, b_sort)
            buildings[code] = b_id
            floors[code] = {}
            for f_no, f_remark, f_sort in FLOORS_SCADA:
                floors[code][f_no] = _ensure_floor_node(c, b_id, code, f_no, f_remark, f_sort)

        # 1. Phase 1 标杆设备 A-AHU-203（100% 保持原样）
        a_building_id = buildings["A"]
        a_2f_id = floors["A"]["2F"]
        ahu_device_id = _ensure_ahu_device(c, a_building_id, a_2f_id)

        points: dict[str, int] = {}
        init_values: dict[str, float] = {}
        reg_offset = 0

        for role, name, dtype, unit, decimals, init_val, min_v, max_v in AHU_MONITOR_SPECS:
            pid = _ensure_scada_point(
                c, ahu_device_id, reg_offset,
                name=name, semantic_role=role, data_type=dtype, unit=unit,
                display_decimals=decimals, min_val=min_v, max_val=max_v,
                is_writable=0,
            )
            points[role] = pid
            init_values[role] = init_val
            reg_offset += 2

        for (
            role, name, dtype, unit, decimals, init_val,
            w_min, w_max, min_level, is_crit, mode_role,
        ) in AHU_CONTROL_SPECS:
            pid = _ensure_scada_point(
                c, ahu_device_id, reg_offset,
                name=name, semantic_role=role, data_type=dtype, unit=unit,
                display_decimals=decimals, min_val=w_min, max_val=w_max,
                is_writable=1, write_min_val=w_min, write_max_val=w_max,
                min_write_level=min_level, is_critical_control=is_crit,
                mode_point_id=points.get(mode_role),
            )
            points[role] = pid
            init_values[role] = init_val
            reg_offset += 2

        _seed_ahu_history_if_empty(c, points, init_values, r)
        _ensure_demo_alarms(c, points)
        _ensure_demo_users(c)

        # 2. Phase 2 跨五栋 16 台暖通冷热源设备
        devices: dict[str, dict[str, Any]] = {}
        for d_name, b_code, f_no, eq_type, tpl_id, px, py, remark in PHASE2_DEVICES_SPECS:
            devices[d_name] = _provision_typed_device(
                c,
                name=d_name,
                building_id=buildings[b_code],
                floor_id=floors[b_code][f_no],
                equipment_type=eq_type,
                template_id=tpl_id,
                pos_x=px,
                pos_y=py,
                remark=remark,
                rng=r,
            )

        # 3. Phase 3.1 跨五栋 16 台动力/水务/配电标杆设备（凑齐全部 16 大类）
        phase3_devices: dict[str, dict[str, Any]] = {}
        for d_name, b_code, f_no, eq_type, tpl_id, px, py, remark, ctrl_flag in PHASE3_DEVICES_SPECS:
            phase3_devices[d_name] = _provision_typed_device(
                c,
                name=d_name,
                building_id=buildings[b_code],
                floor_id=floors[b_code][f_no],
                equipment_type=eq_type,
                template_id=tpl_id,
                pos_x=px,
                pos_y=py,
                remark=remark,
                rng=r,
                is_controllable=ctrl_flag,
            )

        return {
            "site_id": site_id,
            "buildings": buildings,
            "floors": floors,
            "ahu_device_id": ahu_device_id,
            "points": points,
            "init_values": init_values,
            "devices": devices,
            "phase3_devices": phase3_devices,
        }

    if conn is not None:
        return _run(conn)
    with db.transaction() as txn:
        return _run(txn)


def _simulate_ahu_step(
    val_fn: Any,
    r: random.Random,
) -> dict[str, float]:
    sf_cmd = 1.0 if val_fn("sf_cmd", 1.0) >= 0.5 else 0.0
    sf_freq_sp = max(0.0, min(50.0, val_fn("sf_freq_sp", 42.0)))
    rf_cmd = 1.0 if val_fn("rf_cmd", 1.0) >= 0.5 else 0.0
    rf_freq_sp = max(0.0, min(50.0, val_fn("rf_freq_sp", 36.0)))
    mode_auto = 1.0 if val_fn("mode_auto", 1.0) >= 0.5 else 0.0
    cw_valve_sp = max(0.0, min(100.0, val_fn("cw_valve_sp", 46.0)))
    temp_sp = max(16.0, min(28.0, val_fn("temp_sp", 22.0)))
    rh_sp = max(35.0, min(65.0, val_fn("rh_sp", 50.0)))

    cur_supply_temp = val_fn("supply_temp", 21.8)
    cur_supply_rh = val_fn("supply_rh", 48.5)
    cur_return_temp = val_fn("return_temp", 25.2)
    cur_room_dp = val_fn("room_dp", 18.5)
    cur_sf_freq_fb = val_fn("sf_freq_fb", 42.0)
    cur_rf_freq_fb = val_fn("rf_freq_fb", 36.0)
    cur_cw_valve_fb = val_fn("cw_valve_fb", 46.0)

    if sf_cmd < 0.5:
        sf_run = 0.0
        sf_freq_fb = 0.0 if cur_sf_freq_fb < 0.5 else round(cur_sf_freq_fb * 0.35, 2)
        cw_valve_fb = 0.0 if cur_cw_valve_fb < 0.5 else round(cur_cw_valve_fb * 0.35, 2)
        room_dp = round(cur_room_dp + (2.0 - cur_room_dp) * 0.55 + r.uniform(-0.15, 0.15), 2)
    else:
        sf_run = 1.0
        sf_freq_fb = cur_sf_freq_fb + (sf_freq_sp - cur_sf_freq_fb) * 0.5 + r.uniform(-0.12, 0.12)
        sf_freq_fb = round(max(0.0, min(50.0, sf_freq_fb)), 2)

        if mode_auto >= 0.5:
            steady_valve = (26.5 - temp_sp) / 0.10
            prop_valve = cur_cw_valve_fb + (cur_supply_temp - temp_sp) * 14.0
            target_valve = max(0.0, min(100.0, 0.5 * steady_valve + 0.5 * prop_valve))
            cw_valve_fb = cur_cw_valve_fb + (target_valve - cur_cw_valve_fb) * 0.45
        else:
            cw_valve_fb = cur_cw_valve_fb + (cw_valve_sp - cur_cw_valve_fb) * 0.55
        cw_valve_fb = round(max(0.0, min(100.0, cw_valve_fb)), 2)

        target_dp = 3.8 + 0.35 * sf_freq_fb
        room_dp = round(cur_room_dp + (target_dp - cur_room_dp) * 0.45 + r.uniform(-0.2, 0.2), 2)

    if rf_cmd < 0.5:
        rf_run = 0.0
        rf_freq_fb = 0.0 if cur_rf_freq_fb < 0.5 else round(cur_rf_freq_fb * 0.35, 2)
    else:
        rf_run = 1.0
        rf_freq_fb = cur_rf_freq_fb + (rf_freq_sp - cur_rf_freq_fb) * 0.5 + r.uniform(-0.12, 0.12)
        rf_freq_fb = round(max(0.0, min(50.0, rf_freq_fb)), 2)

    target_supply_temp = 26.5 - 0.10 * cw_valve_fb
    supply_temp = round(
        cur_supply_temp + (target_supply_temp - cur_supply_temp) * 0.42 + r.uniform(-0.08, 0.08),
        2,
    )
    return_temp = round(
        cur_return_temp + ((supply_temp + 3.4) - cur_return_temp) * 0.35 + r.uniform(-0.08, 0.08),
        2,
    )
    target_rh = rh_sp + (supply_temp - temp_sp) * 0.6
    supply_rh = round(
        max(25.0, min(80.0, cur_supply_rh + (target_rh - cur_supply_rh) * 0.3 + r.uniform(-0.35, 0.35))),
        2,
    )
    return_rh = round(max(25.0, min(85.0, supply_rh + 4.5 + r.uniform(-0.3, 0.3))), 2)
    hepa_dp = round(max(242.0, min(252.0, 247.0 + r.uniform(-4.5, 4.5))), 2)

    return {
        "supply_temp": supply_temp,
        "supply_rh": supply_rh,
        "return_temp": return_temp,
        "return_rh": return_rh,
        "room_dp": room_dp,
        "sf_run": sf_run,
        "sf_fault": 0.0,
        "sf_remote": val_fn("sf_remote", 1.0),
        "sf_freq_fb": sf_freq_fb,
        "rf_run": rf_run,
        "rf_fault": 0.0,
        "rf_remote": val_fn("rf_remote", 1.0),
        "rf_freq_fb": rf_freq_fb,
        "cw_valve_fb": cw_valve_fb,
        "hepa_dp": hepa_dp,
        "freeze_alarm": 0.0,
    }


def _simulate_chiller_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("start_stop_cmd", 1.0) >= 0.5 else 0.0
    chw_sp = max(5.0, min(12.0, val_fn("chw_temp_sp", 7.0)))
    demand_limit = max(40.0, min(100.0, val_fn("demand_limit_sp", 85.0)))

    cur_load = val_fn("load_pct", 68.0)
    cur_power = val_fn("power_kw", 185.0)
    cur_chw_s = val_fn("chw_supply_t", 7.2)
    cur_chw_r = val_fn("chw_return_t", 12.1)
    cur_cw_s = val_fn("cw_supply_t", 30.5)
    cur_cw_r = val_fn("cw_return_t", 35.2)
    cur_cop = val_fn("cop", 5.4)

    if cmd < 0.5:
        run = 0.0
        load_pct = 0.0 if cur_load < 1.0 else round(cur_load * 0.35, 1)
        power_kw = round(max(1.5, cur_power * 0.3), 1)
        chw_s = round(cur_chw_s + (14.0 - cur_chw_s) * 0.35 + r.uniform(-0.08, 0.08), 2)
        chw_r = round(cur_chw_r + (14.6 - cur_chw_r) * 0.35 + r.uniform(-0.08, 0.08), 2)
        cw_s = round(cur_cw_s + (29.0 - cur_cw_s) * 0.25 + r.uniform(-0.08, 0.08), 2)
        cw_r = round(cw_s + 0.6 + r.uniform(-0.05, 0.05), 2)
        cop = 0.0
        evap_p = round(0.45 + r.uniform(-0.01, 0.01), 2)
        cond_p = round(0.72 + r.uniform(-0.01, 0.01), 2)
        flow_sw = 0.0
    else:
        run = 1.0
        flow_sw = 1.0
        # 设定出水温度越低，制冷负荷越高（同时受需量限载上限约束）
        target_load = min(demand_limit, max(28.0, 68.0 + (7.0 - chw_sp) * 8.5))
        load_pct = round(max(0.0, min(105.0, cur_load + (target_load - cur_load) * 0.45 + r.uniform(-0.4, 0.4))), 1)
        target_power = 22.0 + load_pct * 2.40
        power_kw = round(max(10.0, cur_power + (target_power - cur_power) * 0.48 + r.uniform(-1.2, 1.2)), 1)
        chw_s = round(cur_chw_s + (chw_sp - cur_chw_s) * 0.48 + r.uniform(-0.06, 0.06), 2)
        chw_r = round(cur_chw_r + ((chw_s + 4.9 * (load_pct / 68.0)) - cur_chw_r) * 0.42 + r.uniform(-0.06, 0.06), 2)
        cw_s = round(cur_cw_s + (30.5 - cur_cw_s) * 0.3 + r.uniform(-0.08, 0.08), 2)
        cw_r = round(cur_cw_r + ((cw_s + 4.7 * (load_pct / 68.0)) - cur_cw_r) * 0.4 + r.uniform(-0.08, 0.08), 2)
        target_cop = max(3.6, min(6.6, 5.4 + (chw_s - 7.0) * 0.16 - abs(load_pct - 72.0) * 0.012))
        cop = round(cur_cop + (target_cop - cur_cop) * 0.4 + r.uniform(-0.04, 0.04), 2)
        evap_p = round(max(0.25, 0.30 + chw_s * 0.008 + r.uniform(-0.005, 0.005)), 2)
        cond_p = round(max(0.65, 0.52 + cw_r * 0.0115 + r.uniform(-0.008, 0.008)), 2)

    return {
        "run": run,
        "fault": 0.0,
        "remote": val_fn("remote", 1.0),
        "load_pct": load_pct,
        "power_kw": power_kw,
        "chw_supply_t": chw_s,
        "chw_return_t": chw_r,
        "cw_supply_t": cw_s,
        "cw_return_t": cw_r,
        "chw_flow_sw": flow_sw,
        "cw_flow_sw": flow_sw,
        "evap_press": evap_p,
        "cond_press": cond_p,
        "cop": cop,
    }


def _simulate_pump_station_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("pump_cmd", 1.0) >= 0.5 else 0.0
    freq_sp = max(20.0, min(50.0, val_fn("freq_sp", 44.0)))
    press_sp = max(0.2, min(0.6, val_fn("press_sp", 0.32)))

    cur_freq = val_fn("freq_fb", 43.5)
    cur_dp = val_fn("diff_press", 0.32)
    cur_flow = val_fn("flow_rate", 245.0)
    inlet_p = round(0.22 + r.uniform(-0.008, 0.008), 2)

    if cmd < 0.5:
        p1, p2, p3 = 0.0, 0.0, 0.0
        freq_fb = 0.0 if cur_freq < 0.5 else round(cur_freq * 0.35, 1)
        dp = round(max(0.01, cur_dp * 0.35), 2)
        flow = 0.0 if cur_flow < 2.0 else round(cur_flow * 0.35, 1)
    else:
        p1, p2, p3 = 1.0, 1.0, 0.0
        freq_fb = round(max(0.0, min(50.0, cur_freq + (freq_sp - cur_freq) * 0.5 + r.uniform(-0.15, 0.15))), 1)
        target_dp = press_sp * (0.5 + 0.5 * (freq_fb / 44.0))
        dp = round(max(0.05, cur_dp + (target_dp - cur_dp) * 0.45 + r.uniform(-0.005, 0.005)), 2)
        target_flow = 245.0 * (freq_fb / 43.5)
        flow = round(max(0.0, cur_flow + (target_flow - cur_flow) * 0.45 + r.uniform(-1.5, 1.5)), 1)

    outlet_p = round(inlet_p + dp, 2)
    sec_s = round(8.1 + r.uniform(-0.12, 0.12), 1)
    sec_r = round(sec_s + 4.9 + r.uniform(-0.12, 0.12), 1)
    return {
        "pump_1_run": p1,
        "pump_2_run": p2,
        "pump_3_run": p3,
        "fault": 0.0,
        "remote": val_fn("remote", 1.0),
        "freq_fb": freq_fb,
        "inlet_press": inlet_p,
        "outlet_press": outlet_p,
        "diff_press": dp,
        "flow_rate": flow,
        "sec_supply_t": sec_s,
        "sec_return_t": sec_r,
    }


def _simulate_ah_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("fan_cmd", 1.0) >= 0.5 else 0.0
    freq_sp = max(0.0, min(50.0, val_fn("fan_freq_sp", 38.0)))
    valve_cmd = max(0.0, min(100.0, val_fn("valve_cmd", 42.0)))
    temp_sp = max(16.0, min(28.0, val_fn("temp_sp", 22.5)))
    mode_auto = 1.0 if val_fn("mode_auto", 1.0) >= 0.5 else 0.0

    cur_freq = val_fn("fan_freq_fb", 38.0)
    cur_valve = val_fn("valve_fb", 42.0)
    cur_st = val_fn("supply_temp", 22.6)
    cur_rt = val_fn("return_temp", 25.4)

    if cmd < 0.5:
        run = 0.0
        freq_fb = 0.0 if cur_freq < 0.5 else round(cur_freq * 0.35, 1)
        valve_fb = 0.0 if cur_valve < 0.5 else round(cur_valve * 0.35, 1)
    else:
        run = 1.0
        freq_fb = round(max(0.0, min(50.0, cur_freq + (freq_sp - cur_freq) * 0.5 + r.uniform(-0.12, 0.12))), 1)
        if mode_auto >= 0.5:
            target_v = max(0.0, min(100.0, (26.8 - temp_sp) / 0.10))
            valve_fb = round(cur_valve + (target_v - cur_valve) * 0.45, 1)
        else:
            valve_fb = round(cur_valve + (valve_cmd - cur_valve) * 0.55, 1)

    target_st = 26.8 - 0.10 * valve_fb
    st = round(cur_st + (target_st - cur_st) * 0.42 + r.uniform(-0.08, 0.08), 1)
    rt = round(cur_rt + ((st + 2.8) - cur_rt) * 0.35 + r.uniform(-0.08, 0.08), 1)
    fdp = round(max(10.0, 22.0 + freq_fb * 2.52 + r.uniform(-1.5, 1.5)), 1)
    return {
        "supply_temp": st,
        "return_temp": rt,
        "fan_run": run,
        "fan_fault": 0.0,
        "fan_remote": val_fn("fan_remote", 1.0),
        "fan_freq_fb": freq_fb,
        "valve_fb": valve_fb,
        "filter_dp": fdp,
    }


def _simulate_mau_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("fan_cmd", 1.0) >= 0.5 else 0.0
    damper_cmd = 1.0 if val_fn("oa_damper_cmd", 1.0) >= 0.5 else 0.0
    freq_sp = max(0.0, min(50.0, val_fn("fan_freq_sp", 44.0)))
    dew_sp = max(10.0, min(18.0, val_fn("dew_temp_sp", 13.0)))
    sup_sp = max(16.0, min(26.0, val_fn("supply_temp_sp", 20.5)))

    cur_freq = val_fn("fan_freq_fb", 44.0)
    cur_dew = val_fn("dew_temp", 13.2)
    cur_sup = val_fn("supply_temp", 20.4)
    cur_precool = val_fn("precool_fb", 58.0)
    cur_reheat = val_fn("reheat_fb", 22.0)

    oa_t = round(31.2 + r.uniform(-0.15, 0.15), 1)
    oa_rh = round(68.0 + r.uniform(-0.4, 0.4), 1)

    if cmd < 0.5:
        run = 0.0
        damper_fb = 0.0
        freq_fb = 0.0 if cur_freq < 0.5 else round(cur_freq * 0.35, 1)
        precool = 0.0 if cur_precool < 0.5 else round(cur_precool * 0.35, 1)
        reheat = 0.0 if cur_reheat < 0.5 else round(cur_reheat * 0.35, 1)
        dew = round(cur_dew + (24.0 - cur_dew) * 0.25, 1)
        sup = round(cur_sup + (25.0 - cur_sup) * 0.25, 1)
    else:
        run = 1.0
        damper_fb = damper_cmd
        freq_fb = round(max(0.0, min(50.0, cur_freq + (freq_sp - cur_freq) * 0.5 + r.uniform(-0.12, 0.12))), 1)
        target_precool = max(10.0, min(100.0, 58.0 + (13.0 - dew_sp) * 8.0))
        precool = round(cur_precool + (target_precool - cur_precool) * 0.45, 1)
        dew = round(cur_dew + (dew_sp - cur_dew) * 0.45 + r.uniform(-0.08, 0.08), 1)
        target_reheat = max(0.0, min(100.0, (sup_sp - dew) * 3.0))
        reheat = round(cur_reheat + (target_reheat - cur_reheat) * 0.45, 1)
        sup = round(cur_sup + (sup_sp - cur_sup) * 0.45 + r.uniform(-0.08, 0.08), 1)

    ratio = freq_fb / 44.0 if freq_fb > 0 else 0.05
    return {
        "outdoor_temp": oa_t,
        "outdoor_rh": oa_rh,
        "dew_temp": dew,
        "supply_temp": sup,
        "supply_rh": round(max(30.0, min(70.0, 46.5 + (dew - 13.0) * 1.8 + r.uniform(-0.3, 0.3))), 1),
        "oa_damper_fb": damper_fb,
        "f1_dp": round(65.0 * ratio + r.uniform(-1.0, 1.0), 1),
        "f2_dp": round(132.0 * ratio + r.uniform(-1.5, 1.5), 1),
        "f3_dp": round(215.0 * ratio + r.uniform(-2.0, 2.0), 1),
        "fan_run": run,
        "fan_fault": 0.0,
        "fan_remote": val_fn("fan_remote", 1.0),
        "fan_freq_fb": freq_fb,
        "precool_fb": precool,
        "reheat_fb": reheat,
        "hum_fb": round(15.0 * ratio, 1),
    }


def _simulate_cooling_tower_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("fan_cmd", 1.0) >= 0.5 else 0.0
    freq_sp = max(0.0, min(50.0, val_fn("fan_freq_sp", 39.0)))
    out_sp = max(24.0, min(34.0, val_fn("outlet_temp_sp", 30.0)))
    blowdown = 1.0 if val_fn("blowdown_valve_cmd", 0.0) >= 0.5 else 0.0
    makeup = 1.0 if val_fn("makeup_valve_cmd", 0.0) >= 0.5 else 0.0

    cur_freq = val_fn("fan_freq_fb", 39.0)
    cur_out = val_fn("outlet_temp", 30.4)
    cur_lvl = val_fn("basin_lvl", 78.0)
    cur_cond = val_fn("cond_us", 620.0)

    inlet_t = round(35.2 + r.uniform(-0.12, 0.12), 1)

    if cmd < 0.5:
        run = 0.0
        freq_fb = 0.0 if cur_freq < 0.5 else round(cur_freq * 0.35, 1)
        target_out = inlet_t - 1.2
    else:
        run = 1.0
        freq_fb = round(max(0.0, min(50.0, cur_freq + (freq_sp - cur_freq) * 0.5 + r.uniform(-0.15, 0.15))), 1)
        target_out = max(24.0, min(inlet_t - 1.0, out_sp - (freq_fb - 39.0) * 0.08))

    out_t = round(cur_out + (target_out - cur_out) * 0.45 + r.uniform(-0.08, 0.08), 1)
    lvl_delta = (0.8 if makeup >= 0.5 else 0.0) - (0.6 if blowdown >= 0.5 else 0.0)
    basin_lvl = round(max(30.0, min(98.0, cur_lvl + lvl_delta + r.uniform(-0.2, 0.2))), 1)
    cond_us = round(max(200.0, min(1500.0, cur_cond - (12.0 if blowdown >= 0.5 else 0.0) + r.uniform(-3.0, 3.0))), 1)
    return {
        "fan_run": run,
        "fan_fault": 0.0,
        "fan_remote": val_fn("fan_remote", 1.0),
        "fan_freq_fb": freq_fb,
        "inlet_temp": inlet_t,
        "outlet_temp": out_t,
        "basin_lvl": basin_lvl,
        "cond_us": cond_us,
        "inlet_valve_fb": 1.0,
        "freeze_heater_run": 0.0,
    }


def _simulate_heat_pump_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("start_stop_cmd", 1.0) >= 0.5 else 0.0
    tank_sp = max(35.0, min(60.0, val_fn("tank_temp_sp", 52.0)))
    makeup = 1.0 if val_fn("makeup_valve_cmd", 0.0) >= 0.5 else 0.0

    cur_tank = val_fn("tank_temp", 52.5)
    cur_sup = val_fn("hw_supply_t", 51.8)
    cur_ret = val_fn("hw_return_t", 46.2)
    cur_lvl = val_fn("tank_level", 82.0)
    cur_pwr = val_fn("power_kw", 34.2)

    amb = round(18.5 + r.uniform(-0.15, 0.15), 1)
    if cmd < 0.5:
        run = 0.0
        tank_t = round(cur_tank + (35.0 - cur_tank) * 0.25 + r.uniform(-0.08, 0.08), 1)
        sup_t = round(cur_sup + (34.0 - cur_sup) * 0.3, 1)
        ret_t = round(cur_ret + (33.5 - cur_ret) * 0.3, 1)
        pwr = round(max(0.4, cur_pwr * 0.25), 1)
    else:
        run = 1.0
        tank_t = round(cur_tank + (tank_sp - cur_tank) * 0.45 + r.uniform(-0.08, 0.08), 1)
        sup_t = round(cur_sup + ((tank_sp - 0.3) - cur_sup) * 0.48 + r.uniform(-0.08, 0.08), 1)
        ret_t = round(cur_ret + ((sup_t - 5.5) - cur_ret) * 0.42 + r.uniform(-0.08, 0.08), 1)
        target_pwr = 24.0 + max(0.0, tank_sp - 35.0) * 0.60
        pwr = round(max(5.0, cur_pwr + (target_pwr - cur_pwr) * 0.45 + r.uniform(-0.5, 0.5)), 1)

    lvl = round(max(30.0, min(98.0, cur_lvl + (0.8 if makeup >= 0.5 else 0.0) + r.uniform(-0.2, 0.2))), 1)
    return {
        "run": run,
        "fault": 0.0,
        "remote": val_fn("remote", 1.0),
        "defrost_state": 0.0,
        "hw_supply_t": sup_t,
        "hw_return_t": ret_t,
        "tank_temp": tank_t,
        "tank_level": lvl,
        "ambient_temp": amb,
        "power_kw": pwr,
    }


def _simulate_exhaust_scrubber_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    cmd = 1.0 if val_fn("fan_cmd", 1.0) >= 0.5 else 0.0
    freq_sp = max(0.0, min(50.0, val_fn("fan_freq_sp", 41.0)))
    press_sp = max(-350.0, min(-50.0, val_fn("duct_press_sp", -180.0)))
    circ_cmd = 1.0 if val_fn("circ_pump_cmd", 1.0) >= 0.5 else 0.0
    dosing = 1.0 if val_fn("dosing_cmd", 0.0) >= 0.5 else 0.0

    cur_freq = val_fn("fan_freq_fb", 41.0)
    cur_dp = val_fn("duct_press", -185.0)
    cur_tdp = val_fn("tower_dp", 320.0)
    cur_ph = val_fn("ph_val", 7.4)
    cur_voc = val_fn("voc_val", 18.5)

    if cmd < 0.5:
        run = 0.0
        freq_fb = 0.0 if cur_freq < 0.5 else round(cur_freq * 0.35, 1)
        duct_p = round(cur_dp * 0.35, 1)
        tower_dp = round(max(4.0, cur_tdp * 0.35), 1)
    else:
        run = 1.0
        freq_fb = round(max(0.0, min(50.0, cur_freq + (freq_sp - cur_freq) * 0.5 + r.uniform(-0.15, 0.15))), 1)
        target_p = press_sp * (0.5 + 0.5 * (freq_fb / 41.0))
        duct_p = round(cur_dp + (target_p - cur_dp) * 0.45 + r.uniform(-1.5, 1.5), 1)
        target_tdp = 320.0 * (freq_fb / 41.0)
        tower_dp = round(max(10.0, cur_tdp + (target_tdp - cur_tdp) * 0.45 + r.uniform(-2.0, 2.0)), 1)

    target_ph = 7.7 if dosing >= 0.5 else 7.4
    ph_val = round(max(5.5, min(9.5, cur_ph + (target_ph - cur_ph) * 0.35 + r.uniform(-0.03, 0.03))), 2)
    target_voc = 18.5 if circ_cmd >= 0.5 else 34.0
    voc_val = round(max(5.0, cur_voc + (target_voc - cur_voc) * 0.35 + r.uniform(-0.5, 0.5)), 1)
    return {
        "fan_run": run,
        "fan_fault": 0.0,
        "fan_remote": val_fn("fan_remote", 1.0),
        "fan_freq_fb": freq_fb,
        "duct_press": duct_p,
        "tower_dp": tower_dp,
        "circ_pump_run": circ_cmd,
        "sump_lvl": round(72.0 + r.uniform(-0.5, 0.5), 1),
        "ph_val": ph_val,
        "voc_val": voc_val,
    }


def _simulate_air_compressor_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    run_cmd = 1.0 if val_fn("start_stop_cmd", 1.0) >= 0.5 else 0.0
    load_cmd = 1.0 if val_fn("load_unload_cmd", 1.0) >= 0.5 else 0.0
    load_sp = val_fn("load_press_sp", 0.68)
    unload_sp = val_fn("unload_press_sp", 0.80)
    mid_press = (load_sp + unload_sp) * 0.5

    if run_cmd < 0.5:
        load_state = 0.0
        target_disch_p = 0.12
        target_header_p = max(0.20, val_fn("header_press", 0.72) - 0.04)
        target_temp = 38.0
        target_curr = 0.0
        target_pwr = 0.0
    elif load_cmd >= 0.5:
        load_state = 1.0
        target_disch_p = mid_press + 0.02
        target_header_p = mid_press
        target_temp = 81.5
        target_curr = 142.0
        target_pwr = 78.5
    else:
        load_state = 2.0
        target_disch_p = max(0.35, load_sp - 0.08)
        target_header_p = max(0.45, load_sp - 0.03)
        target_temp = 66.0
        target_curr = 46.0
        target_pwr = 24.5

    cur_dp = val_fn("discharge_press", 0.74)
    cur_hp = val_fn("header_press", 0.72)
    cur_dt = val_fn("discharge_temp", 81.5)
    cur_ia = val_fn("current_a", 142.0)
    cur_pw = val_fn("power_kw", 78.5)

    return {
        "run": run_cmd,
        "load_state": load_state,
        "discharge_press": round(max(0.0, cur_dp + (target_disch_p - cur_dp) * 0.45 + r.uniform(-0.01, 0.01)), 2),
        "header_press": round(max(0.0, cur_hp + (target_header_p - cur_hp) * 0.4 + r.uniform(-0.01, 0.01)), 2),
        "discharge_temp": round(max(20.0, cur_dt + (target_temp - cur_dt) * 0.35 + r.uniform(-0.4, 0.4)), 1),
        "current_a": round(max(0.0, cur_ia + (target_curr - cur_ia) * 0.5 + (r.uniform(-1.5, 1.5) if run_cmd else 0.0)), 1),
        "power_kw": round(max(0.0, cur_pw + (target_pwr - cur_pw) * 0.5 + (r.uniform(-0.8, 0.8) if run_cmd else 0.0)), 1),
        "oil_filter_dp": round(0.08 + r.uniform(-0.005, 0.005), 2),
        "air_filter_dp": round(0.04 + r.uniform(-0.004, 0.004), 2),
        "sep_dp": round(0.12 + r.uniform(-0.006, 0.006), 2),
        "dryer_dew_t": round(3.4 + r.uniform(-0.2, 0.2), 1),
    }


def _simulate_vacuum_pump_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    run_cmd = 1.0 if val_fn("start_stop_cmd", 1.0) >= 0.5 else 0.0
    valve_cmd = 1.0 if val_fn("inlet_valve_cmd", 1.0) >= 0.5 else 0.0
    vac_start = val_fn("vac_start_sp", -75.0)
    vac_stop = val_fn("vac_stop_sp", -88.0)
    target_vac = (vac_start + vac_stop) * 0.5 if (run_cmd >= 0.5 and valve_cmd >= 0.5) else -15.0
    target_temp = 64.0 if run_cmd >= 0.5 else 30.0
    target_curr = 26.4 if run_cmd >= 0.5 else 0.0
    target_pwr = 14.2 if run_cmd >= 0.5 else 0.0

    cur_vac = val_fn("header_vac", -82.5)
    cur_t = val_fn("pump_temp", 64.0)
    cur_ia = val_fn("current_a", 26.4)
    cur_pw = val_fn("power_kw", 14.2)

    return {
        "run": run_cmd,
        "inlet_valve_fb": valve_cmd,
        "header_vac": round(min(0.0, max(-100.0, cur_vac + (target_vac - cur_vac) * 0.4 + r.uniform(-0.6, 0.6))), 1),
        "pump_temp": round(max(18.0, cur_t + (target_temp - cur_t) * 0.35 + r.uniform(-0.4, 0.4)), 1),
        "current_a": round(max(0.0, cur_ia + (target_curr - cur_ia) * 0.5 + (r.uniform(-0.4, 0.4) if run_cmd else 0.0)), 1),
        "power_kw": round(max(0.0, cur_pw + (target_pwr - cur_pw) * 0.5 + (r.uniform(-0.3, 0.3) if run_cmd else 0.0)), 1),
        "oil_or_water_lvl": round(84.0 + r.uniform(-0.3, 0.3), 1),
    }


def _simulate_gas_station_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    run_cmd = 1.0 if val_fn("start_stop_cmd", 1.0) >= 0.5 else 0.0
    press_sp = val_fn("press_sp", 0.62)
    vent_cmd = 1.0 if val_fn("vent_valve_cmd", 0.0) >= 0.5 else 0.0

    target_press = max(0.10, press_sp - (0.08 if vent_cmd else 0.0)) if run_cmd >= 0.5 else 0.15
    target_flow = (185.0 if vent_cmd < 0.5 else 110.0) if run_cmd >= 0.5 else 0.0
    target_purity = 99.94 if run_cmd >= 0.5 else 98.5

    cur_p = val_fn("header_press", 0.62)
    cur_f = val_fn("flow_nm3h", 185.0)
    cur_pur = val_fn("n2_purity", 99.94)
    new_pur = round(min(99.99, max(95.0, cur_pur + (target_purity - cur_pur) * 0.4 + r.uniform(-0.01, 0.01))), 2)
    o2_ppm = round(max(50.0, (100.0 - new_pur) * 10000.0), 1)
    tower_state = 0.0 if val_fn("tower_state", 1.0) >= 0.5 else 1.0

    return {
        "run": run_cmd,
        "n2_purity": new_pur,
        "o2_ppm": o2_ppm,
        "dew_temp": round(-42.5 + r.uniform(-0.4, 0.4), 1),
        "header_press": round(max(0.0, cur_p + (target_press - cur_p) * 0.4 + r.uniform(-0.01, 0.01)), 2),
        "flow_nm3h": round(max(0.0, cur_f + (target_flow - cur_f) * 0.45 + (r.uniform(-2.0, 2.0) if run_cmd else 0.0)), 1),
        "tank_lvl": round(76.0 + r.uniform(-0.4, 0.4), 1),
        "tower_state": tower_state if run_cmd >= 0.5 else val_fn("tower_state", 1.0),
    }


def _simulate_pure_water_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    sys_mode = int(round(val_fn("sys_mode", 1.0)))  # 0=停机, 1=制水, 2=冲洗
    raw_cmd = 1.0 if val_fn("raw_pump_cmd", 1.0) >= 0.5 else 0.0
    hp_cmd = 1.0 if val_fn("hp_pump_cmd", 1.0) >= 0.5 else 0.0
    sup_cmd = 1.0 if val_fn("supply_pump_cmd", 1.0) >= 0.5 else 0.0
    flush_cmd = 1.0 if val_fn("flush_valve_cmd", 0.0) >= 0.5 else 0.0

    if sys_mode == 0:
        raw_run, hp_run, sup_run, uv_run = 0.0, 0.0, sup_cmd, 0.0
        target_in_p, target_out_p = 0.05, 0.04
        target_prod, target_conc = 0.0, 0.0
        target_cond, target_res = 2.6, 12.5
    elif sys_mode == 2 or flush_cmd >= 0.5:
        raw_run, hp_run, sup_run, uv_run = 1.0, 0.0, sup_cmd, 1.0
        target_in_p, target_out_p = 0.42, 0.35
        target_prod, target_conc = 3.5, 12.0
        target_cond, target_res = 3.8, 11.2
    else:
        raw_run, hp_run, sup_run, uv_run = raw_cmd, hp_cmd, sup_cmd, 1.0
        active = 1.0 if (raw_run >= 0.5 and hp_run >= 0.5) else 0.0
        target_in_p = 1.15 if active else 0.20
        target_out_p = 0.92 if active else 0.16
        target_prod = 18.5 if active else 0.0
        target_conc = 4.2 if active else 0.0
        target_cond = 1.4 if active else 2.2
        target_res = 16.8 if active else 14.0

    cur_in_p = val_fn("ro_in_press", 1.15)
    cur_out_p = val_fn("ro_out_press", 0.92)
    new_in_p = round(max(0.0, cur_in_p + (target_in_p - cur_in_p) * 0.45 + r.uniform(-0.01, 0.01)), 2)
    new_out_p = round(max(0.0, cur_out_p + (target_out_p - cur_out_p) * 0.45 + r.uniform(-0.01, 0.01)), 2)
    cur_prod = val_fn("prod_flow", 18.5)
    cur_conc = val_fn("conc_flow", 4.2)
    cur_cond = val_fn("cond_us", 1.4)
    cur_res = val_fn("res_mohm", 16.8)

    return {
        "raw_tank_lvl": round(78.0 + r.uniform(-0.4, 0.4), 1),
        "pure_tank_lvl": round(85.0 + r.uniform(-0.4, 0.4), 1),
        "ro_in_press": new_in_p,
        "ro_out_press": new_out_p,
        "ro_dp": round(max(0.0, new_in_p - new_out_p), 2),
        "cond_us": round(max(0.1, cur_cond + (target_cond - cur_cond) * 0.4 + r.uniform(-0.05, 0.05)), 2),
        "res_mohm": round(min(18.2, max(0.5, cur_res + (target_res - cur_res) * 0.4 + r.uniform(-0.1, 0.1))), 1),
        "prod_flow": round(max(0.0, cur_prod + (target_prod - cur_prod) * 0.5 + (r.uniform(-0.3, 0.3) if target_prod > 0 else 0.0)), 1),
        "conc_flow": round(max(0.0, cur_conc + (target_conc - cur_conc) * 0.5 + (r.uniform(-0.1, 0.1) if target_conc > 0 else 0.0)), 1),
        "raw_pump_run": raw_run,
        "hp_pump_run": hp_run,
        "supply_pump_run": sup_run,
        "uv_run": uv_run,
    }


def _simulate_wastewater_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    lift_cmd = 1.0 if val_fn("lift_pump_cmd", 1.0) >= 0.5 else 0.0
    blower_cmd = 1.0 if val_fn("blower_cmd", 1.0) >= 0.5 else 0.0
    mixer_cmd = 1.0 if val_fn("mixer_cmd", 1.0) >= 0.5 else 0.0
    dosing_freq = val_fn("dosing_freq_sp", 28.0)
    disch_cmd = 1.0 if val_fn("discharge_valve_cmd", 1.0) >= 0.5 else 0.0

    # 加药频率 28Hz 对应中性 7.25 pH，频率升高偏碱、降低偏酸
    target_ph = 7.25 + (dosing_freq - 28.0) * 0.045
    target_flow = 14.6 if (lift_cmd >= 0.5 and disch_cmd >= 0.5) else 0.0
    target_cod = 38.0 if blower_cmd >= 0.5 else 62.0

    cur_ph = val_fn("ph_val", 7.25)
    cur_flow = val_fn("eff_flow", 14.6)
    cur_cod = val_fn("cod_mgl", 38.0)

    return {
        "eq_tank_lvl": round(62.0 + r.uniform(-0.5, 0.5), 1),
        "eff_tank_lvl": round(48.0 + r.uniform(-0.5, 0.5), 1),
        "ph_val": round(min(14.0, max(0.0, cur_ph + (target_ph - cur_ph) * 0.4 + r.uniform(-0.04, 0.04))), 2),
        "orp_mv": round(265.0 + r.uniform(-4.0, 4.0), 1),
        "cod_mgl": round(max(5.0, cur_cod + (target_cod - cur_cod) * 0.35 + r.uniform(-0.8, 0.8)), 1),
        "nh3n_mgl": round(2.4 + r.uniform(-0.1, 0.1), 1),
        "eff_flow": round(max(0.0, cur_flow + (target_flow - cur_flow) * 0.5 + (r.uniform(-0.3, 0.3) if target_flow > 0 else 0.0)), 1),
        "lift_pump_run": lift_cmd,
        "blower_run": blower_cmd,
        "mixer_run": mixer_cmd,
        "dosing_pump_run": 1.0 if dosing_freq > 1.0 else 0.0,
        "discharge_valve_fb": disch_cmd,
    }


def _simulate_safety_monitor_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    return {
        "fire_tank_lvl": round(94.0 + r.uniform(-0.2, 0.2), 1),
        "sprinkler_press": round(0.78 + r.uniform(-0.01, 0.01), 2),
        "hydrant_press": round(0.82 + r.uniform(-0.01, 0.01), 2),
        "fire_pump_run": 0.0,
        "fire_pump_auto": 1.0,
        "fire_pump_fault": 0.0,
        "leak_zone_alarm": 0.0,
        "gas_lel_pct": round(max(0.0, 0.4 + r.uniform(-0.1, 0.1)), 1),
        "gas_toxic_ppm": round(max(0.0, 0.2 + r.uniform(-0.05, 0.05)), 1),
    }


def _simulate_power_dist_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    fan_cmd = 1.0 if val_fn("tx_fan_cmd", 1.0) >= 0.5 else 0.0
    # 风机运行绕组温度稳定在 ~65℃，停机时逐步升高至 ~79℃
    delta_t = 0.0 if fan_cmd >= 0.5 else 14.0
    cur_ta = val_fn("tx_temp_a", 64.2)
    cur_tb = val_fn("tx_temp_b", 66.8)
    cur_tc = val_fn("tx_temp_c", 63.5)

    return {
        "u_ab": round(401.2 + r.uniform(-0.8, 0.8), 1),
        "u_bc": round(400.8 + r.uniform(-0.8, 0.8), 1),
        "u_ca": round(401.5 + r.uniform(-0.8, 0.8), 1),
        "i_a": round(485.0 + r.uniform(-6.0, 6.0), 1),
        "i_b": round(492.0 + r.uniform(-6.0, 6.0), 1),
        "i_c": round(478.0 + r.uniform(-6.0, 6.0), 1),
        "p_kw": round(326.5 + r.uniform(-4.0, 4.0), 1),
        "pf": round(min(1.0, max(0.85, 0.96 + r.uniform(-0.01, 0.01))), 2),
        "tx_temp_a": round(cur_ta + (64.2 + delta_t - cur_ta) * 0.35 + r.uniform(-0.3, 0.3), 1),
        "tx_temp_b": round(cur_tb + (66.8 + delta_t - cur_tb) * 0.35 + r.uniform(-0.3, 0.3), 1),
        "tx_temp_c": round(cur_tc + (63.5 + delta_t - cur_tc) * 0.35 + r.uniform(-0.3, 0.3), 1),
        "busbar_temp": round(48.5 + r.uniform(-0.3, 0.3), 1),
        "tx_fan_run": fan_cmd,
    }


def _simulate_ups_generator_step(val_fn: Any, r: random.Random) -> dict[str, float]:
    gen_test = 1.0 if val_fn("gen_test_cmd", 0.0) >= 0.5 else 0.0
    target_coolant = 78.0 if gen_test >= 0.5 else 32.0
    cur_coolant = val_fn("coolant_temp", 32.0)
    cur_fuel = val_fn("fuel_lvl", 88.0)

    return {
        "load_pct": round(46.5 + r.uniform(-0.8, 0.8), 1),
        "power_kw": round(55.8 + r.uniform(-1.0, 1.0), 1),
        "batt_soc": round(min(100.0, 99.0 + r.uniform(-0.2, 0.2)), 1),
        "batt_volt": round(538.4 + r.uniform(-0.6, 0.6), 1),
        "batt_temp": round(24.6 + r.uniform(-0.2, 0.2), 1),
        "gen_run": gen_test,
        "fuel_lvl": round(max(10.0, cur_fuel - (0.1 if gen_test >= 0.5 else 0.0)), 1),
        "coolant_temp": round(cur_coolant + (target_coolant - cur_coolant) * 0.4 + r.uniform(-0.3, 0.3), 1),
    }


_SIMULATORS = {
    "ahu": _simulate_ahu_step,
    "chiller": _simulate_chiller_step,
    "pump_station": _simulate_pump_station_step,
    "ah": _simulate_ah_step,
    "mau": _simulate_mau_step,
    "cooling_tower": _simulate_cooling_tower_step,
    "heat_pump": _simulate_heat_pump_step,
    "exhaust_scrubber": _simulate_exhaust_scrubber_step,
    "air_compressor": _simulate_air_compressor_step,
    "vacuum_pump": _simulate_vacuum_pump_step,
    "gas_station": _simulate_gas_station_step,
    "pure_water": _simulate_pure_water_step,
    "wastewater": _simulate_wastewater_step,
    "safety_monitor": _simulate_safety_monitor_step,
    "power_dist": _simulate_power_dist_step,
    "ups_generator": _simulate_ups_generator_step,
}


def tick_scada_simulation(
    ctx: dict[str, Any] | None,
    rng: random.Random | None = None,
    ts: int | None = None,
) -> int:
    """读取当前控制设定值并按物理惯性模型平滑联动更新全部 16 类 SCADA 设备监测反馈点。"""
    if not ctx or "points" not in ctx:
        return 0
    r = rng or random.Random()
    now = int(ts if ts is not None else time.time())

    # 汇总 A-AHU-203 与全部 Phase 2 + Phase 3.1 设备列表
    all_entries: list[tuple[int, str, dict[str, int], dict[str, float]]] = [
        (
            int(ctx.get("ahu_device_id") or 0),
            "ahu",
            ctx["points"],
            ctx.get("init_values") or {},
        )
    ]
    for group_key in ("devices", "phase3_devices"):
        for dev_ctx in (ctx.get(group_key) or {}).values():
            if isinstance(dev_ctx, dict) and dev_ctx.get("points"):
                all_entries.append((
                    int(dev_ctx.get("device_id") or 0),
                    str(dev_ctx.get("equipment_type") or ""),
                    dev_ctx["points"],
                    dev_ctx.get("init_values") or {},
                ))

    all_pids: list[int] = []
    for _, _, pts, _ in all_entries:
        all_pids.extend(pts.values())
    if not all_pids:
        return 0

    placeholders = ",".join("?" for _ in all_pids)
    latest_map: dict[int, float] = {}
    all_rows: list[tuple[int, int, float, int]] = []
    dev_ids_to_touch: list[int] = []

    with db.locked_conn() as conn:
        for row in conn.execute(
            f"SELECT point_id, value FROM reading_latest WHERE point_id IN ({placeholders})",
            tuple(all_pids),
        ):
            latest_map[int(row["point_id"])] = float(row["value"])

        for dev_id, eq_type, pts, init_vals in all_entries:
            sim_fn = _SIMULATORS.get(eq_type)
            if sim_fn is None:
                continue

            def _make_val(p_map: dict[str, int], i_map: dict[str, float]):
                def _val(role: str, default: float = 0.0) -> float:
                    pid = p_map.get(role)
                    if pid is not None and pid in latest_map:
                        return latest_map[pid]
                    return float(i_map.get(role, default))
                return _val

            updates = sim_fn(_make_val(pts, init_vals), r)
            for role, val in updates.items():
                pid = pts.get(role)
                if pid is not None:
                    all_rows.append((pid, now, float(val), QUALITY_OK))
            if dev_id > 0:
                dev_ids_to_touch.append(dev_id)

        if all_rows:
            conn.executemany(
                "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
                all_rows,
            )
            conn.executemany(
                "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
                "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
                "WHERE excluded.ts >= reading_latest.ts",
                all_rows,
            )
        if dev_ids_to_touch:
            conn.executemany(
                "UPDATE device SET last_ok_at=? WHERE id=?",
                [(now, did) for did in dev_ids_to_touch],
            )
        conn.commit()
    return len(all_rows)
