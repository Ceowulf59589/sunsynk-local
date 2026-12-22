"""Read-only views of the Sunsynk clock, fault bits and timer."""

from datetime import datetime
from struct import pack

from .protocol import Sensor

BLOCKS = (
    (16, 9),
    (59, 1),
    (103, 4),
    (194, 1),
    (204, 16),
    (230, 3),
    (243, 19),
    (268, 12),
    (312, 4),
)
SWITCHES = {
    "grid_connected": (194, "Grid connected"),
    "grid_charge_enabled": (232, "Grid charge enabled"),
    "priority_load": (243, "Priority load"),
    "solar_export": (247, "Solar export"),
    "use_timer": (248, "Use timer"),
}
SETTINGS = (
    Sensor("rated_power", "Rated power", (16, 17), "W", "power", 0.1, state_class=None),
    Sensor("battery_capacity", "Battery capacity", 204, "Ah", None, state_class=None),
    Sensor(
        "battery_max_charge_current",
        "Battery max charge current",
        210,
        "A",
        "current",
        state_class=None,
    ),
    Sensor(
        "battery_max_discharge_current",
        "Battery max discharge current",
        211,
        "A",
        "current",
        state_class=None,
    ),
    Sensor(
        "battery_shutdown_capacity",
        "Battery shutdown capacity",
        217,
        "%",
        None,
        state_class=None,
    ),
    Sensor(
        "battery_restart_capacity",
        "Battery restart capacity",
        218,
        "%",
        None,
        state_class=None,
    ),
    Sensor(
        "battery_low_capacity", "Battery low capacity", 219, "%", None, state_class=None
    ),
    Sensor(
        "grid_charge_current",
        "Grid charge current",
        230,
        "A",
        "current",
        state_class=None,
    ),
    Sensor("max_sell_power", "Max sell power", 245, "W", "power", state_class=None),
    Sensor(
        "battery_charging_voltage",
        "Battery charging voltage",
        312,
        "V",
        "voltage",
        0.01,
        state_class=None,
    ),
    Sensor(
        "battery_charge_limit_current",
        "Battery charge limit current",
        314,
        "A",
        "current",
        signed=True,
        state_class=None,
    ),
    Sensor(
        "battery_discharge_limit_current",
        "Battery discharge limit current",
        315,
        "A",
        "current",
        signed=True,
        state_class=None,
    ),
)
STATUS = tuple(
    Sensor(key, name, None, None, None, state_class=None)
    for key, name in (
        ("inverter_time", "Inverter time"),
        ("overall_state", "Overall state"),
        ("fault", "Fault"),
        ("timer", "Timer"),
        ("load_limit", "Load limit"),
    )
)


def timer(reg):
    slots = []
    for i in range(6):
        hour, minute = divmod(reg[250 + i], 100)
        soc, power, flags = reg[268 + i], reg[256 + i], reg[274 + i]
        if hour > 23 or minute > 59 or soc > 100 or 65535 in (power, flags):
            return None
        slots.append(
            {
                "start": f"{hour:02}:{minute:02}",
                "soc": soc,
                "power_w": power,
                "grid_charge": bool(flags & 1),
                "gen_charge": bool(flags & 2),
                "flags_raw": flags,
            }
        )
    for i, slot in enumerate(slots):
        slot["end"] = slots[(i + 1) % 6]["start"]
    return slots


def status(reg):
    result = {
        key: bool(reg[index] & 1) if reg.get(index, 65535) != 65535 else None
        for key, (index, _) in SWITCHES.items()
    }
    result["overall_state"] = dict(
        enumerate(("standby", "selfcheck", "ok", "alarm", "fault", "activating"))
    ).get(reg.get(59))
    result["load_limit"] = {0: "Allow export", 1: "Essentials", 2: "Zero export"}.get(
        reg.get(244)
    )
    result["timer"] = timer(reg) if 250 in reg and 268 in reg else None
    result["inverter_time"] = None
    if 22 in reg:
        year, *rest = pack(">3H", reg[22], reg[23], reg[24])
        try:
            if year <= 99:
                result["inverter_time"] = datetime(2000 + year, *rest).isoformat(
                    sep=" "
                )
        except ValueError:
            pass
    result["fault"] = None
    if 103 in reg:
        faults = [
            f"F{i + 1:02}" for i in range(64) if reg[103 + i // 16] & (1 << (i % 16))
        ]
        result["fault"] = " ".join(faults) or "Clear"
    return result
