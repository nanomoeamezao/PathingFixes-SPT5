from datetime import timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from raid_timing import timings


DRIVER = """2026-01-02T21:59:30.0000000Z Menu accepted map=Example empty=True
2026-01-02T21:59:53.0000000Z Entry menu
2026-01-02T21:59:55.0000000Z Entry play
2026-01-02T22:00:00.0000000Z Entry raid-ready
2026-01-02T22:02:15.0000000Z Raid scan-complete
2026-01-02T22:02:16.0000000Z Results leave samples=2
2026-01-02T22:02:18.0000000Z Results disposed
2026-01-02T22:02:25.0000000Z Results screen MainMenu
2026-01-02T22:02:26.0000000Z Results menu-ready
2026-01-02T22:02:41.0000000Z Results quit-from-menu
2026-01-02T22:02:42.0000000Z Done complete""".splitlines()

APPLICATION = """2026-01-03 01:00:00.200|1.0|Info|application|MatchingCompleted:0 real:0 diff:0
2026-01-03 01:00:30.200|1.0|Info|application|LocationLoaded:1 real:1 diff:0
2026-01-03 01:00:33.200|1.0|Info|application|GameCreated:2 real:2 diff:0
2026-01-03 01:01:13.200|1.0|Info|application|GamePooled:3 real:3 diff:0
2026-01-03 01:01:35.200|1.0|Info|application|GameStarted:4 real:4 diff:0""".splitlines()
APPLICATION_ZONE = timezone(timedelta(hours=3))

OBSERVER = [
    dict(kind="menu", world=0, utc="2026-01-02T21:59:51Z"),
    dict(kind="world", world=1, utc="2026-01-02T22:00:04Z"),
    dict(kind="world_end", world=1, utc="2026-01-02T22:02:17.5Z", data=dict(disposed=True)),
    dict(kind="menu", world=1, utc="2026-01-02T22:02:25.2Z"),
]

SCANNER = [
    dict(kind="world", utc="2026-01-02T22:01:36Z"),
    dict(kind="walk_start", utc="2026-01-02T22:01:40Z", target="route", origin="a", direction="forward"),
    dict(kind="walk", utc="2026-01-02T22:01:53Z", target="route", origin="a", direction="forward"),
    dict(kind="complete", utc="2026-01-02T22:02:14.8Z"),
]


