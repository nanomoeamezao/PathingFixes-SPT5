import argparse
from datetime import datetime
from itertools import combinations
import json
from pathlib import Path
import re


APPLICATION_EVENTS = ("MatchingCompleted", "LocationLoaded", "GameCreated", "GamePooled", "GameStarted")
APPLICATION_LINE = re.compile(r"^([^|]+)\|[^|]*\|[^|]*\|application\|(" + "|".join(APPLICATION_EVENTS) + "):")
STARTUP_END_MARKERS = (
    "Raid scan-complete",
    "Results leave", "Results disposed", "Results screen MainMenu", "Results menu-ready",
    "Results quit-from-menu", "Done complete",
)
DRIVER_EVENTS = ("Menu accepted", "Entry menu", "Entry play", "Entry raid-ready", *STARTUP_END_MARKERS)


def timestamp(value, *, local=False, zone=None):
    if not isinstance(value, str):
        return None
    try:
        time = datetime.fromisoformat(value)
    except ValueError:
        return None
    if time.tzinfo is not None:
        return time
    if local:
        return time.replace(tzinfo=zone) if zone is not None else time.astimezone()
    return None


def driver_events(lines):
    for line in lines:
        time, _, action = line.strip().partition(" ")
        for event in DRIVER_EVENTS:
            if action == event or action.startswith(event + " "):
                yield event, timestamp(time)
                break


def application_events(lines, zone):
    for line in lines:
        match = APPLICATION_LINE.match(line)
        if match:
            time, event = match.groups()
            yield event, timestamp(time, local=True, zone=zone)


def unique_events(events):
    times = {}
    for name, time in events:
        times[name] = time if name not in times else None
    return times


def ordered_events(times, names):
    present = [name for name in names if times.get(name) is not None]
    invalid = set()
    for first, last in combinations(present, 2):
        if times[first] > times[last]:
            invalid.update((first, last))
    return {name: times[name] for name in present if name not in invalid}


def start_window(driver):
    start = driver.get("Entry raid-ready") or driver.get("Entry play") or driver.get("Menu accepted")
    later = (driver.get(event) for event in STARTUP_END_MARKERS)
    end = min((time for time in later if time is not None), default=None)
    return start, end


def in_window(events, start, end):
    if start is not None and end is not None:
        for name, time in events:
            if time is not None and start <= time <= end:
                yield name, time


def seconds(start, end, lower=None, upper=None):
    if start is None or end is None or start > end:
        return None
    if (lower is not None and start < lower) or (upper is not None and end > upper):
        return None
    return (end - start).total_seconds()


def walk_times(rows, start, complete):
    result = []
    pending = None
    for row in rows:
        if row.get("kind") not in ("walk_start", "walk"):
            continue
        key = tuple(row.get(field) for field in ("target", "origin", "direction"))
        if row["kind"] == "walk_start":
            if pending is not None:
                result.append(None)
            pending = key, timestamp(row.get("utc"))
        else:
            if pending is not None and pending[0] == key and None not in key and start and complete:
                result.append(seconds(pending[1], timestamp(row.get("utc")), start, complete))
            else:
                result.append(None)
            pending = None
    if pending is not None:
        result.append(None)
    return result


