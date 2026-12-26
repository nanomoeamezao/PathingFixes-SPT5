using System;
using System.Linq;
using HarmonyLib;
using Comfort.Common;
using EFT;
using EFT.Bots;
using EFT.UI;
using EFT.UI.Matchmaker;
using EFT.UI.Screens;

namespace RaidDriver;

internal static class Entry
{
    private const string ProfileName = "SAINTest";
    internal static string MapId { get; set; } = null!;
    internal static bool Empty { get; set; }

    internal static bool Ready() => MenuButton(CurrentScreen()) != null;

    internal static bool LocalMatchingInstalled() =>
        HasPrefix(nameof(TarkovApplication.LocalGameMatching), "OnMatchingPatch")
        && HasPrefix(nameof(TarkovApplication.GamePrepare), "OnGamePreparePatch");

    private static bool HasPrefix(string target, string patch) =>
        Harmony.GetPatchInfo(AccessTools.Method(typeof(TarkovApplication), target))?.Prefixes.Any(p =>
            p.PatchMethod.DeclaringType?.FullName ==
                "SPTushonka.SinglePlayer.Patches.MainMenu.ForceRaidModeToLocalPatches+" + patch) == true;

    internal static string? Describe()
    {
        var current = EftScreenManager._instance?.CurrentScreenController;
        if (current == null) return null;
        var options = current.TryCast<MatchmakerOfflineRaidScreen.OfflineRaidScreenController>();
        var confirm = current.TryCast<MatchMakerAcceptScreen.MatchmakerAcceptScreenController>();
        var settings = options?.RaidSettings ?? confirm?.RaidSettings;
        if (settings == null) return null;
        var group = options?.MatchmakerPlayersController ?? confirm?.MatchmakerPlayersController;
        var next = options?.Screen?._nextButtonSpawner ?? confirm?.Screen?._acceptButton;
        return $"side={settings.Side} mode={settings.RaidMode} onlinePve={settings.OnlinePveRaid} " +
            $"transition={settings.transitionType} transferring={settings.isInTransition} map={settings.SelectedLocation?.Id} " +
            $"solo={SoloTestProfile(group)} next={IsClickable(next)}";
    }

    internal static string? SelectMode()
    {
        var current = CurrentScreen();
        if (current?.ScreenType != EEftScreenType.CharacterSelection) return null;

        var selector = current.TryCast<CharacterSelectionScreen.CharacterSelectionScreenController>();
        if (selector is not { StartupFlow: true, AwaitingSelection: true, Reloading: false }
            || selector.Screen is not { isActiveAndEnabled: true } screen
            || screen._pveSlotView is not { isActiveAndEnabled: true, GameMode: EGameMode.Pve } card
            || card.ProfileData is not { Nickname: ProfileName, Status: ECharacterSelectionProfileStatus.Available,
                HasProfile: true, IsSelectable: true, Side: EPlayerSide.Usec or EPlayerSide.Bear }) return null;

        return Click(card._actionButton, "pve-select");
    }

    internal static string? Step(string? previous)
    {
        var current = CurrentScreen();
        switch (current?.ScreenType)
        {
            case EEftScreenType.MainMenu when previous == null:
                return Click(MenuButton(current), "play");

            case EEftScreenType.SelectRaidSide when previous == "play":
                var side = current.TryCast<MatchMakerSideSelectionScreen.RaidSideSelectionScreenController>();
                if (side?.Screen is { isActiveAndEnabled: true } sideScreen
                    && side.RaidSettings?.Side == ESideType.Pmc
                    && SoloTestProfile(side.MatchmakerPlayersController))
                    return Click(sideScreen._nextButton, "side-next");
                break;

            case EEftScreenType.SelectLocation when previous is "side-next" or "select-map":
                var location = current.TryCast<MatchMakerSelectionLocationScreen.SelectionLocationScreenController>();
                if (location?.Screen is { isActiveAndEnabled: true } locationScreen
                    && location.RaidSettings?.Side == ESideType.Pmc
                    && SoloTestProfile(location.MatchmakerPlayersController))
                    return SelectLocation(locationScreen, previous);
                break;

            case EEftScreenType.OfflineRaid when previous == "location-next":
                var options = current.TryCast<MatchmakerOfflineRaidScreen.OfflineRaidScreenController>();
                if (options?.Screen is { isActiveAndEnabled: true } optionsScreen
                    && OfflineRaid(options.RaidSettings)
                    && SoloTestProfile(options.MatchmakerPlayersController))
                {
                    SetBots(options.RaidSettings);
                    if (options.OfflineRaidSettings != null) SetBots(options.OfflineRaidSettings);
                    return Click(optionsScreen._nextButtonSpawner, "options-next");
                }
                break;

            case EEftScreenType.Insurance when previous == "options-next":
                var insurance = current.TryCast<MatchmakerInsuranceScreen.InsuranceScreenController>();
                if (insurance?.Screen is { isActiveAndEnabled: true } insuranceScreen
                    && SoloTestProfile(insurance.MatchmakerPlayersController))
                    return Click(insuranceScreen._nextButton, "insurance-next");
                break;

            case EEftScreenType.MatchMakerAccept when previous == "insurance-next":
                var confirm = current.TryCast<MatchMakerAcceptScreen.MatchmakerAcceptScreenController>();
                if (confirm?.Screen is { isActiveAndEnabled: true } confirmScreen
                    && OfflineRaid(confirm.RaidSettings)
                    && SoloTestProfile(confirm.MatchmakerPlayersController))
                {
                    SetBots(confirm.RaidSettings);
                    return Click(confirmScreen._acceptButton, "raid-ready");
                }
                break;
        }

        return null;
    }

