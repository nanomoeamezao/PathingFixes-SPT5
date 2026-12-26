import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


def scored_walk(record: dict) -> bool:
    distance = record.get("walked_distance")
    inside = "start_inside" if record.get("direction") == "reverse" else "trigger_inside"
    return (record.get("status") == "arrived"
            and all(record.get(k) is False for k in ("teleported", "rescued", "removed", "extraction_timeout"))
            and record.get("same_floor") is True and record.get("interaction_range") is True
            and (record.get("type") not in {"exit", "quest_trigger"} or record.get(inside) is True)
            and (record.get("type") != "exit" or record.get("direction") == "reverse"
                 or record.get("direction") == "forward" and record.get("start_inside") is False)
            and type(distance) in (float, int) and math.isfinite(distance) and distance > 0
            and type(record.get("intermediates")) is int and record["intermediates"] > 0)


def confirmed_exit(record: dict) -> bool:
    return (all(record.get(k) is True for k in ("eligible", "trigger_inside", "leave_success", "removed"))
            and all(record.get(k) is False for k in ("forced", "rescued", "extraction_timeout"))
            and bool(record.get("target")) and record.get("target") == record.get("leave_target"))


def evaluate(rows):
    head = rows[0] if rows else {}
    keys = ("map", "mode", "variant", "run", "world", "build")
    result = {k: head.get(k) for k in keys}
    result.update(valid=False, reason="interrupted", routes={})
    if not rows or head.get("kind") == "unavailable":
        result["reason"] = head.get("reason", "interrupted")
        return result
    if not all(result[k] for k in keys) or any(row.get("seq") != i or any(row.get(k) != head[k] for k in keys)
                                                for i, row in enumerate(rows, 1)):
        return result | dict(reason="mixed_or_incomplete_capture")
    end = rows[-1]
    if end["kind"] != "complete" or end.get("truncated") is not False:
        return result | dict(reason=end.get("reason", "interrupted"))
    by_kind = defaultdict(list)
    for row in rows:
        by_kind[row["kind"]].append(row)
    if (len(by_kind["world"]) != 1 or len(by_kind["mesh"]) != 1 or len(by_kind["complete"]) != 1
            or by_kind["abort"] or head["world"] < 1):
        return result | dict(reason="world_or_roster_error")
    world = by_kind["world"][0]
    mesh = by_kind["mesh"][0]
    prior = -1
    for roster in by_kind["roster"]:
        if (roster.get("empty") is not True or roster.get("registered") != 1 or roster.get("alive") != 1
                or roster.get("owners") not in (0, None) or not prior < roster["ticks"] <= end["ticks"]):
            return result | dict(reason="invalid_roster_or_ticks")
        prior = roster["ticks"]
    if (world.get("map_actual", "").lower() != head["map"].lower()
            or world.get("empty") is not True or world.get("player") is not True
            or world.get("registered") != 1 or world.get("alive") != 1 or world.get("owners") not in (0, None)
            or mesh["status"] != "settled" or not 0 < mesh["ticks"] < end["ticks"]
            or not all(end.get(k) is True for k in ("roster_ok", "settled", "world_verified"))):
        return result | dict(reason="unverified_world")
    targets = {row["target"]: row for row in by_kind["target"]}
    if (not targets or not by_kind["path"] or len(targets) != end["targets"]
            or any(len(by_kind[k]) != end[k + "s"] for k in ("path", "walk"))
            or any(r["target"] not in targets for r in by_kind["path"])):
        return result | dict(reason="inconsistent_counts")
    routes, observed = {}, {}
    opened = None
    door_changes = Counter()
    for entry in rows:
        if (entry["kind"] == "door_interaction" and entry["status"] == "opened"
                and entry["before"] == "Shut" and entry["state"] == "Open"):
            opened = entry["target"]
        if entry["kind"] == "target":
            observed[entry["target"]] = entry
        if entry["kind"] != "path":
            continue
        target = observed[entry["target"]]
        if target["state"] != entry["state"]:
            return result | dict(reason="stale_target")
        coords = (target["x"], target["y"], target["z"], *entry["anchor"])
        if len(coords) != 6 or not all(math.isfinite(x) for x in coords):
            return result | dict(reason="bad_coordinates")
        if entry["origin"].startswith("approach:"):
            end_point = entry.get("end") or []
            if len(end_point) != 3 or not all(math.isfinite(x) for x in end_point):
                return result | dict(reason="bad_coordinates")
            coords += tuple(end_point)
        key = (entry["target"], target["type"], entry["origin"], entry["direction"], entry["state"],
               tuple(round(v, 2) for v in coords), tuple(target.get("requirements") or []),
               tuple(target.get("eligible_entries") or []), target.get("active"), target.get("key_template"),
               target.get("operatable"), tuple(target.get("switches") or []), target.get("faction"))
        operation = None
        if entry.get("after_door"):
            if not opened:
                return result | dict(reason="unverified_door_change")
            operation = opened
            previous = routes.get((*key, None))
            if previous:
                door_changes[f"{previous} -> {entry['status']}"] += 1
        routes[(*key, operation)] = entry["status"]
    uncovered = len(targets.keys() - {k[0] for k in routes})
    walks = by_kind["walk"]
    expected = by_kind["expected"]
    exits = []
    for key, target in targets.items():
        if target["type"] != "exit":
            continue
        gaps = [dict(state=g["state"], sample_radius=g["radius"], gap=g.get("distance_short"),
                     supported=g["support"], hazard=bool(g.get("hazard")))
                for g in by_kind["exit_gap"] if g["target"] == key]
        exits.append(dict(target=key, name=target.get("name"), object=target.get("object_name"),
                          state=target["state"], gaps=gaps,
                          forward=dict(Counter(v for k, v in routes.items() if k[0] == key and k[3] == "forward")),
                          verified_walks=sum(t["target"] == key and scored_walk(t) for t in walks)))
    return result | dict(valid=True, reason="complete", targets=len(targets), uncovered=uncovered,
                         input_issues=dict(Counter(row["reason"] for row in by_kind["input_issue"])),
                         anchors=dict(Counter(row["status"] for row in by_kind["origin"])),
                         late=len({t["target"] for t in by_kind["target"] if t["late"]}),
                         paths=dict(Counter(routes.values())), routes=routes, after_door=dict(door_changes),
                         door_attempts=dict(Counter(d["status"] for d in by_kind["door_interaction"])),
                         missing=dict(Counter(t["type"] for t in expected if t["status"] != "matched"
                                              and t.get("state") != "unspecified_map")),
                         unspecified=sum(t.get("state") == "unspecified_map" and t["status"] != "matched" for t in expected),
                         walks=dict(Counter("verified" if scored_walk(t) else "unverified" if t["status"] == "arrived"
                                            else t["status"] for t in walks)),
                         exit_routes=exits, exits=sum(confirmed_exit(t) for t in by_kind["exit"]))


