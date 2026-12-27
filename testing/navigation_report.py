import hashlib
import json
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import PurePosixPath

from candidate import original_fill, verified_trial


PROVIDERS = {
    "Stock": (False, False, False),
    "Waypoints": (False, True, True),
    "Pathing": (True, False, False),
    "Combined": (True, True, True),
    "WaypointsOnly": (False, True, False),
}
BASE_PLUGINS = {
    "com.sptushonka.core", "com.sptushonka.custom", "com.sptushonka.debugging", "com.sptushonka.singleplayer",
    "com.bepis.bepinex.configurationmanager", "local.spt.raidobserver", "local.spt.navraiddriver",
    "local.spt.navscanner",
}
REQUIRED_CONTROLS = {
    "navraiddriver.dll", "navscanner.dll", "raidobserver.dll", "sptushonka.core.dll",
    "sptushonka.custom.dll", "sptushonka.singleplayer.dll", "escapefromtarkov.exe",
    "gameassembly.dll", "unityplayer.dll", "spt.server.exe", "sptarkov.server.core.dll",
    "locationservices.json", "globals.json",
}
PRIORITY_TARGETS = {
    "shoreline": {
        "shoreline_vehicle": {"shorl_v-ex"},
        "shoreline_lighthouse_road": {"lighthouse_pass"},
        "shoreline_pier_boat": {"pier boat"},
    },
    "tarkovstreets": {"streets_e8": {"e8_yard"}},
    "lighthouse": {"lighthouse_coastal_south_road": {"coastal_south_road", "scav_coastal_south"}},
    "interchange": {
        "interchange_kiba_outer": {"shopping_mall_designstuff_00050"},
        "interchange_kiba_inner": {"door_shopping_mall_designmain_00000"},
        "interchange_power": {"shopping_mall_designstuff_00055"},
        "interchange_alarm": {"shopping_mall_designstuff_00058"},
        "interchange_kiba_console": {"shopping_mall_designstuff_00059"},
    },
}
FLARE_EXITS = {"e9_sniper", "sniper_exit", "customs_sniper_exit", "wood_sniper_exit"}
BUNDLE_ALIASES = {"factory4_day": "factory4", "factory4_night": "factory4"}
IDENTITY = ("run", "map", "mode", "variant", "batch", "stack", "repeat", "build", "inputs")
GROUP = ("batch", "variant", "mode", "map", "repeat")
SETUP = ("navigation", "navigationBundle", "waypointsConfig")


def target_name(key):
    return key.partition(":")[2].split("@", 1)[0].casefold()


def excluded(key):
    return key[1] == "exit" and (
        target_name(key[0]) in FLARE_EXITS
        or any(requirement.startswith("SecretTransferItem:") for requirement in key[6]))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_hashed(path):
    payload = path.read_bytes().removesuffix(b"\n")
    return json.loads(payload), hashlib.sha256(payload).hexdigest()


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[a-fA-F0-9]{64}", value) is not None


def manifest(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty manifest")
    entries = {}
    for row in rows:
        name, digest = row["file"], row["sha256"]
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or ":" in name or "\\" in name or ".." in path.parts
                or not sha256(digest) or name.casefold() in entries):
            raise ValueError("invalid manifest")
        entries[name.casefold()] = digest.casefold()
    return entries


def expected_flags(mode):
    pathing, waypoints, bundle = PROVIDERS[mode]
    return dict(pathing=pathing, waypoints=waypoints, bundle=bundle, orbit=False, sain=False, mixer=False)


def matches_flags(record, expected):
    return record.keys() == expected.keys() and all(record[key] is value for key, value in expected.items())


def is_registration(provider):
    return (provider["state"] == "registered" and provider["valid"] is True
            and type(provider["handle"]) is int and provider["handle"] != 0 and type(provider["agent"]) is int
            and provider["stockRemoved"] is True)


def active_surfaces(surfaces):
    if not isinstance(surfaces, list):
        raise ValueError("missing surfaces")
    active = [surface for surface in surfaces if surface["valid"] is True]
    if any(type(s["id"]) is not int or type(s["handle"]) is not int or s["handle"] == 0 for s in active):
        raise ValueError("invalid active handle")
    return active


