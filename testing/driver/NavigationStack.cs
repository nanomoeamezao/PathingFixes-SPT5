using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace RaidDriver;

internal sealed record NavigationStack(bool Pathing, bool Waypoints, bool Bundle, bool Orbit, bool Sain, bool Mixer)
{
    internal static string ObserverCapture(string directory, int pid, DateTime sinceUtc) =>
        Directory.EnumerateFiles(directory, $"*-{pid}.jsonl").Single(path =>
            DateTime.TryParseExact(Path.GetFileNameWithoutExtension(path), $"yyyyMMdd-HHmmss-fff'-{pid}'",
                CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out var created)
            && created >= sinceUtc && created <= DateTime.UtcNow);

    internal const string PathingFixesId = "com.fums.pathingfixes";
    internal const string WaypointsId = "xyz.drakia.waypoints";

    internal bool Allows(string navigation, bool empty) => navigation switch
    {
        "Current" => Pathing && (!Bundle || Waypoints) && (!Sain || Waypoints) && (!Mixer || Orbit && Sain),
        "Stock" => Isolated(empty, false, false, false),
        "WaypointsOnly" => Isolated(empty, false, true, false),
        "Waypoints" => Isolated(empty, false, true, true),
        "Pathing" => Isolated(empty, true, false, false),
        "Combined" => Isolated(empty, true, true, true),
        _ => false
    };

    private bool Isolated(bool empty, bool pathing, bool waypoints, bool bundle) =>
        empty && !Orbit && !Sain && !Mixer && Pathing == pathing && Waypoints == waypoints && Bundle == bundle;

    internal bool AllowsPlugins(string navigation, IEnumerable<string> activeIds)
    {
        if (navigation == "Current") return true;
        var remaining = new HashSet<string>(StringComparer.Ordinal)
        {
            "com.sptushonka.core", "com.sptushonka.custom", "com.sptushonka.debugging", "com.sptushonka.singleplayer",
            "com.bepis.bepinex.configurationmanager", "local.spt.raidobserver", "local.spt.navraiddriver", "local.spt.navscanner"
        };
        if (Pathing) remaining.Add(PathingFixesId);
        if (Waypoints) remaining.Add(WaypointsId);
        return activeIds.All(remaining.Remove) && remaining.Count == 0;
    }
}
