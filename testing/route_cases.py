import argparse
import json
from collections import defaultdict
from pathlib import Path

from navigation_report import active_surfaces, compare_routes, excluded, manifest, navigation_capture, paired
from navigation_report import read, read_hashed
from report import capture, scored_walk


DIAGNOSTIC_FIELDS = ("focus", "candidateManifest", "rebuildTarget", "rebuild_target")


def request(key):
    return dict(key=key, target=key[0], origin=key[2], direction=key[3], state=key[4])


def cases(stock, filled, disabled):
    identities = {tuple(row.get(field) for field in ("map", "mode", "variant", "base_build"))
                  for source in (stock, filled, disabled) for row in source.values() if row and row["valid"] is True}
    if len(identities) > 1:
        raise ValueError("route controls differ in map, mode, variant or base build")
    result = dict(comparisons={}, recoveries=[], protected=[])
    protected = defaultdict(list)
    for label in sorted(stock.keys() | filled.keys() | disabled.keys()):
        captures = dict(stock=stock.get(label), filled=filled.get(label))
        if label in disabled:
            captures["disabled"] = disabled[label]
        available = {role: row for role, row in captures.items() if row and row["valid"] is True}
        missing = [role for role in captures if role not in available]
        routes = {role: row["routes"] for role, row in available.items()}
        samples = {role: {key: row["samples"].get(key) for key in routes[role]} for role, row in available.items()}
        keys = set().union(*(statuses.keys() for statuses in routes.values()))
        comparison = dict(captures={role: row["run"] for role, row in available.items()},
                          missing_captures=missing, unmatched=[])
        result["comparisons"][label] = comparison
        transitions = {f"{before}_to_{after}": (before, after) for before, after in
                       (("stock", "filled"), ("filled", "disabled")) if before in routes and after in routes}
        for transition, (before, after) in transitions.items():
            comparison[transition] = compare_routes(routes[before], routes[after], samples[before], samples[after])
            comparison[transition].update(gains=[], losses=[])

        for key in sorted(keys, key=repr):
            observations = {role: dict(status=statuses[key], sample=samples[role][key])
                            for role, statuses in routes.items() if key in statuses}
            absent = [role for role in captures if role not in observations]
            if absent:
                comparison["unmatched"].append(request(key) | dict(observations=observations, missing=absent))
            for transition, (before, after) in transitions.items():
                if before not in observations or after not in observations:
                    continue
                before_complete = observations[before]["status"] == "complete"
                after_complete = observations[after]["status"] == "complete"
                if before_complete != after_complete:
                    changes = comparison[transition]["gains" if after_complete else "losses"]
                    changes.append(request(key) | dict(observations=observations))
                    if observations["filled"]["status"] == "complete":
                        baseline = before if after == "filled" else after
                        protected[key].append(dict(comparison=label, baseline=baseline, observations=observations))
            if not absent and "disabled" in observations:
                original, changed, restored = (observations[role] for role in ("stock", "filled", "disabled"))
                if ((original["status"], changed["status"], restored["status"]) == ("complete", "partial", "complete")
                        and original["sample"] is not None
                        and original["sample"] == changed["sample"] == restored["sample"]):
                    result["recoveries"].append(request(key) | dict(comparison=label, observations=observations))

    result["protected"] = [request(key) | dict(sources=sources)
                           for key, sources in sorted(protected.items(), key=lambda item: repr(item[0]))]
    return result


def disabled_capture(attempt, filled):
    row = navigation_capture(attempt, capture)
    evidence = read(attempt / "navigation.json")
    expected = dict(state="fallback", load="disabled", reason="disabled", ready=True, valid=False,
                    handle=None, agent=filled["pathing"]["agent"], stockRemoved=None)
    if (row["reason"] != "unverified_pathing" or row["navigation"] != "Pathing"
            or any(row[key] != filled[key] for key in
                   ("map", "mode", "variant", "repeat", "build", "location_services",
                    "navigation_bundle", "waypoints_config"))
            or row["quest_state_unchanged"] is not True
            or evidence["state"] != "fallback" or evidence["meshState"] != "stock"
            or evidence["agent"] != expected["agent"] or row["scanner_inferred_agent"] != expected["agent"]
            or filled["scanner_inferred_agent"] != expected["agent"]
            or evidence["pathing"] != expected or evidence["waypoints"]["state"] != "absent"
            or evidence["waypoints"]["valid"] is not False
            or evidence["surfaceEvidence"] != "registered-handles"
            or evidence["before"]["surfaces"] != evidence["after"]["surfaces"]
            or not any(surface["agent"] == expected["agent"] for surface in active_surfaces(evidence["after"]["surfaces"]))):
        raise ValueError("unverified disabled navigation observation")
    inputs, inputs_hash = read_hashed(attempt.parent / "inputs.json")
    if not isinstance(inputs, dict):
        raise ValueError("disabled inputs must be a JSON object")
    artifacts, stack_hash = read_hashed(attempt.parents[1] / "stack.json")
    setup_request = read(attempt / "request.json")
    status = read(attempt / "status.json")
    if any(record.get(key) is not None for record in (inputs, setup_request, status) for key in DIAGNOSTIC_FIELDS):
        raise ValueError("disabled inputs belong to another diagnostic")
    with (attempt / "scan.jsonl").open(encoding="utf-8-sig") as file:
        for line in file:
            record = json.loads(line)
            if record["kind"] == "rebuild" or any(record.get(key) is not None for key in DIAGNOSTIC_FIELDS):
                raise ValueError("disabled scan belongs to another diagnostic")
    before_fixed, after_fixed = filled["controls"]["fixed"], inputs["fixed"]
    before_settings = manifest(before_fixed["settings"])
    after_settings = manifest(after_fixed["settings"])
    config = "com.fums.pathingfixes.cfg"
    if (inputs_hash != row["inputs"].casefold() or stack_hash != row["build"].rsplit("-", 1)[1].casefold()
            or manifest(artifacts) != filled["stack_files"]
            or inputs != filled["controls"] | {"fixed": before_fixed | {"settings": after_fixed["settings"]}}
            or setup_request["invisible"] is not before_fixed["invisible"]
            or any(inputs[key] != setup_request.get(key) for key in ("walks", "botTrial"))
            or (row["chance_extracts"], row["solo_pmcs"]) != (inputs.get("chanceExtracts"), inputs.get("soloPmcs"))
            or {key for key in before_settings.keys() | after_settings.keys()
                if before_settings.get(key) != after_settings.get(key)} != {config}
            or config not in before_settings or config not in after_settings):
        raise ValueError("disabled inputs differ beyond the Pathing Fixes config")
    routes = {key: status for key, status in row["routes"].items() if not excluded(key)}
    return row | dict(valid=True, reason="verified_disabled_diagnostic", routes=routes, base_build=filled["base_build"])