def invalid_observation(evidence, expected, navigation, identity, scanner):
    if (evidence["schema"] != 1 or evidence["world"] != 1
            or any(evidence[key] != identity[key] for key in ("run", "map", "navigation"))
            or not matches_flags(evidence["expectedStack"], expected)):
        return "navigation_identity_mismatch"
    plugins = set(BASE_PLUGINS)
    if expected["pathing"]:
        plugins.add("com.fums.pathingfixes")
    if expected["waypoints"]:
        plugins.add("xyz.drakia.waypoints")
    observed = [row["id"] for row in evidence["plugins"] if row["version"]]
    if len(observed) != len(evidence["plugins"]) or len(observed) != len(plugins) or set(observed) != plugins:
        return "unexpected_plugins"
    duplicate_provider_door = any(len({link["id"] for link in row["links"]}) > 1
                                  and any(link["owner"] != "stock" for link in row["links"])
                                  for row in evidence["duplicateLinks"])
    if evidence["state"] == "conflicting" or evidence["conflicts"] or duplicate_provider_door:
        return "conflicting_registration"
    links = evidence["after"].get("doorLinks")
    if type(links) is not int or links < 0 or evidence["settled"].get("doorLinks") != links:
        return "unstable_door_registry"
    scanner_agent = scanner["scanner_inferred_agent"]
    if (evidence["complete"] is not True or evidence["initializations"] != 1
            or evidence["scannerSettled"] is not True or evidence["stable"] is not True
            or scanner["scanner_agent_filtered"] is not False
            or type(scanner_agent) is not int or type(evidence["agent"]) is not int or scanner_agent != evidence["agent"]):
        return "incomplete_navigation_capture"
    before, after, settled = (evidence[phase]["surfaces"] for phase in ("before", "after", "settled"))
    location = evidence["map"].casefold()
    expected_agent, surface = {
        "bigmap": (1479372276, "NavMesh-Main_Customs"),
        "sandbox": (-1923039037, "NavMesh-Global"),
        "sandbox_high": (-1923039037, "NavMesh-Global"),
    }.get(location, (0, None))
    original = active_surfaces(before)
    stock = {s["id"] for s in original if s["agent"] == expected_agent}
    active = active_surfaces(settled)
    scanner_only = (evidence["surfaceEvidence"] == "scanner-only" and not active
                    and not expected["bundle"] and evidence["meshState"] == "stock")
    if after != settled:
        return "unresolved_stock_surfaces"
    poses = [(s["dataId"], s["agent"], *(s["at"][k] for k in "xyz"), *(s["rotation"][k] for k in "xyzw"))
             for s in active if s["dataId"] is not None]
    if len(set(poses)) != len(poses) or len({s["handle"] for s in active}) != len(active):
        return "conflicting_registration"
    pathing, waypoints = evidence["pathing"], evidence["waypoints"]
    pathing_registered = is_registration(pathing)
    pathing_stock = pathing["state"] == "stock" and pathing["load"] == "not-applicable" and pathing["valid"] is False
    deferred = (expected["bundle"] and pathing["state"] == "deferred" and pathing["load"] == "surface-detached"
                and pathing["valid"] is False and pathing["handle"] is None and pathing["agent"] == 0)
    if expected["pathing"]:
        if pathing["ready"] is not True or not (pathing_stock or pathing_registered or deferred):
            return "unverified_pathing"
    elif pathing["state"] != "absent" or pathing["valid"] is not False:
        return "unexpected_pathing"
    if expected["bundle"]:
        if evidence["state"] == "fallback" or waypoints["state"] == "fallback":
            return "required_bundle_fallback"
        if (waypoints["load"] != "asset-loaded" or not is_registration(waypoints)
                or waypoints["agent"] != expected_agent or scanner_agent != expected_agent
                or surface and (len(original) != 1 or original[0]["name"] != surface)):
            return "unverified_replacement"
        if any(s["agent"] == expected_agent for s in active) or pathing_registered:
            return "conflicting_registration"
        if not stock or not stock <= {s["id"] for s in after if s["valid"] is False}:
            return "unverified_replacement"
    elif expected["waypoints"]:
        if waypoints["state"] != "fallback" or waypoints["load"] != "no-bundle" or waypoints["valid"] is not False:
            return "unverified_dll_control"
    elif waypoints["state"] != "absent" or waypoints["valid"] is not False:
        return "unexpected_waypoints"
    desired = "stock" if navigation == "Stock" else "fallback" if navigation == "WaypointsOnly" else "registered"
    desired_mesh = "replaced" if expected["bundle"] or pathing_registered else "stock"
    if (evidence["state"] != desired or evidence["meshState"] != desired_mesh
            or desired_mesh == "stock" and not (active or scanner_only)
            or expected["waypoints"] and not expected["bundle"] and before != after):
        return "unresolved_registration"
    return None


