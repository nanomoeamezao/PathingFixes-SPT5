using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;
using UnityEngine.AI;

namespace NavScanner;

public sealed partial class Scan
{
    private Il2CppStructArray<float>? areaCosts;

    private Vector3[] FilteredPath(Vector3 from, Vector3 to)
    {
        query.ClearCorners();
        areaCosts ??= Enumerable.Range(0, 32).Select(NavMesh.GetAreaCost).ToArray();
        if (!NavMesh.CalculatePathFilterInternal(from, to, query, agentType, NavMesh.AllAreas, areaCosts)
            || query.status != NavMeshPathStatus.PathComplete) return [];
        Vector3[] points = query.corners;
        return points.Length is >= 2 and <= CornerLimit && (points[0] - from).sqrMagnitude <= .000001f
            && (points[^1] - to).sqrMagnitude <= .000001f ? points : [];
    }

    private IEnumerable<int> CheckForwardLegs(Route route)
    {
        var from = route.Start!.Value;
        var to = route.End!.Value;
        bool direct = FilteredPath(from, to).Length > 0;
        yield return 0;
        var back = FilteredPath(to, from);
        yield return 0;
        IEnumerable<Vector3> Middle(Vector3[] points) => points.Skip(1).SkipLast(1)
            .OrderBy(p => Math.Abs(Vector3.Distance(p, from) - Vector3.Distance(p, to)))
            .Take(4);
        var relays = Middle(back).Concat(Middle(route.Corners)).Append(route.Corners[^1]).Distinct();
        var status = "unresolved";
        string? obstruction = null;
        Vector3[] legOne = [], legTwo = [];
        foreach (var relay in relays)
        {
            if (!Finite(relay) || !GroundSupported(relay) || FindDanger(relay) != null) continue;
            var first = FilteredPath(from, relay);
            yield return 0;
            if (first.Length == 0) continue;
            var second = FilteredPath(first[^1], to);
            yield return 0;
            if (second.Length == 0 || first.Length + second.Length - 1 > CornerLimit) continue;
            var forward = first.Concat(second.Skip(1)).ToArray();
            obstruction = null;
            foreach (var check in PathObstructions(from, forward, route.Target))
            {
                if (check is { } hit)
                {
                    status = hit.Kind;
                    obstruction = hit.Name;
                    break;
                }
                yield return 0;
            }
            if (obstruction != null) continue;
            status = "clear_legs";
            legOne = first;
            legTwo = second;
            if (!direct && route.AtTarget && route.Target.Type is "spawn" or "door"
                && walkCandidates.LastOrDefault() == route)
                walkCandidates[^1] = route with { Status = status, Corners = forward, PathLength = Length(forward),
                    Obstruction = null, TargetReachedByMesh = true };
            break;
        }
        Write("forward_legs", new { target = route.Target.Key, origin = route.Origin.Key, route.Direction,
            route.Target.State, agent_type = agentType, direct, reverse = back.Length > 0, status, obstruction,
            start = Point(from), end = Point(to), route.AtTarget,
            first = legOne.Select(Point).ToArray(), second = legTwo.Select(Point).ToArray() });
    }
}
