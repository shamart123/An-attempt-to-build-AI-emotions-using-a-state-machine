# -*- coding: utf-8 -*-
"""设备持续口：把插在电脑上的东西读成信封。

两种来源：
  串口（COM 口 / 单片机 / 传感器）
  蓝牙（已配对的设备）

只做"感知"：枚举、读状态，不发指令、不写数据。
没有 pyserial 时退回 PowerShell（Windows），不影响使用。
"""
from __future__ import annotations

import json
import subprocess
import time

from . import envelope

PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]


def _ps(cmd, timeout=15):
    try:
        out = subprocess.run(PS + [cmd], capture_output=True, timeout=timeout)
        raw = out.stdout
        for enc in ("utf-8", "gbk", "mbcs"):
            try:
                return raw.decode(enc).strip()
            except Exception:
                continue
        return raw.decode("utf-8", "replace").strip()
    except Exception as exc:  # noqa: BLE001
        return ""


def list_serial():
    """返回 [(port, name, desc)]，读不到就返回空列表。"""
    try:
        import serial.tools.list_ports as lp  # noqa: F401
        return [(p.device, p.description or "", p.hwid or "") for p in lp.comports()]
    except Exception:
        pass
    raw = _ps("Get-CimInstance Win32_SerialPort | Select-Object DeviceID,Name,Description | ConvertTo-Json -Compress")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        out.append((str(d.get("DeviceID") or ""), str(d.get("Name") or ""), str(d.get("Description") or "")))
    return [x for x in out if x[0]]


def list_bluetooth():
    """返回 [(friendly_name, status)]，只列在线的。"""
    raw = _ps("Get-PnpDevice -Class Bluetooth -PresentOnly | "
              "Select-Object FriendlyName,Status | ConvertTo-Json -Compress", timeout=20)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        name = str(d.get("FriendlyName") or "").strip()
        st = str(d.get("Status") or "").strip()
        if name and st.lower() == "ok":
            out.append((name, st))
    return out


def probe_serial():
    items = list_serial()
    if not items:
        return [envelope.make("serial:none", "probe", "没找到串口设备", ok=True)]
    out = []
    for port, name, desc in items[:6]:
        text = "串口 %s 在线（%s）" % (port, name or desc or "未命名")
        out.append(envelope.make("serial:" + port, "probe", text, ok=True, stream=True))
    return out


def probe_bluetooth():
    items = list_bluetooth()
    if not items:
        return [envelope.make("bt:none", "probe", "没找到在线蓝牙设备", ok=True)]
    seen, out = set(), []
    for name, _st in items:
        key = name.split(" ")[0][:18]
        if key in seen:
            continue
        seen.add(key)
        out.append(envelope.make("bt:" + key, "probe", "蓝牙 %s 在线" % name, ok=True, stream=True))
        if len(out) >= 6:
            break
    return out


def probe_all():
    """一次枚举，返回信封列表（给 /sense/probe 用）。"""
    envs = []
    try:
        envs += probe_serial()
    except Exception as exc:  # noqa: BLE001
        envs.append(envelope.make("serial:error", "probe", "", ok=False, error=str(exc)[:80]))
    try:
        envs += probe_bluetooth()
    except Exception as exc:  # noqa: BLE001
        envs.append(envelope.make("bt:error", "probe", "", ok=False, error=str(exc)[:80]))
    return envs


if __name__ == "__main__":
    t0 = time.time()
    for e in probe_all():
        print(envelope.brief(e))
    print("耗时 %.1fs" % (time.time() - t0))
