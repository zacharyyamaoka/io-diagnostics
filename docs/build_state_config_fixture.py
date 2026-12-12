#!/usr/bin/env python3
"""Build the shared fixture for the State / Configuration proposals round (2026-12-11).

Writes prototypes/state-config-2026-12-11/fixture.js: one moteus c1 (the five-bar W1, CAN 14) as a
generic entity -- a config list read from the board's REAL `moteus_tool --dump-config` (2116 keys, saved
2026-11-22) and a state list named after tview's telemetry channels (servo_stats, servo_control,
servo_cmd, motor_position, aux1/aux2, drv8323, system_info, git). Every variant renders from this one
shape, so no variant may carry per-driver layout code (gate G1).

WHAT IS SIMULATED (labelled in the report):
- state values: names follow tview's channels; values are a synthetic sine move (hardware is off);
- `applies` (live | restart): the driver will declare it; here a rule list below stands in for it;
- `default`: moteus factory defaults are not on disk; a tuned key's default is filled from the r4.11 dump
  where the two boards differ, else equals the value;
- `stored` / `expected`: three keys are set live but not saved, two differ from a deployment record.

Run: python3 ~/io-monitor/docs/build_state_config_fixture.py
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "prototypes" / "state-config-2026-12-11" / "fixture.js"
DUMPS = Path.home() / "driver_moteus" / "src" / "driver_moteus" / "data"
C1 = DUMPS / "c1_can14_2026-11-22.cfg"
R4 = DUMPS / "r4_11_can11_2026-11-15.cfg"

# WHY a rule list: Zach 2026-12-11 "split between configurations that can be set live versus those that
# require like a reset ... the hardware can kind of define what those ones are". The real list comes
# from the driver's config record (`applies`); this stand-in only makes the split visible.
RESTART = [r"^id\.", r"^can\.", r"^clock\.", r"^uuid\.", r"^servo\.pwm_rate_hz$", r"^servo\.adc_(cur|aux)_cycles$",
           r"^aux[12]\.(pins\.\d+\.mode|spi\.mode|uart\.mode|i2c\.i2c_mode|i2c\.devices\.\d+\.type)$",
           r"^motor_position\.sources\.\d+\.(type|aux_number|i2c_device)$", r"^drv8323_conf\."]
# The interlock's safety set (docs/state-config-v1.md §8).
SAFETY = [r"^motor_position\.rotor_to_output_ratio$", r"^servo\.pid_position\.k[pid]$", r"^servo\.max_current_A$",
          r"^motor_position\.output\.sign$", r"^servo\.default_timeout_s$", r"^servopos\.position_(min|max)$"]
UNITS = {r"_hz$": "Hz", r"_s$": "s", r"_A$": "A", r"_V$": "V", r"_W$": "W", r"_ohm$": "Ω", r"_H$": "H",
         r"temperature|_temperature$": "°C", r"_Nm$": "N·m", r"_us$": "µs", r"^servo\.max_voltage$": "V"}
NOT_SAVED = {"servo.pid_position.kp": 75, "servo.pid_position.kd": 0.75, "servo.max_current_A": 2}  # stored value differs
STORED = {"servo.pid_position.kp": 60, "servo.pid_position.kd": 0.5, "servo.max_current_A": 4}
EXPECTED = {"servo.default_timeout_s": (0.1, "deployment record fivebar-2026-12-03"),
            "motor_position.rotor_to_output_ratio": (0.1, "deployment record fivebar-2026-12-03"),
            "servo.max_velocity": (50, "deployment record fivebar-2026-12-03")}
FACTORY = {"servo.pid_position.kp": 4, "servo.pid_position.kd": 0.05, "servo.max_current_A": 100,
           "servo.default_timeout_s": 0.1, "servo.timeout_mode": 0, "id.id": 1, "servo.max_velocity": 500,
           "motor_position.rotor_to_output_ratio": 1}


def parse(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        key, _, value = line.partition(" ")
        if key:
            out[key] = value.strip()
    return out


def scalar(text: str):
    if text == "nan":
        return None  # JSON has no NaN; the page draws "nan" (truthful: the board says nan)
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in text else number


def any_match(patterns, key):
    return any(re.search(p, key) for p in patterns)


def unit_of(key):
    for pattern, unit in UNITS.items():
        if re.search(pattern, key):
            return unit
    return ""


def config_rows():
    c1, r4 = parse(C1), parse(R4)
    rows = []
    for key, raw in c1.items():
        value = scalar(raw)
        row = {"key": key, "value": value, "raw": raw, "unit": unit_of(key),
               "applies": "restart" if any_match(RESTART, key) else "live",
               "safety": any_match(SAFETY, key), "type": "float" if isinstance(value, float) else
               ("int" if isinstance(value, int) else "string")}
        default = FACTORY.get(key, scalar(r4[key]) if key in r4 and r4[key] != raw else value)
        row["default"] = default
        if key in STORED:
            row["stored"] = STORED[key]
        if key in EXPECTED:
            row["expected"], row["expected_source"] = EXPECTED[key]
        rows.append(row)
    # one restart-only change waiting: the PWM rate was set in RAM, not saved, board not restarted
    for row in rows:
        if row["key"] == "servo.pwm_rate_hz":
            row["pending_restart"] = 40000
    return rows


# tview channel -> fields. (name, unit, kind, generator) ; kind "wave" moves, "const" stays, "enum" has meanings
def state_rows():
    W, C, E, F = "wave", "const", "enum", "flag"
    spec = {
        "servo_stats": [
            ("mode", "", E, 10, {0: "stopped", 1: "fault", 10: "position", 11: "position timeout", 15: "brake"}),
            ("fault", "", E, 0, {0: "none", 33: "motor driver fault", 39: "over temperature"}),
            ("position", "°", W, (0.0, 40.0, 0.1)), ("velocity", "°/s", W, (0.0, 63.0, 0.1, 1)),
            ("torque_Nm", "N·m", W, (0.02, 0.18, 0.1, 1)), ("d_A", "A", W, (0.0, 0.05, 0.5)),
            ("q_A", "A", W, (0.1, 0.9, 0.1, 1)), ("power_W", "W", W, (1.8, 0.6, 0.5)),
            ("voltage", "V", W, (23.5, 0.04, 0.9)), ("filt_bus_V", "V", W, (23.5, 0.01, 0.2)),
            ("temperature_C", "°C", W, (21.0, 0.2, 0.02)), ("filt_fet_temp_C", "°C", W, (24.6, 0.3, 0.02)),
            ("motor_temp_C", "°C", C, None), ("control_position", "°", W, (0.0, 40.0, 0.1)),
            ("control_velocity", "°/s", W, (0.0, 63.0, 0.1, 1)), ("position_error", "°", W, (0.0, 0.35, 0.1, 2)),
            ("unwrapped_position", "°", W, (0.0, 40.0, 0.1)), ("rezero_state", "", E, 0, {0: "homed"}),
            ("pid_position.error", "°", W, (0.0, 0.35, 0.1, 2)), ("pid_position.p", "N·m", W, (0.0, 0.08, 0.1, 2)),
            ("pid_position.d", "N·m", W, (0.0, 0.05, 0.1, 1)), ("pid_position.integral", "N·m", C, 0.0),
            ("pid_position.command", "N·m", W, (0.02, 0.15, 0.1, 1)),
            ("pid_d.error", "A", W, (0.0, 0.02, 1.0)), ("pid_d.p", "V", W, (0.0, 0.01, 1.0)),
            ("pid_d.integral", "V", W, (0.0, 0.01, 0.4)), ("pid_d.command", "V", W, (0.0, 0.02, 1.0)),
            ("pid_q.error", "A", W, (0.0, 0.04, 1.0)), ("pid_q.p", "V", W, (0.0, 0.02, 1.0)),
            ("pid_q.integral", "V", W, (0.6, 0.3, 0.1, 1)), ("pid_q.command", "V", W, (0.7, 0.4, 0.1, 1)),
            ("cur1_A", "A", W, (0.0, 0.9, 3.0)), ("cur2_A", "A", W, (0.0, 0.9, 3.0, 2)),
            ("cur3_A", "A", W, (0.0, 0.9, 3.0, 4)), ("adc_cur1_raw", "", W, (2048, 60, 3.0)),
            ("adc_cur2_raw", "", W, (2048, 60, 3.0, 2)), ("adc_cur3_raw", "", W, (2048, 60, 3.0, 4)),
            ("adc_voltage_sense_raw", "", W, (1890, 3, 0.9)), ("electrical_theta", "rad", W, (3.14, 3.14, 3.0)),
            ("timeout_s", "s", W, (0.15, 0.05, 2.0)), ("trajectory_done", "", F, 0),
            ("homed", "", F, 1), ("final_timer", "", C, 0), ("total_timer", "", W, (1500, 400, 0.05)),
        ],
        "servo_control": [("d_A", "A", W, (0.0, 0.05, 0.5)), ("q_A", "A", W, (0.1, 0.9, 0.1, 1)),
                          ("torque_Nm", "N·m", W, (0.02, 0.18, 0.1, 1)), ("pwm.a", "", W, (0.5, 0.1, 3.0)),
                          ("pwm.b", "", W, (0.5, 0.1, 3.0, 2)), ("pwm.c", "", W, (0.5, 0.1, 3.0, 4)),
                          ("voltage.a", "V", W, (11.7, 2.3, 3.0)), ("voltage.b", "V", W, (11.7, 2.3, 3.0, 2)),
                          ("voltage.c", "V", W, (11.7, 2.3, 3.0, 4)), ("d_V", "V", W, (0.0, 0.1, 0.5)),
                          ("q_V", "V", W, (0.7, 0.4, 0.1, 1))],
        "servo_cmd": [("mode", "", E, 10, {10: "position"}), ("position", "°", W, (0.0, 40.0, 0.1)),
                      ("velocity", "°/s", W, (0.0, 63.0, 0.1, 1)), ("feedforward_Nm", "N·m", C, 0.0),
                      ("kp_scale", "", C, 1.0), ("kd_scale", "", C, 1.0), ("max_torque_Nm", "N·m", C, 1.05),
                      ("stop_position", "°", C, None), ("watchdog_timeout_s", "s", C, 0.2),
                      ("velocity_limit", "°/s", C, None), ("accel_limit", "°/s²", C, None)],
        "motor_position": [("sources.0.raw", "", W, (8192, 8000, 2.5)), ("sources.0.time_us", "µs", W, (5e5, 4e5, 0.05)),
                           ("sources.0.position", "°", W, (180, 170, 2.5)), ("sources.0.velocity", "°/s", W, (0, 630, 0.1, 1)),
                           ("sources.0.active_velocity", "", F, 1), ("sources.0.nonce", "", W, (128, 120, 5.0)),
                           ("sources.0.compensated_value", "", W, (8192, 8000, 2.5)), ("sources.0.filtered_value", "", W, (8192, 8000, 2.5)),
                           ("sources.0.active_theta", "", F, 1), ("sources.1.raw", "", C, 0), ("sources.1.position", "°", C, 0.0),
                           ("sources.1.velocity", "°/s", C, 0.0), ("sources.2.raw", "", C, 0), ("sources.2.position", "°", C, 0.0),
                           ("output.position", "°", W, (0.0, 40.0, 0.1)), ("output.velocity", "°/s", W, (0.0, 63.0, 0.1, 1)),
                           ("output.source", "", C, 0), ("homed", "", E, 2, {0: "relative", 1: "rotor", 2: "output"}),
                           ("error", "", E, 0, {0: "none"})],
        "aux1": [("pins.0.value", "", F, 0), ("pins.1.value", "", F, 1), ("pins.2.value", "", F, 0),
                 ("pins.3.value", "", F, 0), ("pins.4.value", "", F, 0), ("analog_inputs.0", "", W, (0.51, 0.01, 0.3)),
                 ("analog_inputs.1", "", W, (0.02, 0.005, 0.3)), ("spi.active", "", F, 1), ("spi.value", "", W, (8192, 8000, 2.5)),
                 ("spi.nonce", "", W, (128, 120, 5.0)), ("i2c.devices.0.active", "", F, 0), ("i2c.devices.0.error_count", "", C, 0),
                 ("uart.active", "", F, 0), ("uart.checksum_errors", "", C, 0), ("uart.rx_count", "", C, 0)],
        "aux2": [("pins.0.value", "", F, 0), ("pins.1.value", "", F, 0), ("pins.2.value", "", F, 0),
                 ("pins.3.value", "", F, 0), ("pins.4.value", "", F, 0), ("analog_inputs.0", "", W, (0.0, 0.003, 0.3)),
                 ("spi.active", "", F, 0), ("i2c.devices.0.active", "", F, 0), ("uart.active", "", F, 0)],
        "drv8323": [("status.fault", "", F, 0), ("status.vds_ocp", "", F, 0), ("status.gdf", "", F, 0),
                    ("status.uvlo", "", F, 0), ("status.otsd", "", F, 0), ("status.vds_ha", "", F, 0),
                    ("status.vds_la", "", F, 0), ("status.vds_hb", "", F, 0), ("status.vds_lb", "", F, 0),
                    ("status.vds_hc", "", F, 0), ("status.vds_lc", "", F, 0), ("status.sa_oc", "", F, 0),
                    ("status.sb_oc", "", F, 0), ("status.sc_oc", "", F, 0), ("status.otw", "", F, 0),
                    ("status.cpuv", "", F, 0), ("enabled", "", F, 1), ("power", "", F, 1)],
        "system_info": [("pool_size", "B", C, 4096), ("pool_available", "B", C, 1012), ("idle_count", "", W, (1.6e6, 8e4, 0.4)),
                        ("timer_count", "", W, (20000, 5, 0.2)), ("ms_count", "", W, (1000, 1, 0.2)),
                        ("can_reset_count", "", C, 0), ("can_tx_count", "", W, (60000, 300, 0.05)),
                        ("can_rx_count", "", W, (60000, 300, 0.05)), ("can_tx_full_count", "", C, 0),
                        ("can_rx_error_count", "", C, 0), ("can_bus_off", "", F, 0)],
        "git": [("hash", "", C, "6f063a9"), ("dirty", "", F, 0), ("timestamp", "", C, "2026-06-03 18:41")],
        "firmware": [("version", "", C, "1.0.0"), ("family", "", E, 2, {2: "moteus-c1"}), ("model", "", C, "mjbots-moteus-c1")],
    }
    rows = []
    for channel, fields in spec.items():
        for field in fields:
            name, unit, kind = field[:3]
            row = {"key": f"{channel}.{name}", "unit": unit, "kind": kind}
            if kind == "wave":
                p = field[3]
                row["wave"] = {"mid": p[0], "amp": p[1], "hz": p[2], "phase": p[3] if len(p) > 3 else 0}
            else:
                row["value"] = field[3]
            if kind == "enum":
                row["meanings"] = {str(k): v for k, v in field[4].items()}
            if name in ("filt_fet_temp_C", "temperature_C"):
                row["warn_high"], row["error_high"] = 60, 80
            if name in ("voltage", "filt_bus_V"):
                row["warn_low"], row["error_low"] = 20, 18
            rows.append(row)
    return rows


def main():
    payload = {
        "entity": {"name": "moteus-c1 · CAN 14", "path": "fivebar/can14", "model": "mjbots-moteus-c1",
                   "serial": "ACEAQU4wUAcgNDlF", "firmware": "1.0.0 · 6f063a9", "link": "CAN 14 · fdcanusb 272813EF",
                   "motor": "SteadyWin GIM4305-10SHS", "heard_s": 1},
        "config_source": "moteus_tool --dump-config of the five-bar W1 (CAN 14), 2026-11-22 · 2116 keys, real",
        "state_source": "field names after tview's telemetry channels; values synthetic (hardware off)",
        "config": config_rows(),
        "state": state_rows(),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("// GENERATED by docs/build_state_config_fixture.py -- do not edit\nwindow.FIXTURE = "
                   + json.dumps(payload, separators=(",", ":")) + ";\n")
    live = sum(r["applies"] == "live" for r in payload["config"])
    print(f"{OUT}: {len(payload['config'])} config ({live} live), {len(payload['state'])} state rows")


if __name__ == "__main__":
    main()
