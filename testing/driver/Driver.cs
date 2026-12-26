using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using BepInEx;
using BepInEx.Configuration;
using BepInEx.Unity.IL2CPP;
using Comfort.Common;
using EFT;
using EFT.UI.Screens;
using HarmonyLib;
using Il2CppInterop.Runtime.Injection;
using UnityEngine;
using static RaidDriver.NavigationStack;

namespace RaidDriver;

[BepInPlugin("local.spt.navraiddriver", "Navigation Raid Driver", "0.1.0")]
[BepInDependency("local.spt.raidobserver", "0.1.1")]
[BepInDependency("com.sptushonka.singleplayer", "5.0.0")]
[BepInDependency("com.sptushonka.custom", "5.0.0")]
[BepInProcess("EscapeFromTarkov.exe")]
public sealed class Driver : BasePlugin
{
    private enum Phase { Menu, Entry, Raid, Results, Done }

    private Phase phase;
    private const string BigBrainId = "xyz.drakia.bigbrain";
    private const string OrbitId = "com.chazut.orbit";
    private const string OrbitObserverId = "local.spt.orbitobserver";
    private const string SainId = "me.sol.sain";
    private const string MixerId = "com.chazut.sainpersonalitymixer";
    private const string ScannerId = "local.spt.navscanner";

    private string trace = null!, run = null!, scan = null!, feed = null!, orbitEvents = null!;
    private TestDisplay display = null!;
    private StreamReader? observer, scanner, orbitObserver;
    private PropertyInfo? doorLinksBuilt, sainWorldComponent;
    private NavigationProbe? navigationProbe;
    private JsonElement trialSpec;
    private int minimumSamples, samples, pathingInit;
    private int? scannerEstimatedAgent;
    private long next, deadline, phaseDeadline, exitAfter;
    private bool selected, sawWorld, mapped, disposed, menu, scannerComplete, scannerAborted;
    private bool focused, cleanDisposal, cleanScan, initialMenu;
    private bool withOrbit, withSain, withMixer, botTrial, catalog, catalogSeen;
    private bool orbitReady, orbitCatalogue, orbitDisposed, orbitFeed, stackVerified, scannerSettled;
    private string? previous, lastScreen, trialResult;

