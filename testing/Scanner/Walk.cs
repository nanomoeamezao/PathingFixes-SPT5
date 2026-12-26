using EFT;
using HarmonyLib;
using UnityEngine;

namespace NavScanner;

public sealed partial class Scan
{
    private bool moving, directMove;
    private Vector2 desiredMove;
    private int nativeMoveFrame = -1, hookMoveCalls, directMoveCalls, teleports, walkCount;

    private void HookWalking(Harmony harmony)
    {
        var move = AccessTools.Method(typeof(Player), nameof(Player.Move), [typeof(Vector2)])
            ?? throw new MissingMethodException(nameof(Player), nameof(Player.Move));
        harmony.Patch(move, prefix: new HarmonyMethod(typeof(Scan), nameof(FeedMovement)));
        var teleport = AccessTools.Method(typeof(Player), nameof(Player.Teleport), [typeof(Vector3), typeof(bool)])
            ?? throw new MissingMethodException(nameof(Player), nameof(Player.Teleport));
        harmony.Patch(teleport, postfix: new HarmonyMethod(typeof(Scan), nameof(ObservedTeleport)));
    }

    private static void FeedMovement(Player __instance, ref Vector2 __0)
    {
        if (active is not { moving: true, directMove: false } scan || __instance.Pointer != scan.player?.Pointer) return;
        __0 = scan.desiredMove;
        scan.nativeMoveFrame = Time.frameCount;
        if (__0.sqrMagnitude > .0001f) scan.hookMoveCalls++;
    }

    private static void ObservedTeleport(Player __instance)
    {
        if (active is { moving: true } scan && __instance.Pointer == scan.player?.Pointer)
            scan.teleports++;
    }

    private IEnumerable<int> WalkRoutes()
    {
        if (request.Walks is not { Length: > 0 })
        {
            var control = walkCandidates.LastOrDefault(r => r.Target.Type == "control");
            if (control == null)
            {
                Write("walk", new { target = "control:local", origin = origins[0].Key, direction = "forward",
                    status = "control_unavailable", method = "player", same_floor = false, interaction_range = false,
                    teleported = false, walked_distance = 0, intermediates = 0 });
                walkCount++;
                yield break;
            }
            foreach (var step in WalkRoute(control)) yield return step;
            foreach (var step in WalkExitApproach()) yield return step;
            yield break;
        }

        foreach (var requested in request.Walks)
        {
            var matches = walkCandidates.Where(r => WalkMatches(requested, r))
                .GroupBy(r => r.Target.Key, StringComparer.OrdinalIgnoreCase).Select(group => group.Last()).Take(2).ToArray();
            if (matches.Length != 1)
            {
                Write("walk", new { target = requested.Target, origin = requested.Origin, direction = requested.Direction,
                    status = matches.Length == 0 ? "route_unavailable" : "ambiguous_target", method = "player",
                    same_floor = false, interaction_range = false, teleported = false, walked_distance = 0, intermediates = 0 });
                walkCount++;
                yield return 0;
                continue;
            }
            if (requested.FirstEntry)
            {
                foreach (var step in WalkFirstEntry(matches[0])) yield return step;
                continue;
            }
            foreach (var step in WalkRoute(matches[0], requested.OpenDoor)) yield return step;
        }
    }

    private IEnumerable<int> WalkFirstEntry(Route route)
    {
        var volume = ActiveVolume(route.Target);
        var origin = route.Origin with { Key = "approach:" + route.Origin.Key };
        if (volume != null && route is { Direction: "forward", Status: "complete", PathLength: <= 450f,
            Target: { Type: "exit", State: "RegularMode", Active: true, Requirements.Length: 0, Switches: null } }
            && route.Corners.Length >= 2 && !Inside(volume, route.Corners[0]) && Inside(volume, route.Corners[^1]))
        {
            foreach (var point in WalkingWaypoints(route.Corners, spacing: .25f))
            {
                yield return 0;
                if (!Inside(volume, point) || GroundAnchor(point) is not { } entry || !Inside(volume, entry)
                    || Horizontal(point, entry) > .2f || Horizontal(entry, route.Corners[^1]) < .5f) continue;
                foreach (var leg in Query(route.Target, origin, new Approach(entry, true, entry.y - point.y, true), false))
                {
                    yield return 0;
                    if (leg is not { Status: "complete", Corners.Length: >= 2 } || !Inside(volume, leg.Corners[^1])) continue;
                    RecordPath(leg);
                    foreach (var step in WalkRoute(leg)) yield return step;
                    yield break;
                }
            }
        }
        RecordWalk(route with { Origin = origin }, "no_supported_entry", false, 0, 0, false, false, null, false, player!.Position);
    }

