#!/usr/bin/env python3
"""Send a simplified rocket / CanSat flight simulation over UDP as JSON."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import socket
import time
from typing import Any


GRAVITY_MPS2 = 9.81
LAUNCH_DURATION_S = 1.0
POWERED_ASCENT_DURATION_S = 5.0
POWERED_ACCELERATION_MPS2 = 12.0
PARACHUTE_TERMINAL_VELOCITY_MPS = -15.0
DESCENT_RESPONSE_RATE = 2.0
APOGEE_HOLD_S = 1.0


def utc_now() -> str:
    """Return a millisecond-precision UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class FlightSimulator:
    """Advance a deterministic, one-dimensional flight profile."""

    def __init__(self) -> None:
        self.mission_time_s = 0.0
        self.altitude_m = 0.0
        self.vertical_velocity_mps = 0.0
        self.acceleration_mps2 = 0.0
        self.phase = "LAUNCH"
        self._phase_started_s = 0.0
        self._landed = False

    def step(self, dt: float) -> dict[str, Any]:
        """Advance the simulation by ``dt`` seconds and return one telemetry sample."""
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("dt must be a finite positive number")

        if not self._landed:
            self.mission_time_s += dt
            if self.phase == "LAUNCH":
                self.acceleration_mps2 = 0.0
                self.vertical_velocity_mps = 0.0
                self.altitude_m = 0.0
                if self.mission_time_s >= LAUNCH_DURATION_S:
                    self._set_phase("ASCENT")
            elif self.phase == "ASCENT":
                self._advance_ascent(dt)
            elif self.phase == "APOGEE":
                self.acceleration_mps2 = 0.0
                self.vertical_velocity_mps = 0.0
                if self.mission_time_s - self._phase_started_s >= APOGEE_HOLD_S:
                    self._set_phase("PARACHUTE_DESCENT")
                    self._advance_descent(dt)
            elif self.phase == "PARACHUTE_DESCENT":
                self._advance_descent(dt)

        return self._sample()

    def _advance_ascent(self, dt: float) -> None:
        powered_until_s = LAUNCH_DURATION_S + POWERED_ASCENT_DURATION_S
        if self.mission_time_s <= powered_until_s:
            acceleration = POWERED_ACCELERATION_MPS2
        else:
            acceleration = -GRAVITY_MPS2

        next_velocity = self.vertical_velocity_mps + acceleration * dt
        next_altitude = (
            self.altitude_m
            + self.vertical_velocity_mps * dt
            + 0.5 * acceleration * dt * dt
        )
        if self.vertical_velocity_mps > 0 and next_velocity <= 0:
            self.altitude_m = max(self.altitude_m, next_altitude)
            self.vertical_velocity_mps = 0.0
            self.acceleration_mps2 = 0.0
            self._set_phase("APOGEE")
            return

        self.vertical_velocity_mps = next_velocity
        self.altitude_m = max(0.0, next_altitude)
        self.acceleration_mps2 = acceleration

    def _advance_descent(self, dt: float) -> None:
        delta_v = PARACHUTE_TERMINAL_VELOCITY_MPS - self.vertical_velocity_mps
        acceleration = DESCENT_RESPONSE_RATE * delta_v
        next_velocity = self.vertical_velocity_mps + acceleration * dt
        next_altitude = (
            self.altitude_m
            + self.vertical_velocity_mps * dt
            + 0.5 * acceleration * dt * dt
        )
        if next_altitude <= 0:
            self.altitude_m = 0.0
            self.vertical_velocity_mps = 0.0
            self.acceleration_mps2 = 0.0
            self._landed = True
            self._set_phase("LANDING_COMPLETE")
            return

        self.altitude_m = next_altitude
        self.vertical_velocity_mps = next_velocity
        self.acceleration_mps2 = acceleration

    def _set_phase(self, phase: str) -> None:
        self.phase = phase
        self._phase_started_s = self.mission_time_s

    def _sample(self) -> dict[str, Any]:
        altitude = max(0.0, self.altitude_m)
        pressure_base = max(0.01, 1.0 - altitude / 44330.0)
        pressure_hpa = 1013.25 * pressure_base**5.255
        return {
            "timestamp": utc_now(),
            "mission_time_s": round(self.mission_time_s, 3),
            "phase": self.phase,
            "altitude_m": round(altitude, 2),
            "vertical_velocity_mps": round(self.vertical_velocity_mps, 2),
            "acceleration_mps2": round(self.acceleration_mps2, 2),
            "pressure_hpa": round(pressure_hpa, 2),
            "temperature_c": round(15.0 - 0.0065 * altitude, 2),
            "battery_voltage_v": round(max(6.6, 8.4 - 0.003 * self.mission_time_s), 2),
        }


def positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than zero")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="destination host or IP (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5005, help="destination UDP port (default: 5005)")
    parser.add_argument(
        "--interval",
        type=positive_float,
        default=0.1,
        help="telemetry interval in seconds (default: 0.1)",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not args.host:
        parser.error("--host cannot be empty")
    return args


def main() -> None:
    args = parse_args()
    simulator = FlightSimulator()
    destination = (args.host, args.port)

    print(f"Sending telemetry to {args.host}:{args.port} every {args.interval:g}s; press Ctrl+C to stop.")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            while True:
                sample = simulator.step(args.interval)
                sender.sendto(json.dumps(sample, separators=(",", ":")).encode("utf-8"), destination)
                if sample["phase"] == "LANDING_COMPLETE":
                    print("Landing complete; simulation finished.")
                    break
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nSimulation stopped.")
    except OSError as exc:
        raise SystemExit(f"Could not send telemetry to {args.host}:{args.port}: {exc}") from exc


if __name__ == "__main__":
    main()
