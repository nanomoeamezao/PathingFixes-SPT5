import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from candidate import FILES, SOURCE

from test_report import fixture


PROVIDER_FLAGS = {
    "Stock": (False, False, False),
    "Pathing": (True, False, False),
    "Waypoints": (False, True, True),
    "WaypointsOnly": (False, True, False),
    "Combined": (True, True, True),
}
BASE_PLUGINS = {
    "local.spt.navraiddriver", "local.spt.navscanner", "local.spt.raidobserver",
    "com.sptushonka.core", "com.sptushonka.custom", "com.sptushonka.debugging", "com.sptushonka.singleplayer",
    "com.bepis.bepinex.configurationmanager",
}


def write(path, value):
    content = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    path.write_bytes(content + b"\n")
    return hashlib.sha256(content).hexdigest().upper()


def item(file, digit="1"):
    return dict(file=file, sha256=digit * 64)


def capture_fixture(root, navigation, paths, *, map_id="Shoreline", change=None, observation=None,
                    repeat=1, attempt=None, extra_artifacts=(), scanner_agent=0, scanner_filtered=False):
    pathing, waypoints, bundle = PROVIDER_FLAGS[navigation]
    attempt = attempt or navigation.lower()
    stack = root / "Candidate" / "Scan" / navigation
    slot = stack / map_id / str(repeat)
    directory = slot / attempt
    directory.mkdir(parents=True, exist_ok=True)
    plugins = set(BASE_PLUGINS)
    files = [item(name) for name in (
        "BepInEx/plugins/NavRaidDriver.dll", "BepInEx/plugins/NavScanner.dll",
        "BepInEx/plugins/RaidObserver.dll", "BepInEx/plugins/spt/SPTushonka.Core.dll",
        "BepInEx/plugins/spt/SPTushonka.Custom.dll", "BepInEx/plugins/spt/SPTushonka.SinglePlayer.dll",
        "EscapeFromTarkov.exe", "SPT_Runtime/SPT.Server.exe",
        "GameAssembly.dll", "UnityPlayer.dll", "SPT_Runtime/SPTarkov.Server.Core.dll",
        "SPT_Runtime/SPT_Data/database/templates/locationServices.json",
        "SPT_Runtime/SPT_Data/database/globals.json",
    )]
    artifacts = [entry for entry in files if entry["file"].startswith("BepInEx/plugins/")]
    if pathing:
        plugins.add("com.fums.pathingfixes")
        artifacts.append(item("BepInEx/plugins/NavTest.PathingFixes/PathingFixes.dll", "2"))
        if map_id == "Interchange" and not extra_artifacts:
            artifacts.extend(dict(file="BepInEx/plugins/NavTest.PathingFixes/fills/" + name, sha256=SOURCE[k])
                             for k, name in FILES.items())
    if waypoints:
        plugins.add("xyz.drakia.waypoints")
        artifacts.append(item("BepInEx/plugins/DrakiaXYZ-Waypoints/DrakiaXYZ-Waypoints.dll", "3"))
    alias = map_id.lower()
    bundle_entry = item(f"BepInEx/plugins/DrakiaXYZ-Waypoints/navmesh/{alias}-navmesh.bundle", "4") if bundle else None
    if bundle_entry:
        artifacts.append(bundle_entry)
    fixed = dict(invisible=True, seedSha256="5" * 64, files=files, settings=[item("BepInEx.cfg", "6")],
                 catalogSha256="7" * 64, launcherSha256="8" * 64)
    build = "SPT-5.0.0-EFT-48982-" + write(slot.parent / "stack.json", artifacts + list(extra_artifacts))
    inputs = dict(fixed=fixed, mapFiles=[item(f"SPT_Runtime/SPT_Data/database/locations/{alias}/base.json", "7")],
                  walks=None, botTrial=None, populatedSamples=None)
    if change:
        change(inputs)
    identity = dict(run=attempt, map=map_id, mode="Scan", variant="Candidate", batch=root.name,
                    stack=navigation, repeat=repeat, build=build, inputs=write(slot / "inputs.json", inputs))
    expected = dict(pathing=pathing, waypoints=waypoints, bundle=bundle, orbit=False, sain=False, mixer=False)
    setup = dict(navigation=navigation, expectedStack=expected,
                 waypointsConfig="9" * 64 if waypoints else None,
                 navigationBundle=(dict(bundle_entry, alias=alias) if bundle else None))
    write(slot / "navigation.json", dict(setup, build=build))
    write(directory / "request.json", dict(identity, **setup, world=1, profile="SAINTest", invisible=True))
    write(directory / "status.json", dict(identity, **setup, status="complete", questStateUnchanged=True,
                                         chanceExtracts=inputs.get("chanceExtracts")))
    stock = dict(id=1, dataId=11, agent=0, handle=21, valid=True, name="Scene",
                 at=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0, w=1))
    replacement = dict(stock, id=2, dataId=12, handle=22, name="Replacement")
    state = "registered" if bundle or pathing else "fallback" if waypoints else "stock"
    navigation_evidence = dict(
        schema=1, run=attempt, map=map_id, world=1, navigation=navigation,
        expectedStack=expected, state=state, complete=True, initializations=1, agent=scanner_agent,
        scannerSettled=True, stable=True,
        meshState="replaced" if bundle else "stock", surfaceEvidence="registered-handles",
        plugins=[dict(id=id, version="1.0.0") for id in sorted(plugins)],
        pathing=dict(state="stock" if pathing else "absent", load="not-applicable" if pathing else "absent",
                     ready=pathing, valid=False, handle=None, agent=None, stockRemoved=None),
        waypoints=dict(state="registered" if bundle else "fallback" if waypoints else "absent",
                       load="asset-loaded" if bundle else "no-bundle" if waypoints else "absent", valid=bundle,
                       handle=22 if bundle else None, agent=0 if bundle else None, stockRemoved=bundle),
        before=dict(surfaces=[stock]), after=dict(surfaces=[dict(stock, valid=False)] if bundle else [stock]),
        settled=dict(surfaces=[dict(stock, valid=False)] if bundle else [stock]), harmony=[], conflicts=[], duplicateLinks=[],
    )
    for phase in ("after", "settled"):
        navigation_evidence[phase]["doorLinks"] = 20
    if observation:
        observation(navigation_evidence, stock, replacement)
    write(directory / "navigation.json", navigation_evidence)
    rows = fixture("Candidate")
    head, mesh, target, route, end = rows
    rows = [head | {"map_actual": map_id}, dict(mesh, agent_type=scanner_agent, agent_filtered=scanner_filtered)]
    for i, (name, status, target_fields, route_fields) in enumerate(paths):
        key = f"{target_fields.get('type', 'exit')}:{name}@10,{i},0"
        path = dict(route, target=key, state="RegularMode", status=status,
                    target_reached_by_mesh=status == "complete",
                    nav_status="PathComplete" if status == "complete" else None)
        rows += [dict(target, name=name, target=key, y=i, state="RegularMode", active=True,
                      **{k: v for k, v in target_fields.items() if k not in {"active", "state"}}),
                 path | route_fields]
        for field in ("active", "state"):
            if field in target_fields:
                rows[-2][field] = target_fields[field]
        rows[-1]["state"] = rows[-2]["state"]
    rows.append(dict(end, paths=len(paths), targets=len(paths)))
    with (directory / "scan.jsonl").open("w", encoding="utf-8") as file:
        for index, row in enumerate(rows, 1):
            file.write(json.dumps(dict(row, run=attempt, map=map_id, mode="Scan", build=build, seq=index)) + "\n")
    return directory


