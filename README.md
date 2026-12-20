# Rocket and CanSat Telemetry Simulator

A small, real-time flight simulation and terminal ground station for experimenting with rocket and CanSat telemetry. The simulator sends JSON datagrams over UDP; the ground station displays incoming data in a live Rich dashboard, detects apogee, and records each received sample to a timestamped CSV file.

> **Scope:** This is a software demonstration, not a flight dynamics model or flight-qualified system. Do not use its output for real launch, recovery, or safety decisions.

## Features

- Simulates launch, powered ascent and coast, apogee, parachute descent, and landing completion.
- Streams altitude, vertical velocity, vertical acceleration, barometric pressure, estimated temperature, battery voltage, phase, and timestamps.
- Displays live telemetry and phase-change alerts in the terminal.
- Detects apogee from the vertical-velocity sign change and retains the maximum observed altitude.
- Writes every valid received packet to a UTC-timestamped CSV file.
- Configurable UDP endpoints, sample interval, and output directory.

## Architecture

```text
+-------------------+       UDP / JSON        +--------------------+
|  simulator.py     | ----------------------> | ground_station.py  |
|  flight dynamics  |      default :5005      | Rich live dashboard|
|  telemetry sender |                         | apogee detection   |
+-------------------+                         | timestamped CSV    |
                                              +--------------------+
```

`simulator.py` advances a deterministic, simplified vertical flight model and emits one JSON object per sample. `ground_station.py` binds a UDP socket, validates incoming telemetry, updates the dashboard and flight monitor, and appends valid samples to a CSV log. The programs communicate only through the documented UDP packet format, so they can run on separate machines when configured to use reachable addresses.

### Telemetry packet

Each UTF-8 JSON datagram contains:

| Field | Type | Unit / format |
| --- | --- | --- |
| `timestamp` | string | UTC ISO 8601 timestamp |
| `mission_time_s` | number | Seconds since simulation start |
| `phase` | string | `LAUNCH`, `ASCENT`, `APOGEE`, `PARACHUTE_DESCENT`, or `LANDING_COMPLETE` |
| `altitude_m` | number | Metres above the simulated launch site |
| `vertical_velocity_mps` | number | Metres per second; positive is upward |
| `acceleration_mps2` | number | Vertical acceleration in metres per second squared |
| `pressure_hpa` | number | Estimated ambient pressure in hectopascals |
| `temperature_c` | number | Estimated ambient temperature in degrees Celsius |
| `battery_voltage_v` | number | Simulated battery voltage in volts |

## Requirements

- Python 3.10 or newer
- `rich` (installed from `requirements.txt`)

## Installation

```bash
git clone https://github.com/kozmo-space/cansat-telemetry-simulator.git
cd cansat-telemetry-simulator
python -m venv .venv
```

Activate the virtual environment:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1
```

Install the dependency:

```bash
python -m pip install -r requirements.txt
```

## Quick start

Open two terminals in the project directory and activate the virtual environment in each.

1. Start the ground station (listens on `0.0.0.0:5005` by default):

   ```bash
   python ground_station.py
   ```

2. Start the simulator, which sends packets to `127.0.0.1:5005` by default:

   ```bash
   python simulator.py
   ```

The simulator exits after landing. The ground station continues listening until interrupted with `Ctrl+C`; it also exits after receiving a `LANDING_COMPLETE` sample. Flight logs are saved under `logs/` by default.

## Configuration

Send telemetry to a different host or port:

```bash
python simulator.py --host 192.168.1.20 --port 5005 --interval 0.1
```

Bind the ground station to a specific interface, choose a port, and select a log directory:

```bash
python ground_station.py --host 0.0.0.0 --port 5005 --output-dir flight-logs
```

Use `--help` on either program to see all available options. The simulator's default sample interval is `0.1` seconds. For remote use, ensure the destination is reachable and the receiving machine's firewall permits UDP traffic on the selected port. Bind the ground station to the narrowest suitable network interface; `0.0.0.0` listens on all IPv4 interfaces.

## Tests

Run the standard-library unit tests from the project root:

```bash
python -m unittest discover -s tests -v
```

## Limitations

The flight model is intentionally simplified and deterministic. It does not model wind, orientation, sensor noise, drag during ascent, terrain, or real battery behaviour. Pressure and temperature are estimates based on altitude. UDP is connectionless and does not guarantee delivery, ordering, or authenticity; the ground station records packets it receives and validates, not missing samples.

## License

No license has been specified yet.
