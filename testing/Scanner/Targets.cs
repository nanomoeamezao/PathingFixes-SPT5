using System.Text.Json;
using EFT;
using EFT.Game.Spawning;
using EFT.Interactive;
using UnityEngine;
using Object = UnityEngine.Object;

namespace NavScanner;

public sealed partial class Scan
{
    private readonly Dictionary<string, Target> targets = new(StringComparer.OrdinalIgnoreCase);
    private readonly List<Target> pending = [];
    private readonly HashSet<string> observed = new(StringComparer.OrdinalIgnoreCase);
    private Target[] doors = [];

    private sealed record Target(string Key, string Type, string Name, Vector3 Position, string State,
        bool Active = true, string Source = "scene", string? Zone = null, string? Template = null,
        Collider? Volume = null, WorldInteractiveObject? Interactive = null, string? Faction = null,
        string[]? Requirements = null, string[]? Entries = null, string? KeyTemplate = null, string? ObjectName = null,
        bool? Operatable = null, string[]? Switches = null);

    private sealed record External(string Map, string Target, string Type, string Name, float? X, float? Y,
        float? Z, string? State, string? Zone, string? Template, string? Run, int? World);

    private static string[]? SwitchStates(Switch? current)
    {
        if (current == null) return null;
        var chain = new List<string>();
        var seen = new HashSet<nint>();
        while (current != null && seen.Add(current.Pointer))
        {
            var door = current.Door;
            chain.Add($"{current.Id}:{current.DoorState}:{current.Operatable}:{current.TargetStatus}"
                + (door == null ? "" : $":{door.Id}:{door.DoorState}"));
            current = current.PreviousSwitch;
        }
        return [.. chain];
    }

    private void Register(Target target, bool late)
    {
        observed.Add(target.Key);
        if (!Finite(target.Position)) return;
        if (targets.TryGetValue(target.Key, out var old))
        {
            if (old.Active == target.Active && old.State == target.State
                && old.KeyTemplate == target.KeyTemplate && old.Operatable == target.Operatable
                && (old.Switches ?? []).SequenceEqual(target.Switches ?? [])
                && (old.Position - target.Position).sqrMagnitude <= .01f
                && (old.Requirements ?? []).SequenceEqual(target.Requirements ?? [])
                && (old.Entries ?? []).SequenceEqual(target.Entries ?? []))
                return;
        }
        else if (targets.Count >= TargetLimit)
        {
            truncated = true;
            return;
        }
        targets[target.Key] = target;
        pending.Add(target);
        var bounds = target.Volume != null ? target.Volume.bounds : (Bounds?)null;
        Write("target", new { target = target.Key, target.Type, target.Name, target.State, target.Active, target.Source,
            target.Zone, target.Template, target.Faction, target.Requirements, target.ObjectName, eligible_entries = target.Entries,
            target.Operatable, target.Switches,
            key_template = target.KeyTemplate, late, x = target.Position.x, y = target.Position.y, z = target.Position.z,
            bounds_min = bounds.HasValue ? Point(bounds.Value.min) : null,
            bounds_max = bounds.HasValue ? Point(bounds.Value.max) : null });
    }

