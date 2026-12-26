using EFT.Interactive;
using UnityEngine;
using Object = UnityEngine.Object;

namespace NavScanner;

public sealed partial class Scan
{
    private const float HazardProbeStep = 1.5f;
    private const int HazardProbeLimit = 128;
    private readonly List<BorderFootprint> borders = [];
    private readonly List<MineFootprint> mines = [];

    private sealed record BorderFootprint(BorderZone Zone, Bounds? Bounds);
    private sealed record MineFootprint(MineDirectional Mine, Collider Trigger, Bounds Broad,
        Matrix4x4 WorldToLocal, Vector3 Center, Vector3 Half);
    private readonly record struct Obstruction(string Kind, string Name);

    private IEnumerable<int> CaptureHazards()
    {
        borders.Clear();
        mines.Clear();
        foreach (var zone in Object.FindObjectsOfType<BorderZone>(true))
        {
            if (zone != null)
                borders.Add(new BorderFootprint(zone, BorderBounds(zone)));
            yield return 0;
        }

        var seen = new HashSet<int>();
        foreach (var mine in Object.FindObjectsOfType<MineDirectional>(true))
        {
            if (mine == null || !mine.gameObject.activeInHierarchy) continue;
            foreach (var trigger in mine.GetComponentsInChildren<Collider>())
            {
                if (trigger != null && trigger.enabled && trigger.isTrigger && seen.Add(trigger.GetInstanceID())
                    && (trigger.gameObject.Pointer == mine.gameObject.Pointer
                        || trigger.GetComponent<MineDirectionalColliders>() != null))
                {
                    var padding = new Vector3(.4f, .8f, .4f);
                    var broad = trigger.bounds;
                    if (trigger.TryCast<BoxCollider>() is { } box)
                    {
                        var scale = box.transform.lossyScale;
                        var localPadding = new Vector3(padding.x / Math.Max(.0001f, Math.Abs(scale.x)),
                            padding.y / Math.Max(.0001f, Math.Abs(scale.y)), padding.z / Math.Max(.0001f, Math.Abs(scale.z)));
                        broad.Expand(padding.magnitude * 2f);
                        mines.Add(new MineFootprint(mine, trigger, broad, box.transform.worldToLocalMatrix,
                            box.center, box.size * .5f + localPadding));
                    }
                    else
                    {
                        broad.Expand(padding * 2f);
                        mines.Add(new MineFootprint(mine, trigger, broad, Matrix4x4.identity, broad.center, broad.extents));
                    }
                }
                yield return 0;
            }
        }
    }

    private static Bounds? BorderBounds(BorderZone zone)
    {
        var half = zone._extents;
        var collider = zone.Collider;
        if (half.x <= 0f || half.z <= 0f) return null;
        var transform = zone.transform;
        var bounds = new Bounds(transform.position, Vector3.zero);
        for (var corner = 0; corner < 4; corner++)
            bounds.Encapsulate(transform.TransformPoint(new Vector3((corner & 1) == 0 ? -half.x : half.x,
                0f, (corner & 2) == 0 ? -half.z : half.z)));
        if (collider != null) bounds.Encapsulate(collider.bounds);
        return bounds;
    }

    private IEnumerable<Obstruction?> HazardChecks(Vector3 from, Vector3 end)
    {
        var chestFrom = from + Vector3.up * .8f;
        var chestEnd = end + Vector3.up * .8f;
        var walked = new Bounds(chestFrom, Vector3.zero);
        walked.Encapsulate(chestEnd);
        for (var index = 0; index < mines.Count; index++)
        {
            if ((index & 15) == 15) yield return null;
            var mine = mines[index];
            if (!walked.Intersects(mine.Broad)) continue;
            if (MineIntersects(mine, chestFrom, chestEnd))
            {
                yield return new Obstruction("hazard", mine.Mine.name);
                yield break;
            }
            yield return null;
        }
        var distance = Horizontal(from, end);
        for (var borderIndex = 0; borderIndex < borders.Count; borderIndex++)
        {
            if ((borderIndex & 15) == 15) yield return null;
            var border = borders[borderIndex];
            float first = 0, last = 1;
            if (border.Bounds is { } bounds && (!ClipAxis(from.x - bounds.center.x, end.x - bounds.center.x,
                    bounds.extents.x, ref first, ref last)
                || !ClipAxis(from.z - bounds.center.z, end.z - bounds.center.z, bounds.extents.z, ref first, ref last)))
                continue;
            var zone = border.Zone;
            if (zone == null || !zone.enabled || !zone.gameObject.activeInHierarchy) continue;
            var steps = (int)MathF.Ceiling(distance * (last - first) / HazardProbeStep);
            if (steps > HazardProbeLimit)
            {
                yield return new Obstruction("search_limit", zone.name);
                yield break;
            }
            for (var index = 0; index <= steps; index++)
            {
                var point = steps == 0 ? Vector3.Lerp(from, end, first)
                    : Vector3.Lerp(from, end, first + (last - first) * index / steps);
                if (zone.IsInTriggerZone(point))
                {
                    yield return new Obstruction("hazard", zone.name);
                    yield break;
                }
                yield return null;
            }
        }
    }

    private string? FindDanger(Vector3 point)
    {
        foreach (var check in HazardChecks(point, point))
            if (check is { } obstruction) return obstruction.Name;
        return null;
    }

    private static bool MineIntersects(MineFootprint mine, Vector3 from, Vector3 end)
    {
        if (mine.Mine == null || !mine.Mine.gameObject.activeInHierarchy || mine.Trigger == null
            || !mine.Trigger.enabled || !mine.Trigger.gameObject.activeInHierarchy) return false;
        var a = mine.WorldToLocal.MultiplyPoint3x4(from) - mine.Center;
        var b = mine.WorldToLocal.MultiplyPoint3x4(end) - mine.Center;
        float first = 0, last = 1;
        return ClipAxis(a.x, b.x, mine.Half.x, ref first, ref last)
            && ClipAxis(a.y, b.y, mine.Half.y, ref first, ref last)
            && ClipAxis(a.z, b.z, mine.Half.z, ref first, ref last);
    }

    private static bool ClipAxis(float from, float to, float half, ref float first, ref float last)
    {
        var extent = to - from;
        if (Math.Abs(extent) < .000001f) return Math.Abs(from) <= half;
        var near = (-half - from) / extent;
        var far = (half - from) / extent;
        if (near > far) (near, far) = (far, near);
        first = Math.Max(first, near);
        last = Math.Min(last, far);
        return first <= last;
    }
}
