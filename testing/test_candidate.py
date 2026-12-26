import hashlib
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from candidate import AGENT, EXPECTED, SOURCE, load_candidate
from focus import main
from navigation_report import navigation_capture, read
from report import capture
from test_navigation_report import capture_fixture, write


SAMPLE = dict(start=[0, 0, 0], end=[10, 0, 0], floor_delta=0)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def registered(evidence, stock, replacement):
    stock.update(name="NavMesh-Road", agent=AGENT)
    evidence.update(meshState="replaced")
    evidence["pathing"].update(state="registered", load="asset-loaded", handle=22, valid=True,
                               agent=AGENT, stockRemoved=True)
    for phase in ("before", "after", "settled"):
        evidence[phase].update(surfaces=[stock], duplicateLinks=[])


class CandidateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.recipe = self.root / "candidate.json"
        self.fill = self.root / "fills"
        self.fill.mkdir()
        self.bundle = self.fill / "interchange-navmesh.bundle"
        self.bundle.write_bytes(b"test round trip")
        manifest = self.bundle.with_suffix(".json")
        write(manifest, dict(map="interchange", stockName="NavMesh-Road", agentTypeID=AGENT,
                             bundleSha256=digest(self.bundle)))
        self.output = dict(bundle=digest(self.bundle), manifest=digest(manifest))
        self.data = dict(EXPECTED, source=SOURCE, kind="roundtrip", output=self.output)
        write(self.recipe, self.data)
        self.pin = digest(self.recipe)

    def test_tampering_and_source_identity(self):
        self.assertEqual(load_candidate(self.recipe, self.pin)["sha256"], self.pin)
        for change in (dict(variant="Sandbox"), dict(alias="bigmap"), dict(agent=0), dict(provider="Waypoints"),
                       dict(build="48981"), dict(surface="other"), dict(source=dict(SOURCE, stock="0" * 64))):
            write(self.recipe, self.data | change)
            with self.assertRaises(ValueError):
                load_candidate(self.recipe, digest(self.recipe))
        write(self.recipe, self.data)
        with self.assertRaises(ValueError):
            load_candidate(self.recipe, "0" * 64)
        self.bundle.write_bytes(b"replaced")
        with self.assertRaises(ValueError):
            load_candidate(self.recipe, self.pin)

    def attempt(self):
        identity = load_candidate(self.recipe, self.pin)
        prefix = "BepInEx/plugins/NavTest.PathingFixes/fills/interchange-navmesh."
        files = [dict(file=prefix + "bundle", sha256=self.output["bundle"]),
                 dict(file=prefix + "json", sha256=self.output["manifest"])]
        old = capture_fixture(self.root / "test", "Pathing", [("point", "complete", {}, SAMPLE)],
                              map_id="Interchange", extra_artifacts=files, scanner_agent=AGENT, observation=registered,
                              change=lambda d: d.update(candidateManifest=identity))
        self.assertFalse(navigation_capture(old, capture)["valid"])
        stack = old.parents[2]
        new = stack.with_name("PathingTrial")
        attempt = new / old.relative_to(stack)
        stack.rename(new)
        observation = attempt / "navigation.json"
        write(observation, dict(read(observation), candidateHash=self.pin))
        for name in ("request.json", "status.json"):
            path = attempt / name
            write(path, dict(read(path), stack=new.name, candidateManifest=identity))
        return attempt, identity

    def test_scoring_requires_matched_controls_and_samples(self):
        trial, _ = self.attempt()
        argv = ["focus.py", str(self.root), "--full", "--attempt", str(trial),
                "--candidate", str(self.recipe), "--sha256", self.pin]

        def replay(baseline=None):
            args = argv if baseline is None else argv + ["--baseline", str(baseline)]
            stdout, stderr = StringIO(), StringIO()
            with (patch("sys.argv", args), patch("focus.controls", return_value=([], archival, {"recoveries": [key]})),
                  redirect_stdout(stdout), redirect_stderr(stderr)):
                try:
                    code = main()
                except SystemExit as error:
                    return error.code, stderr.getvalue()
            return code, json.loads(stdout.getvalue())["recoveries"]

        def baseline(batch, sample=SAMPLE, change=None, status="partial"):
            path = capture_fixture(self.root / batch, "Pathing", [("point", status, {}, sample)],
                                   map_id="Interchange", scanner_agent=AGENT, observation=registered, change=change)
            self.assertTrue(navigation_capture(path, capture)["valid"])
            return path

        archival = navigation_capture(baseline("archived"), capture)
        key, = archival["routes"]
        self.assertIn("--baseline", replay()[1])
        code, result = replay(baseline("matched"))
        self.assertEqual((code, result["exact"]), (0, {"complete": 1}))
        code, result = replay(baseline("already-clear", status="complete"))
        self.assertEqual((code, result["exact"]), (1, {}))
        self.assertEqual(len(result["changed_baseline"]), 1)
        mismatch = baseline("different-settings", change=lambda data: data["fixed"]["settings"][0].update(sha256="F" * 64))
        self.assertEqual(replay(mismatch)[0], 2)
        self.assertIn("different trial controls", replay(mismatch)[1])
        code, result = replay(baseline("changed-sample", SAMPLE | {"end": [10, .05, 0]}))
        self.assertEqual(code, 1)
        self.assertEqual(result["exact"], {})
        self.assertEqual(len(result["different_samples"]), 1)

    def test_no_candidate_as_reference(self):
        path, identity = self.attempt()
        self.assertFalse(capture(path / "scan.jsonl")["valid"])
        self.assertFalse(navigation_capture(path, capture)["valid"])
        self.assertTrue(navigation_capture(path, capture, candidate=identity)["valid"])
        self.assertFalse(navigation_capture(path, capture, candidate=dict(identity, sha256="F" * 64))["valid"])
        for name, changes in (("status.json", dict(status="interrupted")), ("request.json", dict(candidateManifest=None)),
                              ("navigation.json", dict(initializations=2)), ("navigation.json", dict(state="fallback"))):
            file = path / name
            data = read(file)
            write(file, data | changes)
            self.assertFalse(navigation_capture(path, capture, candidate=identity)["valid"])
            write(file, data)
        file = path / "navigation.json"
        data = read(file)
        data["before"]["surfaces"][0]["name"] = "Other"
        write(file, data)
        self.assertFalse(navigation_capture(path, capture, candidate=identity)["valid"])

    def test_stripped_trial_markers_cannot_disguise_a_swapped_fill(self):
        prefix = "BepInEx/plugins/NavTest.PathingFixes/fills/interchange-navmesh."
        files = [dict(file=prefix + "bundle", sha256=self.output["bundle"]),
                 dict(file=prefix + "json", sha256=self.output["manifest"])]
        for i, artifacts in enumerate((files, files[:1], [dict(files[0], sha256=SOURCE["bundle"])])):
            path = capture_fixture(self.root / f"stripped{i}", "Pathing", [("point", "complete", {}, {})],
                                   map_id="Interchange", extra_artifacts=artifacts, scanner_agent=AGENT,
                                   observation=registered)
            self.assertFalse(navigation_capture(path, capture)["valid"])
            self.assertFalse(capture(path / "scan.jsonl")["valid"])

    def test_population_bot_trial_is_not_a_mesh_experiment(self):
        write(self.root / "status.json", dict(stack="OrbitBotTrial", status="complete", mode="Populated",
              batch="bots", repeat=1, inputs="123", run="pop", build="48982", map="Interchange", variant="Candidate"))
        bot = dict(id=1, role="assault", members=1, layer="Patrol", ghost=False, combat=False, active=False)
        events = [("ready", {}), ("bot", bot), ("bot_trial", {"status": "timeout"}), ("disposed", {})]
        (self.root / "orbit.events.jsonl").write_text("".join(
            json.dumps(dict(map="Interchange", run="pop", world=1, kind=kind, data=data)) + "\n"
            for kind, data in events), encoding="utf-8")
        result = capture(self.root / "scan.jsonl")
        self.assertEqual(result["reason"], "populated_capture")
        self.assertEqual(result["trial"], "timeout")