    private static IScreenController<EEftScreenType>? CurrentScreen()
    {
        if (Singleton<GameWorld>.Instance != null) return null;

        var current = EftScreenManager._instance?.CurrentScreenController;
        if (current == null) return null;

        var preloader = PreloaderUI.Instance;
        if (preloader?.ErrorScreen is { isActiveAndEnabled: true }
            || preloader?.MessageScreen is { isActiveAndEnabled: true, IsModal: true }) return null;

        return current;
    }

    private static DefaultUIButton? MenuButton(IScreenController<EEftScreenType>? current)
    {
        if (current?.ScreenType != EEftScreenType.MainMenu) return null;

        var menu = current.TryCast<MenuScreen.MainMenuScreenController>();
        if (menu?.ModeDescriptor?.GameMode != EGameMode.Pve || !IsTestPmc(menu.Profile)
            || menu.Screen is not { isActiveAndEnabled: true, _inGameScreenStatus: false } screen)
            return null;

        return IsClickable(screen._playButton) ? screen._playButton : null;
    }

    private static bool IsTestPmc(Profile? profile) =>
        profile?.Nickname == ProfileName && profile.Side is EPlayerSide.Usec or EPlayerSide.Bear;

    private static bool SoloTestProfile(MatchmakerPlayersController? matchmaker)
    {
        var session = matchmaker?._eftSession;
        return session?.GameMode == EGameMode.Pve && IsTestPmc(session.Profile)
            && matchmaker!.GroupPlayers is { Count: <= 1 };
    }

    private static string? SelectLocation(MatchMakerSelectionLocationScreen screen, string previous)
    {
        if (ExpectedMap(screen.SelectedLocation)) return Click(screen._acceptButton, "location-next");
        if (previous != "side-next") return null;

        var buttons = screen._locationButtonDict;
        if (buttons == null) return null;
        foreach (var location in buttons.Keys)
        {
            var button = buttons[location];
            if (button == null || !button.isActiveAndEnabled || button._lockedIcon is { activeInHierarchy: true })
                continue;

            if (string.Equals(location.HighLevelLocationId, MapId, StringComparison.OrdinalIgnoreCase)
                && ExpectedMap(screen.GetLocationByLevel(location)))
            {
                screen.OnLocationSelected(screen.GetLocationByLevel(location));
                return "select-map";
            }
            JsonType.EDateTime? time = null;
            if (MapId.StartsWith("factory4_", StringComparison.OrdinalIgnoreCase) &&
                location.Id.StartsWith("factory4_", StringComparison.OrdinalIgnoreCase))
            {
                foreach (var option in new[] { JsonType.EDateTime.CURR, JsonType.EDateTime.PAST })
                {
                    if (!ExpectedMap(screen.GetLocationByTime(location, option))) continue;
                    time = option;
                    break;
                }
            }
            if (time == null && !ExpectedMap(location)) continue;

            screen.OnLocationSelected(location);
            if (time != null) screen.UpdateSelectedTime(time.Value);
            return "select-map";
        }

        return null;
    }

    private static bool OfflineRaid(RaidSettings? settings) =>
        settings is { Side: ESideType.Pmc, OnlinePveRaid: false, isInTransition: false,
            transitionType: ELocationTransition.None or ELocationTransition.Common,
            RaidMode: ERaidMode.Local or ERaidMode.Online }
        && ExpectedMap(settings.SelectedLocation);

    private static bool ExpectedMap(JsonType.LocationSettings.Location? location) =>
        location is { Enabled: true, Locked: false, ForceOnlineRaidInPVE: false }
        && string.Equals(location.Id, MapId, StringComparison.OrdinalIgnoreCase);

    private static void SetBots(RaidSettings? settings)
    {
        if (settings?.BotSettings == null) throw new InvalidOperationException("Missing offline bot settings");
        var amount = Empty ? EBotAmount.NoBots : EBotAmount.AsOnline;
        var waves = settings.WavesSettings;
        waves.BotAmount = amount;
        waves.IsBosses = !Empty;
        waves.IsTaggedAndCursed = false;
        settings.WavesSettings = waves;
        var bots = settings.BotSettings;
        bots.BotAmount = amount;
        settings.BotSettings = bots;
        if (settings.WavesSettings.BotAmount != amount || settings.WavesSettings.IsBosses == Empty ||
            settings.BotSettings.BotAmount != amount) throw new InvalidOperationException("Bot settings did not apply");
    }

    private static bool IsClickable(DefaultUIButton? button) =>
        button != null && button.isActiveAndEnabled && button.Interactable;

    private static string? Click(DefaultUIButton? button, string action)
    {
        if (!IsClickable(button)) return null;
        button!.OnClick.Invoke();
        return action;
    }
}