    private IEnumerable<int> Discover(bool late)
    {
        observed.Clear();
        foreach (var step in CaptureHazards()) yield return step;
        if (!late)
            Register(new Target("spawn:player", "spawn", "Actual player spawn", player!.Position, "present"), false);
        yield return 1;
        foreach (var exfil in Object.FindObjectsOfType<ExfiltrationPoint>(true))
        {
            if (exfil != null)
            {
                var name = exfil.Settings?.Name ?? exfil.name;
                Collider volume = exfil._collider;
                if (volume == null) volume = exfil.GetComponent<Collider>();
                var place = exfil.transform.position;
                if (volume != null && volume.bounds.size.sqrMagnitude > .001f)
                    place = volume.bounds.center;
                var requirements = new List<string>();
                if (exfil.Requirements != null)
                    foreach (var requirement in exfil.Requirements)
                        if (requirement != null)
                            requirements.Add($"{requirement.Requirement}:{requirement.Id}:{requirement.Count}:{requirement.RequiredSlot}");
                var entries = new List<string>();
                if (exfil.EligibleEntryPoints != null)
                    foreach (var entry in exfil.EligibleEntryPoints)
                        entries.Add(entry);
                var faction = exfil.TryCast<SharedExfiltrationPoint>() != null ? "shared"
                    : exfil.TryCast<ScavExfiltrationPoint>() != null ? "scav" : "pmc";
                var key = SceneKey("exit", name, exfil.transform.position);
                if (faction != "pmc") key += "#" + faction;
                Register(new Target(key, "exit", name, place,
                    exfil.Status.ToString(), exfil.gameObject.activeInHierarchy && exfil.enabled,
                    Volume: volume, Faction: faction, Requirements: [.. requirements], Entries: [.. entries],
                    ObjectName: exfil.name, Switches: SwitchStates(exfil.Switch)), late);
            }
            yield return 0;
        }
        foreach (var marker in Object.FindObjectsOfType<SpawnPointMarker>(true))
        {
            if (marker != null)
            {
                var at = marker.Position;
                var label = marker.SpawnPoint?.Id ?? marker.name;
                Register(new Target(SceneKey("spawn", label, at), "spawn", label, at, "present",
                    marker.gameObject.activeInHierarchy, Zone: marker.SpawnPoint?.Infiltration), late);
            }
            yield return 0;
        }
        foreach (var interactive in Object.FindObjectsOfType<WorldInteractiveObject>(true))
        {
            if (interactive != null)
            {
                var type = interactive.TryCast<Switch>() != null ? "switch"
                    : interactive.TryCast<Door>() != null || interactive.TryCast<ExfiltrationDoor>() != null ? "door" : null;
                if (type != null)
                {
                    var at = interactive.transform.position;
                    var id = string.IsNullOrEmpty(interactive.Id) ? interactive.name : interactive.Id;
                    Register(new Target(SceneKey(type, id, at), type, id, at, interactive.DoorState.ToString(),
                        interactive.gameObject.activeInHierarchy && interactive.enabled, Interactive: interactive,
                        KeyTemplate: interactive.KeyId, Operatable: interactive.Operatable,
                        Switches: SwitchStates(interactive.TryCast<Switch>())), late);
                }
            }
            yield return 0;
        }
        foreach (var trigger in Object.FindObjectsOfType<TriggerWithId>(true))
        {
            if (trigger != null)
            {
                var at = trigger.transform.position;
                var volume = trigger.GetComponent<Collider>();
                var id = string.IsNullOrEmpty(trigger.Id) ? trigger.name : trigger.Id;
                var label = id == trigger.name ? id : $"{id}/{trigger.name}";
                Register(new Target(SceneKey("quest_trigger", label, at), "quest_trigger", trigger.name, at,
                    "present", trigger.gameObject.activeInHierarchy && trigger.enabled,
                    Zone: id, Volume: volume), late);
            }
            yield return 0;
        }
        foreach (var container in Object.FindObjectsOfType<LootableContainer>(true))
        {
            if (container != null)
            {
                var at = container.transform.position;
                var id = string.IsNullOrEmpty(container.Id) ? container.name : container.Id;
                bool spawned = container.ItemOwner != null;
                Register(new Target(SceneKey("container", id, at), "container", container.name, at,
                    spawned ? container.DoorState.ToString() : "unspawned",
                    spawned && container.gameObject.activeInHierarchy && container.enabled,
                    Interactive: container, KeyTemplate: container.KeyId, Operatable: container.Operatable), late);
            }
            yield return 0;
        }
        foreach (var item in Object.FindObjectsOfType<LootItem>(true))
        {
            if (item != null && item.Item != null && item.TryCast<Corpse>() == null)
            {
                var at = item.transform.position;
                var type = item.Item.QuestItem ? "quest_item" : "loose_loot";
                var template = item.Item.TemplateId.ToString();
                Register(new Target(SceneKey(type, template, at), type, template, at, "spawned",
                    item.gameObject.activeInHierarchy, Template: template), late);
            }
            yield return 0;
        }

        if (request.Feed != null && File.Exists(request.Feed))
        {
            using var reader = OpenExternal(request.Feed);
            for (var index = 0; index < TargetLimit && reader.ReadLine() is { } line; index++)
            {
                var row = ParseExternal(line);
                if (row != null && row.X is { } x && row.Y is { } y && row.Z is { } z)
                    Register(new Target(row.Target, row.Type, row.Name, new Vector3(x, y, z), row.State ?? "present",
                        Source: "orbit", Zone: row.Zone, Template: row.Template), late);
                yield return 0;
            }
            if (!reader.EndOfStream) truncated = true;
        }
        if (late)
        {
            foreach (var target in targets.Values.ToArray())
            {
                if (target.Active && target.Source == "scene" && target.Key != "spawn:player" && target.Type != "control"
                    && !observed.Contains(target.Key))
                    Register(target with { Active = false, State = "despawned", Volume = null, Interactive = null }, true);
                yield return 0;
            }
        }
        doors = targets.Values.Where(t => t.Type == "door" && t.Active).ToArray();
        Write("inventory", new { late, targets = targets.Count, zones = borders.Count, mine_triggers = mines.Count, truncated });
    }