class CompareNavigation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "comparison"

    def capture(self, navigation, statuses, **kwargs):
        return capture_fixture(self.root, navigation, statuses, **kwargs)

    def report(self, code=0):
        process = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("report.py")),
                                  str(self.root), "--navigation"], text=True, capture_output=True)
        self.assertEqual(process.returncode, code, process.stderr or process.stdout)
        return json.loads(process.stdout)

    def test_paired_scan_tracks_gains_regressions_unmatched_and_priority_targets(self):
        self.capture("Stock", [("Shorl_V-Ex", "wrong_floor", {}, {}), ("Lighthouse_pass", "complete", {}, {}),
                               ("Pier Boat", "blocked", {"state": "RegularMode"}, {})])
        self.capture("Waypoints", [("Shorl_V-Ex", "complete", {}, {}), ("Lighthouse_pass", "blocked", {}, {}),
                                   ("Pier Boat", "inactive", {"state": "NotPresent", "active": False}, {})])
        report = self.report()
        pair, = report["comparisons"]
        self.assertEqual(pair["matched_paths"], {"wrong_floor -> complete": 1, "complete -> blocked": 1})
        self.assertEqual((pair["coverage_gains"], pair["coverage_regressions"]), (1, 1))
        self.assertEqual((pair["unmatched_before"], pair["unmatched_after"]), (1, 1))
        self.assertEqual(pair["priority_targets"]["shoreline_vehicle"]["coverage_gains"], 1)
        self.assertEqual(pair["priority_targets"]["shoreline_pier_boat"]["unmatched_before"], 1)
        self.assertEqual([run["walks"] for run in report["runs"]], [{}, {}])
        self.assertEqual([run["exits"] for run in report["runs"]], [0, 0])

    def test_reaching_mesh_behind_a_closed_door_is_not_a_traversal_gain(self):
        reached = dict(nav_status="PathComplete", target_reached_by_mesh=True, obstruction="door:Shut")
        self.capture("Stock", [("Pier Boat", "partial", {}, {})])
        self.capture("Waypoints", [("Pier Boat", "blocked", {}, reached)])
        report = self.report()
        pair, = report["comparisons"]
        self.assertEqual(pair["mesh_only"]["coverage_gains"], 1)
        self.assertEqual(pair["coverage_gains"], 0)
        after = next(run for run in report["runs"] if run["navigation"] == "Waypoints")
        self.assertEqual(after["mesh_paths"], {"complete": 1})
        self.assertEqual(after["paths"], {"blocked": 1})

    def test_invalid_or_partial_replacement_never_compares_as_registered(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths)
        self.capture("Waypoints", paths, observation=lambda nav, *_: nav["waypoints"].update(valid=False))
        report = self.report(1)
        bad = next(run for run in report["runs"] if run["navigation"] == "Waypoints")
        self.assertFalse(bad["valid"])
        self.assertFalse(any(pair["comparable"] for pair in report["comparisons"]))

    def test_deferred_fill_requires_a_verified_replacement(self):
        def deferred(nav, *_):
            nav["pathing"].update(state="deferred", load="surface-detached", agent=0)

        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Waypoints", paths)
        self.capture("Combined", paths, observation=deferred)
        pair, = self.report()["comparisons"]
        self.assertTrue(pair["comparable"])
        self.capture("Pathing", paths, observation=deferred)
        bad = next(r for r in self.report(1)["runs"] if r["navigation"] == "Pathing")
        self.assertEqual(bad["reason"], "unverified_pathing")

    def test_unobserved_or_unstable_door_registry_is_not_a_clean_run(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths, observation=lambda nav, *_: nav["settled"].update(doorLinks=None))
        self.capture("Combined", paths, observation=lambda nav, *_: nav["after"].update(doorLinks=19))
        self.assertEqual([r["reason"] for r in self.report(1)["runs"]], ["unstable_door_registry"] * 2)

    def test_patch_swap_requires_active_surface_to_be_removed_and_stay_removed(self):
        def claim_swap(nav, stock, replacement):
            nav["after"]["surfaces"].clear()
            nav["settled"]["surfaces"].clear()

        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths)
        self.capture("Waypoints", paths, observation=claim_swap)
        report = self.report(1)
        self.assertFalse(any(pair["comparable"] for pair in report["comparisons"]))

    def test_duplicate_geometry_rejects_even_when_provider_claims_success(self):
        def duplicate(nav, stock, replacement):
            nav["after"]["surfaces"] = [stock, dict(stock, id=3, handle=23)]
            nav["settled"]["surfaces"] = nav["after"]["surfaces"]

        self.capture("Pathing", [("Shorl_V-Ex", "partial", {}, {})], observation=duplicate)
        report = self.report(1)
        self.assertEqual(report["runs"][0]["navigation_state"], "conflicting")

    def test_stock_only_duplicate_link_does_not_invalidate_control(self):
        def duplicate(nav, *_):
            nav["duplicateLinks"] = [dict(door="Door", links=[dict(id=1, owner="stock"), dict(id=2, owner="stock")])]

        self.capture("Stock", [("Shorl_V-Ex", "partial", {}, {})], observation=duplicate)
        self.assertTrue(self.report()["runs"][0]["valid"])

    def test_scanner_only_stock_reports_surface_limit(self):
        def absent(nav, *_):
            nav.update(surfaceEvidence="scanner-only")
            for phase in ("before", "after", "settled"):
                nav[phase]["surfaces"].clear()

        self.capture("Stock", [("gate", "complete", {}, {})], map_id="Sandbox", observation=absent)
        run, = self.report()["runs"]
        self.assertTrue(run["valid"])
        self.assertEqual(run["surface_evidence"], "scanner-only")

    def test_nondefault_agents_are_valid_for_stock_and_pathing(self):
        agent = 1479372276

        def nondefault_stock(nav, stock, _):
            stock["agent"] = agent

        def nondefault_pathing(nav, stock, replacement):
            stock["agent"] = agent
            nav.update(meshState="replaced")
            nav["pathing"].update(state="registered", load="asset-loaded", valid=True, handle=replacement["handle"],
                                  agent=agent, stockRemoved=True)

        self.capture("Stock", [("spawn", "partial", {}, {})], map_id="bigmap",
                     observation=nondefault_stock, scanner_agent=agent)
        self.capture("Pathing", [("spawn", "complete", {}, {})], map_id="bigmap",
                     observation=nondefault_pathing, scanner_agent=agent)
        report = self.report()
        self.assertEqual(report["comparisons"][0]["coverage_gains"], 1)
        for run in report["runs"]:
            self.assertEqual(run["scanner_inferred_agent"], agent)
            self.assertFalse(run["scanner_agent_filtered"])

    def test_customs_requires_matching_stock_and_replacement(self):
        agent = 1479372276

        def customs(nav, stock, _):
            stock.update(agent=agent, name="NavMesh-Main_Customs")
            for phase in ("after", "settled"):
                nav[phase]["surfaces"] = [dict(stock, valid=False)]
            nav["waypoints"].update(agent=agent)

        self.capture("Waypoints", [("spawn", "complete", {}, {})], map_id="bigmap",
                     observation=customs, scanner_agent=agent)
        self.assertEqual(self.report()["runs"][0]["scanner_inferred_agent"], agent)

        def wrong_surface(nav, stock, replacement):
            customs(nav, stock, replacement)
            stock["name"] = "Scene"

        self.capture("Combined", [("spawn", "complete", {}, {})], map_id="bigmap",
                     observation=wrong_surface, scanner_agent=agent)
        self.assertIn("unverified_replacement", [r.get("reason") for r in self.report(1)["runs"]])

    def test_ground_zero_requires_native_agent_and_global_surface_for_each_map(self):
        agent = -1923039037

        def converted(nav, stock, _):
            stock.update(agent=agent, name="NavMesh-Global")
            for phase in ("after", "settled"):
                nav[phase]["surfaces"] = [dict(stock, valid=False)]
            nav["waypoints"].update(agent=agent)

        for location in ("Sandbox", "Sandbox_high"):
            self.capture("Waypoints", [("spawn", "complete", {}, {})], map_id=location,
                         observation=converted, scanner_agent=agent)
        self.assertEqual(len(self.report()["runs"]), 2)
        self.capture("Combined", [("spawn", "complete", {}, {})], map_id="Sandbox_high")
        self.assertIn("unverified_replacement", [r.get("reason") for r in self.report(1)["runs"]])

    def test_waypoints_still_requires_default_replacement_agent(self):
        self.capture("Waypoints", [("Shorl_V-Ex", "complete", {}, {})],
                     observation=lambda nav, *_: nav["waypoints"].update(agent=1479372276))
        report = self.report(1)
        self.assertEqual(report["runs"][0]["reason"], "unverified_replacement")

    def test_filtered_scanner_is_not_comparable_with_all_area_queries(self):
        self.capture("Stock", [("Shorl_V-Ex", "partial", {}, {})], scanner_filtered=True)
        self.assertEqual(self.report(1)["runs"][0]["reason"], "incomplete_navigation_capture")

    def test_unstable_registration_does_not_compare_even_with_complete_scanner(self):
        self.capture("Waypoints", [("Shorl_V-Ex", "complete", {}, {})],
                     observation=lambda nav, *_: nav.update(stable=False))
        report = self.report(1)
        self.assertEqual(report["runs"][0]["reason"], "incomplete_navigation_capture")

    def test_required_bundle_fallback_distinct_from_dll_only_control_and_conflict(self):
        def fallback(nav, stock, _):
            nav.update(state="fallback", after=dict(surfaces=[stock]), settled=dict(surfaces=[stock]))
            nav["waypoints"].update(state="fallback", load="rejected", valid=False, handle=None,
                                    agent=None, stockRemoved=False)

        def conflict(nav, stock, replacement):
            nav.update(state="conflicting", complete=False, conflicts=["duplicate-surfaces"],
                       settled=dict(surfaces=[stock, replacement]))

        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths)
        self.capture("Waypoints", paths, observation=fallback)
        self.capture("Combined", paths, observation=conflict)
        self.capture("WaypointsOnly", paths)
        report = self.report(1)
        states = {run["navigation"]: run["navigation_state"] for run in report["runs"]}
        self.assertEqual(states, {"Stock": "stock", "Waypoints": "fallback", "Combined": "conflicting",
                                  "WaypointsOnly": "fallback"})
        self.assertEqual([(p["before_navigation"], p["after_navigation"]) for p in report["comparisons"]
                          if p["comparable"]], [("Stock", "WaypointsOnly")])

    def test_wrong_floor_and_blocked_exit_stay_noncomplete(self):
        self.capture("Stock", [("Shorl_V-Ex", "missing_floor", {}, {})])
        self.capture("Waypoints", [("Shorl_V-Ex", "blocked", {}, {})])
        pair, = self.report()["comparisons"]
        self.assertEqual(pair["matched_paths"], {"missing_floor -> blocked": 1})
        self.assertEqual(pair["coverage_gains"], 0)

    def test_collocated_active_and_inactive_spawn_is_excluded_and_listed(self):
        paths = [("Shorl_V-Ex", "partial", {}, {}), ("marker", "complete", {"type": "spawn", "source": "scene"}, {})]
        self.capture("Stock", paths)
        candidate = self.capture("Waypoints", paths)
        scan = candidate / "scan.jsonl"
        rows = [json.loads(line) for line in scan.read_text(encoding="utf-8").splitlines()]
        rows.insert(-2, dict(rows[-3], active=False))
        rows.insert(-1, dict(rows[-2], status="inactive", nav_status=None, target_reached_by_mesh=False))
        rows[-1]["paths"] = 3
        scan.write_text("".join(json.dumps(dict(r, seq=i)) + "\n" for i, r in enumerate(rows, 1)), encoding="utf-8")
        report = self.report()
        self.assertEqual(report["runs"][-1]["excluded_spawns"], ["spawn:marker@10,1,0"])
        self.assertEqual(report["comparisons"][0]["matched_paths"], {"partial -> partial": 1})
        self.assertEqual(report["comparisons"][0]["unmatched_before"], 1)

    def test_conflicting_results_for_same_route_do_not_count_as_gain(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths)
        candidate = self.capture("Waypoints", paths)
        scan = candidate / "scan.jsonl"
        rows = [json.loads(line) for line in scan.read_text(encoding="utf-8").splitlines()]
        rows.insert(-1, dict(rows[-2], status="complete", seq=5, nav_status="PathComplete",
                             target_reached_by_mesh=True))
        rows[-1].update(paths=2, seq=6)
        scan.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        report = self.report(1)
        self.assertEqual(report["runs"][-1]["reason"], "ambiguous_route_result")

    def test_changed_anchor_door_state_or_access_leaves_paths_unmatched(self):
        self.capture("Stock", [("gate", "blocked", {"type": "door", "state": "Shut"}, {}),
                               ("Shorl_V-Ex", "blocked", {"requirements": ["Payment:10"]}, {}),
                               ("Lighthouse_pass", "partial", {}, {})])
        self.capture("Waypoints", [("gate", "complete", {"type": "door", "state": "Open"}, {}),
                                   ("Shorl_V-Ex", "complete", {"requirements": ["Payment:5"]}, {}),
                                   ("Lighthouse_pass", "complete", {}, {"anchor": [2, 0, 0]})])
        pair, = self.report()["comparisons"]
        self.assertFalse(pair["comparable"])
        self.assertEqual((pair["unmatched_before"], pair["unmatched_after"]), (3, 3))

    def test_exact_samples_preserve_floor_endpoints_and_door_side(self):
        sampled = dict(start=[0, 0, 0], end=[10, 0, 0], floor_delta=0.1)
        before = [
            ("Shorl_V-Ex", "partial", {}, sampled),
            ("Lighthouse_pass", "partial", {}, sampled),
            ("Pier Boat", "partial", {}, sampled),
            ("gate", "partial", {"type": "door", "state": "Shut"}, dict(sampled, door_side_m=1)),
            ("No sample", "missing_floor", {}, {}),
            ("Shifted start", "partial", {}, sampled),
            ("Unchanged samples", "complete", {}, sampled),
        ]
        after = [
            ("Shorl_V-Ex", "complete", {}, sampled),
            ("Lighthouse_pass", "complete", {}, dict(sampled, floor_delta=0.2)),
            ("Pier Boat", "complete", {}, dict(sampled, end=[10, 0, 0.001])),
            ("gate", "complete", {"type": "door", "state": "Shut"}, dict(sampled, door_side_m=-1)),
            ("No sample", "missing_floor", {}, {}),
            ("Shifted start", "complete", {}, dict(sampled, start=[0, 0, 0.001])),
            ("Unchanged samples", "blocked", {}, sampled),
        ]
        self.capture("Stock", before)
        self.capture("Waypoints", after)
        pair, = self.report()["comparisons"]
        self.assertEqual(pair["coverage_gains"], 5)
        exact = pair["exact_samples"]
        self.assertEqual(exact["matched_paths"], {"partial -> complete": 1, "complete -> blocked": 1})
        self.assertEqual(exact["coverage_gains"], 1)
        self.assertEqual(exact["coverage_regressions"], 1)
        self.assertEqual(exact["different_samples"], 4)
        self.assertEqual(exact["missing_samples"], 1)
        self.assertEqual(pair["priority_targets"]["shoreline_vehicle"]["exact_samples"]["coverage_gains"], 1)

    def test_disabled_exit_cannot_gain_actionable_coverage_even_with_enabled_component(self):
        states = ("Hidden", "NotPresent", "AwaitsManualActivation", "AwaitingManualActivation", "Unavailable")
        for provider, status in (("Stock", "partial"), ("Waypoints", "complete")):
            self.capture(provider, [(state, status, {"state": state}, {}) for state in states])
        report = self.report()
        pair, = report["comparisons"]
        self.assertEqual(pair["coverage_gains"], 0)
        self.assertEqual(pair["matched_paths"], {"inactive -> inactive": len(states)})
        candidate = report["runs"][-1]
        self.assertEqual(candidate["exit_routes"][0]["mesh_forward"], {"complete": 1})
        self.assertEqual(candidate["exit_routes"][0]["forward"], {"inactive": 1})
        self.assertEqual(candidate["exits"], 0)

    def test_fixed_inputs_drift_prevents_pair_even_with_matching_routes(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Stock", paths)
        self.capture("Waypoints", paths, change=lambda inputs: inputs.update(chanceExtracts="8" * 64))
        pair, = self.report()["comparisons"]
        self.assertFalse(pair["comparable"])
        self.assertEqual(pair["reason"], "different_controls")

    def test_artifact_missing_from_only_one_stack_prevents_pair_when_provider_is_shared(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        self.capture("Waypoints", paths, extra_artifacts=[item("BepInEx/plugins/DrakiaXYZ-Waypoints/points/test.json")])
        self.capture("Combined", paths)
        pair, = self.report()["comparisons"]
        self.assertFalse(pair["comparable"])
        self.assertEqual(pair["reason"], "different_shared_provider")

    def test_edited_inputs_or_unexpected_plugin_refuse_scoring(self):
        paths = [("Shorl_V-Ex", "partial", {}, {})]
        stock = self.capture("Stock", paths)
        self.capture("Waypoints", paths, observation=lambda nav, *_:
                     nav["plugins"].append({"id": "unrequested.plugin", "version": "1.0.0"}))
        with (stock.parent / "inputs.json").open("ab") as file:
            file.write(b" ")
        report = self.report(1)
        self.assertEqual({run["reason"] for run in report["runs"]}, {"inputs_hash_mismatch", "unexpected_plugins"})
