import json
import tempfile
import unittest
from pathlib import Path

from navigation_report import navigation_capture
from report import capture
from test_navigation_report import capture_fixture, write
from test_route_cases import request, observation, capture as control
from focus import forward_results, score


class FocusChecks(unittest.TestCase):
    def test_legs_require_exact_forward_join_and_keep_direct_failure(self):
        key = request()
        observed = control("replay", observation(key, "partial"))
        start, mid, end = [0, 0, 0], [5, 0, 0], [10, 0, 0]
        legs = dict(target=key[0], origin=key[2], direction=key[3], state=key[4], status="clear_legs",
                    agent_type=-334000983, direct=False, reverse=True, obstruction=None, at_target=True,
                    start=start, end=end, first=[start, mid], second=[mid, end])
        def result(*rows):
            return forward_results(observed, observed, [key], rows)
        self.assertEqual(result(legs), {"clear_legs": 1})
        self.assertEqual(observed["routes"][key], "partial")
        for change in (dict(first=[mid, start]), dict(second=[[5, 1, 0], end]), dict(state="Locked"),
                       dict(agent_type=0), dict(obstruction="wall"), dict(direction="reverse"),
                       dict(direct=True), dict(at_target=False), dict(first=[]), dict(first=[start, None, mid])):
            self.assertEqual(result(legs | change), {"unresolved": 1})
        self.assertEqual(result(legs, legs), {"unresolved": 1})
        self.assertEqual(result(), {"unresolved": 1})

    def test_control_replay_checks_exact_samples_and_keeps_missing_routes(self):
        key = request()
        other = request("reverse")
        observed = control("replay", observation(key, "complete"), observation(other, "complete", sample_offset=.05))
        reference = control("control", observation(key, "partial"), observation(other, "complete"),
                            observation(request(floor=4.5), "complete"))
        changes = score(observed, reference, [key, other, request(floor=4.5)])
        self.assertEqual(changes["exact"], {"complete": 1})
        self.assertEqual(changes["different_samples"], [other])
        self.assertEqual(changes["unmatched"], [request(floor=4.5)])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "speed"
        self.focus = [{"target": "spawn:point@10,0,0", "origin": "spawn:start"}]
        self.attempt = capture_fixture(root, "Stock", [
            ("point", "partial", {"type": "spawn"}, {"origin": "spawn:start"})],
            change=lambda inputs: inputs.update(focus=self.focus))

    def test_unlabelled_focus_cannot_score_as_full(self):
        self.assertFalse(navigation_capture(self.attempt, capture)["valid"])
        self.assertFalse(capture(self.attempt / "scan.jsonl")["valid"])

    def test_screen_requires_matching_requests_and_both_directions(self):
        parent = self.attempt.parents[2]
        new = parent.with_name("StockFocus")
        dest = new / self.attempt.relative_to(parent)
        parent.rename(new)
        for name in ("request.json", "status.json"):
            path = dest / name
            write(path, dict(json.loads(path.read_bytes()), stack="StockFocus", focus=self.focus))
        scan = dest / "scan.jsonl"
        rows = list(map(json.loads, scan.read_bytes().splitlines()))
        rows[0]["focus"] = self.focus
        rows.insert(-1, dict(rows[-2], direction="reverse"))
        rows[-1]["paths"] = 2
        for i, row in enumerate(rows, 1):
            row["seq"] = i
        scan.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.assertFalse(navigation_capture(dest, capture)["valid"])
        self.assertFalse(capture(scan)["valid"])
        self.assertTrue(navigation_capture(dest, capture, screening=True)["valid"])
        rows[-2]["origin"] = "spawn:elsewhere"
        scan.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.assertFalse(navigation_capture(dest, capture, screening=True)["valid"])
        rows[-2]["origin"] = "spawn:start"
        scan.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.assertTrue(navigation_capture(dest, capture, screening=True)["valid"])
        request = dest / "request.json"
        write(request, dict(json.loads(request.read_bytes()), focus=[]))
        self.assertFalse(navigation_capture(dest, capture, screening=True)["valid"])
