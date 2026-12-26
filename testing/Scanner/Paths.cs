using EFT.Interactive;
using UnityEngine;
using UnityEngine.AI;

namespace NavScanner;

public sealed partial class Scan
{
    private const float FloorTolerance = .65f;
    private const float InteractionReach = 1.45f;
    private const float ExitApproachLimit = 30f;
    private const int CornerLimit = 160;
    private readonly List<Origin> origins = [];
    private readonly List<Route> walkCandidates = [];
    private NavMeshPath query = null!;
    private int pathCount;
    private Target? calibration;

    private sealed record Origin(string Key, Vector3 Position, Vector3? Ground);
    private readonly record struct Approach(Vector3 Position, bool AtTarget, float FloorDelta, bool Supported);
    private sealed record Route(Target Target, Origin Origin, string Direction, string Status, string? NavStatus,
        Vector3? Start, Vector3? End, Vector3[] Corners, float? DistanceShort, float? FloorDelta,
        string? Obstruction, bool TargetReachedByMesh, float? PathLength, bool AtTarget = false);

    private int ReadAgentType()
    {
        var api = Type.GetType("PathingFixes.PathingApi, PathingFixes");
        if (api?.GetProperty("NavAgentType")?.GetValue(null) is int configured) return configured;
        var largest = -1f;
        var type = 0;
        foreach (var mesh in Resources.FindObjectsOfTypeAll<NavMeshData>())
        {
            if (mesh == null) continue;
            var extent = mesh.sourceBounds.size;
            var area = extent.x * extent.z;
            if (area <= largest) continue;
            largest = area;
            type = mesh.buildSettings.agentTypeID;
        }
        return type;
    }

    private IEnumerable<int> SelectOrigins()
    {
        query = new NavMeshPath();
        var spawn = targets["spawn:player"];
        origins.Add(new Origin(spawn.Key, spawn.Position, GroundAnchor(spawn.Position)));
        var markers = targets.Values.Where(t => t.Type == "spawn" && t.Key != spawn.Key && t.Active)
            .OrderBy(t => t.Key, StringComparer.Ordinal).ToArray();
        foreach (var key in request.Focus?.Select(pair => pair.Origin).Distinct() ?? [])
        {
            if (markers.SingleOrDefault(t => t.Key == key) is { } marker) AddOrigin(marker);
            else Write("input_issue", new { reason = "missing_focus_origin", origin = key });
            yield return 0;
        }
        foreach (var requested in request.Walks ?? [])
        {
            var matching = markers.Where(t => Match(t, requested.Origin)).Take(2).ToArray();
            if (matching.Length == 1 && origins.All(o => o.Key != matching[0].Key))
                AddOrigin(matching[0]);
            yield return 0;
        }
        var catalogAnchors = markers.Where(t => t.Source == "catalog").ToArray();
        var seeds = catalogAnchors.Length != 0 ? catalogAnchors : markers;
        var paired = false;
        var usableStarts = 0;
        foreach (var first in seeds)
        {
            var start = GroundAnchor(first.Position);
            yield return 0;
            if (!start.HasValue) continue;
            if (++usableStarts > 16) break;
            foreach (var marker in seeds.OrderByDescending(t => (t.Position - first.Position).sqrMagnitude))
            {
                if (Horizontal(first.Position, marker.Position) < 12f) continue;
                var ground = GroundAnchor(marker.Position);
                if (ground.HasValue && Calculate(start.Value, ground.Value)
                    && query.status == NavMeshPathStatus.PathComplete)
                {
                    if (origins.All(o => o.Key != first.Key))
                        origins.Add(new Origin(first.Key, first.Position, start));
                    if (origins.All(o => o.Key != marker.Key))
                        origins.Add(new Origin(marker.Key, marker.Position, ground));
                    paired = true;
                    break;
                }
                yield return 0;
            }
            if (paired) break;
        }
        if (!paired) Write("input_issue", new { reason = "no_connected_catalogue_pair" });
        else if (!(request.Walks ?? []).Any(w => EqualsIgnoreCase(w.Origin, spawn.Key)))
            origins.RemoveAt(0);

        foreach (var origin in origins)
        {
            Write("origin", new { origin = origin.Key, at = Point(origin.Position),
                ground = origin.Ground.HasValue ? Point(origin.Ground.Value) : null,
                status = origin.Ground.HasValue ? "ready" : "missing_floor" });
            yield return 0;
        }

        if (request.Mode != "Walk" || request.Walks is { Length: > 0 } || origins[0].Ground is not { } from)
            yield break;
        for (var index = 0; index < 16; index++)
        {
            var angle = index * Mathf.PI / 8;
            var position = from + new Vector3(Mathf.Cos(angle), 0, Mathf.Sin(angle)) * 4f;
            var ground = GroundAnchor(position);
            if (!ground.HasValue || Mathf.Abs(ground.Value.y - from.y) > FloorTolerance
                || Horizontal(ground.Value, from) < 3f) continue;
            var control = new Target("control:local", "control", "Calibration walk", ground.Value, "present");
            foreach (var route in Query(control, origins[0], new Approach(ground.Value, true, 0f, true), false))
            {
                if (route is { Status: "complete", PathLength: >= 3f and < 8f })
                {
                    calibration = control;
                    Register(control, false);
                    yield break;
                }
                yield return 0;
            }
        }
    }

