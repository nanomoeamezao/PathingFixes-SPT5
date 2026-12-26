import json
import tempfile
import unittest
from pathlib import Path
from shutil import copytree

from navigation_report import navigation_capture, read
from report import capture as read_capture
from route_cases import cases, disabled_capture, replay
from test_navigation_report import capture_fixture, item, write


def request(direction="forward", floor=0, requirements=(), state="Shut"):
    return ("door:IDEA", "door", "spawn:outside", direction, state, (10, floor, 0, 0, floor, 0),
            requirements, ("entry",), True, "key", True, (), "Pmc", ((), ()), None)


def observation(key, status, *, sample_offset=0):
    x, floor, z, ax, ay, az = key[5]
    endpoints = (ax + sample_offset, ay, az, x, floor, z, 0, 0.1)
    if key[3] == "reverse":
        endpoints = (*endpoints[3:6], *endpoints[:3], *endpoints[6:])
    return key, status, endpoints


def capture(run, *observations):
    return dict(valid=True, run=run, map="Interchange", mode="Walk",
                routes={key: status for key, status, _ in observations},
                samples={key: endpoints for key, _, endpoints in observations})


def filled_evidence(evidence, stock, replacement):
    evidence["pathing"].update(state="registered", load="asset-loaded", handle=22, valid=True,
                               agent=0, stockRemoved=True)
    evidence["meshState"] = "replaced"
    for phase in ("after", "settled"):
        evidence[phase]["surfaces"] = [dict(stock, valid=False), replacement]


def disabled_evidence(evidence, _stock, _replacement):
    evidence["state"] = "fallback"
    evidence["pathing"].update(state="fallback", load="disabled", reason="disabled", agent=0)


def control(root, digit, observation):
    def settings(inputs):
        inputs["fixed"]["settings"].append(item("com.fums.pathingfixes.cfg", digit))

    return capture_fixture(root, "Pathing", [("Idea", "complete", {}, {})], map_id="Interchange",
                           change=settings, observation=observation)


def edit_scan(attempt, amend):
    path = attempt / "scan.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]
    amend(rows)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def walk_control(root, provider, target, *, repeat=1, walks=None):
    source = capture_fixture(root, provider, [(target, "complete", {}, {})], map_id="Interchange", repeat=repeat,
                             change=lambda inputs: inputs.update(walks=walks),
                             observation=filled_evidence if provider == "Pathing" else None)
    destination = root / "Candidate" / "Walk" / provider / "Interchange"
    copytree(source.parents[1], destination)
    attempt = destination / str(repeat) / source.name
    request_file = attempt / "request.json"
    status_file = attempt / "status.json"
    write(request_file, read(request_file) | {"mode": "Walk", "walks": walks})
    write(status_file, read(status_file) | {"mode": "Walk"})

    def walk_mode(rows):
        for row in rows:
            row["mode"] = "Walk"

    edit_scan(attempt, walk_mode)
    return attempt


