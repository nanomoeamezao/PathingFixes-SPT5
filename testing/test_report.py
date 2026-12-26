import unittest

from catalog import quests_for_map
from report import bot_trial, compare, confirmed_exit, evaluate, gameplay, scored_walk


def fixture(variant="Reference", status="partial", origin=0):
    base = dict(run=variant, map="factory4_day", world=1, mode="Walk", variant=variant, build="48982")
    rows = [dict(kind="world", map_actual="Factory4_day", empty=True, player=True, registered=1, alive=1),
            dict(kind="mesh", status="settled", ticks=5),
            dict(kind="target", target="gate", type="exit", state="Ready", late=True, x=10, y=0, z=0),
            dict(kind="path", target="gate", state="Ready", origin="A", direction="forward",
                 anchor=[origin, 0, 0], status=status, distance_short=1),
            dict(kind="complete", roster_ok=True, world_verified=True, settled=True, ticks=35,
                 targets=1, paths=1, walks=0, truncated=False)]
    return [dict(row, **base, seq=i) for i, row in enumerate(rows, 1)]


class NavigationEvidence(unittest.TestCase):
    def test_controlled_departure_and_reused_id_are_separate(self):
        meta = dict(run="a", map="Sandbox", world=1)
        bot = dict(id=1, role="pmcBEAR", members=1, ghost=False, gained=0, leader=True, pending=False,
                   brain="Rat", archetype="Cautious", active=True, combat=False, layer="OrbitBrainLayer", category="Exfil")
        rows = [("ready", {}), ("bot", bot), ("bot_trial_start", dict(Id=1)),
                ("depart", dict(id=1, target="Gate", forced=False, rescued=False, extraction_timeout=False,
                                trigger_inside=True, eligible=True)),
                ("leave", dict(id=1, target="Gate", alive=True)),
                ("bot_trial", dict(status="extracted", id=1, target="exit:Gate@1,2,3", leave=True, removed=True,
                                   trigger_inside=True, checkpoints=3, required_checkpoints=3, walked_distance=5)),
                ("removed", dict(id=1, target="Gate", roster_absent=True)),
                ("bot", dict(bot, role="assault", gained=4)), ("disposed", {})]
        def summarize():
            return gameplay(meta, (dict(meta, kind=kind, data=data) for kind, data in rows))
        result = summarize()
        self.assertEqual(result["exits"], 0)
        self.assertEqual(result["trial"], "extracted")
        self.assertEqual(result["observed_bots"]["other"], 1)
        self.assertNotIn("inventory_increase", result["observed_bots"])
        rows[6][1]["id"] = 2
        self.assertEqual(summarize()["trial"], "unverified-extraction")

    def test_extract_trial_requires_a_verified_physical_walk_on_the_same_route(self):
        rows = fixture("Candidate", "complete")
        route = rows[3]
        route.update(type="exit", state="RegularMode", target="exit:Gate", corners=[[0, 0, 0], [10, 0, 0]])
        rows[2].update(target=route["target"], state=route["state"])
        self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "A")
        rows.insert(4, dict(route, seq=5, kind="walk", status="arrived", teleported=False, removed=False,
                            same_floor=True, interaction_range=True, start_inside=False, trigger_inside=True, intermediates=4,
                            walked_distance=10, extraction_timeout=False, rescued=False))
        rows[-1].update(seq=6, walks=1)
        self.assertEqual(bot_trial(rows, "exit:Gate", "A")["corners"][-1], dict(x=10, y=0, z=0))
        self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "B")
        for start in (True, None):
            rows[4]["start_inside"] = start
            self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "A")
            self.assertFalse(scored_walk(rows[4]))
        rows[4]["start_inside"] = False
        rows[4]["rescued"] = True
        self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "A")

    def test_exit_trial_preserves_corners_and_replays_only_recorded_floor_adjustments(self):
        rows = fixture("Candidate", "complete")
        route = rows[3]
        route.update(type="exit", state="RegularMode", target="exit:Gate", corners=[[0, 0, 0], [3, 0, 0], [6, 0, 0]])
        rows[2].update(target=route["target"], state=route["state"])
        floor = dict(route, seq=5, kind="walk_floor", point=[4.5, 0, 0], floor=[4.5, .7, 0])
        del floor["state"]
        rows.insert(4, floor)
        rows.insert(5, dict(route, seq=6, kind="walk", status="arrived", teleported=False, removed=False,
                            same_floor=True, interaction_range=True, start_inside=False, trigger_inside=True,
                            intermediates=3, walked_distance=6.4, extraction_timeout=False, rescued=False))
        rows[-1].update(seq=7, walks=1)
        expected = [dict(x=x, y=y, z=0) for x, y in ((0, 0), (3, 0), (4.5, .7), (6, 0))]
        self.assertEqual(bot_trial(rows, "exit:Gate", "A")["corners"], expected)
        for bad in ([4.5, 2, 0], [4.5, .7, .5], [4.5, float("nan"), 0]):
            floor["floor"] = bad
            self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "A")
        floor.update(point=[6, 0, 0], floor=[6, .7, 0])
        self.assertRaises(ValueError, bot_trial, rows, "exit:Gate", "A")

    def test_trial_can_replay_the_measured_walk_but_rejects_gaps_and_unrelated_footsteps(self):
        rows = fixture("Candidate", "complete")
        route = rows[3]
        route.update(type="exit", state="RegularMode", target="exit:Gate", corners=[[0, 0, 0], [5, 0, 0]])
        rows[2].update(target=route["target"], state=route["state"])
        rows[4:4] = [
            dict(route, seq=5, kind="walk_start", checkpoints=3, at=[0, 0, 0]),
            dict(route, seq=6, kind="walk_point", checkpoint=0, at=[1.6, .5, 0]),
            dict(route, seq=7, kind="walk_point", checkpoint=1, at=[3.2, .4, 0]),
            dict(route, seq=8, kind="walk", status="arrived", teleported=False, removed=False, same_floor=True,
                 interaction_range=True, start_inside=False, trigger_inside=True, intermediates=2, at=[4.9, 0, 0],
                 walked_distance=5.1, extraction_timeout=False, rescued=False)]
        rows[-1].update(seq=9, walks=1)
        replay = bot_trial(rows, "exit:Gate", "A", measured=True)
        self.assertEqual([list(p.values()) for p in replay["corners"]], [r["at"] for r in rows[4:8]])
        for change in ({"checkpoint": 0}, {"origin": "B"}, {"at": [5, 8, 0]}, {"at": [3, float("nan"), 0]}):
            bad = [*rows[:6], rows[6] | change, *rows[7:]]
            self.assertRaises(ValueError, bot_trial, bad, "exit:Gate", "A", measured=True)

    def test_gameplay_requires_same_bot_and_matching_leave(self):
        meta = dict(run="a", map="Woods", world=1)
        bot = dict(id=1, role="pmcUSEC", members=2, ghost=False, gained=0, leader=True, pending=False,
                   brain="Rat", archetype="Cautious", active=True, combat=False, layer="OrbitBrainLayer", category="Exfil")
        events = []
        def emit(kind, **fields):
            events.append(dict(meta, kind=kind, data=fields))
        emit("ready")
        emit("bot", **bot)
        emit("bot", **dict(bot, layer="SAIN : Squad Layer", combat=True, active=False))
        emit("bot", **bot)
        emit("depart", id=1, target="Gate", forced=False, rescued=False, extraction_timeout=False,
             trigger_inside=True, eligible=True)
        emit("leave", id=1, target="Gate", alive=True)
        emit("removed", id=1, target="Gate", roster_absent=True)
        emit("disposed")
        result = gameplay(meta, events)
        self.assertEqual(result["observed_bots"]["resumed_objective"], 1)
        self.assertEqual(result["observed_bots"]["squad_resumed_objective"], 1)
        self.assertEqual(result["ownership_samples"], {"SAIN : Squad Layer": 1})
        events[2]["data"].update(active=True, ghost=True)
        conflict = gameplay(meta, events)
        self.assertEqual(conflict["ownership_samples"]["orbit_active_during_sain"], 1)
        self.assertEqual(conflict["observed_bots"]["ghost_during_sain"], 1)
        self.assertNotIn("resumed_objective", conflict["observed_bots"])
        events[2]["data"].update(active=False, ghost=False)
        self.assertEqual(result["exits"], 1)
        events[-2]["data"]["roster_absent"] = False
        self.assertEqual(gameplay(meta, events)["exits"], 0)
        events[-2]["data"]["roster_absent"] = True
        events[-2]["data"]["id"] = 2
        self.assertEqual(gameplay(meta, events)["exits"], 0)
        events[-1]["world"] = 2
        self.assertRaises(ValueError, gameplay, meta, events)

    def test_scored_walk_requires_real_travel(self):
        arrived = dict(status="arrived", same_floor=True, interaction_range=True, trigger_inside=True,
                       teleported=False, rescued=False, removed=False, extraction_timeout=False,
                       intermediates=3, walked_distance=5.1, type="exit", direction="forward", start_inside=False)
        self.assertTrue(scored_walk(arrived))
        reverse = dict(arrived, direction="reverse", trigger_inside=None, start_inside=True)
        self.assertTrue(scored_walk(reverse))
        self.assertFalse(scored_walk(dict(reverse, start_inside=False)))
        for key in ("teleported", "rescued", "removed", "extraction_timeout"):
            self.assertFalse(scored_walk(dict(arrived, **{key: True})))
        for key in ("same_floor", "interaction_range", "trigger_inside", "intermediates", "walked_distance"):
            self.assertFalse(scored_walk(dict(arrived, **{key: False})))
        self.assertFalse(scored_walk({"status": "complete"}))

    def test_removal_outside_or_wrong_exit_cannot_pass(self):
        left = dict(eligible=True, trigger_inside=True, leave_success=True, removed=True,
                    target="Gate", leave_target="Gate", forced=False, extraction_timeout=False, rescued=False)
        self.assertTrue(confirmed_exit(left))
        for change in (dict(trigger_inside=False), dict(leave_target="Cellars"), dict(forced=True),
                       dict(leave_success=False), dict(extraction_timeout=True), dict(eligible=False)):
            self.assertFalse(confirmed_exit(left | change))

    def test_world_and_roster_guards(self):
        for key, value in (("ticks", 5), ("roster_ok", False), ("settled", False), ("paths", 2)):
            rows = fixture()
            rows[-1][key] = value
            self.assertFalse(evaluate(rows)["valid"])
        for key, value in (("run", "stale"), ("world", 2), ("seq", 9)):
            rows = fixture()
            rows[2][key] = value
            self.assertFalse(evaluate(rows)["valid"])
        self.assertFalse(evaluate(fixture()[:-1])["valid"])
        self.assertFalse(evaluate([dict(kind="unavailable", map="labyrinth", reason="transition")])["valid"])

    def test_late_target_and_only_matching_routes_compare(self):
        ref = evaluate(fixture())
        self.assertEqual(ref["late"], 1)
        self.assertEqual(ref["paths"], {"partial": 1})
        candidate = evaluate(fixture("Candidate", "blocked"))
        self.assertEqual(candidate["paths"], {"blocked": 1})
        self.assertEqual(compare(ref, candidate), {"partial -> blocked": 1})
        self.assertEqual(compare(ref, candidate | {"location_services": "different"}), {})
        self.assertEqual(compare(ref, candidate | {"chance_extracts": "forced"}), {})
        self.assertEqual(compare(ref | {"chance_extracts": "forced"}, candidate | {"chance_extracts": "forced"}),
                         {"partial -> blocked": 1})
        self.assertEqual(compare(dict(ref, stack="PathingFixes"), dict(candidate, stack="Orbit")), {})
        self.assertEqual(compare(ref, evaluate(fixture("Candidate", "complete", origin=5))), {})
        for field, value in (("operatable", False), ("switches", ["power:Open"]), ("key_template", "key")):
            changed = fixture("Candidate", "complete")
            changed[2][field] = value
            self.assertEqual(compare(ref, evaluate(changed)), {})
        rows = fixture("Candidate", "complete")
        rows[3]["state"] = "Open"
        self.assertEqual(compare(ref, evaluate(rows)), {})
        rows = fixture()
        rows[4:4] = [dict(rows[2], state="Open", seq=5), dict(rows[3], state="Open", status="complete", seq=6)]
        rows[-1].update(paths=2, seq=7)
        self.assertEqual(evaluate(rows)["paths"], {"partial": 1, "complete": 1})

    def test_automatic_entry_needs_matching_endpoints(self):
        baseline = fixture("Reference", "complete")
        candidate = fixture("Candidate", "complete")
        for rows in (baseline, candidate):
            rows[3].update(origin="approach:spawn:A", end=[10, 0, 0])
        self.assertEqual(compare(evaluate(baseline), evaluate(candidate)), {"complete -> complete": 1})
        candidate[3]["end"][2] = 3
        self.assertEqual(compare(evaluate(baseline), evaluate(candidate)), {})

    def test_mod_quest_with_nested_zone_and_find_item(self):
        quests = {"addon": {"conditions": {"AvailableForFinish": [
            {"id": "a", "counter": {"conditions": [{"conditionType": "Location", "target": ["Factory4_Day"]},
                                                   {"conditionType": "InZone", "zoneIds": ["workshop"]}]}},
            {"id": "b", "conditionType": "FindItem", "target": ["key", "cash"]}]}}}
        rows = list(quests_for_map(quests, {"key"}, {"Id": "factory4_day", "_Id": "factory"}))
        self.assertEqual([r["name"] for r in rows], ["workshop", "key"])
        other = list(quests_for_map(quests, {"key"}, {"Id": "Woods", "_Id": "woods"}))
        self.assertEqual([r["name"] for r in other], ["key"])

    def test_door_rechecks_require_observed_open_and_preserve_original_block(self):
        rows = fixture(status="blocked")
        rows[4:4] = [dict(rows[2], kind="door_interaction", seq=5, before="Shut", state="Open", status="opened"),
                     dict(rows[3], after_door=True, status="complete", seq=6)]
        rows[-1].update(paths=2, seq=7)
        result = evaluate(rows)
        self.assertEqual(result["paths"], {"blocked": 1, "complete": 1})
        self.assertEqual(result["after_door"], {"blocked -> complete": 1})
        rows[4]["status"] = "requested"
        self.assertFalse(evaluate(rows)["valid"])
