using EFT;
using EFT.Interactive;
using Il2CppInterop.Runtime;
using UnityEngine;

namespace NavScanner;

public sealed partial class Scan
{
    private readonly Dictionary<string, HashSet<string>> doorBlockedTargets = new(StringComparer.Ordinal);
    private readonly HashSet<string> pendingDoorRechecks = new(StringComparer.Ordinal);
    private bool doorInteractionRequested;

    private static bool MatchesDoorWalk(WalkRequest walk, Target target) =>
        target.Type == "door" && walk.Direction == "forward" && walk.Target == target.Key;

    private IEnumerable<Approach?> ProbeStand(WorldInteractiveObject door, Vector3 stand)
    {
        var mask = player!.MovementContext.GroundMask | standableExtraMask;
        var across = WorldInteractiveObject.GetRotationAxis(door.DoorForward, door.transform);
        var side = Vector3.Dot(stand - door.transform.position, across);
        for (var index = 0; index < 9; index++)
        {
            var angle = index * Mathf.PI / 4f;
            var seed = index == 0 ? stand : stand + new Vector3(Mathf.Cos(angle), 0, Mathf.Sin(angle)) * .45f;
            if (Physics.Raycast(seed + Vector3.up * .25f, Vector3.down, out var floor, 2.25f, mask,
                    QueryTriggerInteraction.Ignore)
                && Sample(floor.point, .55f, out var hit) && Mathf.Abs(hit.position.y - floor.point.y) <= .25f
                && (door.TryCast<Door>() == null || Vector3.Dot(hit.position - door.transform.position, across) * side > 0f)
                && GroundSupported(hit.position) && FindDanger(hit.position) == null && InReach(door, hit.position))
                yield return new Approach(hit.position, true, hit.position.y - stand.y, true);
            else yield return null;
        }
    }

    private static bool InReach(WorldInteractiveObject door, Vector3 feet)
    {
        var head = feet + Vector3.up * 1.4f;
        var view = door.GetViewDirection(feet);
        var delta = view - head;
        var mask = LayersMaskController.HighPolyWithTerrainMask | (1 << LayersMaskController.DoorLayer);
        return delta.sqrMagnitude > .0001f && delta.sqrMagnitude <= InteractionReach * InteractionReach
            && door.InteractsFromAppropriateDirection(delta.normalized)
            && (!Physics.Linecast(head, view, out var hit, mask, QueryTriggerInteraction.Ignore)
                || hit.collider != null && hit.collider.GetComponentInParent<WorldInteractiveObject>()?.Pointer == door.Pointer);
    }

    private IEnumerable<int> OpenWalkDoor(Route route, bool arrived)
    {
        var local = player!;
        var door = route.Target.Interactive?.TryCast<Door>();
        if (!arrived || !OrdinaryShutDoor(door) || doorInteractionRequested
            || !local.MovementContext.IsGrounded || FindDanger(local.Position) != null || !InReach(door!, local.Position))
        {
            RecordDoorInteraction(route, door, !arrived ? "stand_unverified" : "ineligible");
            yield break;
        }

        doorInteractionRequested = true;
        if (!RequestNativeOpen(local, door!))
        {
            RecordDoorInteraction(route, door, "native_refused");
            yield break;
        }

        RecordDoorInteraction(route, door, "requested");
        var deadline = Environment.TickCount64 + 5000;
        while (door != null && door.DoorState != EDoorState.Open && Environment.TickCount64 < deadline)
            yield return 1;
        if (door == null || door.DoorState != EDoorState.Open)
        {
            RecordDoorInteraction(route, door, "open_unverified");
            yield break;
        }

        var settle = Environment.TickCount64 + 750;
        while (Environment.TickCount64 < settle) yield return 1;
        if (door.DoorState != EDoorState.Open)
        {
            RecordDoorInteraction(route, door, "open_unverified");
            yield break;
        }
        RecordDoorInteraction(route, door, "opened");
        pendingDoorRechecks.Add(route.Target.Key);
        if (doorBlockedTargets.TryGetValue(door.Id, out var blocked))
            pendingDoorRechecks.UnionWith(blocked);
    }

    private bool OrdinaryShutDoor(Door? door)
    {
        if (door == null || !door.enabled || !door.gameObject.activeInHierarchy
            || door.GetIl2CppType() != Il2CppType.Of<Door>() || !door.Operatable
            || door.DoorState != EDoorState.Shut || !string.IsNullOrEmpty(door.KeyId))
            return false;
        foreach (var target in targets.Values)
            if (target.Type == "switch" && target.Interactive?.TryCast<Switch>()?.Door?.Pointer == door.Pointer)
                return false;
        var padlockApi = Type.GetType("PathingFixes.PadlockApi, PathingFixes");
        return padlockApi != null && padlockApi.GetMethod("All", Type.EmptyTypes)?.Invoke(null, null)
            is WorldInteractiveObject[] padlocked && padlocked.All(item => item?.Pointer != door.Pointer);
    }

    private static bool RequestNativeOpen(Player player, Door door)
    {
        var interaction = Door.Interact(player, EInteractionType.Open);
        if (!interaction.Succeeded) return false;
        player.ExecuteInteraction(door, interaction.Value);
        return true;
    }

    private void RecordDoorInteraction(Route route, Door? door, string status) =>
        Write("door_interaction", new { target = route.Target.Key, origin = route.Origin.Key, route.Direction,
            before = route.Target.State, state = door?.DoorState.ToString(), status, at = Point(player!.Position) });

    private void RememberDoorBlocker(Route route)
    {
        if (doorInteractionRequested || route.Obstruction == null || !(request.Walks ?? []).Any(w => w.OpenDoor)) return;
        var blocker = route.Obstruction.StartsWith("nearby:", StringComparison.Ordinal) ? route.Obstruction[7..] : route.Obstruction;
        var separator = blocker.LastIndexOf(':');
        if (separator <= 0 || blocker[(separator + 1)..] != nameof(EDoorState.Shut)) return;
        var door = blocker[..separator];
        if (!doorBlockedTargets.TryGetValue(door, out var blocked)) doorBlockedTargets[door] = blocked = [];
        blocked.Add(route.Target.Key);
    }

    private void QueueDoorRechecks()
    {
        if (pendingDoorRechecks.Count == 0) return;
        var queued = pending.Select(target => target.Key).ToHashSet(StringComparer.Ordinal);
        foreach (var key in pendingDoorRechecks)
            if (targets.TryGetValue(key, out var target) && queued.Add(key))
                pending.Add(target);
    }
}