def saved_attempt(work, batch, provider):
    attempts = sorted({file.parent for name in ("status.json", "request.json", "scan.jsonl")
                       for file in (work / batch / "Candidate" / "Walk" / provider / "Interchange").glob(f"*/*/{name}")})
    return attempts[0] if len(attempts) == 1 else None


def walk_evidence(attempt, row):
    fields = ("target", "origin", "direction")
    requests = read(attempt / "request.json").get("walks") or []
    walks = {tuple(item[key] for key in fields): [] for item in requests}
    if len(walks) != len(requests):
        raise ValueError("duplicate walk requests")
    with (attempt / "scan.jsonl").open(encoding="utf-8-sig") as file:
        for line in file:
            record = json.loads(line)
            if record["kind"] not in {"path", "walk", "walk_start", "walk_floor", "walk_point"}:
                continue
            events = walks.get(tuple(record.get(key) for key in fields))
            if events is None:
                continue
            if record["kind"] == "walk":
                if any(event["kind"] == "walk" for event in events):
                    raise ValueError("duplicate walk results")
                record["verified"] = scored_walk(record)
            events.append(record)
    return [dict(comparison=attempt.parents[5].name, run=row["run"], request=item,
                 events=walks[tuple(item[key] for key in fields)]) for item in requests]


def replay(work):
    stock, filled, disabled, walks, issues = {}, {}, {"cross02": None}, [], {}
    for batch in ("cross02", "legs01", "terrain02"):
        attempts = {role: saved_attempt(work, batch, provider)
                    for role, provider in (("stock", "Stock"), ("filled", "Pathing"))}
        checked = {role: navigation_capture(attempt, capture)
                   for role, attempt in attempts.items() if attempt}
        for role, controls in (("stock", stock), ("filled", filled)):
            controls[batch] = checked.get(role)
            if role not in checked or not checked[role]["valid"]:
                issues[f"{batch}/{role}"] = checked.get(role, {}).get("reason", "missing_or_ambiguous_attempt")
        if len(checked) == 2 and all(row["valid"] for row in checked.values()):
            if checked["stock"]["repeat"] != checked["filled"]["repeat"]:
                comparison = dict(comparable=False, reason="different_repeats")
            else:
                comparison = paired(checked["stock"], checked["filled"], False)
            if not comparison["comparable"]:
                issues[batch] = comparison["reason"]
                if comparison["reason"] != "no_matching_routes":
                    stock[batch] = filled[batch] = None
        for role, controls in (("stock", stock), ("filled", filled)):
            if controls[batch] and controls[batch]["valid"]:
                try:
                    walks.extend(walk_evidence(attempts[role], controls[batch]))
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    controls[batch] = None
                    issues[f"{batch}/{role}"] = str(exc)
    attempt = saved_attempt(work, "nofill01", "Pathing")
    if attempt and filled["cross02"] and filled["cross02"]["valid"]:
        try:
            disabled["cross02"] = disabled_capture(attempt, filled["cross02"])
            walks.extend(walk_evidence(attempt, disabled["cross02"]))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            disabled["cross02"] = None
            issues["nofill01/disabled"] = str(exc)
    else:
        issues["nofill01/disabled"] = "missing_or_ambiguous_attempt_or_fill_control"
    return cases(stock, filled, disabled) | dict(walks=walks, issues=issues)


def main():
    parser = argparse.ArgumentParser(description="Review saved Interchange route controls offline.")
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    result = replay(args.work)
    print(json.dumps(result, allow_nan=False))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