def navigation_capture(attempt, capture, *, screening=False, candidate=None):
    slot = attempt.parent
    map_dir, stack_dir, mode_dir, variant_dir, batch_dir = attempt.parents[1:6]
    row = dict(run=attempt.name, map=map_dir.name, stack=stack_dir.name, navigation=stack_dir.name,
               mode=mode_dir.name, variant=variant_dir.name, batch=batch_dir.name, repeat=int(slot.name),
               valid=False, reason="malformed_or_missing_capture", navigation_state="unresolved", routes={})
    try:
        if screening or candidate is not None:
            suffix = ("Trial" if candidate is not None else "") + ("Focus" if screening else "")
            row["navigation"] = stack_dir.name.removesuffix(suffix)
            if (row["stack"] != row["navigation"] + suffix or row["navigation"] not in PROVIDERS
                    or row["variant"] != "Candidate" or row["mode"] not in ("Scan", "Walk")):
                return row | dict(reason="wrong_screening_stack")
        status = read(attempt / "status.json")
        if any(status[key] != row[key] for key in (*GROUP, "run", "stack", "navigation")):
            return row | dict(reason="attempt_identity_mismatch")
        scan = capture(attempt / "scan.jsonl", navigation=True, diagnostic=True)
        row.update(scan)
        row["valid"] = False
        navigation_file = attempt / "navigation.json"
        if scan["valid"] or navigation_file.is_file():
            evidence = read(navigation_file)
            if all(evidence[k] == row[k] for k in ("run", "map", "navigation")):
                row.update(navigation_state=evidence["state"], plugins=evidence["plugins"], pathing=evidence["pathing"],
                           waypoints=evidence["waypoints"], harmony=evidence["harmony"],
                           conflicts=evidence["conflicts"], duplicate_links=evidence["duplicateLinks"],
                           mesh_state=evidence["meshState"], surface_evidence=evidence["surfaceEvidence"])
        if not scan["valid"]:
            return row
        request = read(attempt / "request.json")
        setup = read(slot / "navigation.json")
        expected = expected_flags(row["navigation"])
        if (any(request[key] != status[key] for key in (*IDENTITY, *SETUP))
                or any(setup[key] != request[key] for key in (*SETUP, "build"))
                or request["world"] != 1 or request["profile"] != "SAINTest"
                or not all(matches_flags(r["expectedStack"], expected) for r in (request, setup))):
            return row | dict(reason="request_identity_mismatch")
        row.update(navigation_bundle=setup["navigationBundle"], waypoints_config=setup["waypointsConfig"])
        failure = invalid_observation(evidence, expected, row["navigation"], request, row)
        if failure:
            if failure == "conflicting_registration":
                row["navigation_state"] = "conflicting"
            elif row["navigation_state"] in {"stock", "registered"} and failure != "required_bundle_fallback":
                row["navigation_state"] = "unresolved"
            return row | dict(reason=failure)
        if row["quest_state_unchanged"] is not True:
            return row | dict(reason="changed_quest_state")
        inputs, digest = read_hashed(slot / "inputs.json")
        if digest != status["inputs"].casefold():
            return row | dict(reason="inputs_hash_mismatch")
        if screening:
            focus = inputs.get("focus")
            if (not isinstance(focus, list) or not 1 <= len(focus) <= 128
                    or any(record.get("focus") != focus for record in (status, request, scan))
                    or any(set(pair) != {"target", "origin"} or not pair["origin"].startswith("spawn:")
                           or not pair["target"] for pair in focus)):
                return row | dict(reason="invalid_focus")
            expected_pairs = {(pair["target"], pair["origin"], direction)
                              for pair in focus for direction in ("forward", "reverse")}
            observed = {(key[0], key[2], key[3]) for key in row["routes"] if not excluded(key)}
            if len(expected_pairs) != 2 * len(focus) or observed != expected_pairs:
                return row | dict(reason="unresolved_focus", missing=sorted(expected_pairs - observed))
        elif any(record.get("focus") is not None for record in (inputs, status, request, scan)):
            return row | dict(reason="screening_only")
        artifacts, digest = read_hashed(map_dir / "stack.json")
        base, _, suffix = status["build"].rpartition("-")
        if not base or digest != suffix.casefold():
            return row | dict(reason="stack_hash_mismatch")
        stack_files = manifest(artifacts)
        if any(record.get("candidateManifest") != candidate for record in (status, inputs, request)):
            return row | dict(reason="candidate_identity_mismatch")
        if candidate is not None:
            if request["invisible"] is not True or not verified_trial(candidate, evidence, stack_files, base):
                return row | dict(reason="unverified_candidate")
        elif evidence.get("candidateHash") is not None or (
                expected["pathing"] and row["map"].casefold() == "interchange" and not original_fill(stack_files)):
            return row | dict(reason="unexpected_experimental_fill")
        fixed = inputs["fixed"]
        controls = manifest(fixed["files"])
        if (not all(sha256(fixed[key]) for key in ("seedSha256", "catalogSha256", "launcherSha256"))
                or type(fixed["invisible"]) is not bool
                or fixed["invisible"] is not request["invisible"]
                or not REQUIRED_CONTROLS <= {PurePosixPath(file).name for file in controls}
                or not any(PurePosixPath(file).name == "bepinex.cfg" for file in manifest(fixed["settings"]))
                or any(digest != stack_files.get(file) for file, digest in controls.items()
                       if file.startswith("bepinex/plugins/"))
                or not manifest(inputs["mapFiles"])
                or any(inputs[key] != request.get(key) for key in ("walks", "botTrial"))
                or any(status.get(key) != inputs.get(key) for key in ("chanceExtracts", "soloPmcs"))):
            return row | dict(reason="unverified_controls")
        bundle = setup["navigationBundle"]
        cfg = setup.get("waypointsConfig")
        alias = row["map"].casefold()
        alias = BUNDLE_ALIASES.get(alias, alias)
        artifact_names = Counter(PurePosixPath(file).name for file in stack_files)
        providers = {"pathingfixes.dll": expected["pathing"], "drakiaxyz-waypoints.dll": expected["waypoints"]}
        if (expected["bundle"] != bool(bundle)
                or any(artifact_names[name] != required for name, required in providers.items())
                or bundle and (bundle["alias"] != alias or not sha256(bundle["sha256"])
                               or PurePosixPath(bundle["file"]).name != f"{alias}-navmesh.bundle"
                               or stack_files.get(bundle["file"].casefold()) != bundle["sha256"].casefold())
                or cfg is not None and (not expected["waypoints"] or not sha256(cfg))):
            return row | dict(reason="unverified_provider_artifacts")
        excluded_exits = {key[0] for key in row["routes"] if excluded(key)}
        row["exit_routes"] = [exit for exit in row["exit_routes"] if exit["target"] not in excluded_exits]
        row["excluded_exits"] = sorted(excluded_exits)
        row["routes"] = {key: value for key, value in row["routes"].items() if not excluded(key)}
        row["mesh_routes"] = {key: row["mesh_routes"][key] for key in row["routes"]}
        row["mesh_paths"] = dict(Counter(row["mesh_routes"].values()))
        row["paths"] = dict(Counter(row["routes"].values()))
        row.update(valid=True, reason="complete", controls=inputs, base_build=base, stack_files=stack_files)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        row["reason"] = "malformed_or_missing_capture"
    return row