    private void AddOrigin(Target marker) =>
        origins.Add(new Origin(marker.Key, marker.Position, GroundAnchor(marker.Position)));

    private IEnumerable<int> ProbeTargets()
    {
        QueueDoorRechecks();
        foreach (var target in pending)
        {
            if (request.Focus != null && !request.Focus.Any(pair => pair.Target == target.Key)) continue;
            var probes = new List<Approach>(4);
            var wrongFloor = false;
            if (target.Active && target.Interactive == null)
            {
                foreach (var attempt in ProbeApproaches(target, target.Position))
                {
                    if (attempt.HasValue) Collect(attempt.Value, probes, ref wrongFloor);
                    yield return 0;
                }
            }
            if (target.Type == "exit" && !probes.Any(p => p.AtTarget))
                foreach (var step in MeasureExitGap(target)) yield return step;
            foreach (var origin in origins)
            {
                if (request.Focus != null && !request.Focus.Contains(new FocusPair(target.Key, origin.Key))) continue;
                if (!target.Active || !origin.Ground.HasValue)
                {
                    var status = !target.Active ? "inactive" : "origin_unavailable";
                    RecordPath(NoRoute(target, origin, status, false));
                    RecordPath(NoRoute(target, origin, status, true));
                    yield return 0;
                    continue;
                }
                if (target.Interactive != null)
                {
                    probes.Clear();
                    wrongFloor = false;
                    var side = origin.Ground.Value;
                    side.y = target.Position.y;
                    var stand = target.Interactive.GetInteractionParameters(side).InteractionPosition;
                    if (target.Type is "door" or "switch")
                    {
                        foreach (var attempt in ProbeStand(target.Interactive, stand))
                        {
                            if (attempt.HasValue) Collect(attempt.Value, probes, ref wrongFloor);
                            yield return 0;
                        }
                    }
                    if (probes.Count == 0)
                    {
                        foreach (var attempt in ProbeApproaches(target, stand))
                        {
                            if (attempt.HasValue) Collect(attempt.Value, probes, ref wrongFloor);
                            yield return 0;
                        }
                    }
                    if (target.Type is "door" or "switch" && !probes.Any(p => p.AtTarget))
                    {
                        var floor = Physics.Raycast(stand + Vector3.up * .25f, Vector3.down, out var surface, 2.25f,
                            player!.MovementContext.GroundMask | standableExtraMask, QueryTriggerInteraction.Ignore);
                        var seed = floor ? surface.point : stand;
                        var found = Sample(seed, 12f, out var mesh);
                        Write("interaction_gap", new { target = target.Key, target.State, origin = origin.Key,
                            stand = Point(stand), floor = floor ? Point(seed) : null,
                            nearest = found ? Point(mesh.position) : null,
                            gap = found ? Vector3.Distance(seed, mesh.position) : (float?)null,
                            support = found && GroundSupported(mesh.position),
                            reachable = found && InReach(target.Interactive, mesh.position) });
                        yield return 0;
                    }
                }

                if (probes.Count == 0)
                {
                    string status = target.Type is ("exit" or "quest_trigger") && ActiveVolume(target) == null
                        ? "missing_volume" : wrongFloor ? "wrong_floor" : "missing_floor";
                    RecordPath(NoRoute(target, origin, status, false));
                    RecordPath(NoRoute(target, origin, status, true));
                    yield return 0;
                    continue;
                }
                for (var direction = 0; direction < 2; direction++)
                {
                    var reverse = direction == 1;
                    Route? best = null;
                    foreach (var approach in probes)
                    {
                        foreach (var route in Query(target, origin, approach, reverse))
                        {
                            if (route != null && (best == null || Quality(route) > Quality(best)
                                || Quality(route) == Quality(best) && route.DistanceShort < best.DistanceShort))
                                best = route;
                            yield return 0;
                        }
                        if (best?.Status == "complete") break;
                    }
                    RecordPath(best!);
                    if (request.Focus != null && best?.Status == "partial" && best.NavStatus == "PathPartial")
                        foreach (var step in CheckForwardLegs(best)) yield return step;
                }
            }
        }
        pending.Clear();
        pendingDoorRechecks.Clear();
    }

