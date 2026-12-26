import tempfile
import unittest
from pathlib import Path

from navigation_report import navigation_capture, read
from report import capture as read_capture
from route_cases import cases, disabled_capture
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

            paths = [("Idea", "complete", {}, {})]
            return capture_fixture(root, "Pathing", paths, map_id="Interchange", change=settings,
                                   observation=observation)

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
