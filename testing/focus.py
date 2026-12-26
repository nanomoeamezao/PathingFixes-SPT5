import argparse
import json
import math
from collections import Counter
from pathlib import Path

from candidate import load_candidate

from navigation_report import navigation_capture
from report import capture
from route_cases import replay, saved_attempt


def score(observed, reference, keys):
    exact, different, missing = Counter(), [], []
    for key in keys:
        if key not in observed["routes"] or key not in reference["routes"]:
            missing.append(key)
        elif reference["samples"].get(key) is None or observed["samples"].get(key) != reference["samples"][key]:
            different.append(key)
        else:
            exact[observed["routes"][key]] += 1
    return dict(exact=dict(exact), different_samples=different, unmatched=missing)


def forward_results(observed, reference, keys, records):
    def valid_leg(leg):
        return (isinstance(leg, list) and 2 <= len(leg) <= 160
                and all(isinstance(p, list) and len(p) == 3
                        and all(type(x) in (float, int) and math.isfinite(x) for x in p) for p in leg))

    counts = Counter()
    for key in keys:
        sample = reference["samples"].get(key)
        if sample is None or sample != observed["samples"].get(key):
            counts["unresolved"] += 1
            continue
        if observed["routes"].get(key) == "complete":
            counts["direct_complete"] += 1
            continue
        matches = [r for r in records if (r.get("target"), r.get("origin"), r.get("direction"), r.get("state"))
                   == (key[0], key[2], key[3], key[4])]
        row = matches[0] if len(matches) == 1 else {}
        first, second = row.get("first"), row.get("second")
        clear = (observed["routes"].get(key) == "partial" and row.get("status") == "clear_legs"
                 and row.get("agent_type") == -334000983 and row.get("direct") is False
                 and row.get("at_target") is True and row.get("obstruction", "") is None
                 and row.get("start") == list(sample[:3]) and row.get("end") == list(sample[3:6])
                 and valid_leg(first) and valid_leg(second) and len(first) + len(second) <= 161
                 and math.dist(first[0], row["start"]) <= .001 and math.dist(second[-1], row["end"]) <= .001
                 and math.dist(first[-1], second[0]) <= .001)
        counts["clear_legs" if clear else "unresolved"] += 1
    return dict(counts)


def controls(work):
    frozen = replay(work)
    if frozen["issues"]:
        raise ValueError(frozen["issues"])
    stock, filled = (navigation_capture(saved_attempt(work, "cross02", provider), capture)
                     for provider in ("Stock", "Pathing"))
    changes = frozen["comparisons"]["cross02"]["filled_to_disabled"]
    keys = {row["key"] for group in (changes["gains"], changes["losses"], frozen["recoveries"],
                                     frozen["protected"]) for row in group}
    origins = {k[2] for k in keys}
    nearby = [k for k, status in filled["routes"].items() if k[1] == "spawn" and k[3] == "forward"
              and k[2] in origins and status == stock["routes"].get(k) == "complete"
              and (sample := filled["samples"][k]) is not None and stock["samples"].get(k) == sample
              and math.dist(sample[:3], sample[3:6]) < 110]
    pairs = sorted({(k[0], k[2]) for k in keys.union(nearby)})
    groups = {name: [row["key"] for row in frozen[name]] for name in ("recoveries", "protected")}
    groups["disabled_gains"] = [row["key"] for row in changes["gains"]]
    groups["disabled_losses"] = [row["key"] for row in changes["losses"]]
    groups["nearby"] = nearby
    return [dict(target=t, origin=o) for t, o in pairs], filled, groups


def main():
    parser = argparse.ArgumentParser(description="Select Interchange controls or check a focused replay against the original fill.")
    parser.add_argument("work", type=Path)
    parser.add_argument("--attempt", type=Path)
    parser.add_argument("--check", type=Path, help="Require the exact frozen request list before launching")
    parser.add_argument("--full", action="store_true", help="Check direct results from a full cold survey")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if bool(args.candidate) != bool(args.sha256) or args.candidate and not args.attempt:
        parser.error("Provide --attempt, --candidate and --sha256 together for a trial")
    pairs, filled, groups = controls(args.work)
    if args.check and json.loads(args.check.read_text(encoding="utf-8-sig")) != pairs:
        parser.error("Focused requests differ from the frozen Interchange controls")
    if args.attempt is None:
        print(json.dumps(pairs))
        return 0
    candidate = load_candidate(args.candidate, args.sha256) if args.candidate else None
    trial = navigation_capture(args.attempt, capture, screening=not args.full, candidate=candidate)
    if not trial["valid"] or trial["map"] != "Interchange" or not args.full and trial["focus"] != pairs:
        parser.error(f"Unverified or different screen: {trial['reason']} {trial.get('missing', [])}")
    result = {name: score(trial, filled, keys) for name, keys in groups.items()}
    unresolved = any(group["different_samples"] or group["unmatched"] for group in result.values())
    if not args.full:
        with (args.attempt / "scan.jsonl").open(encoding="utf-8-sig") as src:
            records = [row for row in map(json.loads, src) if row["kind"] == "forward_legs"]
        result["forward_checks"] = forward_results(trial, filled, groups["recoveries"], records)
    print(json.dumps(result, allow_nan=False))
    return int(unresolved)


if __name__ == "__main__":
    raise SystemExit(main())