    private IEnumerable<int> MeasureExitGap(Target target)
    {
        var volume = ActiveVolume(target);
        if (volume == null) yield break;
        const float radius = 80f;
        var box = volume.bounds;
        int levels = Math.Clamp((int)MathF.Ceiling(box.size.y / 3), 1, 24);
        float? gap = null;
        Vector3 edge = default;
        for (int level = 0; level < levels; level++)
        for (int i = 0; i < 25; i++)
        {
            var seed = new Vector3(box.center.x + (i % 5 - 2) * box.extents.x / 2,
                box.min.y + (level + .5f) * box.size.y / levels, box.center.z + (i / 5 - 2) * box.extents.z / 2);
            if (Sample(seed, radius, out var hit))
            {
                var distance = Vector3.Distance(hit.position, volume.ClosestPoint(hit.position));
                if (!gap.HasValue || distance < gap.Value)
                {
                    gap = distance;
                    edge = hit.position;
                }
            }
            yield return 0;
        }
        Write("exit_gap", new { target = target.Key, target.State, radius, distance_short = gap,
            last = gap.HasValue ? Point(edge) : null, support = gap.HasValue && GroundSupported(edge),
            hazard = gap.HasValue ? FindDanger(edge) : null, approach_limit = ExitApproachLimit });
        if (target.Active && target.State is not ("Hidden" or "NotPresent")
            && RebuildWindow.For(request.Map, target.Name, 0, 0) != null)
            foreach (var step in SurveyApproach(target, volume, gap.HasValue ? edge : null)) yield return step;
    }

    private static void Collect(Approach candidate, List<Approach> probes, ref bool wrongFloor)
    {
        if (!candidate.Supported)
        {
            wrongFloor |= Math.Abs(candidate.FloorDelta) > FloorTolerance;
            return;
        }
        if (probes.Count < 4 && probes.All(p => (p.Position - candidate.Position).sqrMagnitude > .45f))
            probes.Add(candidate);
    }

    private IEnumerable<Approach?> ProbeApproaches(Target target, Vector3 center)
    {
        var volume = ActiveVolume(target);
        if (volume != null)
        {
            var bounds = volume.bounds;
            var layers = Math.Clamp((int)MathF.Ceiling(bounds.size.y / 1.4f), 1, 36);
            var found = new List<Vector3>(4);
            Approach? nearest = null;
            float nearestGap = float.PositiveInfinity;
            for (var layer = 0; layer < layers && found.Count < 4; layer++)
            for (var point = 0; point < 9 && found.Count < 4; point++)
            {
                var cell = point == 0 ? 4 : point <= 4 ? point - 1 : point;
                var seed = new Vector3(bounds.center.x + (cell % 3 - 1) * bounds.extents.x * .75f,
                    bounds.min.y + (layer + .5f) * bounds.size.y / layers,
                    bounds.center.z + (cell / 3 - 1) * bounds.extents.z * .75f);
                if (Sample(seed, 1.1f, out var hit)
                    && Inside(volume, hit.position) && GroundSupported(hit.position)
                    && found.All(p => (p - hit.position).sqrMagnitude > .45f))
                {
                    found.Add(hit.position);
                    yield return new Approach(hit.position, true, hit.position.y - seed.y, true);
                }
                else yield return null;

                if (target.Type != "exit" || found.Count != 0 || !Sample(seed, ExitApproachLimit, out hit))
                    continue;
                var gap = Vector3.Distance(volume.ClosestPoint(hit.position), hit.position);
                var delta = hit.position.y - seed.y;
                if (gap < nearestGap && gap <= ExitApproachLimit && Math.Abs(delta) <= 1.5f && GroundSupported(hit.position))
                {
                    nearest = new Approach(hit.position, Inside(volume, hit.position), delta, true);
                    nearestGap = gap;
                }
                yield return null;
            }
            if (found.Count == 0 && nearest.HasValue) yield return nearest;
            yield break;
        }

        if (target.Type is "exit" or "quest_trigger") yield break;
        var spread = target.Type is "spawn" or "control" or "authored" or "patrol" ? .55f : .85f;
        for (var offset = 0; offset < 9; offset++)
        {
            var angle = offset * Mathf.PI / 4;
            var seed = offset == 0 ? center : center + new Vector3(Mathf.Cos(angle), 0, Mathf.Sin(angle)) * spread;
            if (!Sample(seed, 1.15f, out var hit))
            {
                yield return null;
                continue;
            }
            var delta = hit.position.y - center.y;
            var raised = target.Type is "loot" or "loose_loot" or "quest_item" or "container";
            var supported = Math.Abs(delta) <= (raised ? InteractionReach : FloorTolerance) && GroundSupported(hit.position);
            var inside = target.Type is not ("exit" or "quest_trigger") && Horizontal(hit.position, center) <= InteractionReach
                && (target.Type is "door" or "switch" ? InReach(target.Interactive!, hit.position)
                    : VisibleInteraction(hit.position, center, target));
            yield return new Approach(hit.position, inside, delta, supported);
        }
    }