PAIR_INPUTS = ("map", "mode", "batch", "stack", "repeat", "inputs", "location_services", "chance_extracts")


def compare(reference, candidate):
    if (not reference["valid"] or not candidate["valid"] or reference["variant"] != "Reference"
            or candidate["variant"] != "Candidate" or reference["run"] == candidate["run"]
            or any(reference.get(k) != candidate.get(k) for k in PAIR_INPUTS)):
        return {}
    before, after = reference["routes"], candidate["routes"]
    return dict(Counter(f"{before[k]} -> {after[k]}" for k in before.keys() & after.keys()))


def bot_trial(rows, target, origin):
    result = evaluate(rows)
    if not result["valid"] or result["mode"] != "Walk" or result["variant"] != "Candidate":
        raise ValueError("A verified candidate walk is required")
    selected = None
    for row in rows:
        if (row.get("target"), row.get("origin"), row.get("direction"), row.get("state")) != (
                target, origin, "forward", "RegularMode"):
            continue
        if row["kind"] == "path":
            selected = row if row["status"] == "complete" and row["type"] == "exit" else None
        if row["kind"] == "walk" and selected and scored_walk(row):
            corners = [dict(zip("xyz", point, strict=True)) for point in selected["corners"]]
            if not 2 <= len(corners) <= 128:
                raise ValueError("Unsupported exit route length")
            return dict(target=target, origin=origin, direction="forward", state="RegularMode", corners=corners)
    raise ValueError("No matching verified exit walk")