class RaidTiming(unittest.TestCase):
    def test_wall_time_phases(self):
        result = timings(DRIVER, APPLICATION, OBSERVER, scanner=SCANNER, application_zone=APPLICATION_ZONE)
        phases = result["phases_seconds"]
        self.assertEqual(result["start_seconds"], 95.2)
        self.assertAlmostEqual(sum(phases.values()), result["total_seconds"])
        self.assertEqual(result["total_seconds"], 192)
        self.assertEqual(phases["menu_wait"], 23)
        self.assertEqual(phases["pre_entry_wait"], 2)
        self.assertEqual(phases["map_load"], 30)
        self.assertEqual(phases["creation"], 3)
        self.assertEqual(phases["pooling"], 40)
        self.assertEqual(phases["pooled_to_started"], 22)
        self.assertEqual(phases["work"], 39.8)
        self.assertEqual(phases["return_to_menu"], 10)
        self.assertEqual(phases["post_menu_wait"], 15)
        self.assertIsNone(result["deployment_seconds"])
        self.assertEqual(result["nested_seconds"]["observer_world_after_matching"], 3.8)
        self.assertEqual(result["nested_seconds"]["observer_leave_to_disposed"], 1.5)
        self.assertEqual(result["nested_seconds"]["scanner_work"], 38.8)
        self.assertEqual(result["nested_seconds"]["walks"], [13])

    def test_missing_or_reordered_events(self):
        missing = [line for line in APPLICATION if "GameCreated" not in line]
        changed = [line.replace("01:00:33.200", "01:00:29.200") for line in APPLICATION]
        driver = [line for line in DRIVER if "menu-ready" not in line and "Results disposed" not in line]
        scan = [dict(kind=row["kind"], frame=frame) for frame, row in enumerate(SCANNER)]
        for application in (missing, changed):
            with self.subTest(application=application):
                result = timings(driver, application, [], scanner=scan, application_zone=APPLICATION_ZONE)
                self.assertIsNone(result["phases_seconds"]["creation"])
                self.assertIsNone(result["phases_seconds"]["pooling"])
                self.assertEqual(result["phases_seconds"]["return_to_menu"], 9)
                self.assertEqual(result["phases_seconds"]["post_menu_wait"], 16)
                self.assertEqual(result["return_marker"], "screen MainMenu")
                self.assertEqual(result["start_seconds"], 95.2)
                self.assertIsNone(result["nested_seconds"]["leave_to_disposed"])
                self.assertIsNone(result["nested_seconds"]["observer_world_after_matching"])
                self.assertIsNone(result["nested_seconds"]["scanner_work"])
                self.assertEqual(result["nested_seconds"]["walks"], [None])

    def test_application_timing_stops_at_earliest_later_milestone(self):
        cases = (("Results disposed", "01:02:18.500"), ("Results screen MainMenu", "01:02:25.500"),
                 ("Results menu-ready", "01:02:26.500"), ("Results quit-from-menu", "01:02:41.500"))
        for index, (marker, late) in enumerate(cases):
            with self.subTest(marker=marker):
                missing = ["Raid scan-complete", "Results leave", *(event for event, _ in cases[:index])]
                driver = [line for line in DRIVER if not any(event in line for event in missing)]
                application = [line.replace("01:01:35.200", late) for line in APPLICATION]
                result = timings(driver, application, OBSERVER, application_zone=APPLICATION_ZONE)
                self.assertIsNone(result["start_seconds"])
                self.assertIsNone(result["phases_seconds"]["pooled_to_started"])
                self.assertEqual(result["phases_seconds"]["pooling"], 40)

    def test_walk_timing_requires_matching_ordered_endpoints(self):
        mismatched = [row | dict(origin="b") if row["kind"] == "walk" else row for row in SCANNER]
        reversed_time = [row | dict(utc="2026-01-02T22:01:39Z") if row["kind"] == "walk" else row
                         for row in SCANNER]
        for scanner in (mismatched, reversed_time):
            result = timings(DRIVER, APPLICATION, OBSERVER, scanner=scanner, application_zone=APPLICATION_ZONE)
            self.assertTrue(all(value is None for value in result["nested_seconds"]["walks"]))

    def test_command_correlates_unique_application_session(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            attempt = root / "attempt"
            attempt.mkdir()
            (attempt / "driver.log").write_text("\n".join(DRIVER), encoding="utf-8")
            (attempt / "observer.jsonl").write_text("\n".join(map(json.dumps, OBSERVER)), encoding="utf-8")
            logs = root / "Logs"
            logs.mkdir()
            for name in ("current", "other"):
                (logs / name).mkdir()
            (logs / "current" / "test application_000.log").write_text("\n".join(APPLICATION), encoding="utf-8")
            (logs / "other" / "test application_000.log").write_text(
                "\n".join(line.replace("2026-01-03", "2026-01-04") for line in APPLICATION), encoding="utf-8")
            command = [sys.executable, "-B", str(Path(__file__).with_name("raid_timing.py")),
                       str(attempt), "--logs", str(logs), "--application-offset=+03:00"]
            result = json.loads(subprocess.check_output(command, text=True))[0]
            self.assertEqual(result["application_sessions"], 1)
            self.assertEqual(result["start_seconds"], 95.2)
            (logs / "other" / "test application_000.log").write_text("\n".join(APPLICATION), encoding="utf-8")
            ambiguous = json.loads(subprocess.check_output(command, text=True))[0]
            self.assertEqual(ambiguous["application_sessions"], 2)
            self.assertIsNone(ambiguous["start_seconds"])
            self.assertEqual(ambiguous["total_seconds"], 192)

            partial = [line for line in DRIVER if "Raid scan-complete" not in line and "Results leave" not in line]
            (attempt / "driver.log").write_text("\n".join(partial), encoding="utf-8")
            (logs / "other" / "test application_000.log").write_text(
                APPLICATION[-1].replace("01:01:35.200", "01:02:35.000"), encoding="utf-8")
            bounded = json.loads(subprocess.check_output(command, text=True))[0]
            self.assertEqual(bounded["application_sessions"], 1)
            self.assertEqual(bounded["start_seconds"], 95.2)
            self.assertEqual(bounded["phases_seconds"]["post_menu_wait"], 15)


if __name__ == "__main__":
    unittest.main()