class RouteCases(unittest.TestCase):
    def test_cases_keep_direction_floor_and_access(self):
        forward = request()
        reverse = request("reverse")
        upstairs = request(floor=4.5)
        locked = request(requirements=("RequiresKey",), state="Locked")
        stock = capture("stock", *(observation(key, "complete") for key in (forward, reverse, upstairs, locked)))
        filled = capture("filled", *(observation(key, "partial") for key in (forward, reverse, upstairs, locked)))
        disabled = capture("disabled", observation(forward, "complete"), observation(reverse, "complete"),
                           observation(upstairs, "complete", sample_offset=.001), observation(locked, "partial"))

        result = cases({"primary": stock}, {"primary": filled}, {"primary": disabled})

        self.assertEqual({row["key"] for row in result["recoveries"]}, {forward, reverse})
        self.assertEqual({row["direction"] for row in result["recoveries"]}, {"forward", "reverse"})
        self.assertEqual(result["comparisons"]["primary"]["filled_to_disabled"]["coverage_gains"], 3)
        self.assertEqual(result["comparisons"]["primary"]["filled_to_disabled"]["exact_samples"]["different_samples"], 1)

    def test_absent_is_unresolved(self):
        forward = request()
        reverse = request("reverse")
        stock = capture("stock", observation(forward, "complete"), observation(reverse, "partial"))
        filled = capture("filled", observation(reverse, "complete"))
        disabled = capture("disabled", observation(forward, "complete"), observation(reverse, "partial"))

        result = cases({"primary": stock}, {"primary": filled}, {"primary": disabled})
        comparison = result["comparisons"]["primary"]

        self.assertEqual(result["recoveries"], [])
        self.assertEqual(comparison["unmatched"][0]["key"], forward)
        self.assertEqual(comparison["unmatched"][0]["missing"], ["filled"])
        self.assertEqual(comparison["filled_to_disabled"]["coverage_regressions"], 1)
        self.assertEqual([row["key"] for row in comparison["filled_to_disabled"]["losses"]], [reverse])
        self.assertEqual(result["protected"][0]["key"], reverse)

    def test_protected_gains_keep_each_repeat_and_its_samples(self):
        forward, reverse = request(), request("reverse")
        stock = capture("stock", observation(forward, "partial"), observation(reverse, "complete"))
        filled = capture("filled", observation(forward, "complete", sample_offset=.002), observation(reverse, "complete"))
        repeat_stock = capture("repeat-stock", observation(forward, "partial"), observation(reverse, "partial"))
        repeat_filled = capture("repeat-filled", observation(forward, "complete"), observation(reverse, "complete"))
        disabled = capture("disabled", observation(forward, "partial"), observation(reverse, "partial"))

        result = cases({"primary": stock, "repeat": repeat_stock}, {"primary": filled, "repeat": repeat_filled},
                       {"primary": disabled})

        protected = {row["key"]: row["sources"] for row in result["protected"]}
        self.assertEqual(set(protected), {forward, reverse})
        self.assertEqual({(row["comparison"], row["baseline"]) for row in protected[forward]},
                         {("primary", "stock"), ("primary", "disabled"), ("repeat", "stock")})
        self.assertEqual(protected[forward][0]["observations"]["filled"]["sample"][0], .002)

    def test_missing_capture_cannot_score_other_role(self):
        stock = capture("stock", observation(request(), "partial"))

        result = cases({"primary": stock}, {}, {"primary": None})

        self.assertEqual(result["recoveries"], [])
        self.assertEqual(result["protected"], [])
        self.assertEqual(result["comparisons"]["primary"]["missing_captures"], ["filled", "disabled"])

    def test_disabled_capture_accepts_only_the_pathing_config_change(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            filled = navigation_capture(control(root / "filled", "2", filled_evidence), read_capture)
            attempt = control(root / "disabled", "3", disabled_evidence)
            self.assertTrue(filled["valid"], filled["reason"])
            self.assertFalse(navigation_capture(attempt, read_capture)["valid"])
            self.assertTrue(disabled_capture(attempt, filled)["valid"])
            inputs_file = attempt.parent / "inputs.json"
            inputs = read(inputs_file)
            inputs["fixed"]["settings"].append(item("unrelated.cfg", "4"))
            digest = write(inputs_file, inputs)
            for name in ("request.json", "status.json"):
                file = attempt / name
                write(file, read(file) | {"inputs": digest})
            with self.assertRaisesRegex(ValueError, "differ beyond"):
                disabled_capture(attempt, filled)

    def test_disabled_capture_rejects_changed_walks_and_bot_trial(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            filled = navigation_capture(control(root / "filled", "2", filled_evidence), read_capture)
            attempt = control(root / "disabled", "3", disabled_evidence)
            request_file = attempt / "request.json"
            original = read(request_file)
            for field, value in (("walks", [{"target": "other"}]), ("botTrial", {"target": "other"})):
                with self.subTest(field=field):
                    write(request_file, original | {field: value})
                    with self.assertRaisesRegex(ValueError, "differ beyond"):
                        disabled_capture(attempt, filled)

    def test_disabled_capture_rejects_non_object_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            filled = navigation_capture(control(root / "filled", "2", filled_evidence), read_capture)
            attempt = control(root / "disabled", "3", disabled_evidence)
            digest = write(attempt.parent / "inputs.json", [])
            for name in ("request.json", "status.json"):
                identity = attempt / name
                write(identity, read(identity) | {"inputs": digest})

            with self.assertRaisesRegex(ValueError, "disabled inputs must be a JSON object"):
                disabled_capture(attempt, filled)

    def test_disabled_capture_rejects_diagnostic_markers_from_each_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            filled = navigation_capture(control(root / "filled", "2", filled_evidence), read_capture)
            for index, (source, field) in enumerate((
                    ("request.json", "focus"), ("status.json", "candidateManifest"),
                    ("scan.jsonl", "rebuild_target"), ("inputs.json", "rebuildTarget"))):
                with self.subTest(source=source):
                    attempt = control(root / f"disabled-{index}", "3", disabled_evidence)
                    if source == "scan.jsonl":
                        edit_scan(attempt, lambda rows: rows[0].update({field: {}}))
                    elif source == "inputs.json":
                        path = attempt.parent / source
                        digest = write(path, read(path) | {field: {}})
                        for name in ("request.json", "status.json"):
                            identity = attempt / name
                            write(identity, read(identity) | {"inputs": digest})
                    else:
                        path = attempt / source
                        write(path, read(path) | {field: {}})
                    with self.assertRaisesRegex(ValueError, "another diagnostic"):
                        disabled_capture(attempt, filled)

    def test_disabled_capture_rejects_a_different_scan_and_evidence_agent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            filled = navigation_capture(control(root / "filled", "2", filled_evidence), read_capture)
            attempt = control(root / "disabled", "3", disabled_evidence)
            path = attempt / "navigation.json"
            write(path, read(path) | {"agent": 1})
            edit_scan(attempt, lambda rows: rows[1].update(agent_type=1))
            with self.assertRaisesRegex(ValueError, "unverified disabled navigation observation"):
                disabled_capture(attempt, filled)

    def test_replay_preserves_both_unmatched_controls(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            walk_control(root / "legs01", "Stock", "Idea")
            walk_control(root / "legs01", "Pathing", "Power")

            result = replay(root)

            self.assertEqual(result["issues"]["legs01"], "no_matching_routes")
            comparison = result["comparisons"]["legs01"]
            self.assertEqual(comparison["missing_captures"], [])
            self.assertEqual({row["target"] for row in comparison["unmatched"]}, {"exit:Idea@10,0,0", "exit:Power@10,0,0"})

    def test_replay_rejects_mixed_repeats(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            walk_control(root / "legs01", "Stock", "Idea", repeat=1)
            walk_control(root / "legs01", "Pathing", "Idea", repeat=2)

            result = replay(root)

            self.assertEqual(result["issues"]["legs01"], "different_repeats")
            self.assertEqual(result["comparisons"]["legs01"]["missing_captures"], ["stock", "filled"])

    def test_replay_rejects_duplicate_walk_identities(self):
        walk = dict(target="exit:Idea@10,0,0", origin="A", direction="forward")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            walk_control(root / "legs01", "Stock", "Idea", walks=[walk, walk | {"state": "RegularMode"}])

            result = replay(root)

            self.assertIn("duplicate walk", result["issues"]["legs01/stock"])
            self.assertEqual(result["comparisons"]["legs01"]["missing_captures"], ["stock", "filled"])

    def test_replay_rejects_duplicate_walk_results(self):
        walk = dict(target="exit:Idea@10,0,0", origin="A", direction="forward")

        def duplicate_results(rows):
            event = dict(rows[-2], kind="walk", status="arrived", **walk)
            rows[-1]["walks"] = 2
            rows[-1:-1] = [dict(event, seq=5), dict(event, seq=6)]
            rows[-1]["seq"] = 7

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            attempt = walk_control(root / "legs01", "Stock", "Idea", walks=[walk])
            edit_scan(attempt, duplicate_results)

            result = replay(root)

            self.assertEqual(result["issues"]["legs01/stock"], "duplicate walk results")
            self.assertEqual(result["comparisons"]["legs01"]["missing_captures"], ["stock", "filled"])
