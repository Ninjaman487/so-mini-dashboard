# SO Mini Dashboard

It shows your resources, market prices, leaderboards and the best solo dungeons to run today.

It never performs any action in game.

## Install and run (Windows)

1. Download `SO-Mini-Dashboard.exe` from the
   [latest release](https://github.com/Ninjaman487/so-mini-dashboard/releases/latest).
2. Double-click `SO-Mini-Dashboard.exe`. The dashboard opens in your browser.
3. Press **API** and add your game API key (see [Data sources](#data-sources)).

Keep the black window open while you use it; close it to stop the dashboard.

The first time, Windows may show "Windows protected your PC", because the file is not
code-signed. Click **More info**, then **Run anyway**.

## Updating

Your version is shown next to the title (for example `v1.0.0`). When a newer release is
out, a green **Update available** badge appears there. Click it, download the new `.exe`
and replace the old one. Your saved history is kept.

## Tabs

- **Resources**: every currency, resource and material, with change per hour and value.
- **Market**: best buy and sell price, spread and trend for every resource, from the game API every hour.
- **Progress** (off for now): net worth, income per hour and the minigame leaderboards. Its wave, kill and time
  details are not in the game API. It comes back by setting `GameReader.PROGRESS_TAB = True`.
- **Dungeons**: the solo dungeon entrances that pay the most relics today, an upgrade what-if and a relic tracker
  (relics per day and per run, next to what the plan predicted), from the game API.
  Prioritize can rank and plan by Obsidian, Ivory, Iron, Onyx or All Dungeon Powers instead of relics.
- **Squad Bonuses**: what every squadron gives its members, by source.
- **Crafting**: what a craft is worth at your levels, what an anomaly would add to your items, and how new Sensors change Voyager rewards.
- **Map**: the galaxy with toggles for every discovered system (Full galaxy, colored by star type when zoomed in), the Starter systems, your squadron's Space Stations and their range, every other
  squadron's Space Stations, this week's Squad Dungeon entrances and your ship, with how far each entrance is from your
  nearest station.
- **Stats and Upgrades**: your five Squad Dungeon stats (Damage, HP, Gather, Craft, Explore) worked out with the
  formulas in [docs/SQUAD_DUNGEON_FORMULAS.md](docs/SQUAD_DUNGEON_FORMULAS.md), and an upgrade planner: what the next Technology points, Craftron 3000 levels or tier, Forge
  level or a better part adds to Relics per run and Squad Craft, with what it costs.

Under the tabs, a strip shows when each number on the open tab was read.

## Data sources

The dashboard reads the official read-only game API (the Steam game's API) with your personal key, every
30 minutes, and nothing else from the game. It works the same whether you play in the Steam app or in a browser.
It reads your account (resources, lab queue, skills, pets), solo dungeon entrances (with which ones you ran, where
you are, your stations and wallet), your Dungeon Setup and solo stats, market prices, the minigame rankings,
your squadron, every squadron's Space Stations and this week's Squad Dungeon entrances.

The API does not give everything the game shows:

- your resources, lab and skills update every 30 minutes, with each API read;
- relics held are not in it, and solo dungeon runs today are counted from the lifetime runs total, so they are known
  only once the dashboard has read the API on both sides of midnight UTC (until then the plan assumes all runs are left);
- recent clears are not in it, so each run's levels are worked out from the relics it paid, and the start level
  (10 below the median of your last six clears) is exact once six single runs have been seen; until then it uses
  the runs seen so far, or your highest clear;
- there are no solo dungeon logs, so the relic tracker works from the lifetime Relics earned and runs totals: a run
  shows up at the next read (every 30 minutes), two runs between reads share one row, and there are no replays;
- the minigame rankings give score and rank only, without wave, kill and time details;
- the lab queue does not say which building each queue belongs to;

To add your key: in the game open **Profile > API Key > Generate**, then in the dashboard press **API**, paste it and
press **Save key**. It reads the Steam game's API (steamapi.stellarodyssey.app), so use the key from your Steam account.
The key is kept encrypted for your Windows account in `%LOCALAPPDATA%\SOMiniDashboard`, never in this folder, and is sent
only to the game's API. Each kind of data may be read 50 times a day (UTC); the dashboard uses at most 48, reuses answers
that have not changed (those are free), never retries after the limit, and stops if the game suspends the key.
The **API** panel shows the calls used today and what each source last answered.

**Compact** gives a narrow layout. **Alerts** turns on desktop notifications.

## Privacy

The page is served only to your own computer (`127.0.0.1:8766`). The only other connections
are to GitHub (the release check, `--no-update-check`, and the shared lists and galaxy map, `--no-shared-data`)
and, with a key, the official game API. Nothing is uploaded. API answers are cached in the same folder. Saved history is in `%LOCALAPPDATA%\SOMiniDashboard`.

## Troubleshooting

- **"No API key"**: add your key under **API** (see Data sources). The first read can take a minute.
- **Port already in use**: run it with another port, for example `SO-Mini-Dashboard.exe --port 8777`.
- **Antivirus removed the file**: check the download against the `.sha256` file on the release
  page, or run it from source.

## Run from source

Needs Python 3.10 or newer.

```powershell
python -m stellar_dashboard --open
```

Options: `--port`, `--poll` (seconds between reads), `--no-market`, `--data` (history folder),
`--no-update-check`, `--no-shared-data`, `--version`.

Tests: `python -m pytest -q tests`. Build the exe: `python build_exe.py` (needs PyInstaller).
Pushing a tag like `v1.0.1` publishes a release. Extra panels: `stellar_dashboard/addons.py`.

Fan-made; not affiliated with the makers of Stellar Odyssey. MIT licence.