    public override void Load()
    {
        string? request = Environment.GetEnvironmentVariable("ORBIT_NAV_RUN_REQUEST");
        if (request == null) return;
        var root = Path.GetFullPath(Path.Combine(BepInEx.Paths.BepInExRootPath, ".."));
        var testing = Path.GetDirectoryName(root)!;
        if (!string.Equals(testing, Environment.GetEnvironmentVariable("ORBIT_NAV_TEST_ROOT"), StringComparison.OrdinalIgnoreCase)
            || !string.Equals(Path.GetFileName(root), "runtime", StringComparison.OrdinalIgnoreCase)
            || !File.Exists(Path.Combine(root, "NavTest", "ready"))
            || !PrivatePath(request, Path.Combine(testing, "work"))) return;

        trace = Path.Combine(Path.GetDirectoryName(request)!, "driver.log");
        try
        {
            var file = new FileInfo(request);
            if (file.Length > 65536 || Singleton<GameWorld>.Instance != null)
                throw new InvalidDataException("Invalid request or existing world");
            using var document = JsonDocument.Parse(File.ReadAllText(request));
            var payload = document.RootElement;
            run = payload.GetProperty("run").GetString()!;
            Entry.MapId = payload.GetProperty("map").GetString()!;
            scan = payload.GetProperty("output").GetString()!;
            var stack = payload.GetProperty("expectedStack");
            withOrbit = stack.GetProperty("orbit").GetBoolean();
            withSain = stack.GetProperty("sain").GetBoolean();
            withMixer = stack.GetProperty("mixer").GetBoolean();
            var expected = new NavigationStack(stack.GetProperty("pathing").GetBoolean(),
                stack.GetProperty("waypoints").GetBoolean(), stack.GetProperty("bundle").GetBoolean(),
                withOrbit, withSain, withMixer);
            string navigation = payload.GetProperty("navigation").GetString()!;
            botTrial = payload.TryGetProperty("botTrial", out var trial);
            if (botTrial) trialSpec = trial.Clone();
            string attempt = Path.GetDirectoryName(request)!;
            if (withOrbit)
            {
                feed = payload.GetProperty("feed").GetString()!;
                if (!PrivatePath(feed, attempt) || Path.GetDirectoryName(feed) != attempt)
                    throw new InvalidDataException("Invalid ORBIT feed path");
                orbitEvents = Path.ChangeExtension(feed, "events.jsonl");
            }
            catalog = payload.TryGetProperty("catalog", out var catalogPath);
            if (catalog && (!PrivatePath(catalogPath.GetString()!, attempt) || new FileInfo(catalogPath.GetString()!).Length == 0))
                throw new InvalidDataException("Missing private map catalogue");
            Entry.Empty = payload.GetProperty("mode").GetString() is "Scan" or "Walk";
            focused = payload.TryGetProperty("focus", out var pairs);
            bool fillTrial = payload.TryGetProperty("candidateManifest", out var recipe);
            if (fillTrial && (!Entry.Empty || !payload.GetProperty("invisible").GetBoolean()
                || Entry.MapId != "Interchange" || navigation != "Pathing"
                || payload.GetProperty("variant").GetString() != "Candidate"
                || payload.GetProperty("stack").GetString() != (focused ? "PathingTrialFocus" : "PathingTrial")
                || recipe.GetProperty("sha256").GetString()?.Length != 64))
                throw new InvalidDataException("Invalid Interchange trial");
            if (focused && (!Entry.Empty || !payload.GetProperty("invisible").GetBoolean()
                || navigation == "Current" || payload.GetProperty("variant").GetString() != "Candidate"
                || payload.GetProperty("stack").GetString() != navigation + (fillTrial ? "TrialFocus" : "Focus")
                || pairs.GetArrayLength() is 0 or > 128))
                throw new InvalidDataException("Invalid screening request");
            int timeout = payload.GetProperty("timeoutSeconds").GetInt32();
            minimumSamples = Entry.Empty ? 2 : payload.GetProperty("populatedSamples").GetInt32();
            if (!Guid.TryParseExact(run, "N", out _) || string.IsNullOrEmpty(Entry.MapId)
                || payload.GetProperty("profile").GetString() != "SAINTest" || payload.GetProperty("world").GetInt32() != 1
                || payload.GetProperty("mode").GetString() is not ("Scan" or "Walk" or "Populated")
                || (Entry.Empty && Environment.GetEnvironmentVariable("ORBIT_NAV_SCAN_REQUEST") != request)
                || !PrivatePath(scan, attempt) || timeout is < 120 or > 3600
                || catalog != Entry.Empty || !expected.Allows(navigation, Entry.Empty)
                || (botTrial && (Entry.Empty || !withOrbit || withMixer || trial.ValueKind != JsonValueKind.Object
                    || payload.GetProperty("variant").GetString() != "Candidate"))
                || minimumSamples is < 2 or > 1800 || !Entry.LocalMatchingInstalled())
                throw new InvalidDataException("Rejected navigation raid request");

            navigationProbe = new NavigationProbe(Path.Combine(attempt, "navigation.json"), run, Entry.MapId, navigation,
                expected, fillTrial ? recipe.GetProperty("sha256").GetString() : null);
            string directory = Path.Combine(BepInEx.Paths.BepInExRootPath, "RaidObserver");
            string capture = NavigationStack.ObserverCapture(directory, Environment.ProcessId, file.LastWriteTimeUtc);
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(request)!, "observer.path"), capture);
            observer = OpenLog(capture);
            var displayOptions = Environment.GetEnvironmentVariable("SPT_RAID_DISPLAY")?.Split(' ');
            bool invisible = payload.GetProperty("invisible").GetBoolean();
            if (displayOptions is not ["True", var desktop, var displayMode] ||
                !Guid.TryParse(desktop, out var desktopId) || desktopId == Guid.Empty ||
                (invisible ? displayMode != "--invisible-warp" || desktopId != Guid.Parse(run) : displayMode != "--background-warp"))
                throw new InvalidOperationException("Missing approved WARP display settings");
            display = TestDisplay.Attach(directory, Record)
                ?? throw new InvalidOperationException("Missing approved WARP display settings");
            if (Entry.Empty && Entry.MapId is "Lighthouse" or "Woods" or "TarkovStreets")
            {
                var testHooks = new Harmony("local.spt.navraiddriver.empty");
                testHooks.Patch(AccessTools.Method(typeof(EFT.Vehicle.BtrController._InitServer_d__56), "MoveNext"),
                    prefix: new HarmonyMethod(typeof(Driver), nameof(SkipBtrServer)));
                Record("empty-raid BTR server hook installed");
            }
            long now = Environment.TickCount64;
            deadline = now + timeout * 1000L;
            phaseDeadline = now + 180000;
            ClassInjector.RegisterTypeInIl2Cpp<DriverLoop>();
            AddComponent<DriverLoop>().Driver = this;
            Record($"accepted map={Entry.MapId} empty={Entry.Empty}");
        }
        catch (Exception error) { Fail(error); }
    }

    private static bool SkipBtrServer(EFT.Vehicle.BtrController._InitServer_d__56 __instance)
    {
        if (__instance.__1__state != -1) return true;
        __instance.__1__state = -2;
        var completion = __instance.__t__builder;
        completion.SetResult();
        __instance.__t__builder = completion;
        return false;
    }

    private static bool PrivatePath(string path, string directory) => Path.IsPathFullyQualified(path) &&
        Path.GetFullPath(path).StartsWith(Path.TrimEndingDirectorySeparator(directory) + Path.DirectorySeparatorChar,
            StringComparison.OrdinalIgnoreCase);

    private static StreamReader OpenLog(string path) => new(File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite));

    private void Record(string action) => File.AppendAllText(trace, $"{DateTime.UtcNow:O} {phase} {action}\n");

    private void Finish(string reason)
    {
        phase = Phase.Done;
        navigationProbe?.Finish();
        observer?.Dispose();
        scanner?.Dispose();
        orbitObserver?.Dispose();
        Record(reason);
    }

    private void Fail(Exception error)
    {
        Log.LogError($"Navigation raid stopped: {error.GetType().Name} in {error.TargetSite?.Name}");
        if (error is InvalidOperationException && error.TargetSite?.DeclaringType?.Assembly == typeof(Driver).Assembly)
            Log.LogError(error.Message);
        try { Finish($"error {error.GetType().Name} {error.TargetSite?.Name}"); }
        catch (IOException) { }
    }

    internal void Update()
    {
        long now = Environment.TickCount64;
        if (phase == Phase.Done || now < next) return;
        next = now + 500;
        try
        {
            if (now > deadline || now > phaseDeadline)
            {
                Finish($"timeout phase={phase} samples={samples} catalog={catalogSeen} orbitCatalog={orbitCatalogue} orbitFeed={orbitFeed} orbitDisposed={orbitDisposed} trial={trialResult}");
                return;
            }
            ReadObserver();
            if (withOrbit) ReadOrbitEvidence();
            if (phase == Phase.Raid)
            {
                if (Entry.Empty) ReadScanner();
                if (!mapped || samples < minimumSamples || Entry.Empty && !(scannerComplete || scannerAborted)) return;
                if (!stackVerified)
                {
                    if (navigationProbe!.Expected.Pathing && (pathingInit != 1 || doorLinksBuilt?.GetValue(null) is not true))
                        throw new InvalidOperationException("Pathing Fixes did not complete BotsController.Init in the raid");
                    if (navigationProbe.Expected.Pathing) Record("pathing-fixes-init=verified");
                    if (withSain)
                    {
                        var component = sainWorldComponent?.GetValue(null);
                        var world = component?.GetType().GetProperty("GameWorld")?.GetValue(component) as GameWorld;
                        if (world == null || world.Pointer != Singleton<GameWorld>.Instance.Pointer)
                            throw new InvalidOperationException("SAIN did not activate in the current raid");
                        Record("sain-world=verified");
                    }
                    stackVerified = true;
                }
                if (!scannerAborted && (catalog && !catalogSeen || withOrbit && !(orbitReady && orbitCatalogue && orbitFeed)
                    || botTrial && trialResult == null)) return;
                display.Check(Record);
                navigationProbe!.Save(pathingInit == 1, Entry.Empty ? scannerSettled && scannerComplete : null, scannerEstimatedAgent);
                phase = Phase.Results;
                phaseDeadline = now + 120000;
                previous = null;
                Record($"leave samples={samples}");
                Exit.EndRaid();
                return;
            }

            var screen = EftScreenManager._instance?.CurrentScreenController?.ScreenType.ToString();
            if (screen != lastScreen)
            {
                lastScreen = screen;
                Record($"screen {screen}");
                if (phase == Phase.Entry && Entry.Describe() is { } info) Record(info);
            }
            if (phase == Phase.Menu && !selected && Entry.SelectMode() is { } select)
            {
                selected = true;
                Record(select);
                return;
            }
            if (phase == Phase.Menu && Entry.Ready() && display.WindowReady(Record))
            {
                CheckStack();
                display.Check(Record);
                phase = Phase.Entry;
                phaseDeadline = now + 60000;
                Record("menu");
                if (!focused || !initialMenu) next = now + 2000;
                return;
            }
            if (focused && phase == Phase.Entry && previous == null)
            {
                if (!Entry.Ready() || !display.WindowReady(Record)) return;
                display.Check(Record);
            }
            if (phase == Phase.Results)
            {
                if (!disposed || withOrbit && !orbitDisposed) return;
                if (menu && Entry.Ready())
                {
                    if (exitAfter == 0)
                    {
                        exitAfter = now + 15000;
                        Record("menu-ready");
                    }
                    if (now < exitAfter)
                    {
                        if (!focused || !cleanScan || !cleanDisposal || !scanner!.EndOfStream || !observer!.EndOfStream
                            || !File.Exists(Path.Combine(Path.GetDirectoryName(trace)!, "profile-settled"))) return;
                        Record("screening-ready");
                    }
                    Record("quit-from-menu");
                    Finish(scannerAborted ? "scanner-abort" : botTrial && trialResult != "extracted" ? "bot-trial-failed" : "complete");
                    Application.Quit();
                    return;
                }
            }

            string? step = phase switch
            {
                Phase.Entry => Entry.Step(previous),
                Phase.Results => Exit.Step(previous),
                _ => null
            };
            if (step == null) return;
            previous = step;
            Record(step);
            if (step == "raid-ready")
            {
                phase = Phase.Raid;
                phaseDeadline = deadline;
            }
        }
        catch (Exception error) { Fail(error); }
    }

    private void ReadObserver()
    {
        while (observer!.ReadLine() is { } line)
        {
            using var document = JsonDocument.Parse(line);
            var row = document.RootElement;
            string? kind = row.GetProperty("kind").GetString();
            int world = row.GetProperty("world").GetInt32();
            var data = row.GetProperty("data");
            if (kind is "error" or "hook_error") throw new InvalidOperationException("Observer reported a fault");
            if (kind == "world")
            {
                if (phase != Phase.Raid || sawWorld || world != 1)
                    throw new InvalidOperationException("Unexpected observer world");
                sawWorld = true;
            }
            if (kind == "map")
            {
                mapped = sawWorld && world == 1 && string.Equals(data.GetProperty("map").GetString(), Entry.MapId,
                    StringComparison.OrdinalIgnoreCase);
                if (!mapped) throw new InvalidOperationException("Wrong observer map");
            }
            if (Entry.Empty && kind == "bot") throw new InvalidOperationException("Bot present in an empty raid");
            if (kind == "ticks" && phase == Phase.Raid && mapped && world == 1
                && data.GetProperty("status").GetString() == "Started" && data.GetProperty("player").GetBoolean()
                && data.GetProperty("updates").GetInt32() > 0 && data.GetProperty("worldTicks").GetInt32() > 0
                && data.GetProperty("hookTicks").GetInt32() > 0)
            {
                var (_, player) = Exit.TestRaid();
                int active = data.GetProperty("active").GetInt32();
                if (Entry.Empty)
                {
                    var gameWorld = Singleton<GameWorld>.Instance;
                    foreach (var other in gameWorld.AllAlivePlayersList)
                        if (other != null && other.Pointer != player.Pointer)
                            throw new InvalidOperationException("Unexpected player in an empty raid");
                    if (active != 0) throw new InvalidOperationException("Active bots in an empty raid");
                    samples++;
                }
                else if (active > 0 && data.GetProperty("controllerTicks").GetInt32() > 0) samples++;
            }
            if (kind == "world_end")
            {
                if (phase != Phase.Results || world != 1 || !data.GetProperty("disposed").GetBoolean())
                    throw new InvalidOperationException("World ended without disposal");
                disposed = true;
                cleanDisposal = focused && data.TryGetProperty("disposeHook", out var hook) && hook.GetBoolean()
                    && data.TryGetProperty("disposeEvent", out var disposedEvent) && disposedEvent.GetBoolean()
                    && data.TryGetProperty("eventCleared", out var cleared) && cleared.GetBoolean()
                    && data.TryGetProperty("tracked", out var tracked) && tracked.GetInt32() == 0;
                Record("disposed");
            }
            if (kind == "menu" && phase == Phase.Menu && world == 0) initialMenu = true;
            if (kind == "menu" && disposed && world == 1) menu = true;
        }
    }

    private void ReadScanner()
    {
        if (scanner == null && File.Exists(scan)) scanner = OpenLog(scan);
        int lines = 0;
        while (lines++ < 4096 && scanner?.ReadLine() is { } line)
        {
            using var document = JsonDocument.Parse(line);
            var row = document.RootElement;
            string? kind = row.GetProperty("kind").GetString();
            if (!MatchesRun(row)) throw new InvalidOperationException("Unexpected scanner record");
            if (kind == "expected" && row.TryGetProperty("source", out var source) && source.GetString() == "catalog")
                catalogSeen = true;
            if (kind == "mesh" && row.GetProperty("status").GetString() == "settled")
            {
                if (scannerSettled) throw new InvalidOperationException("Unexpected duplicate scanner mesh record");
                if (row.GetProperty("agent_filtered").GetBoolean())
                    throw new InvalidOperationException("Expected unfiltered scanner navigation queries");
                scannerSettled = true;
                scannerEstimatedAgent = row.GetProperty("agent_type").GetInt32();
            }
            if (kind is not ("complete" or "abort")) continue;
            if (scannerComplete || scannerAborted)
                throw new InvalidOperationException("Unexpected scanner terminal record");
            scannerComplete = kind == "complete";
            cleanScan = focused && scannerComplete && scannerSettled && catalogSeen
                && row.TryGetProperty("truncated", out var truncated) && !truncated.GetBoolean()
                && row.TryGetProperty("roster_ok", out var roster) && roster.GetBoolean()
                && row.TryGetProperty("world_verified", out var verified) && verified.GetBoolean()
                && row.TryGetProperty("settled", out var settled) && settled.GetBoolean();
            scannerAborted = kind == "abort";
            Record($"scan-{kind}");
        }
    }

    private bool MatchesRun(JsonElement row) => row.GetProperty("run").GetString() == run
        && row.GetProperty("world").GetInt32() == 1
        && string.Equals(row.GetProperty("map").GetString(), Entry.MapId, StringComparison.OrdinalIgnoreCase);

    private void ReadOrbitEvidence()
    {
        if (orbitObserver == null && File.Exists(orbitEvents)) orbitObserver = OpenLog(orbitEvents);
        while (orbitObserver?.ReadLine() is { } line)
        {
            using var document = JsonDocument.Parse(line);
            var row = document.RootElement;
            if (!MatchesRun(row)) throw new InvalidOperationException("Unexpected ORBIT observer run");
            switch (row.GetProperty("kind").GetString())
            {
                case "ready": orbitReady = true; break;
                case "catalog": orbitCatalogue = true; break;
                case "disposed": orbitDisposed = true; break;
                case "error": throw new InvalidOperationException("ORBIT observer reported a fault");
                case "bot_trial" when botTrial:
                    var result = row.GetProperty("data");
                    string status = result.GetProperty("status").GetString() ?? "missing-status";
                    if (trialResult != null || phase != Phase.Raid && (phase != Phase.Menu
                        || status is not ("unsupported_target_or_state" or "invalid_route" or "unsupported_hooks")))
                        throw new InvalidOperationException("Unexpected bot trial result");
                    trialResult = status;
                    if (trialResult == "extracted" && (!result.GetProperty("trigger_inside").GetBoolean()
                        || !result.GetProperty("leave").GetBoolean() || !result.GetProperty("removed").GetBoolean()
                        || result.GetProperty("walked_distance").GetDouble() <= 0
                        || result.GetProperty("checkpoints").GetInt32() != result.GetProperty("required_checkpoints").GetInt32()
                        || new[] { "target", "origin", "direction", "state" }.Any(key =>
                            result.GetProperty(key).GetString() != trialSpec.GetProperty(key).GetString())
                        || result.TryGetProperty("error", out var trialError) && trialError.ValueKind != JsonValueKind.Null))
                        trialResult = "unverified-extraction";
                    Record($"bot-trial status={trialResult}");
                    break;
            }
        }
        if (!orbitFeed && orbitCatalogue && new FileInfo(feed).Length > 0)
        {
            using var reader = OpenLog(feed);
            using var document = JsonDocument.Parse(reader.ReadLine()!);
            if (!MatchesRun(document.RootElement) || string.IsNullOrEmpty(document.RootElement.GetProperty("target").GetString()))
                throw new InvalidOperationException("Unexpected ORBIT waypoint feed");
            orbitFeed = true;
            Record("orbit-catalog-and-feed=verified");
        }
    }

    private void CheckStack()
    {
        var plugins = IL2CPPChainloader.Instance.Plugins;
        var probe = navigationProbe!;
        probe.Plugins = plugins.Where(pair => pair.Value.Instance != null)
            .Select(pair => new NavigationProbe.Plugin(pair.Key, pair.Value.Metadata.Version.ToString()))
            .OrderBy(plugin => plugin.Id, StringComparer.Ordinal).ToArray();
        if (!probe.Expected.AllowsPlugins(probe.Mode, probe.Plugins.Select(plugin => plugin.Id)))
            throw new InvalidOperationException("Unexpected isolated client plugin set");
        foreach (var (id, expected) in new[] { (PathingFixesId, probe.Expected.Pathing), (WaypointsId, probe.Expected.Waypoints),
                     (BigBrainId, withSain), (ScannerId, Entry.Empty), (OrbitId, withOrbit), (OrbitObserverId, withOrbit),
                     (SainId, withSain), (MixerId, withMixer) })
        {
            bool active = plugins.TryGetValue(id, out var plugin) && plugin.Instance != null;
            if (active != expected) throw new InvalidOperationException($"Unexpected plugin state for {id}");
        }
        if (probe.Plugins.Any(plugin => new[] { "QuestingBots", "LootingBots", "Fika" }.Any(name =>
                plugin.Id.Contains(name, StringComparison.OrdinalIgnoreCase))))
            throw new InvalidOperationException("Unexpected incompatible client plugin");
        var init = AccessTools.Method(typeof(BotsController), nameof(BotsController.Init));
        var pathingAssembly = probe.Expected.Pathing ? plugins[PathingFixesId].Instance.GetType().Assembly : null;
        if (pathingAssembly != null)
        {
            var pathing = pathingAssembly.GetType("PathingFixes.PathingApi");
            doorLinksBuilt = pathing?.GetProperty("DoorLinksBuilt");
            if (doorLinksBuilt == null || pathing?.GetEvent("DoorLinksReady") is not { } ready
                || Harmony.GetPatchInfo(init)?.Postfixes.Any(patch => patch.owner == PathingFixesId) != true)
                throw new InvalidOperationException("Pathing Fixes Init hook is missing");
            ready.AddEventHandler(null, (Action)(() => pathingInit++));
        }
        probe.Attach(init, pathingAssembly, probe.Expected.Waypoints ? (BasePlugin)plugins[WaypointsId].Instance : null);
        if (withOrbit && !orbitReady) throw new InvalidOperationException("ORBIT observer did not initialize");
        if (withMixer)
        {
            var config = ((BasePlugin)plugins[MixerId].Instance).Config;
            var enabled = new ConfigDefinition("1. General", "Enabled");
            if (!Harmony.HasAnyPatches(MixerId) || !config.TryGetEntry<bool>(enabled, out var toggle) || !toggle.Value
                || new[] { "Normal", "Chad", "Wreckless", "Rat", "Snapping Turtle", "Coward", "Timmy", "GigaChad" }.Any(name =>
                    !config.TryGetEntry<float>(new ConfigDefinition("2. Personality chances", name), out var weight)
                    || weight.Value != (name == "Rat" ? 100f : 0f)))
                throw new InvalidOperationException("The active Mixer configuration does not force Rat");
            Record("mixer-rat=verified");
        }
        if (!withSain) return;
        var sain = plugins[SainId].Instance.GetType();
        sainWorldComponent = sain.Assembly.GetType("SAIN.Components.GameWorldComponent")?.GetProperty("Instance");
        var loaded = sain.GetProperty("LoadedPreset", BindingFlags.Public | BindingFlags.Static)?.GetValue(null);
        if (loaded == null || sainWorldComponent == null || Harmony.GetPatchInfo(init)?.Postfixes.Any(patch =>
            patch.PatchMethod.DeclaringType?.FullName == "SAIN.Patches.GameWorld.GetBotControllerPatch") != true)
            throw new InvalidOperationException("SAIN live preset or patches are missing");
        if (!withOrbit) return;
        var global = loaded?.GetType().GetProperty("GlobalSettings")?.GetValue(loaded);
        var general = global?.GetType().GetField("General")?.GetValue(global);
        var extract = general?.GetType().GetField("Extract")?.GetValue(general);
        if (extract?.GetType().GetField("SAIN_EXTRACT_TOGGLE")?.GetValue(extract) is not false)
            throw new InvalidOperationException("Disable SAIN Extract Behavior in the isolated preset and restart");
        Record("sain-extraction=off");
    }
}

internal sealed class DriverLoop(IntPtr pointer) : MonoBehaviour(pointer)
{
    internal Driver? Driver;
    private void Update() => Driver?.Update();
}