    private IEnumerable<int> WalkExitApproach()
    {
        foreach (var route in walkCandidates.Where(r => r.Target.Type == "exit").OrderBy(r => r.PathLength))
        {
            var volume = ActiveVolume(route.Target);
            if (volume == null || route.Corners.Length < 2 || !Inside(volume, route.Corners[^1])) continue;
            var entry = route.Corners[^1];
            foreach (var point in WalkingWaypoints(route.Corners.Reverse().ToArray()).Take(80))
            {
                yield return 0;
                if (Inside(volume, point))
                {
                    entry = point;
                    continue;
                }
                if (Vector3.Distance(point, volume.ClosestPoint(point)) < 7f) continue;
                var start = GroundAnchor(point);
                var end = GroundAnchor(entry);
                if (!start.HasValue || !end.HasValue || Inside(volume, start.Value) || !Inside(volume, end.Value)) break;
                var origin = new Origin("approach:" + route.Origin.Key, start.Value, start);
                foreach (var leg in Query(route.Target, origin, new Approach(end.Value, true, 0f, true), false))
                {
                    yield return 0;
                    if (leg is not { Status: "complete", PathLength: >= 5f and <= 16f }) continue;
                    RecordPath(leg);
                    foreach (var step in WalkRoute(leg)) yield return step;
                    yield break;
                }
                break;
            }
        }
    }

