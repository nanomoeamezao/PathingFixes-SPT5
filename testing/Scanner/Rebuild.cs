using UnityEngine;
using UnityEngine.AI;
using Object = UnityEngine.Object;

namespace NavScanner;

public sealed partial class Scan
{
    private sealed record Corridor(Vector3 Edge, Vector3 Goal, RebuildWindow Window);
    private readonly Dictionary<string, Corridor> corridors = [];

    private IEnumerable<int> SurveyApproach(Target target, Collider volume, Vector3? nearest)
    {
        corridors.Remove(target.Key);
        var center = volume.bounds.center;
        if (nearest == null)
        {
            for (int ring = 80; ring <= 180; ring += 12)
            {
                for (int i = 0; i < 80; i++)
                {
                    var angle = i * Mathf.PI / 40;
                    var point = center + new Vector3(Mathf.Cos(angle), 0, Mathf.Sin(angle)) * ring;
                    if (Sample(point, 21, out var hit) && GroundSupported(hit.position) && FindDanger(hit.position) == null
                        && (!nearest.HasValue || (hit.position - center).sqrMagnitude < (nearest.Value - center).sqrMagnitude))
                        nearest = hit.position;
                    yield return 0;
                }
                if (nearest.HasValue) break;
            }
        }
        if (nearest is not { } edge || !GroundSupported(edge) || FindDanger(edge) != null)
        {
            Write("approach_profile", new { target = target.Key, status = "no_supported_edge" });
            yield break;
        }
        var inside = volume.ClosestPoint(edge);
        var goal = Vector3.MoveTowards(inside, center, 1.25f);
        var width = Horizontal(goal, edge);
        if (width < .5f || Inside(volume, edge))
        {
            Write("approach_profile", new { target = target.Key, status = "mesh_at_exit", edge = Point(edge) });
            yield break;
        }
        if (RebuildWindow.For(request.Map, target.Name, width, goal.y - edge.y) is not { } window)
        {
            Write("approach_profile", new { target = target.Key, status = "outside_limits", edge = Point(edge) });
            yield break;
        }
        int mask = player!.MovementContext.GroundMask | standableExtraMask;
        int steps = (int)MathF.Ceiling(width / .5f);
        var previous = edge;
        var issues = new Dictionary<string, int>();
        var blocked = new Dictionary<string, float[]>();
        var points = new List<float[]>();
        for (int i = 0; i <= steps; i++)
        {
            var seed = Vector3.Lerp(edge, goal, (float)i / steps);
            string? issue = null;
            var at = seed;
            if (!Physics.Raycast(seed + Vector3.up * 2.5f, Vector3.down, out var floor, 5f, mask, QueryTriggerInteraction.Ignore))
                issue = "missing_ground";
            else
            {
                at = floor.point;
                if (floor.normal.y < .7071f) issue = "slope";
                else if (Math.Abs(at.y - previous.y) > .45f) issue = "step";
                else if (FindDanger(at) is { } zone) issue = "hazard:" + zone;
                else if (Physics.CheckCapsule(at + Vector3.up * .39f, at + Vector3.up * 1.48f, .29f, mask,
                    QueryTriggerInteraction.Ignore)) issue = "clearance";
                else if (Physics.Linecast(previous + Vector3.up * .8f, at + Vector3.up * .8f, out var hit, mask,
                    QueryTriggerInteraction.Ignore)) issue = "wall:" + hit.collider?.name;
                else if (i == steps && !Inside(volume, at)) issue = "floor_outside_exit";
                previous = at;
            }
            if (issue != null)
            {
                issues[issue] = issues.GetValueOrDefault(issue) + 1;
                blocked.TryAdd(issue, Point(at));
            }
            if (i % 4 == 0 || i == steps) points.Add(Point(at));
            yield return 0;
        }
        Write("approach_profile", new { target = target.Key, status = issues.Count == 0 ? "supported" : "inspect",
            edge = Point(edge), goal = Point(goal), distance = width, samples = steps + 1, issues, blocked, points });
        corridors[target.Key] = new Corridor(edge, goal, window);
    }

