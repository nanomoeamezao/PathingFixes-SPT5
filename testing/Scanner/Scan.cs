using System.Buffers;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using Comfort.Common;
using EFT;
using HarmonyLib;
using Il2CppInterop.Runtime.Injection;
using UnityEngine;

namespace NavScanner;

[BepInPlugin(Id, "Navigation Scanner", "0.1.0")]
[BepInDependency("com.sptushonka.core", "5.0.0")]
[BepInProcess("EscapeFromTarkov.exe")]
public sealed partial class Scan : BasePlugin
{
    private const string Id = "local.spt.navscanner";
    private const string TestProfile = "SAINTest";
    private const int TargetLimit = 20000;
    private const long WorkBudgetMs = 480000;
    private const int FrameBudgetMs = 24;
    private static Scan? active;
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
    private Request request = null!;
    private StreamWriter output = null!;
    private IEnumerator<int>? work;
    private Player? player;
    private nint worldPointer;
    private long loadDeadline, started, previousTickAt, nextRosterReport;
    private int sequence, ticks, previousTicks, stableMeshChecks, agentType, standableExtraMask;
    private bool finished, meshReady, truncated;
    private Vector3 previousMeshPoint;

    private sealed record Request(string Run, string Map, string Mode, string Variant, int World,
        string Output, string Profile, string Build, string? Feed, string? Catalog, WalkRequest[]? Walks, string? RebuildTarget,
        FocusPair[]? Focus, string? Stack);
    private sealed record FocusPair(string Target, string Origin);
    private sealed record WalkRequest(string Target, string Origin, string Direction, bool OpenDoor = false, bool FirstEntry = false);