    private IEnumerable<int> WalkRoute(Route route, bool openDoor = false)
    {
        var local = player!;
        nativeMoveFrame = -1;
        teleports = hookMoveCalls = directMoveCalls = 0;
        if (route.Start is not { } start || route.End is not { } end || route.Corners.Length < 2
            || request.Focus != null && route.Status is not ("complete" or "clear_legs")
            || route.Status is not ("complete" or "partial" or "approach_only" or "clear_legs")
            || route.Direction == "reverse" && !route.TargetReachedByMesh || !GroundSupported(start))
        {
            RecordWalk(route, "unsafe_or_unavailable_route", false, 0, 0, false, false, null, false, local.Position);
            yield break;
        }

        foreach (var step in CaptureHazards()) yield return step;
        foreach (var check in PathObstructions(start, route.Corners, route.Target))
        {
            if (check is { } obstruction)
            {
                RecordWalk(route, obstruction.Kind, false, 0, 0, false, false, null, false, local.Position,
                    currentObstruction: obstruction.Name);
                yield break;
            }
            yield return 0;
        }
        var waypoints = new List<Vector3>();
        foreach (var point in WalkingWaypoints(route.Corners, route))
        {
            waypoints.Add(point);
            if ((waypoints.Count & 15) == 0) yield return 0;
        }
        if (waypoints.Count < 2)
        {
            RecordWalk(route, "route_too_short", false, 0, 0, false, false, null, false, local.Position);
            yield break;
        }
        if (FindDanger(start) is { } startHazard)
        {
            RecordWalk(route, "hazard", false, 0, 0, false, false, null, false, local.Position,
                currentObstruction: startHazard);
            yield break;
        }
        bool staged = Vector3.Distance(start, local.Position) > .75f;
        if (staged)
        {
            var stageDeadline = Environment.TickCount64 + 3000;
            local.Teleport(start);
            Write("stage", new { target = route.Target.Key, origin = route.Origin.Key, route.Direction, at = Point(start) });
            yield return 1;
            while (Environment.TickCount64 < stageDeadline
                && (Vector3.Distance(start, local.Position) > .75f || local.MovementContext.IsGrounded != true))
                yield return 1;
        }
        if (Vector3.Distance(start, local.Position) > .85f || !local.MovementContext.IsGrounded || FindDanger(local.Position) != null)
        {
            RecordWalk(route, "start_unverified", staged, 0, 0, false, false, null, false, local.Position);
            yield break;
        }

        var previous = local.Position;
        bool? startedInside = route.Target.Type is "exit" or "quest_trigger"
            ? ActiveVolume(route.Target) is { } initial && Inside(initial, previous) : null;
        if (route.Direction == "reverse" && startedInside == false)
        {
            RecordWalk(route, "outside_start_volume", staged, 0, 0, false, false, null, false, previous, false);
            yield break;
        }
        if (route.Direction == "forward" && route.Target.Type == "exit" && startedInside == true)
        {
            RecordWalk(route, "already_inside", staged, 0, 0, false, false, true, false, previous, true);
            yield break;
        }
        var moved = 0f;
        var passed = 0;
        var progress = float.PositiveInfinity;
        var walkStarted = Environment.TickCount64;
        var lastProgress = walkStarted;
        var deadline = walkStarted + (long)Math.Clamp((route.PathLength ?? 0f) * 750f, 90000f, 270000f);
        var lastFrameAt = walkStarted;
        int next = 0;
        desiredMove = Vector2.zero;
        moving = true;
        Write("walk_start", new { target = route.Target.Key, origin = route.Origin.Key, route.Direction,
            route.Target.State, staged, at = Point(previous), checkpoints = waypoints.Count });
        var status = "timeout";
        string? currentObstruction = null;
        while (Environment.TickCount64 < deadline)
        {
            var now = Environment.TickCount64;
            var at = local.Position;
            var displacement = Vector3.Distance(previous, at);
            if (teleports != 0 || displacement > Math.Clamp((now - lastFrameAt) * .007f + .5f, .8f, 2.4f))
            {
                status = "discontinuity";
                break;
            }
            var crossed = WalkHazard(previous, at);
            if (crossed.HasValue)
            {
                status = crossed.Value.Kind;
                currentObstruction = crossed.Value.Name;
                break;
            }
            moved += displacement;
            previous = at;
            lastFrameAt = now;
            var waypoint = waypoints[next];
            var horizontal = Horizontal(at, waypoint);
            bool needsEntry = next == waypoints.Count - 1 && route.Direction == "forward" && route.Target.Type == "exit"
                && route.Status == "complete" && ActiveVolume(route.Target) is { } trigger && !Inside(trigger, at);
            if (horizontal <= (needsEntry ? .08f : .55f) && Math.Abs(at.y - waypoint.y) <= FloorTolerance)
            {
                if (next == waypoints.Count - 1)
                {
                    status = route.Status is "complete" or "clear_legs" ? "arrived" : "stopped_short";
                    break;
                }
                passed++;
                Write("walk_point", new { target = route.Target.Key, origin = route.Origin.Key, route.Direction,
                    checkpoint = next, at = Point(at), walked_distance = moved });
                waypoint = waypoints[++next];
                progress = float.PositiveInfinity;
            }
            var remaining = Vector3.Distance(at, waypoint);
            if (remaining + .15f < progress)
            {
                progress = remaining;
                lastProgress = now;
            }
            if (now - lastProgress > 4500)
            {
                status = "stuck";
                break;
            }
            var forward = new Vector3(waypoint.x - at.x, 0, waypoint.z - at.z);
            var lookAhead = at + forward.normalized * Math.Min(.5f, forward.magnitude);
            var ahead = WalkHazard(at, lookAhead);
            if (ahead.HasValue)
            {
                status = ahead.Value.Kind;
                currentObstruction = ahead.Value.Name;
                break;
            }
            var slope = (waypoint.y - at.y) * (.5f / Mathf.Max(.5f, forward.magnitude));
            if (!GroundSupported(lookAhead) && !GroundSupported(lookAhead + Vector3.up * Mathf.Clamp(slope, -.35f, .35f)))
            {
                status = "unsupported_floor";
                break;
            }
            var flat = forward.normalized;
            var relative = Quaternion.Euler(0, 0, local.Rotation.x) * new Vector2(flat.x, flat.z);
            desiredMove = new Vector2(relative.x, relative.y);
            if (nativeMoveFrame != Time.frameCount && desiredMove.sqrMagnitude > .0001f)
            {
                directMove = true;
                try
                {
                    local.Move(desiredMove);
                    directMoveCalls++;
                }
                finally { directMove = false; }
            }
            yield return 1;
        }
        var discontinuity = status == "discontinuity";
        StopMotion();
        var final = local.Position;
        bool sameFloor = Math.Abs(final.y - end.y) <= FloorTolerance && local.MovementContext.IsGrounded;
        var inside = route.Direction == "forward" && route.Target.Type is ("exit" or "quest_trigger")
            ? ActiveVolume(route.Target) is { } volume && Inside(volume, final) : (bool?)null;
        bool inRange = inside ?? InInteractionRange(route, final);
        if (status == "arrived" && (!sameFloor || !inRange || passed == 0 || moved < 1f
            || hookMoveCalls + directMoveCalls == 0))
            status = !sameFloor ? "wrong_floor" : !inRange ? "outside_interaction_range" : "insufficient_motion";
        RecordWalk(route, status, staged, moved, passed, sameFloor, inRange, inside, discontinuity, final,
            startedInside, currentObstruction);
        if (openDoor)
            foreach (var step in OpenWalkDoor(route, status == "arrived")) yield return step;
    }