    private IEnumerable<Route?> Query(Target target, Origin origin, Approach approach, bool reverse)
    {
        var anchor = origin.Ground!.Value;
        var from = reverse ? approach.Position : anchor;
        var to = reverse ? anchor : approach.Position;
        query.ClearCorners();
        var found = Calculate(from, to);
        var navStatus = query.status.ToString();
        var native = found ? query.corners : null;
        var direction = reverse ? "reverse" : "forward";
        if (native == null || native.Length == 0 || query.status == NavMeshPathStatus.PathInvalid)
        {
            yield return new Route(target, origin, direction, "invalid", navStatus, from, to, [], null,
                approach.FloorDelta, null, false, null);
            yield break;
        }
        var limit = Math.Min(native.Length, CornerLimit);
        var corners = new Vector3[limit];
        for (var index = 0; index < limit; index++)
        {
            corners[index] = native[index];
            if ((index & 15) == 15) yield return null;
        }
        var end = corners[^1];
        var volume = ActiveVolume(target);
        var wanted = reverse ? to : volume != null ? volume.ClosestPoint(end)
            : approach.AtTarget ? approach.Position : target.Position;
        var shortage = Vector3.Distance(end, wanted);
        var complete = query.status == NavMeshPathStatus.PathComplete && Vector3.Distance(end, to) <= .55f;
        string status = native.Length > CornerLimit ? "search_limit" : !complete ? "partial"
            : approach.AtTarget ? "complete" : "approach_only";
        string? obstruction = null;
        foreach (var check in PathObstructions(from, corners, target))
        {
            if (check is { } hit)
            {
                obstruction = hit.Name;
                if (status != "search_limit" || hit.Kind == "hazard") status = hit.Kind;
                break;
            }
            yield return null;
        }
        if (obstruction == null && status == "partial") obstruction = NearbyClosedDoor(end);
        yield return new Route(target, origin, direction, status, navStatus, from, to, corners, shortage,
            approach.FloorDelta, obstruction, complete && approach.AtTarget, Length(corners), approach.AtTarget);
    }

    private IEnumerable<Obstruction?> PathObstructions(Vector3 from, Vector3[] corners, Target target)
    {
        foreach (var end in corners)
        {
            foreach (var check in HazardChecks(from, end))
            {
                yield return check;
                if (check.HasValue) yield break;
            }
            if ((from - end).sqrMagnitude >= .0025f
                && Physics.Linecast(from + Vector3.up * .86f, end + Vector3.up * .86f, out var hit,
                player!.MovementContext.GroundMask, QueryTriggerInteraction.Ignore) && hit.collider != null)
            {
                var door = hit.collider.GetComponentInParent<WorldInteractiveObject>();
                if (door == null || target.Interactive?.Pointer != door.Pointer || (hit.point - end).sqrMagnitude > .25f)
                {
                    yield return new Obstruction("blocked", door != null ? $"{door.Id}:{door.DoorState}" : hit.collider.name);
                    yield break;
                }
            }
            from = end;
            yield return null;
        }
    }

    private string? NearbyClosedDoor(Vector3 point)
    {
        foreach (var item in doors)
        {
            if ((item.Position - point).sqrMagnitude > 6.25f) continue;
            if (item.Interactive is { DoorState: EFT.Interactive.EDoorState.Locked or EFT.Interactive.EDoorState.Shut } door)
                return $"nearby:{door.Id}:{door.DoorState}";
        }
        return null;
    }

