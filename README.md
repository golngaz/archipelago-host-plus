# Archipelago Host+

A graphical host for [Archipelago](https://github.com/ArchipelagoMW/Archipelago) 0.6.8. It does what the built-in
**Host** does (host a multiworld from your `output/` folder), with a proper interface on top.

> ⚠️ **Vibe-coded project.** All the code was written by an AI (Claude, by Anthropic) from plain-language
> instructions, then tested on a real game with friends. It was not reviewed line by line. It works for us, but it
> comes with no warranty: **back up your `.apsave` before using it on a game in progress.** Issues and PRs welcome.

![Console](captures/01_console.png)

## Install

1. Download [`hostplus.apworld`](hostplus.apworld?raw=1) and double-click it (Archipelago installs it like any apworld).
2. Restart the Launcher and click **Host+**.

To uninstall, delete `custom_worlds/hostplus.apworld`. Archipelago itself is never modified.

## Features

### Launch
Pick a game from `output/` (shows whether a save exists), optionally change port and passwords. Everything else
comes from `host.yaml`, like the regular Host.

### Console
Color-coded logs with a tag per event type (item, hint, join, chat, death…). Filters, search, click a line to copy it.
All the regular server commands work.

### Autocomplete
Type `/` and get suggestions: commands, then player names, then items or locations from *that player's* game.
`Tab` to accept, `↑`/`↓` to pick.

### Hints
A sortable table of every hint from every session, including old logs from the regular Host. Filter by player,
text, found/not found, current game.

### Hint quota
Console `/hint` is limited: by default **1 hint per hour of play**, and time only counts while at least 2 players
are in game. Players' own `!hint` is not affected.
`/admin-hint` bypasses the quota and is not saved in the hint history. `/quota` shows the status; the **Quota…**
button changes the settings.

### Players
Who is online, goal status, check progress, items received. Click a player to see their items.

### DeathLink
Per-player DeathLink: a player's deaths can trigger the DeathLink only **once every N deaths**, or not at all.
Change it any time during a session, from the **DeathLink** tab or with `/deathlink <player> <N|on|off|reset>`
(`/deathlink global on|off` for everyone). Shows who has DeathLink enabled.

### Sessions
Every past session (date, players, items, hints). Double-click to reopen its log with colors and search.

## Good to know

- Sessions hosted with the regular Host don't record which game was hosted, so they show `?` as seed.
- Don't run Host and Host+ at the same time: they use the same port.

## Files

- `hostplus.apworld`: the module to install
- `src/hostplus/`: source code
- `build_apworld.py`: rebuilds the apworld from `src/` (`python build_apworld.py`)
- `captures/`: screenshots

## License

[MIT](LICENSE). Not affiliated with the Archipelago project.
