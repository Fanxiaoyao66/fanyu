"""Deterministic speed-meter checks with simulated transfer counters and clocks."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    from shelf_slow import SlowSpeed


MB = 1_000_000
TOTAL = 8_000 * MB
INACTIVE = {"slow": False, "seconds": 0, "average": 0}


class SlowSpeedTests(unittest.TestCase):
    def test_strict_decimal_threshold_and_thirty_elapsed_seconds(self):
        for speed in (4_999_999, 5_000_000, 5_200_000):
            with self.subTest(speed=speed):
                meter = SlowSpeed()
                for t in range(31):
                    row = meter.tick((t + 1) * speed, TOTAL, speed, t)
                    self.assertEqual(
                        row,
                        {
                            "slow": speed < 5_000_000 and t == 30,
                            "seconds": t if speed < 5_000_000 else 0,
                            "average": speed,
                        },
                    )
                    self.assertIs(type(row["seconds"]), int)
                    self.assertIs(type(row["average"]), int)

    def test_no_warning_during_preallocation_or_resume_setup(self):
        meter = SlowSpeed()
        for t in range(90):
            # Unknown length, an empty progress poll, then existing partial bytes on disk.
            count = 0 if t < 40 else 500 * MB
            self.assertEqual(meter.tick(count, 0 if t < 5 else TOTAL, 0, t), INACTIVE)
        for t in range(31):
            row = meter.tick((501 + t) * MB, TOTAL, MB, 90 + t)
            self.assertEqual(row["average"], MB)
            self.assertEqual(row["seconds"], t)
            self.assertEqual(row["slow"], t == 30)

    def test_real_poll_cadence_and_repeated_timestamp(self):
        meter = SlowSpeed()
        for i in range(56):
            t = 100.0 + i * 0.55
            done = MB + 1_100_000 * i
            row = meter.tick(done, TOTAL, 2 * MB, t)
            self.assertEqual(meter.tick(done, TOTAL, 0, t), row)
            self.assertEqual(row["average"], 2 * MB)
            self.assertEqual(row["slow"], i == 55)
        self.assertEqual(row["seconds"], 30)

    def test_moving_window_interpolates_the_oldest_interval(self):
        meter = SlowSpeed()
        meter.tick(MB, TOTAL, MB, 0)
        meter.tick(3 * MB, TOTAL, MB, 2)
        meter.tick(11 * MB, TOTAL, 4 * MB, 4)
        # Only the final second of the first interval belongs to [1, 6].
        row = meter.tick(27 * MB, TOTAL, 8 * MB, 6)
        self.assertEqual(row, {"average": 5 * MB, "slow": False, "seconds": 0})

    def test_short_burst_and_rpc_glitch_do_not_restart_timer(self):
        meter = SlowSpeed()
        done = MB
        for t in range(31):
            delivered = 7 * MB if t == 13 else 4 * MB
            done += delivered
            # A missing instantaneous rate must not erase actual completed bytes.
            row = meter.tick(done, TOTAL, 0 if t == 29 else delivered, t)
            self.assertEqual(row["seconds"], t)
        self.assertEqual(row, {"average": 4 * MB, "seconds": 30, "slow": True})

    def test_sustained_recovery_clears_the_warning_and_starts_a_new_period(self):
        meter = SlowSpeed()
        done = 0
        for t in range(67):
            rate = 10 * MB if t == 31 else 4 * MB
            done += rate
            row = meter.tick(done, TOTAL, rate, t)
            self.assertEqual(row["slow"], t in (30, 66))
            if 31 <= t <= 36:
                self.assertEqual(row["seconds"], 0)

    def test_stalled_transfer_with_live_heartbeats_counts_as_slow(self):
        meter = SlowSpeed()
        meter.tick(MB, TOTAL, MB, 0)
        meter.tick(2 * MB, TOTAL, MB, 1)
        for t in range(2, 31):
            row = meter.tick(2 * MB, TOTAL, 0, t)
        self.assertEqual(row, {"average": 0, "seconds": 30, "slow": True})

    def test_clock_gap_regression_and_source_change_break_continuity(self):
        for done, total, now in (
            (32 * MB, TOTAL, 50),
            (32 * MB, TOTAL, 20),
            (MB, TOTAL, 31),
            (32 * MB, TOTAL + 1, 31),
        ):
            with self.subTest(done=done, total=total, now=now):
                meter = SlowSpeed()
                for t in range(31):
                    row = meter.tick((1 + t) * MB, TOTAL, MB, t)
                self.assertTrue(row["slow"])
                fresh = meter.tick(done, total, MB, now)
                self.assertFalse(fresh["slow"])
                self.assertEqual(fresh["seconds"], 0)
                self.assertEqual(meter.tick(done + MB, total, MB, now + 1)["seconds"], 1)

    def test_complete_verifying_or_empty_counters_clear_active_warning(self):
        for done, total, rate in (
            (TOTAL, TOTAL, 0),
            (TOTAL, TOTAL, MB),
            (TOTAL + 1, TOTAL, 0),
            (0, TOTAL, MB),
            (MB, 0, 0),
        ):
            with self.subTest(done=done, total=total, rate=rate):
                meter = SlowSpeed()
                for t in range(31):
                    row = meter.tick((1 + t) * MB, TOTAL, MB, t)
                self.assertTrue(row["slow"])
                self.assertEqual(meter.tick(done, total, rate, 31), INACTIVE)
                self.assertEqual(meter.tick(MB, TOTAL, MB, 32)["seconds"], 0)

    def test_parallel_transfers_and_returned_snapshots_are_independent(self):
        slow, fast = SlowSpeed(), SlowSpeed()
        for t in range(40):
            a = slow.tick((1 + t) * MB, TOTAL, MB, t)
            b = fast.tick((1 + t) * 8 * MB, TOTAL, 8 * MB, t)
            self.assertEqual(a["slow"], t >= 30)
            self.assertFalse(b["slow"])
            b["slow"] = True
            a["seconds"] = 0
        self.assertEqual(slow.tick(41 * MB, TOTAL, MB, 40)["seconds"], 40)
        self.assertFalse(fast.tick(328 * MB, TOTAL, 8 * MB, 40)["slow"])


if __name__ == "__main__":
    unittest.main()