def timings(driver, application, observer, *, scanner=(), application_zone=None):
    recorded = unique_events(driver_events(driver))
    return_event = "Results menu-ready" if "Results menu-ready" in recorded else "Results screen MainMenu"
    driver = ordered_events(recorded, (
        *DRIVER_EVENTS[:6], return_event, "Results quit-from-menu", "Done complete",
    ))
    application = ordered_events(
        unique_events(in_window(application_events(application, application_zone), *start_window(recorded))),
        APPLICATION_EVENTS,
    )
    observer = unique_events((row["kind"], timestamp(row.get("utc"))) for row in observer
                             if row.get("world") == 1 and (row.get("kind") in ("world", "menu")
                             or row.get("kind") == "world_end" and (row.get("data") or {}).get("disposed") is True))
    scanner = list(scanner)
    scan_times = unique_events((row.get("kind"), timestamp(row.get("utc"))) for row in scanner
                               if row.get("kind") in ("world", "complete"))
    events = driver | application
    phases = (
        ("menu_wait", "Menu accepted", "Entry menu"),
        ("pre_entry_wait", "Entry menu", "Entry play"),
        ("entry_flow", "Entry play", "Entry raid-ready"),
        ("matching", "Entry raid-ready", "MatchingCompleted"),
        ("map_load", "MatchingCompleted", "LocationLoaded"),
        ("creation", "LocationLoaded", "GameCreated"),
        ("pooling", "GameCreated", "GamePooled"),
        ("pooled_to_started", "GamePooled", "GameStarted"),
        ("work", "GameStarted", "Raid scan-complete"),
        ("leave_delay", "Raid scan-complete", "Results leave"),
        ("return_to_menu", "Results leave", return_event),
        ("post_menu_wait", return_event, "Results quit-from-menu"),
        ("finish", "Results quit-from-menu", "Done complete"),
    )
    leave = driver.get("Results leave")
    menu_return = driver.get(return_event)
    started = application.get("GameStarted")
    driver_complete = driver.get("Raid scan-complete")
    scan_start, scan_complete = scan_times.get("world"), scan_times.get("complete")
    return {
        "total_seconds": seconds(driver.get("Menu accepted"), driver.get("Done complete")),
        "start_seconds": seconds(driver.get("Entry raid-ready"), started),
        "deployment_seconds": None,
        "return_marker": return_event.removeprefix("Results ") if menu_return is not None else None,
        "phases_seconds": {name: seconds(events.get(start), events.get(end)) for name, start, end in phases},
        "nested_seconds": {
            "observer_world_after_matching": seconds(application.get("MatchingCompleted"), observer.get("world"),
                                                     upper=started),
            "leave_to_disposed": seconds(leave, recorded.get("Results disposed"), upper=menu_return),
            "observer_leave_to_disposed": seconds(leave, observer.get("world_end"), upper=menu_return),
            "observer_return_to_menu": seconds(leave, observer.get("menu"), upper=driver.get("Results quit-from-menu")),
            "scanner_start_after_game_started": seconds(started, scan_start, upper=driver_complete),
            "scanner_work": seconds(scan_start, scan_complete, started, driver_complete),
            "scanner_complete_to_driver": seconds(scan_complete, driver_complete, lower=started),
            "walks": walk_times(scanner, scan_start, scan_complete),
        },
    }


def read_lines(path):
    return path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if path.is_file() else []


def utc_offset(value):
    if not re.fullmatch(r"[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise argparse.ArgumentTypeError("expected a UTC offset such as +03:00")
    return datetime.fromisoformat("2000-01-01T00:00:00" + value).tzinfo


def main():
    parser = argparse.ArgumentParser(description="Measure wall-clock phases in saved raid attempts.")
    parser.add_argument("attempts", nargs="+", type=Path, help="attempt directories containing driver.log")
    parser.add_argument("--logs", type=Path, default=Path(__file__).parent / "runtime" / "Logs",
                        help="directory containing EFT application log sessions")
    parser.add_argument("--application-offset", type=utc_offset,
                        help="offset of archived EFT dates, for example --application-offset=+03:00 (default: local time)")
    args = parser.parse_args()
    sessions = {}
    for path in sorted(args.logs.glob("*/*application_*.log")):
        sessions.setdefault(path.parent, []).extend(read_lines(path))
    sessions = [(lines, list(application_events(lines, args.application_offset))) for lines in sessions.values()]

    results = []
    for attempt in args.attempts:
        driver = read_lines(attempt / "driver.log")
        if not driver:
            parser.error(f"missing driver log in {attempt}")
        window = start_window(unique_events(driver_events(driver)))
        matches = [lines for lines, events in sessions if next(in_window(events, *window), None) is not None]
        result = timings(driver, matches[0] if len(matches) == 1 else (),
                         map(json.loads, read_lines(attempt / "observer.jsonl")),
                         scanner=map(json.loads, read_lines(attempt / "scan.jsonl")),
                         application_zone=args.application_offset)
        results.append(dict(attempt=str(attempt), application_sessions=len(matches), **result))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
