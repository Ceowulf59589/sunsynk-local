# Sunsynk Local

A Home Assistant integration that reads a Sunsynk inverter, and can change four of its settings, over the home network. It talks to the E-Linter dongle that came with the inverter. No cloud, no extra hardware.

Built for one house and shared as it is. It's for an **8 kW (or smaller) single-phase Sunsynk hybrid with an E-Linter dongle**. Use it at your own risk.

## What it does
- **Reads** solar, battery, house and grid power, energy totals, faults, the six timer slots and the main battery settings. Every 30 seconds by default.
- **Changes four settings, only if you turn that on:**

| Control | Range |
|---|---|
| Slot 1 target | the battery's low level to 100% |
| Slot 1 charge source | Off, Grid, Generator, Grid and generator |
| Slot 6 target | the battery's low level to 100% |
| Max charge current | 0 to 185 A |

Nothing else on the inverter can be changed, because the code for it isn't there.

## How changes are kept safe
- Off by default. Turn them on in the integration's settings with **Allow changes to the inverter**.
- Before each change it checks that it's the same inverter, that it's 8 kW or less, and that the setting is still what Home Assistant last showed.
- It sends the change once, then reads it back. If the inverter doesn't confirm it, you get an error. It never resends by itself.
- **Only one thing should change the inverter at a time.** Stop SolarSynkV3 or any other controller first.

## Install
1. Give the dongle a fixed address in your router.
2. In Home Assistant: **Settings > Marketplace > Add from link**, enter `Ceowulf59589/sunsynk-local`, install it and restart.
3. **Settings > Devices & services > Add integration > Sunsynk Local**, then enter the dongle's address.

Needs Home Assistant 2026.12 or later.

## Signs
- Battery power and current: positive is discharging, negative is charging.
- Grid CT power: positive is importing, negative is exporting.

## Tests
They use a pretend dongle and never contact a real inverter.

```sh
pip install homeassistant ruff
PYTHONPATH=.:tests python -m unittest discover -s tests
```

## Credits
Based on [E-Linter Direct](https://github.com/mneveroff/sunsynk-elinter-local) 0.3.3 by mneveroff, which includes code from [Sol-Ark Local](https://github.com/jayburkard/ha-solark-local) by jayburkard. Sensor definitions follow [kellerza/sunsynk](https://github.com/kellerza/sunsynk). All under the MIT licence: see [LICENSE](LICENSE) and [LICENSE-solark.txt](custom_components/sunsynk_local/LICENSE-solark.txt).

Changed from the original: 8 kW limit instead of 5 kW, four controls instead of 72 behind one switch, single-phase Sunsynk only, no clock sync, and its own name so the two never overwrite each other.