    private void RecordPath(Route route)
    {
        pathCount++;
        var afterDoor = pendingDoorRechecks.Contains(route.Target.Key);
        if (!afterDoor && request.Mode == "Walk" && (request.Walks is { Length: > 0 }
            ? request.Walks.Any(w => WalkMatches(w, route))
            : route.Direction == "forward" && (route.Target.Key == calibration?.Key && route.Origin.Key == origins[0].Key
                || route.Status == "complete" && route.Target is { Type: "exit", State: "RegularMode", Faction: "pmc",
                    Active: true, Requirements.Length: 0, Switches: null })))
            walkCandidates.Add(route);
        float? approachSide = null;
        if (route.Target.Interactive?.TryCast<Door>() is { } door)
        {
            var at = route.Direction == "forward" ? route.End : route.Start;
            if (at.HasValue)
                approachSide = Vector3.Dot(at.Value - door.transform.position,
                    WorldInteractiveObject.GetRotationAxis(door.DoorForward, door.transform));
        }
        Write("path", new { target = route.Target.Key, route.Target.Type, route.Target.State, origin = route.Origin.Key,
            route.Direction, route.Status, nav_status = route.NavStatus, route.DistanceShort, route.FloorDelta,
            route.Obstruction, route.PathLength, route.TargetReachedByMesh, door_side_m = approachSide, after_door = afterDoor,
            anchor = Point(route.Origin.Position),
            start = route.Start.HasValue ? Point(route.Start.Value) : null,
            end = route.End.HasValue ? Point(route.End.Value) : null,
            last = route.Corners.Length > 0 ? Point(route.Corners[^1]) : null,
            corners = request.Focus != null || route.Target.Type == "exit" || (request.Walks ?? []).Any(w => WalkMatches(w, route))
                ? route.Corners.Select(Point).ToArray() : null,
            corner_count = route.Corners.Length });
        RememberDoorBlocker(route);
    }

    private static Route NoRoute(Target target, Origin origin, string status, bool reverse) =>
        new(target, origin, reverse ? "reverse" : "forward", status, null, null, null, [], null, null, null, false, null);

    private static int Quality(Route route) => route.Status switch
    {
        "complete" => 6, "approach_only" => 5, "blocked" => 4, "partial" => 3, "hazard" => 2,
        "search_limit" => 1, _ => 0
    };

    private Vector3? GroundAnchor(Vector3 point)
    {
        if (Sample(point, 1.1f, out var hit)
            && Math.Abs(hit.position.y - point.y) <= FloorTolerance && GroundSupported(hit.position)
            && FindDanger(hit.position) == null)
            return hit.position;
        return null;
    }

    private bool GroundSupported(Vector3 point) =>
        Physics.Raycast(point + Vector3.up * .45f, Vector3.down, out _, .85f,
            player!.MovementContext.GroundMask | standableExtraMask, QueryTriggerInteraction.Ignore);

    private static bool Sample(Vector3 at, float radius, out NavMeshHit hit) =>
        NavMesh.SamplePosition(at, out hit, radius, NavMesh.AllAreas);

    private bool Calculate(Vector3 from, Vector3 to) =>
        NavMesh.CalculatePath(from, to, NavMesh.AllAreas, query);

    private bool VisibleInteraction(Vector3 feet, Vector3 at, Target target)
    {
        if (target.Interactive == null && target.Type is not ("quest_item" or "loose_loot")) return true;
        var eye = feet + Vector3.up * 1.15f;
        return !Physics.Linecast(eye, at, out var hit, player!.MovementContext.GroundMask, QueryTriggerInteraction.Ignore)
            || hit.collider == null || (hit.point - at).sqrMagnitude <= .04f
            || target.Interactive != null && hit.collider.GetComponentInParent<EFT.Interactive.WorldInteractiveObject>()?.Pointer
                == target.Interactive.Pointer;
    }

    private static Collider? ActiveVolume(Target target) => target.Volume != null
        && target.Volume.enabled && target.Volume.bounds.size.sqrMagnitude > .001f ? target.Volume : null;

    private static bool Inside(Collider volume, Vector3 point) =>
        volume.bounds.Contains(point) && (volume.ClosestPoint(point) - point).sqrMagnitude <= .0001f;

    private static float Horizontal(Vector3 from, Vector3 to)
    {
        var dx = from.x - to.x;
        var dz = from.z - to.z;
        return MathF.Sqrt(dx * dx + dz * dz);
    }

    private static float Length(Vector3[] corners)
    {
        var length = 0f;
        for (var index = 1; index < corners.Length; index++) length += Vector3.Distance(corners[index - 1], corners[index]);
        return length;
    }

    private static bool Match(Target target, string value) =>
        EqualsIgnoreCase(target.Key, value) || EqualsIgnoreCase(target.Name, value);

    private static bool EqualsIgnoreCase(string? a, string? b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

    private static bool WalkMatches(WalkRequest request, Route route) =>
        (request.OpenDoor ? MatchesDoorWalk(request, route.Target) : Match(route.Target, request.Target))
        && EqualsIgnoreCase(route.Origin.Key, request.Origin) && route.Direction == request.Direction;
}