def shifts(before, after):
    common = before.keys() & after.keys()
    changes = Counter(f"{before[k]} -> {after[k]}" for k in common)
    return dict(matched_paths=dict(sorted(changes.items())),
                unmatched_before=len(before) - len(common), unmatched_after=len(after) - len(common),
                coverage_gains=sum(before[k] != "complete" and after[k] == "complete" for k in common),
                coverage_regressions=sum(before[k] == "complete" and after[k] != "complete" for k in common))


def compare_routes(before, after, before_samples, after_samples):
    common = before.keys() & after.keys()
    before_exact = {(*k, before_samples[k]): status for k, status in before.items() if before_samples[k] is not None}
    after_exact = {(*k, after_samples[k]): status for k, status in after.items() if after_samples[k] is not None}
    exact = shifts(before_exact, after_exact)
    exact["unmatched_before"] += len(before) - len(before_exact)
    exact["unmatched_after"] += len(after) - len(after_exact)
    measured = {k for k in common if before_samples[k] is not None and after_samples[k] is not None}
    exact["different_samples"] = sum(before_samples[k] != after_samples[k] for k in measured)
    exact["missing_samples"] = len(common) - len(measured)
    return shifts(before, after) | {"exact_samples": exact}


def shared_artifacts(row, shared):
    prefixes = {"pathing": "bepinex/plugins/navtest.pathingfixes/", "waypoints": "bepinex/plugins/drakiaxyz-waypoints/"}
    omitted_dirs = tuple(directory for provider, directory in prefixes.items() if not shared[provider])
    bundle = row["navigation_bundle"]
    omitted_bundle = bundle["file"].casefold() if bundle and not shared["bundle"] else None
    return {f: digest for f, digest in row["stack_files"].items() if not f.startswith(omitted_dirs) and f != omitted_bundle}


