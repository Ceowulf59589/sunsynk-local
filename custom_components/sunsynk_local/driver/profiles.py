"""Which inverter registers hold which reading."""

from .protocol import ProtocolError, Sensor
from .status import BLOCKS, SETTINGS, STATUS, SWITCHES, status


def energy(key, address):
    return Sensor(
        key,
        key.replace("_", " ").capitalize().replace("pv ", "PV "),
        address,
        "kWh",
        "energy",
        0.1,
        state_class="total_increasing",
    )


# Keep energy words in low, high order even when frequency separates them.
SUNSYNK_FIELDS = (
    Sensor("battery_soc", "Battery SOC", 184, "%", "battery"),
    Sensor("battery_voltage", "Battery voltage", 183, "V", "voltage", 0.01),
    Sensor("battery_current", "Battery current", 191, "A", "current", 0.01, True),
    Sensor("battery_power", "Battery power", 190, "W", "power", signed=True),
    Sensor(
        "battery_temperature",
        "Battery temperature",
        182,
        "°C",
        "temperature",
        0.1,
        offset=-100,
    ),
    Sensor(
        "dc_transformer_temperature",
        "DC transformer temperature",
        90,
        "°C",
        "temperature",
        0.1,
        offset=-100,
    ),
    Sensor(
        "radiator_temperature",
        "Radiator temperature",
        91,
        "°C",
        "temperature",
        0.1,
        offset=-100,
    ),
    Sensor("grid_frequency", "Grid frequency", 79, "Hz", "frequency", 0.01),
    Sensor("grid_voltage", "Grid voltage", 150, "V", "voltage", 0.1),
    Sensor("grid_power", "Grid power", 169, "W", "power", signed=True),
    Sensor("grid_ct_power", "Grid CT power", 172, "W", "power", signed=True),
    Sensor("inverter_voltage", "Inverter voltage", 154, "V", "voltage", 0.1),
    Sensor("inverter_current", "Inverter current", 164, "A", "current", 0.01),
    Sensor("inverter_power", "Inverter power", 175, "W", "power", signed=True),
    Sensor("inverter_frequency", "Inverter frequency", 193, "Hz", "frequency", 0.01),
    Sensor("load_power", "Load power", 178, "W", "power", signed=True),
    Sensor("load_frequency", "Load frequency", 192, "Hz", "frequency", 0.01),
    Sensor("pv1_power", "PV1 power", 186, "W", "power", signed=True),
    Sensor("pv1_voltage", "PV1 voltage", 109, "V", "voltage", 0.1),
    Sensor("pv1_current", "PV1 current", 110, "A", "current", 0.1),
    Sensor("pv2_power", "PV2 power", 187, "W", "power", signed=True),
    Sensor("pv2_voltage", "PV2 voltage", 111, "V", "voltage", 0.1),
    Sensor("pv2_current", "PV2 current", 112, "A", "current", 0.1),
    energy("total_battery_charge", (72, 73)),
    energy("total_battery_discharge", (74, 75)),
    energy("total_grid_import", (78, 80)),
    energy("total_grid_export", (81, 82)),
    energy("total_load_energy", (85, 86)),
    energy("total_pv_energy", (96, 97)),
    energy("day_battery_charge", 70),
    energy("day_battery_discharge", 71),
    energy("day_grid_import", 76),
    energy("day_grid_export", 77),
    energy("day_load_energy", 84),
    energy("day_pv_energy", 108),
)


# Used when the dongle won't accept the larger grouped reads.
RANGES = ((70, 17), (90, 8), (108, 5), (150, 20), (172, 12), (184, 10))
EXTRAS = BLOCKS
FIELDS = SUNSYNK_FIELDS + SETTINGS
BINARY = SWITCHES
DERIVED = (
    ("pv_power", "PV power"),
    ("battery_charge_power", "Battery charge power"),
    ("battery_discharge_power", "Battery discharge power"),
    ("grid_import_power", "Grid import power"),
    ("grid_export_power", "Grid export power"),
)
SENSORS = (
    *FIELDS,
    *(Sensor(key, name, None, "W", "power") for key, name in DERIVED),
    Sensor("last_report", "Last report", None, None, "timestamp", state_class=None),
    *STATUS,
    Sensor("grid_current", "Grid current", None, "A", "current"),
)


def signed(word):
    return word - 65536 if word >= 32768 else word


def decode(registers):
    """Turn one complete set of registers into named readings."""
    values = {field.key: field.read(registers) for field in FIELDS}
    if not 0 <= values["battery_soc"] <= 100:
        raise ProtocolError("Invalid battery percentage")
    values["pv_power"] = values["pv1_power"] + values["pv2_power"]
    watts, ct = values["battery_power"], values["grid_ct_power"]
    values.update(
        battery_charge_power=max(0, -watts),
        battery_discharge_power=max(0, watts),
        grid_import_power=max(0, ct),
        grid_export_power=max(0, -ct),
        grid_current=round(sum(signed(registers[i]) for i in (160, 161)) / 100, 2),
    )
    values.update(status(registers))
    for key in (
        "battery_low_capacity",
        "battery_restart_capacity",
        "battery_shutdown_capacity",
    ):
        if (values[key] or 0) > 100:
            values[key] = None
    return values
