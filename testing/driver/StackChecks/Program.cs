using RaidDriver;

var captures = Directory.CreateTempSubdirectory("capture-check-");
try
{
    File.WriteAllText(Path.Combine(captures.FullName, "20241225-230839-722-28328.jsonl"), "old");
    File.WriteAllText(Path.Combine(captures.FullName, "20241226-022816-599-28328.jsonl"), "live");
    File.WriteAllText(Path.Combine(captures.FullName, "20241226-022816-603-28329.jsonl"), "different");
    var file = NavigationStack.ObserverCapture(captures.FullName, 28328, new DateTime(2024, 12, 26, 2, 28, 12, DateTimeKind.Utc));
    Require(File.ReadAllText(file) == "live", "Reused PID selected an earlier capture");
}
finally
{
    foreach (var item in captures.GetFiles()) item.Delete();
    captures.Delete();
}

string[] baseIds =
[
    "com.sptushonka.core", "com.sptushonka.custom", "com.sptushonka.debugging", "com.sptushonka.singleplayer",
    "com.bepis.bepinex.configurationmanager", "local.spt.raidobserver", "local.spt.navraiddriver", "local.spt.navscanner"
];
var cases = new (string Mode, NavigationStack Stack, string[] Providers)[]
{
    ("Stock", new(false, false, false, false, false, false), []),
    ("WaypointsOnly", new(false, true, false, false, false, false), ["xyz.drakia.waypoints"]),
    ("Waypoints", new(false, true, true, false, false, false), ["xyz.drakia.waypoints"]),
    ("Pathing", new(true, false, false, false, false, false), ["com.fums.pathingfixes"]),
    ("Combined", new(true, true, true, false, false, false), ["com.fums.pathingfixes", "xyz.drakia.waypoints"])
};

foreach (var (mode, stack, providers) in cases)
{
    string[] ids = [.. baseIds, .. providers];
    Require(stack.Allows(mode, true) && stack.AllowsPlugins(mode, ids.Reverse()), $"{mode} rejected exact plugins");
    Require(!stack.AllowsPlugins(mode, ids.Append("fixture.unexpected")), $"{mode} accepted an extra plugin");
    foreach (string id in ids)
    {
        var missing = ids.Where(candidate => candidate != id);
        Require(!stack.AllowsPlugins(mode, missing), $"{mode} accepted missing {id}");
        Require(!stack.AllowsPlugins(mode, ids.Append(id)), $"{mode} accepted duplicate {id}");
        Require(!stack.AllowsPlugins(mode, missing.Append(ids.First(candidate => candidate != id))),
            $"{mode} accepted same-size duplicate in place of {id}");
    }
}

var current = new NavigationStack(true, true, false, true, true, false);
Require(current.Allows("Current", false) && current.AllowsPlugins("Current", baseIds.Append("fixture.unrelated")),
    "Current unexpectedly requires the isolated allowlist");
Console.WriteLine("Isolated plugin set checks passed for all five modes. Current bypasses the isolated allowlist.");

static void Require(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}
