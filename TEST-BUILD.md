# Pathing Fixes 1.0.1-test.1

OpenAI Codex prepared this solo SPT 5.0.0 and EFT 48982 build from [MrFums' Pathing Fixes 1.0.0](https://github.com/MrFums/PathingFixes-SPT5/tree/92c97f224f6167542a908fdda54b762d44703304). It works with and without ORBIT.

The loader checks the location, finite sample coordinates and bundle SHA-256 before a fill can replace the stock mesh. The manifest, plugin and bundle must come from the same package. A rejected pair leaves the game's floor in place. The original fills cover Interchange, Shoreline and Woods. This build retains the original room assets, door rules and padlock behavior. No new terrain or exit links have been validated.

## Install and restore

Close the client and server. Back up the entire `BepInEx/plugins/PathingFixes` folder and any saved configuration. Check the SHA-256 sidecar. Replace the plugin folder with the one in this archive. Keep a single copy of the DLL with its `fills` and `rooms` folders alongside it. Existing configuration can stay in place. Start the game and check the Pathing Fixes log for the loaded version and any rejected fill.

To undo the update, close the game and restore the complete previous folder and settings. If removing Pathing Fixes entirely, disable dependent plugins such as ORBIT first.

## Scope

The navigation scanner and walker are separate test tools created by OpenAI Codex using [SPT Raid Tools](https://github.com/nanomoeamezao/SPT-Raid-Tools). Find the sources and the map report in `ORBIT-navigation-SPT5-48982-source.zip`. Keep that archive out of normal play.

The fill checks accepted all three shipped maps and rejected swapped, foreign and malformed controls. An invisible no-bot Factory trial walked 9.51 m, opened an ordinary door through EFT and recorded 519 directed queries changing from blocked to complete. These counts describe the effect of one door. An all-area path query cannot prove a particular bot walked a route, looted a container or extracted. No additional geometry for the seven reported extraction gaps on Shoreline, Lighthouse, Woods or Streets ships here.