    private IEnumerable<int> PreviewRebuild(string name)
    {
        var selected = targets.Values.Where(t => t.Type == "exit" && t.Active && t.Name == name
            && t.State is not ("Hidden" or "NotPresent" or "AwaitsManualActivation")).ToArray();
        if (selected.Length != 1 || ActiveVolume(selected[0]) is not { } volume ||
            !corridors.TryGetValue(selected[0].Key, out var corridor))
        {
            Write("rebuild", new { target = name, status = "no_bounded_gap" });
            yield break;
        }
        yield return 1;
        var target = selected[0];
        var settings = NavMesh.GetSettingsByID(agentType);
        if (settings.agentTypeID != agentType || settings.agentRadius <= 0f || settings.agentHeight <= 0f)
        {
            Write("rebuild", new { target = target.Key, status = "unknown_agent", agent = agentType });
            yield break;
        }
        var (edge, goal, window) = corridor;
        var direction = new Vector3(goal.x - edge.x, 0, goal.z - edge.z).normalized;
        var size = new Vector3(Math.Abs(direction.x) * window.Length + Math.Abs(direction.z) * window.Width,
            window.Height, Math.Abs(direction.z) * window.Length + Math.Abs(direction.x) * window.Width);
        var bounds = new Bounds((edge + goal) * .5f, size);
        var sources = new Il2CppSystem.Collections.Generic.List<NavMeshBuildSource>();
        int mask = player!.MovementContext.GroundMask | standableExtraMask;
        NavMeshBuilder.CollectSources(bounds, mask, NavMeshCollectGeometry.PhysicsColliders, 0,
            new Il2CppSystem.Collections.Generic.List<NavMeshBuildMarkup>(), sources);
        if (sources.Count is < 1 or > 12000)
        {
            Write("rebuild", new { target = target.Key, status = "source_limit", count = sources.Count });
            yield break;
        }
        yield return 1;
        settings.maxJobWorkers = 2;
        var data = NavMeshBuilder.BuildNavMeshData(settings, sources, bounds, Vector3.zero, Quaternion.identity);
        if (data == null)
        {
            Write("rebuild", new { target = target.Key, status = "build_failed", count = sources.Count });
            yield break;
        }
        NavMeshDataInstance instance = default;
        string status = "no_supported_interior";
        Vector3? end = null;
        Vector3[] corners = [];
        try
        {
            instance = NavMesh.AddNavMeshData(data);
            if (!instance.valid) status = "registration_failed";
            else if (Sample(goal, 3f, out var hit) && Inside(volume, hit.position) && GroundSupported(hit.position))
            {
                end = hit.position;
                status = FindDanger(hit.position) != null ? "hazard"
                    : !Calculate(edge, hit.position) || query.status != NavMeshPathStatus.PathComplete ? "disconnected"
                    : "connected";
                if (status == "connected")
                {
                    corners = query.corners.Take(CornerLimit + 1).ToArray();
                    if (corners.Length is < 2 or > CornerLimit || !Inside(volume, corners[^1])
                        || Vector3.Distance(edge, corners[0]) > .55f) status = "invalid_endpoints";
                    else if (PathObstructions(edge, corners, target).FirstOrDefault(o => o != null) is { } obstruction)
                        status = obstruction.Kind;
                    else if (WalkingWaypoints(corners).Any(p => !bounds.Contains(p) || !GroundSupported(p)))
                        status = "unsupported";
                }
            }
        }
        finally
        {
            if (instance.valid) instance.Remove();
            Object.Destroy(data);
        }
        if (instance.valid) throw new InvalidOperationException("Preview surface is still registered");
        Write("rebuild", new { target = target.Key, status, agent = agentType, sources = sources.Count,
            center = Point(bounds.center), size = Point(bounds.size), edge = Point(edge), goal = Point(goal),
            end = end.HasValue ? Point(end.Value) : null, corners = corners.Select(Point).ToArray(), removed = true });
    }
}