    private Obstruction? WalkHazard(Vector3 from, Vector3 to)
    {
        foreach (var check in HazardChecks(from, to))
            if (check.HasValue) return check;
        return null;
    }

    private IEnumerable<Vector3> WalkingWaypoints(Vector3[] corners, Route? walk = null, float spacing = 1.8f)
    {
        for (var index = 1; index < corners.Length; index++)
        {
            var from = corners[index - 1];
            var end = corners[index];
            var subdivisions = Math.Clamp((int)MathF.Ceiling(Vector3.Distance(from, end) / spacing), 1, 200);
            for (var step = 1; step <= subdivisions; step++)
            {
                var point = Vector3.Lerp(from, end, (float)step / subdivisions);
                if (walk != null && step < subdivisions
                    && Physics.Raycast(point + Vector3.up * 1.25f, Vector3.down, out var floor, 2.5f,
                        player!.MovementContext.GroundMask | standableExtraMask, QueryTriggerInteraction.Ignore)
                    && floor.normal.y >= .7071f && Math.Abs(floor.point.y - point.y) > FloorTolerance * .5f
                    && GroundAnchor(floor.point) is { } anchor && Horizontal(point, anchor) <= .2f)
                {
                    Write("walk_floor", new { target = walk.Target.Key, origin = walk.Origin.Key, walk.Direction,
                        point = Point(point), floor = Point(floor.point) });
                    point.y = floor.point.y;
                }
                yield return point;
            }
        }
    }

    private bool InInteractionRange(Route route, Vector3 position)
    {
        if (route.Direction == "reverse" || route.Target.Type is "spawn" or "control")
            return route.End.HasValue && Horizontal(route.End.Value, position) <= .65f;
        var target = route.Target;
        if (target.Type is "door" or "switch")
            return target.Interactive != null && InReach(target.Interactive, position);
        var at = target.Interactive != null
            ? target.Interactive.GetInteractionParameters(position).InteractionPosition : target.Position;
        return Horizontal(position, at) <= InteractionReach && VisibleInteraction(position, at, target);
    }

    private void StopMotion()
    {
        if (!moving) return;
        moving = false;
        if (player != null && player.HealthController?.IsAlive == true)
            player.Move(Vector2.zero);
    }

    private void RecordWalk(Route route, string status, bool staged, float distance, int intermediates,
        bool sameFloor, bool inRange, bool? inside, bool teleported, Vector3 final, bool? startedInside = null,
        string? currentObstruction = null)
    {
        walkCount++;
        Write("walk", new { target = route.Target.Key, route.Target.Type, route.Target.State, origin = route.Origin.Key,
            route.Direction, status, path_status = route.Status, walked_distance = distance, intermediates,
            teleported, staged, same_floor = sameFloor, interaction_range = inRange, trigger_inside = inside, start_inside = startedInside,
            method = "player", rescued = false, removed = false, extraction_timeout = false,
            movement_calls = hookMoveCalls + directMoveCalls, hook_move_calls = hookMoveCalls, direct_move_calls = directMoveCalls,
            obstruction = currentObstruction ?? route.Obstruction, at = Point(final) });
    }
}
