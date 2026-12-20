import json
import unittest

from ground_station import FlightMonitor, parse_telemetry
from simulator import FlightSimulator


class SimulatorTests(unittest.TestCase):
    def test_simulation_visits_all_phases_and_lands(self):
        simulator = FlightSimulator()
        phases = set()
        samples = []
        for _ in range(1000):
            sample = simulator.step(0.1)
            samples.append(sample)
            phases.add(sample["phase"])
            if sample["phase"] == "LANDING_COMPLETE":
                break

        self.assertEqual(
            phases,
            {"LAUNCH", "ASCENT", "APOGEE", "PARACHUTE_DESCENT", "LANDING_COMPLETE"},
        )
        self.assertGreater(max(sample["altitude_m"] for sample in samples), 100)
        self.assertEqual(samples[-1]["altitude_m"], 0.0)
        self.assertEqual(samples[-1]["vertical_velocity_mps"], 0.0)
        self.assertEqual(samples[-1]["pressure_hpa"], 1013.25)

    def test_step_rejects_non_positive_or_non_finite_interval(self):
        simulator = FlightSimulator()
        for interval in (0, -0.1, float("inf"), float("nan")):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                simulator.step(interval)


class GroundStationTests(unittest.TestCase):
    def make_sample(self, **overrides):
        sample = {
            "timestamp": "2026-01-01T00:00:00.000+00:00",
            "mission_time_s": 1.0,
            "phase": "ASCENT",
            "altitude_m": 10.0,
            "vertical_velocity_mps": 5.0,
            "acceleration_mps2": 12.0,
            "pressure_hpa": 1012.0,
            "temperature_c": 14.9,
            "battery_voltage_v": 8.4,
        }
        sample.update(overrides)
        return sample

    def test_parser_accepts_valid_simulator_packet(self):
        sample = self.make_sample()
        self.assertEqual(parse_telemetry(json.dumps(sample).encode()), sample)

    def test_parser_rejects_missing_and_non_finite_values(self):
        missing_field = self.make_sample()
        del missing_field["altitude_m"]
        with self.assertRaisesRegex(ValueError, "missing field"):
            parse_telemetry(json.dumps(missing_field).encode())

        non_finite = self.make_sample(altitude_m=float("nan"))
        with self.assertRaisesRegex(ValueError, "finite number"):
            parse_telemetry(json.dumps(non_finite).encode())

    def test_monitor_detects_apogee_on_velocity_reversal(self):
        monitor = FlightMonitor()
        monitor.update(self.make_sample())
        _, detected = monitor.update(
            self.make_sample(
                timestamp="2026-01-01T00:00:01.000+00:00",
                mission_time_s=2.0,
                phase="PARACHUTE_DESCENT",
                altitude_m=20.0,
                vertical_velocity_mps=-1.0,
            )
        )
        self.assertTrue(detected)
        self.assertEqual(monitor.apogee_altitude_m, 20.0)


if __name__ == "__main__":
    unittest.main()