    public override void Load()
    {
        var path = Environment.GetEnvironmentVariable("ORBIT_NAV_SCAN_REQUEST");
        if (string.IsNullOrEmpty(path)) return;
        try
        {
            if (!Path.IsPathFullyQualified(path)) throw new InvalidDataException("Scanner request needs an absolute path.");
            request = JsonSerializer.Deserialize<Request>(File.ReadAllText(path), Json)
                ?? throw new InvalidDataException("Scanner request is empty.");
            if (request.Profile != TestProfile || request.World < 1 || string.IsNullOrWhiteSpace(request.Run)
                || string.IsNullOrWhiteSpace(request.Map) || string.IsNullOrWhiteSpace(request.Build)
                || request.Mode is not ("Scan" or "Walk") || request.Variant is not ("Reference" or "Candidate")
                || string.IsNullOrWhiteSpace(request.Output) || !AbsoluteFile(request.Output)
                || !AbsoluteFile(request.Feed) || !AbsoluteFile(request.Catalog)
                || request.RebuildTarget != null && (request.Variant != "Candidate" || request.Mode != "Scan"
                    || request.Feed != null || RebuildWindow.For(request.Map, request.RebuildTarget, 0, 0) == null)
                || (request.Walks?.Length ?? 0) > 16
                || request.Focus is { } focus && (focus.Length is 0 or > 128 || request.Variant != "Candidate"
                    || request.Feed != null || request.RebuildTarget != null || focus.Distinct().Count() != focus.Length
                    || focus.Any(pair => pair == null || string.IsNullOrWhiteSpace(pair.Target)
                        || pair.Origin?.StartsWith("spawn:", StringComparison.Ordinal) != true)
                    || request.Mode == "Walk" && request.Walks is not { Length: > 0 }
                    || request.Walks?.Any(w => w == null || w.OpenDoor || w.FirstEntry
                        || !focus.Contains(new FocusPair(w.Target, w.Origin))) == true)
                || request.Walks is { Length: > 0 } walks && walks.Any(w => w?.OpenDoor == true)
                    && (request.Mode != "Walk" || walks.Length != 1 || walks[0].Direction != "forward"
                        || walks[0].Target?.StartsWith("door:", StringComparison.Ordinal) != true)
                || request.Walks?.Any(w => w == null || string.IsNullOrWhiteSpace(w.Target)
                    || w.FirstEntry && (request.Mode != "Walk" || w.OpenDoor || w.Direction != "forward"
                        || !w.Target.StartsWith("exit:", StringComparison.Ordinal))
                    || string.IsNullOrWhiteSpace(w.Origin) || w.Direction is not ("forward" or "reverse")) == true)
                throw new InvalidDataException("Invalid scanner request.");
            output = new StreamWriter(File.Open(request.Output, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
                { AutoFlush = true };
            active = this;
            Write("loaded", new { schema = 1, target_limit = TargetLimit, work_budget_ms = WorkBudgetMs,
                frame_budget_ms = FrameBudgetMs, request.Focus, request.Stack });
            var harmony = new Harmony(Id);
            harmony.Patch(AccessTools.Method(typeof(GameWorld), nameof(GameWorld.DoWorldTick)),
                postfix: new HarmonyMethod(typeof(Scan), nameof(WorldTick)));
            if (request.Mode == "Walk") HookWalking(harmony);
            ClassInjector.RegisterTypeInIl2Cpp<ScanLoop>();
            AddComponent<ScanLoop>().Scanner = this;
            loadDeadline = Environment.TickCount64 + 480000;
        }
        catch (Exception error)
        {
            Fail("startup_error", error);
        }
    }

    private static bool AbsoluteFile(string? path) => path == null || Path.IsPathFullyQualified(path);

    private static void WorldTick(GameWorld __instance)
    {
        if (active is { finished: false } scanner && scanner.worldPointer == __instance.Pointer)
            scanner.ticks++;
    }

    private GameWorld? VerifiedWorld(long now)
    {
        var world = Singleton<GameWorld>.Instance;
        var game = Singleton<AbstractGame>.Instance?.TryCast<LocalGame>();
        if (world == null || game?.Status != GameStatus.Started)
        {
            if (worldPointer != 0) Finish("abort", "world_ended");
            else if (now >= loadDeadline) Finish("abort", "world_timeout");
            return null;
        }

        var local = world.MainPlayer;
        if (!world.IsLocalGame() || world.TryCast<ClientLocalGameWorld>() == null
            || world.TryCast<HideoutGameWorld>() != null || world.TryCast<NarrateGameWorld>() != null
            || !string.Equals(world.LocationId, request.Map, StringComparison.OrdinalIgnoreCase)
            || game._raidSettings is not { mode: ELocalMode.PVE_OFFLINE,
                transitionType: ELocationTransition.None or ELocationTransition.Common }
            || local == null || !local.IsYourPlayer || local.IsAI || local.HealthController?.IsAlive != true
            || local.Profile?.Nickname != TestProfile || string.IsNullOrEmpty(local.ProfileId) || local.ProfileId != game.ProfileId
            || (worldPointer != 0 && (world.Pointer != worldPointer || local.Pointer != player?.Pointer)))
        {
            Finish("abort", "unexpected_world_or_player");
            return null;
        }

        var registered = world.RegisteredPlayers;
        var living = world.AllAlivePlayersList;
        var owners = Singleton<IBotGame>.Instance?.BotsController?.Bots?.BotOwners;
        int? botCount = null;
        if (owners != null)
        {
            botCount = 0;
            foreach (var owner in owners)
                if (owner != null) botCount++;
        }
        if (registered == null || living == null || registered.Count != 1 || living.Count != 1
            || registered[0]?.Pointer != local.Pointer || living[0]?.Pointer != local.Pointer
            || botCount > 0)
        {
            Write("roster", new { registered = registered?.Count, alive = living?.Count, owners = botCount, empty = false, ticks });
            Finish("abort", "unexpected_roster");
            return null;
        }

        if (worldPointer == 0)
        {
            player = local;
            worldPointer = world.Pointer;
            started = previousTickAt = now;
            Write("world", new { status = "Started", map_actual = world.LocationId, empty = true,
                raid_mode = game._raidSettings.mode.ToString(),
                registered = registered.Count, alive = living.Count, owners = botCount, player = true });
        }
        if (ticks != previousTicks)
        {
            previousTicks = ticks;
            previousTickAt = now;
        }
        if (now >= nextRosterReport)
        {
            Write("roster", new { registered = registered.Count, alive = living.Count, owners = botCount,
                empty = true, ticks, mesh_ready = meshReady });
            nextRosterReport = now + 1000;
        }
        if (now - previousTickAt > 8000 || now - started > WorkBudgetMs)
        {
            Finish("abort", now - previousTickAt > 8000 ? "stale_world" : "scan_timeout");
            return null;
        }
        return world;
    }

    internal void Update()
    {
        if (finished) return;
        try
        {
            var now = Environment.TickCount64;
            var world = VerifiedWorld(now);
            if (world == null || ticks < 5 || now - started < 2500) return;
            if (work == null)
            {
                var local = player!;
                if (local.MovementContext == null || local.MovementContext.GroundMask == 0 || !Finite(local.Position))
                {
                    if (now - started > 12000) Finish("abort", "player_movement_unavailable");
                    return;
                }
                var levelBorder = LayerMask.NameToLayer("LevelBorder");
                if (levelBorder >= 0 && !Physics.GetIgnoreLayerCollision(local.gameObject.layer, levelBorder))
                    standableExtraMask = 1 << levelBorder;
                work = Survey().GetEnumerator();
            }
            var frame = Stopwatch.GetTimestamp();
            while (Stopwatch.GetElapsedTime(frame).TotalMilliseconds < FrameBudgetMs)
            {
                if (!work.MoveNext())
                {
                    Finish(truncated ? "abort" : "complete", truncated ? "search_limit" : "survey_complete");
                    return;
                }
                if (work.Current != 0) break;
            }
        }
        catch (Exception error)
        {
            Fail("scan_error", error);
        }
    }

    private IEnumerable<int> Survey()
    {
        foreach (var step in Discover(false)) yield return step;
        foreach (var step in ReadCatalogPoints()) yield return step;
        agentType = ReadAgentType();
        var seeds = targets.Values.Where(t => t.Type == "spawn" && t.Active)
            .OrderByDescending(t => t.Source == "catalog").ThenBy(t => t.Key, StringComparer.Ordinal)
            .Select(t => t.Position).ToArray();
        while (stableMeshChecks < 3)
        {
            if (Environment.TickCount64 - started >= 40000)
            {
                Finish("abort", "mesh_unavailable_or_unsettled");
                yield return 1;
                yield break;
            }
            Vector3? ground = null;
            foreach (var seed in seeds)
            {
                ground = GroundAnchor(seed);
                yield return 0;
                if (ground.HasValue) break;
            }
            if (ground is { } point)
            {
                stableMeshChecks = (point - previousMeshPoint).sqrMagnitude <= .25f ? stableMeshChecks + 1 : 1;
                previousMeshPoint = point;
            }
            else stableMeshChecks = 0;
            var nextCheck = Environment.TickCount64 + 1000;
            while (Environment.TickCount64 < nextCheck && stableMeshChecks < 3) yield return 1;
        }
        meshReady = true;
        Write("mesh", new { status = "settled", ticks, agent_type = agentType, agent_filtered = false,
            at = Point(previousMeshPoint), level_border_support = standableExtraMask != 0 });
        foreach (var step in SelectOrigins()) yield return step;
        foreach (var step in ProbeTargets()) yield return step;

        while (Environment.TickCount64 - started < 16000) yield return 1;
        foreach (var step in Discover(true)) yield return step;
        foreach (var step in ProbeTargets()) yield return step;
        if (request.Mode == "Walk")
            foreach (var step in WalkRoutes()) yield return step;
        foreach (var step in Discover(true)) yield return step;
        foreach (var step in ProbeTargets()) yield return step;
        foreach (var step in MatchCatalog()) yield return step;
        if (request.RebuildTarget != null)
            foreach (var step in PreviewRebuild(request.RebuildTarget)) yield return step;
    }

    private void Fail(string reason, Exception error)
    {
        Log.LogError($"Navigation scanner stopped: {reason}, {error.GetType().Name} in {error.TargetSite?.Name}");
        if (output != null)
        {
            Write("error", new { reason, error = error.GetType().Name, member = error.TargetSite?.Name });
            Finish("abort", reason);
        }
        else finished = true;
    }

    private void Finish(string kind, string reason)
    {
        if (finished) return;
        finished = true;
        StopMotion();
        Write(kind, new { reason, ticks, targets = targets.Count, paths = pathCount, walks = walkCount,
            mesh_ready = meshReady, settled = meshReady, roster_ok = kind == "complete",
            truncated, world_verified = worldPointer != 0 });
        output.Dispose();
        active = null;
    }

    private void Write(string kind, object details)
    {
        var buffer = new ArrayBufferWriter<byte>();
        using (var json = new Utf8JsonWriter(buffer))
        {
            json.WriteStartObject();
            json.WriteString("kind", kind);
            json.WriteString("run", request.Run);
            json.WriteNumber("world", request.World);
            json.WriteString("map", request.Map);
            json.WriteString("mode", request.Mode);
            json.WriteString("variant", request.Variant);
            json.WriteString("build", request.Build);
            json.WriteNumber("seq", ++sequence);
            json.WriteNumber("frame", Time.frameCount);
            if (kind is "walk_start" or "walk" or "world" or "complete") json.WriteString("utc", DateTime.UtcNow);
            foreach (var property in JsonSerializer.SerializeToElement(details, Json).EnumerateObject())
                property.WriteTo(json);
            json.WriteEndObject();
        }
        output.WriteLine(Encoding.UTF8.GetString(buffer.WrittenSpan));
    }

    private static float[] Point(Vector3 point) => [point.x, point.y, point.z];
    private static bool Finite(Vector3 point) => float.IsFinite(point.x) && float.IsFinite(point.y) && float.IsFinite(point.z);
}

internal sealed class ScanLoop(IntPtr pointer) : MonoBehaviour(pointer)
{
    internal Scan? Scanner;
    private void LateUpdate() => Scanner?.Update();
}