    private IEnumerable<int> ReadCatalogPoints()
    {
        if (request.Catalog == null || !File.Exists(request.Catalog)) yield break;
        using var reader = OpenExternal(request.Catalog);
        for (var index = 0; index < TargetLimit && reader.ReadLine() is { } line; index++)
        {
            var row = ParseExternal(line);
            if (row != null && !targets.ContainsKey(row.Target) && row.X is { } x && row.Y is { } y && row.Z is { } z)
                Register(new Target(row.Target, row.Type, row.Name, new Vector3(x, y, z), "catalog_coordinate",
                    Source: "catalog", Zone: row.Zone, Template: row.Template), false);
            yield return 0;
        }
        if (!reader.EndOfStream) truncated = true;
    }

    private IEnumerable<int> MatchCatalog()
    {
        var known = targets.Values.Where(t => t.Source != "catalog").ToArray();
        var byZone = known.Where(t => !string.IsNullOrEmpty(t.Zone))
            .ToLookup(t => t.Zone!, StringComparer.OrdinalIgnoreCase);
        var byTemplate = known.Where(t => !string.IsNullOrEmpty(t.Template))
            .ToLookup(t => t.Template!, StringComparer.OrdinalIgnoreCase);
        var byName = known
            .ToLookup(t => (t.Type.ToLowerInvariant(), t.Name.ToLowerInvariant()));
        foreach (var (file, source) in new[] { (request.Catalog, "catalog"), (request.Feed, "orbit") })
        {
            if (file == null || !File.Exists(file)) continue;
            using var reader = OpenExternal(file);
            for (var index = 0; index < TargetLimit && reader.ReadLine() is { } line; index++)
            {
                var row = ParseExternal(line);
                if (row != null)
                {
                    var hasCoordinates = row.X.HasValue && row.Y.HasValue && row.Z.HasValue;
                    if (source == "catalog" || !hasCoordinates)
                    {
                        var matches = row.Type.StartsWith("quest", StringComparison.Ordinal) && row.Zone != null
                            ? byZone[row.Zone].Where(t => t.Type == "quest_trigger")
                            : row.Template != null ? byTemplate[row.Template].Where(t => t.Type == "quest_item")
                            : byName[(row.Type.ToLowerInvariant(), row.Name.ToLowerInvariant())];
                        var matched = matches.ToArray();
                        var status = matched.Any(t => t.Active) ? "matched" : matched.Length != 0 ? "inactive"
                            : row.Type.StartsWith("quest", StringComparison.Ordinal) && row.Zone == null
                                && row.Template == null && !hasCoordinates ? "unresolved" : "absent";
                        Write("expected", new { row.Target, row.Type, row.Name, row.State, row.Zone, row.Template,
                            status, source, matched_targets = matched.Select(t => t.Key).ToArray(), row.X, row.Y, row.Z });
                    }
                }
                yield return 0;
            }
            if (!reader.EndOfStream) truncated = true;
        }
    }

    private External? ParseExternal(string line)
    {
        if (string.IsNullOrWhiteSpace(line)) return null;
        External? row;
        try { row = JsonSerializer.Deserialize<External>(line, Json); }
        catch (JsonException)
        {
            Write("input_issue", new { reason = "invalid_json" });
            return null;
        }
        return row != null && !string.IsNullOrWhiteSpace(row.Target) && !string.IsNullOrWhiteSpace(row.Type)
            && !string.IsNullOrWhiteSpace(row.Name) && string.Equals(row.Map, request.Map, StringComparison.OrdinalIgnoreCase)
            && (row.Run == null || row.Run == request.Run) && (row.World == null || row.World == request.World) ? row : null;
    }

    private static StreamReader OpenExternal(string path) =>
        new(File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite));

    private static string SceneKey(string type, string id, Vector3 at) =>
        FormattableString.Invariant($"{type}:{id}@{at.x:F2},{at.y:F2},{at.z:F2}");
}