def gameplay(status, events):
    observed = defaultdict(list)
    departed, leaves = {}, {}
    exits, counts = set(), Counter()
    generations = Counter()
    controlled = trial = trial_exit = None
    for event in events:
        if event["world"] != 1 or any(event[key] != status[key] for key in ("run", "map")):
            raise ValueError("Mixed gameplay events")
        kind, data = event["kind"], event["data"]
        counts[kind] += 1
        if kind == "bot":
            observed[data["id"], generations[data["id"]]].append(data)
        elif kind == "bot_trial_start":
            controlled = (data["Id"], generations[data["Id"]])
        elif kind == "depart":
            departed[data["id"]] = data
            leaves.pop(data["id"], None)
        elif kind == "leave" and data.get("alive") is True and data["id"] in departed:
            leaves[data["id"]] = data["target"]
        elif kind == "removed" and data["id"] in leaves:
            bot = data["id"]
            key = (bot, generations[bot])
            departure = departed[bot]
            matched = data.get("roster_absent") is True and data["target"] == leaves[bot] == departure["target"]
            if matched:
                if key == controlled:
                    if (departure.get("trigger_inside") is True and departure.get("forced") is False
                            and departure.get("extraction_timeout") is False):
                        trial_exit = data["target"]
                elif confirmed_exit(departure | dict(leave_success=True, leave_target=leaves[bot], removed=True)):
                    exits.add(key)
                generations[bot] += 1
                del departed[bot], leaves[bot]
        elif kind == "bot_trial":
            trial = data
    if counts["ready"] != 1 or counts["disposed"] != 1 or counts["error"] or not observed:
        raise ValueError("Missing or incomplete ORBIT lifecycle")
    trial_status = trial["status"] if trial else None
    if trial_status == "extracted" and not (
            counts["bot_trial_start"] == counts["bot_trial"] == 1 and controlled and trial_exit
            and trial["id"] == controlled[0] and trial["target"].startswith(f"exit:{trial_exit}@")
            and trial["leave"] is True and trial["removed"] is True and trial["trigger_inside"] is True
            and trial["checkpoints"] == trial["required_checkpoints"] > 0
            and math.isfinite(trial["walked_distance"]) and trial["walked_distance"] >= 2 and not trial.get("error")):
        trial_status = "unverified-extraction"
    totals, ownership = Counter(), Counter()
    for samples in observed.values():
        ghost = travelling = False
        combat_group = None
        pmc = samples[0]["role"].lower() in {"pmcusec", "pmcbear"}
        totals["pmc" if pmc else "other"] += 1
        totals["squad" if any(s["members"] and s["members"] > 1 for s in samples) else "solo"] += 1
        seen = set()
        for sample in samples:
            layer = sample["layer"]
            sain = layer in {"SAIN : Squad Layer", "SAIN : Combat Layer"}
            if sain:
                ownership[layer] += 1
                if sample["active"]:
                    ownership["orbit_active_during_sain"] += 1
            if sample["ghost"]:
                ghost = True
                if sain:
                    seen.add("ghost_during_sain")
            elif ghost:
                seen.add("woke")
            if sample is not samples[0] and sample["gained"] > 0:
                seen.add("inventory_increase")
            if pmc and sample["leader"] and sample["pending"] is False:
                seen.add("rat_cautious" if sample["brain"] == "Rat" and sample["archetype"] == "Cautious"
                         else "other_leader_personality")
            if sample["combat"] and sain:
                seen.add("sain_combat")
                if travelling and not sample["active"] and not sample["ghost"]:
                    combat_group = "squad" if (sample["members"] or 0) > 1 else "solo"
            if sain and (sample["active"] or sample["ghost"]):
                combat_group = None
            if sample["active"] and not sample["ghost"] and not sample["combat"] and layer == "OrbitBrainLayer" and sample["category"]:
                travelling = True
                if combat_group:
                    seen.add("resumed_objective")
                    seen.add(combat_group + "_resumed_objective")
                    combat_group = None
        totals.update(seen)
    return dict(observed_bots=dict(totals), ownership_samples=dict(ownership), exits=len(exits), trial=trial_status,
                interactions=counts["interaction"], doors=counts["door"], shared_items=counts["shared_item"],
                rescues=counts["rescue"])


