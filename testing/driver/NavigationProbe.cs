using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using BepInEx.Configuration;
using BepInEx.Logging;
using BepInEx.Unity.IL2CPP;
using Comfort.Common;
using EFT;
using HarmonyLib;
using Unity.AI.Navigation;
using UnityEngine;
using UnityEngine.AI;
using Logger = BepInEx.Logging.Logger;
using Object = UnityEngine.Object;

namespace RaidDriver;

internal sealed class NavigationProbe(string output, string run, string map, string navigation, NavigationStack expected,
    string? candidateHash) : ILogListener
{
    internal sealed record Plugin(string Id, string Version);
    private readonly record struct Point(float X, float Y, float Z);
    private readonly record struct Rotation(float X, float Y, float Z, float W);
    private sealed record Surface(int Id, int? DataId, int Agent, int Handle, bool Valid, string? Name, Point At, Rotation Rotation);
    private sealed record Snapshot(Surface[] Surfaces, int? DoorLinks, Duplicate[] DuplicateLinks);
    private sealed record DoorLink(int Id, string Owner);
    private sealed record Duplicate(string Door, DoorLink[] Links);
    private sealed record PatchOwner(string Target, string Stage, string Owner, string Patch);
    private sealed record Provider(string State, string Load, int? Handle = null, bool Valid = false, int? Agent = null,
        bool? StockRemoved = null, bool Ready = false, string? Reason = null);

    private static NavigationProbe? active;
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
    private static readonly Regex FillResult = new(@" loaded in \d+ ms \(stock '(.*?)' emptied=(True|False);", RegexOptions.CultureInvariant);

    internal NavigationStack Expected { get; } = expected;
    internal string Mode { get; } = navigation;
    internal Plugin[] Plugins { get; set; } = [];

    private Assembly? pathingAssembly, waypointsAssembly;
    private FieldInfo? pathingInstance, pathingData, waypointInstance;
    private PropertyInfo? pathingMap, pathingAgent;
    private string? waypointBundle, stockName, problem, fillRejection;
    private bool waypointEnabled, waypointBundlePresent, waypointRejected, saved, listenerAttached;
    private bool? stockEmptied, waypointApplied;
    private Snapshot? before, after;
    private PatchOwner[] harmony = [];
    private int initializations, waypointAttempts;
    private int? waypointAgent;
    private MonoBehaviour? replacement;

    internal void Attach(MethodBase init, Assembly? pathing, BasePlugin? waypoints)
    {
        pathingAssembly = pathing;
        pathingAgent = pathing?.GetType("PathingFixes.PathingApi")?.GetProperty("NavAgentType");
        var fill = pathing?.GetType("PathingFixes.Fills.NavmeshFills");
        pathingInstance = fill?.GetField("_instance", AccessTools.all);
        pathingData = fill?.GetField("_added", AccessTools.all);
        pathingMap = fill?.GetProperty("LiveMap", AccessTools.all);

        var hooks = new Harmony("local.spt.navraiddriver.navigation");
        active = this;
        if (waypoints != null)
        {
            var pluginType = waypoints.GetType();
            waypointsAssembly = pluginType.Assembly;
            var patches = Harmony.GetPatchInfo(init);
            if (patches?.Prefixes.Any(patch => patch.PatchMethod.DeclaringType ==
                    waypointsAssembly.GetType("DrakiaXYZ.Waypoints.Patches.WaypointPatch")) != true
                || !patches.Postfixes.Any(patch => patch.PatchMethod.DeclaringType ==
                    waypointsAssembly.GetType("DrakiaXYZ.Waypoints.Patches.DoorLinkPatch")))
                throw new InvalidOperationException("Waypoints Init hooks are missing");
            var directory = pluginType.GetField("NavMeshFolder")?.GetValue(null) as string;
            if (string.IsNullOrEmpty(directory) || !waypoints.Config.TryGetEntry<bool>(
                    new ConfigDefinition("General", "EnableCustomNavmesh"), out var toggle))
                throw new InvalidOperationException("Waypoints configuration is missing");
            waypointEnabled = toggle.Value;
            string alias = map.ToLowerInvariant();
            if (alias.StartsWith("factory4_", StringComparison.Ordinal)) alias = "factory4";
            if (alias == "sandbox_high" && !File.Exists(Path.Combine(directory, "sandbox_high-navmesh.bundle")))
                alias = "sandbox";
            waypointBundle = alias + "-navmesh.bundle";
            var bundles = Directory.Exists(directory) ? Directory.GetFiles(directory, "*.bundle") : [];
            waypointBundlePresent = bundles.Length == 1 && string.Equals(Path.GetFileName(bundles[0]), waypointBundle,
                StringComparison.OrdinalIgnoreCase);
            if (waypointBundlePresent != Expected.Bundle || bundles.Length != (Expected.Bundle ? 1 : 0))
                throw new InvalidOperationException("Unexpected Waypoints bundle set");

            var type = waypointsAssembly.GetType("DrakiaXYZ.Waypoints.Components.RuntimeNavMeshReplacement");
            waypointInstance = type?.GetField("instance", AccessTools.all);
            if (waypointInstance == null || type?.GetMethod("Apply", [typeof(NavMeshData)]) is not { } apply)
                throw new InvalidOperationException("Unsupported Waypoints registration API");
            hooks.Patch(apply, prefix: Hook(nameof(BeforeWaypointApply), Priority.First),
                postfix: Hook(nameof(AfterWaypointApply), Priority.Last));
        }
        hooks.Patch(init, prefix: Hook(nameof(BeforeInit), Priority.First), postfix: Hook(nameof(AfterInit), Priority.Last));
        harmony = ReadPatchOwners(init);
        Logger.Listeners.Add(this);
        listenerAttached = true;
    }

    private static HarmonyMethod Hook(string name, int priority) => new(typeof(NavigationProbe), name) { priority = priority };

    private static void BeforeInit()
    {
        var probe = active;
        if (probe == null) return;
        try
        {
            probe.CaptureBeforeInit();
        }
        catch (Exception error) { probe.problem = error.GetType().Name; }
    }

    private void CaptureBeforeInit()
    {
        if (string.Equals(Singleton<GameWorld>.Instance?.LocationId, map, StringComparison.OrdinalIgnoreCase) && ++initializations == 1)
            before = Capture();
    }

    private static void AfterInit()
    {
        var probe = active;
        if (probe == null || probe.initializations != 1 || probe.after != null) return;
        try { probe.after = Capture(); }
        catch (Exception error) { probe.problem = error.GetType().Name; }
    }

    private static void BeforeWaypointApply(MonoBehaviour __instance, NavMeshData data)
    {
        var probe = active;
        if (probe == null || probe.initializations != 1) return;
        try
        {
            probe.waypointAttempts++;
            probe.replacement = __instance;
            probe.waypointAgent = data.buildSettings.agentTypeID;
        }
        catch (Exception error) { probe.problem = error.GetType().Name; }
    }

    private static void AfterWaypointApply(bool __result)
    {
        if (active is { waypointAttempts: 1 } probe) probe.waypointApplied = __result;
    }

    public LogLevel LogLevelFilter => LogLevel.Info | LogLevel.Warning | LogLevel.Error;

    public void LogEvent(object sender, LogEventArgs entry)
    {
        if (initializations != 1 || after != null || entry.Data is not string message) return;
        if (entry.Source.SourceName == "Fums-PathingFixes" && message.StartsWith("Navmesh fill", StringComparison.Ordinal))
        {
            var result = FillResult.Match(message);
            if (result.Success)
            {
                stockName = result.Groups[1].Value;
                stockEmptied = result.Groups[2].Value == "True";
                if (entry.Level != LogLevel.Info) fillRejection = "post-swap-check-failed";
            }
            else if (message.StartsWith("Navmesh fill deferred:", StringComparison.Ordinal)) fillRejection = "surface-detached";
            else fillRejection = entry.Level == LogLevel.Info ? "disabled" : "fill-rejected";
        }
        if (waypointBundle != null && message.Contains(waypointBundle, StringComparison.OrdinalIgnoreCase)
            && (message.StartsWith("Rejected Customs bundle ", StringComparison.Ordinal)
                || message.StartsWith("Rejected Ground Zero bundle ", StringComparison.Ordinal)
                || message.StartsWith("Error loading navMeshBundle:", StringComparison.Ordinal)
                || message.StartsWith("Bundle did not contain a NavMeshData asset", StringComparison.Ordinal)))
            waypointRejected = true;
    }

    public void Dispose() => Finish();

    internal void Finish()
    {
        if (active == this) active = null;
        if (listenerAttached) Logger.Listeners.Remove(this);
        listenerAttached = false;
        if (!saved) Save(false, null, null, true);
    }

    internal void Save(bool pathingReady, bool? scannerSettled, int? scannerEstimatedAgent, bool partial = false)
    {
        Snapshot? settled = null;
        var pathing = new Provider(Expected.Pathing ? "unresolved" : "absent", Expected.Pathing ? "unresolved" : "absent");
        var waypoints = new Provider(Expected.Waypoints ? "unresolved" : "absent", Expected.Waypoints ? "unresolved" : "absent");
        var conflicts = new List<string>();
        bool stable = false;
        if (!partial)
        {
            try
            {
                settled = Capture();
                pathing = ReadPathing(pathingReady);
                waypoints = ReadWaypoints(settled);
                stable = after?.DoorLinks != null && after.DoorLinks == settled.DoorLinks
                    && after.Surfaces.SequenceEqual(settled.Surfaces);
                CheckConflicts(pathing, waypoints, settled, conflicts);
                if (candidateHash != null && (pathing is not { State: "registered", Agent: -334000983 }
                    || before?.Surfaces is not [{ Valid: true, Agent: -334000983, Name: "NavMesh-Road" } road]
                    || pathing.Handle == road.Handle || !before.Surfaces.SequenceEqual(settled.Surfaces)
                    || settled.DuplicateLinks.Length != 0))
                    conflicts.Add("unverified-interchange-trial");
            }
            catch (Exception error) { problem = error.GetType().Name; }
        }
        int? agent = scannerEstimatedAgent ?? (waypoints.Valid ? waypoints.Agent : null) ?? pathing.Agent ??
            settled?.Surfaces.FirstOrDefault(surface => surface.Valid)?.Agent;
        bool hasHandles = pathing.Valid || waypoints.Valid || settled?.Surfaces.Any(surface => surface.Valid) == true;
        string surfaceEvidence = hasHandles ? "registered-handles" : scannerSettled == true ? "scanner-only" : "unavailable";
        bool complete = !partial && initializations == 1 && before != null && stable && problem == null
            && scannerSettled != false && (hasHandles || scannerSettled == true)
            && (!Expected.Pathing || pathing.Ready) && pathing.State != "unresolved" && waypoints.State != "unresolved";
        string state = conflicts.Count > 0 ? "conflicting" : !complete ? "unresolved"
            : Expected.Bundle ? waypoints.State
            : pathing.State == "registered" || Mode == "Pathing" && pathing.State == "stock" ? "registered"
            : Expected.Waypoints || pathing.State == "fallback" ? "fallback" : "stock";
        string meshState = state is "conflicting" or "unresolved" ? state
            : pathing.State == "registered" || waypoints.State == "registered" ? "replaced" : "stock";

        var observation = new { schema = 1, run, map, world = 1, navigation = Mode, expectedStack = Expected, plugins = Plugins,
            state, meshState, surfaceEvidence, candidateHash, complete, initializations, agent, scannerSettled, scannerEstimatedAgent,
            scannerAgentFiltered = scannerEstimatedAgent.HasValue ? (bool?)false : null,
            stable, before, after, settled, pathing, waypoints, conflicts, harmony, duplicateLinks = settled?.DuplicateLinks ?? [], problem };
        string json = JsonSerializer.Serialize(observation, Json);
        using var writer = new StreamWriter(File.Open(output, FileMode.CreateNew, FileAccess.Write, FileShare.Read));
        writer.Write(json);
        saved = true;
    }

    private Provider ReadPathing(bool ready)
    {
        if (!Expected.Pathing) return new("absent", "absent");
        var mesh = pathingData?.GetValue(null) as NavMeshData;
        var handle = pathingInstance?.GetValue(null) is NavMeshDataInstance instance ? instance : default;
        int? agent = mesh != null ? mesh.buildSettings.agentTypeID : pathingAgent?.GetValue(null) as int?;
        bool valid = handle.valid;
        bool mapped = string.Equals(pathingMap?.GetValue(null) as string, map, StringComparison.OrdinalIgnoreCase);
        bool stockWasActive = before?.Surfaces.Any(surface => surface.Valid && surface.Name == stockName && surface.Agent == agent) == true;
        string state = ready && pathingInstance != null && pathingData != null && pathingMap != null
            ? valid && mapped && mesh != null && stockWasActive && stockEmptied == true && fillRejection == null ? "registered"
                : !valid && mesh == null && !mapped && fillRejection == "surface-detached" && Expected.Bundle ? "deferred"
                : !valid && mesh == null && !mapped && fillRejection != null ? "fallback"
                : !valid && mesh == null && !mapped && map.ToLowerInvariant() is not ("shoreline" or "woods" or "interchange") ? "stock"
                : "unresolved"
            : "unresolved";
        string load = mesh != null ? "asset-loaded" : fillRejection ?? (state == "stock" ? "not-applicable" : "unresolved");
        return new(state, load, handle.id == 0 ? null : handle.id, valid, agent, stockEmptied, ready, fillRejection);
    }

    private Provider ReadWaypoints(Snapshot settled)
    {
        if (!Expected.Waypoints) return new("absent", "absent");
        var handle = replacement != null && waypointInstance?.GetValue(replacement) is NavMeshDataInstance instance ? instance : default;
        bool valid = handle.valid;
        bool customs = map.Equals("bigmap", StringComparison.OrdinalIgnoreCase);
        bool groundZero = map.ToLowerInvariant() is "sandbox" or "sandbox_high";
        int agent = customs ? 1479372276 : groundZero ? -1923039037 : 0;
        var original = before?.Surfaces.Where(surface => surface.Valid && surface.Agent == agent).ToArray() ?? [];
        bool removed = original.Length > 0 && after != null
            && (!customs || original is [{ Name: "NavMesh-Main_Customs" }])
            && (!groundZero || before?.Surfaces is [{ Valid: true, Name: "NavMesh-Global" }])
            && original.All(surface => after.Surfaces.Any(current => current.Id == surface.Id && !current.Valid))
            && settled.Surfaces.All(surface => !surface.Valid || surface.Agent != agent);
        bool unchanged = before != null && after != null && before.Surfaces.SequenceEqual(after.Surfaces);
        string load = !waypointBundlePresent ? "no-bundle" : !waypointEnabled ? "disabled" : waypointAttempts > 0 ? "asset-loaded"
            : waypointRejected ? "rejected" : "unresolved";
        bool ready = initializations == 1 && after != null;
        string state = ready && valid && waypointApplied == true && waypointAttempts == 1 && waypointAgent == agent && removed ? "registered"
            : ready && !valid && unchanged && (load is "no-bundle" or "disabled" or "rejected" || waypointApplied == false) ? "fallback"
            : "unresolved";
        return new(state, load, handle.id == 0 ? null : handle.id, valid, waypointAgent, removed, ready,
            waypointApplied == false ? "no-replaceable-surface" : null);
    }

    private static void CheckConflicts(Provider pathing, Provider waypoints, Snapshot settled, List<string> conflicts)
    {
        if (pathing.Valid && waypoints.Valid) conflicts.Add("multiple-replacement-handles");
        if (pathing.Valid && pathing.StockRemoved == false) conflicts.Add("pathing-stock-not-emptied");
        if (waypoints.Valid && settled.Surfaces.Any(surface => surface.Valid && surface.Agent == waypoints.Agent))
            conflicts.Add("waypoints-and-stock-surfaces");
        if (settled.Surfaces.Where(surface => surface.Valid && surface.DataId != null)
            .GroupBy(surface => (surface.DataId, surface.Agent, surface.At, surface.Rotation)).Any(group => group.Count() > 1))
            conflicts.Add("duplicate-surface-registration");
        if (settled.DuplicateLinks.Any(duplicate => duplicate.Links.Select(link => link.Id).Distinct().Count() > 1 &&
            duplicate.Links.Any(link => link.Owner != "stock")))
            conflicts.Add("duplicate-provider-door-links");
    }

    private static Snapshot Capture()
    {
        var surfaces = new List<Surface>();
        foreach (var surface in NavMeshSurface.activeSurfaces)
        {
            if (surface == null) continue;
            var handle = surface.navMeshDataInstance;
            var data = surface.navMeshData;
            var position = surface.m_LastPosition;
            var rotation = surface.m_LastRotation;
            surfaces.Add(new(surface.GetInstanceID(), data == null ? null : data.GetInstanceID(), surface.agentTypeID, handle.id,
                handle.valid, data == null ? null : data.name, new(position.x, position.y, position.z),
                new(rotation.x, rotation.y, rotation.z, rotation.w)));
        }
        var registry = Object.FindObjectOfType<BotDoorsController>()?._navMeshDoorLinks;
        var associations = new List<(int Id, string Door, DoorLink Link)>();
        if (registry != null)
        {
            foreach (var link in registry)
            {
                var door = link?.Door;
                if (link == null || door == null || !link.gameObject.activeInHierarchy) continue;
                string owner = link.name.StartsWith("PathingFixes_Door_", StringComparison.Ordinal) ? "pathing"
                    : link.name.StartsWith("DoorLink_Custom_", StringComparison.Ordinal) ? "waypoints" : "stock";
                associations.Add((door.GetInstanceID(), door.Id, new(link.GetInstanceID(), owner)));
            }
        }
        var duplicates = associations.GroupBy(association => association.Id).Where(group => group.Count() > 1)
            .Select(group => new Duplicate(group.First().Door, group.Select(association => association.Link).ToArray()))
            .OrderBy(duplicate => duplicate.Door, StringComparer.Ordinal).ToArray();
        return new(surfaces.OrderBy(surface => surface.Id).ToArray(), registry?.Count, duplicates);
    }

    private PatchOwner[] ReadPatchOwners(MethodBase init)
    {
        var rows = new List<PatchOwner>();
        foreach (var target in Harmony.GetAllPatchedMethods())
        {
            if (Harmony.GetPatchInfo(target) is not { } patches) continue;
            var stages = new[] { ("prefix", patches.Prefixes), ("postfix", patches.Postfixes),
                ("transpiler", patches.Transpilers), ("finalizer", patches.Finalizers) };
            if (target != init && !stages.SelectMany(stage => stage.Item2).Any(patch =>
                    patch.PatchMethod.DeclaringType?.Assembly is { } assembly && (assembly == pathingAssembly || assembly == waypointsAssembly)))
                continue;
            foreach (var (stage, methods) in stages)
                foreach (var patch in methods)
                    rows.Add(new($"{target.DeclaringType?.FullName}.{target.Name}", stage, patch.owner,
                        $"{patch.PatchMethod.DeclaringType?.FullName}.{patch.PatchMethod.Name}"));
        }
        return rows.OrderBy(row => row.Target, StringComparer.Ordinal).ToArray();
    }
}
