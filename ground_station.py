#!/usr/bin/env python3
"""Receive, display, and record simulated rocket / CanSat UDP telemetry."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import socket
from typing import Any

from rich import box
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


TELEMETRY_FIELDS = (
    "timestamp",
    "mission_time_s",
    "phase",
    "altitude_m",
    "vertical_velocity_mps",
    "acceleration_mps2",
    "pressure_hpa",
    "temperature_c",
    "battery_voltage_v",
)
NUMERIC_FIELDS = (
    "mission_time_s",
    "altitude_m",
    "vertical_velocity_mps",
    "acceleration_mps2",
    "pressure_hpa",
    "temperature_c",
    "battery_voltage_v",
)
PHASE_STYLES = {
    "LAUNCH": "bold yellow",
    "ASCENT": "bold green",
    "APOGEE": "bold magenta",
    "PARACHUTE_DESCENT": "bold cyan",
    "LANDING_COMPLETE": "bold bright_green",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def parse_telemetry(payload: bytes) -> dict[str, Any]:
    """Decode and validate a telemetry datagram, raising ValueError if invalid."""
    try:
        sample = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid UTF-8 JSON: {exc}") from exc
    if not isinstance(sample, dict):
        raise ValueError("telemetry must be a JSON object")

    missing = [field for field in TELEMETRY_FIELDS if field not in sample]
    if missing:
        raise ValueError(f"missing field(s): {', '.join(missing)}")
    if not isinstance(sample["timestamp"], str) or not sample["timestamp"]:
        raise ValueError("timestamp must be a non-empty string")
    if not isinstance(sample["phase"], str) or not sample["phase"]:
        raise ValueError("phase must be a non-empty string")
    for field in NUMERIC_FIELDS:
        value = sample[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{field} must be a finite number")
    if sample["mission_time_s"] < 0:
        raise ValueError("mission_time_s cannot be negative")
    return sample


class FlightMonitor:
    """Track phase changes and infer apogee from received altitude and velocity."""

    def __init__(self) -> None:
        self.latest: dict[str, Any] | None = None
        self.previous_velocity_mps: float | None = None
        self.maximum_altitude_m = 0.0
        self.apogee_detected = False
        self.apogee_altitude_m: float | None = None
        self.apogee_timestamp: str | None = None

    def update(self, sample: dict[str, Any]) -> tuple[str | None, bool]:
        previous_phase = self.latest["phase"] if self.latest else None
        velocity = float(sample["vertical_velocity_mps"])
        altitude = float(sample["altitude_m"])
        phase_changed = sample["phase"] != previous_phase

        self.maximum_altitude_m = max(self.maximum_altitude_m, altitude)
        if not self.apogee_detected and altitude > 0 and (
            (self.previous_velocity_mps is not None and self.previous_velocity_mps > 0 >= velocity)
            or sample["phase"] == "APOGEE"
        ):
            self.apogee_detected = True
            self.apogee_altitude_m = self.maximum_altitude_m
            self.apogee_timestamp = sample["timestamp"]

        self.previous_velocity_mps = velocity
        self.latest = sample
        return (sample["phase"] if phase_changed else None, self.apogee_detected)


def create_dashboard(
    monitor: FlightMonitor,
    bind_address: str,
    csv_path: Path,
) -> Layout:
    layout = Layout()
    layout.split_column(
        Layout(name="title", size=3),
        Layout(name="content", ratio=1),
        Layout(name="footer", size=3),
    )
    layout["title"].update(
        Panel(
            Text("ROCKET & CANSAT  |  TELEMETRY GROUND STATION", style="bold white", justify="center"),
            style="blue",
            box=box.DOUBLE,
        )
    )

    body = Layout()
    body.split_row(Layout(name="flight", ratio=2), Layout(name="status", ratio=1))
    sample = monitor.latest
    flight_table = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=True, header_style="bold cyan")
    flight_table.add_column("Flight telemetry", style="white")
    flight_table.add_column("Live value", justify="right", style="bold")
    values = [
        ("Mission time", f"{sample['mission_time_s']:.1f} s" if sample else "Waiting for telemetry"),
        ("Altitude", f"{sample['altitude_m']:.1f} m" if sample else "--"),
        ("Vertical velocity", f"{sample['vertical_velocity_mps']:.1f} m/s" if sample else "--"),
        ("Acceleration", f"{sample['acceleration_mps2']:.2f} m/s²" if sample else "--"),
        ("Pressure", f"{sample['pressure_hpa']:.2f} hPa" if sample else "--"),
        ("Temperature", f"{sample['temperature_c']:.1f} °C" if sample else "--"),
        ("Battery", f"{sample['battery_voltage_v']:.2f} V" if sample else "--"),
        ("Maximum altitude", f"{monitor.maximum_altitude_m:.1f} m"),
    ]
    for label, value in values:
        flight_table.add_row(label, value)
    body["flight"].update(Panel(flight_table, title="LIVE FLIGHT DATA", border_style="cyan"))

    phase = sample["phase"] if sample else "WAITING"
    phase_style = PHASE_STYLES.get(phase, "bold yellow")
    status_text = Text()
    status_text.append(f"{phase}\n\n", style=phase_style)
    if monitor.apogee_detected:
        status_text.append("APOGEE DETECTED\n", style="bold magenta")
        status_text.append(f"{monitor.apogee_altitude_m:.1f} m\n", style="white")
        status_text.append(f"{monitor.apogee_timestamp}\n", style="dim")
    else:
        status_text.append("Apogee not yet detected\n", style="dim")
    if sample:
        status_text.append(f"\nLast packet\n{sample['timestamp']}", style="dim")
    body["status"].update(Panel(status_text, title="FLIGHT STATUS", border_style="magenta"))
    layout["content"].update(body)
    layout["footer"].update(
        Panel(
            f"UDP listener: {bind_address}    |    CSV: {csv_path}",
            style="dim",
            box=box.ROUNDED,
        )
    )
    return layout


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0", help="IPv4 interface to listen on (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5005, help="UDP port to listen on (default: 5005)")
    parser.add_argument("--output-dir", type=Path, default=Path("logs"), help="directory for flight CSV files")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not args.host:
        parser.error("--host cannot be empty")
    return args


def make_csv_path(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    candidate = output_dir / f"cansat_flight_{timestamp}.csv"
    suffix = 1
    while candidate.exists():
        candidate = output_dir / f"cansat_flight_{timestamp}_{suffix}.csv"
        suffix += 1
    return candidate


def main() -> None:
    args = parse_args()
    console = Console()
    csv_path = make_csv_path(args.output_dir)
    monitor = FlightMonitor()
    bind_address = f"{args.host}:{args.port}"

    try:
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.settimeout(0.25)
        receiver.bind((args.host, args.port))
    except OSError as exc:
        raise SystemExit(f"Could not bind UDP listener to {bind_address}: {exc}") from exc

    console.print(f"Listening on UDP {bind_address}; recording to {csv_path}")
    try:
        with receiver, csv_path.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=("received_at_utc", *TELEMETRY_FIELDS))
            writer.writeheader()
            with Live(
                create_dashboard(monitor, bind_address, csv_path),
                console=console,
                screen=True,
                refresh_per_second=8,
            ) as live:
                while True:
                    try:
                        payload, address = receiver.recvfrom(65535)
                    except socket.timeout:
                        live.update(create_dashboard(monitor, bind_address, csv_path))
                        continue

                    try:
                        sample = parse_telemetry(payload)
                    except ValueError as exc:
                        console.print(f"[bold red]Rejected invalid packet from {address}: {exc}[/]")
                        continue

                    phase_change, apogee_detected = monitor.update(sample)
                    if phase_change:
                        console.print(f"[bold yellow]Flight phase: {phase_change}[/]")
                    if apogee_detected and monitor.apogee_timestamp == sample["timestamp"]:
                        console.print(
                            "[bold magenta]Apogee detected at "
                            f"{monitor.apogee_altitude_m:.1f} m[/]"
                        )
                    writer.writerow({"received_at_utc": utc_now(), **sample})
                    csv_file.flush()
                    live.update(create_dashboard(monitor, bind_address, csv_path))
                    if sample["phase"] == "LANDING_COMPLETE":
                        break
    except KeyboardInterrupt:
        console.print("\n[yellow]Ground station stopped by user.[/]")
    except OSError as exc:
        raise SystemExit(f"Ground station I/O error: {exc}") from exc
    finally:
        console.print(f"Flight log saved to {csv_path}")


if __name__ == "__main__":
    main()