def capture(path):
    status = {}
    try:
        record = path.with_name("status.json")
        if record.exists():
            saved = json.loads(record.read_text(encoding="utf-8-sig"))
            status = {k: saved[k] for k in ("batch", "stack", "repeat", "inputs", "run", "build", "map", "mode", "variant")}
            status["quest_state_unchanged"] = saved.get("questStateUnchanged")
            status["location_services"] = saved.get("locationServices")
            status["chance_extracts"] = saved.get("chanceExtracts")
            status["solo_pmcs"] = saved.get("soloPmcs")
            if saved["status"] != "complete":
                return status | dict(valid=False, reason="runner_" + saved["status"], routes={})
        if status.get("mode") == "Populated":
            summary = {}
            if status["stack"].startswith("Orbit"):
                with path.with_name("orbit.events.jsonl").open(encoding="utf-8-sig") as file:
                    summary = gameplay(status, (json.loads(line) for line in file))
            return status | dict(valid=True, reason="populated_capture", routes={}) | summary
        with path.open(encoding="utf-8-sig") as file:
            result = evaluate([json.loads(line) for line in file])
        if status and any(status[k] != result.get(k) for k in ("run", "build", "map", "mode", "variant")):
            return status | dict(valid=False, reason="identity_mismatch", routes={})
        return status | result
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return status | dict(valid=False, reason="malformed_or_missing_capture", routes={})


def summarize(root):
    runs = [capture(path) for path in sorted(root.rglob("scan.jsonl"))]
    for status in sorted(root.rglob("status.json")):
        if not status.with_name("scan.jsonl").exists():
            runs.append(capture(status.with_name("scan.jsonl")))
    changes = []
    for before in runs:
        if before.get("variant") != "Reference":
            continue
        for after in runs:
            if (not before.get("inputs") or before.get("mode") == "Populated" or after.get("variant") != "Candidate"
                    or not before["valid"] or not after["valid"]
                    or any(before.get(k) != after.get(k) for k in PAIR_INPUTS)):
                continue
            matched = compare(before, after)
            changes.append(dict(map=before["map"], reference=before["run"], candidate=after["run"],
                                comparable=bool(matched),
                                matched_paths=matched, unmatched_before=len(before["routes"]) - sum(matched.values()),
                                unmatched_after=len(after["routes"]) - sum(matched.values())))
    for run in runs:
        del run["routes"]
    return dict(runs=runs, comparisons=changes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare verified scan attempts with identical anchors and targets.")
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bot-trial", nargs=2, metavar=("TARGET", "ORIGIN"))
    args = parser.parse_args()
    if args.bot_trial:
        path = args.root / "scan.jsonl"
        if not capture(path)["valid"] or not path.with_name("status.json").exists():
            parser.error("Select a completed runner attempt")
        with path.open(encoding="utf-8-sig") as file:
            trial = bot_trial([json.loads(line) for line in file], *args.bot_trial)
        text = json.dumps(trial, allow_nan=False)
        if args.output:
            args.output.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        raise SystemExit(0)
    report = summarize(args.root)
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    if not report["runs"] or not all(r["valid"] for r in report["runs"]):
        raise SystemExit(1)