def paired(before, after, ambiguous):
    result = {key: before[key] for key in GROUP}
    result.update(before=before["run"], after=after["run"], before_navigation=before["navigation"],
                  after_navigation=after["navigation"], comparable=False)
    if ambiguous:
        return result | dict(reason="ambiguous_attempts")
    if not before["valid"] or not after["valid"]:
        return result | dict(reason="unverified_attempt")
    if any(before[key] != after[key] for key in ("controls", "base_build", "location_services")):
        return result | dict(reason="different_controls")
    before_flags, after_flags = (expected_flags(r["navigation"]) for r in (before, after))
    shared = {provider: before_flags[provider] and after_flags[provider] for provider in before_flags}
    old_bundle, new_bundle = before["navigation_bundle"], after["navigation_bundle"]
    if (shared_artifacts(before, shared) != shared_artifacts(after, shared)
            or shared["bundle"] and old_bundle != new_bundle
            or shared["waypoints"] and before["waypoints_config"] != after["waypoints_config"]):
        return result | dict(reason="different_shared_provider")
    old_routes, new_routes = before["routes"], after["routes"]
    old_samples, new_samples = before["samples"], after["samples"]
    summary = compare_routes(old_routes, new_routes, old_samples, new_samples)
    summary["mesh_only"] = compare_routes(before["mesh_routes"], after["mesh_routes"], old_samples, new_samples)
    comparable = bool(summary["matched_paths"])
    priorities = {
        label: compare_routes({k: v for k, v in old_routes.items() if target_name(k[0]) in names},
                              {k: v for k, v in new_routes.items() if target_name(k[0]) in names},
                              old_samples, new_samples)
        for label, names in PRIORITY_TARGETS.get(before["map"].casefold(), {}).items()
    }
    return result | summary | dict(comparable=comparable, reason="matched" if comparable else "no_matching_routes",
                                   priority_targets=priorities)


def summarize_navigation(root, capture):
    attempts = {file.parent for name in ("status.json", "request.json", "scan.jsonl") for file in root.rglob(name)}
    runs, groups = [], defaultdict(lambda: defaultdict(list))
    for attempt in sorted(attempts):
        if attempt.parent.name in PROVIDERS and (attempt / "scan.jsonl").is_file():
            unavailable = capture(attempt / "scan.jsonl")
            runs.append(unavailable | dict(navigation=attempt.parent.name, navigation_state="not_observed"))
        elif (len(attempt.parents) >= 6 and attempt.parents[2].name in PROVIDERS
              and attempt.parent.name.isdecimal() and attempt.parents[3].name in {"Scan", "Walk"}):
            row = navigation_capture(attempt, capture)
            runs.append(row)
            groups[tuple(row[k] for k in GROUP)][row["navigation"]].append(row)
    comparisons = []
    for group in groups.values():
        for a, b in combinations((name for name in PROVIDERS if name in group), 2):
            selected = []
            ambiguous = False
            for name in (a, b):
                valid = [r for r in group[name] if r["valid"]]
                ambiguous |= len(valid) > 1
                selected.append((valid or group[name])[-1])
            comparisons.append(paired(*selected, ambiguous))
    internal = ("routes", "mesh_routes", "samples", "controls", "base_build", "stack_files")
    for run in runs:
        for key in internal:
            run.pop(key, None)
    return dict(runs=runs, comparisons=comparisons)
