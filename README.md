# SO Mini Dashboard

It shows your resources, lab queues, market prices, skills, leaderboards and the best solo dungeons to run today.

It never performs any action in game.

## Install and run (Windows)

1. Download `SO-Mini-Dashboard.exe` from the
   [latest release](https://github.com/Ninjaman487/so-mini-dashboard/releases/latest).
2. Double-click `SO-Mini-Dashboard.exe`. The dashboard opens in your browser.

Keep the black window open while you use it; close it to stop the dashboard.

The first time, Windows may show "Windows protected your PC", because the file is not
code-signed. Click **More info**, then **Run anyway**.

## Updating

Your version is shown next to the title (for example `v1.0.0`). When a newer release is
out, a green **Update available** badge appears there. Click it, download the new `.exe`
and replace the old one. Your saved history is kept.

## Tabs

- **Overview**: what needs you now, running lab queues, skills and resource value.
- **Resources**: every currency, resource and material, with change per hour and value.
- **Lab**: every building's queue and finish time.
- **Market**: best buy and sell price, spread and trend for every resource, from the game API every hour.
- **Progress** (off for now): net worth, income per hour and the minigame leaderboards. Its wave, kill and time
  details are not in the game API. It comes back by setting `GameReader.PROGRESS_TAB = True`.
- **Dungeons**: the solo dungeon entrances that pay the most relics today and an upgrade what-if, from the game API.
- **Squad Bonuses**: what every squadron gives its members, by source.

## Data sources

The dashboard works the same whether you play in the Steam app or in a browser:

- **Game API (app or browser):** with your personal key, the official read-only Steam API every 30 minutes:
  your account (resources, lab queue, skills, pets), solo dungeon entrances (with which ones you ran, where you
  are, your stations and wallet), your Dungeon Setup and solo stats, market prices, the minigame rankings and your squadron.

The dashboard never connects to the game window (the Steam app's DevTools port) and never reads it; the game API is
its only source of game data. That costs what only the game window has:

- live updates: your resources, lab and skills update every 30 minutes, with each API read;
- solo dungeon runs today and relics held (the plan assumes all of today's runs are left);
- recent clears: the start level is worked out from your highest clear instead;
- solo dungeon logs, so no relic tracker, replay player or formula checks;
- the minigame leaderboards' wave, kill and time details (the API rankings give score and rank only).

The API's lab queue does not say which building each queue belongs to, so the Lab tab lists them as Lab queue 1, 2, ...

To add your key: in the game open **Profile > API Key > Generate**, then in the dashboard press **API**, paste it and
press **Save key**. It reads the Steam game's API (steamapi.stellarodyssey.app), so use the key from your Steam account.
The key is kept encrypted for your Windows account in `%LOCALAPPDATA%\SOMiniDashboard`, never in this folder, and is sent
only to the game's API. Each kind of data may be read 50 times a day (UTC); the dashboard uses at most 48, reuses answers
that have not changed (those are free), never retries after the limit, and stops if the game suspends the key.
The **API** panel shows the calls used today and what each source last answered.

**Compact** gives a narrow layout. **Alerts** turns on desktop notifications.

## Privacy

The page is served only to your own computer (`127.0.0.1:8766`). The only other connections
are to GitHub (the release check, `--no-update-check`, and the shared list, `--no-shared-data`)
and, with a key, the official game API. Nothing is uploaded. API answers are cached in the same folder. Saved history is in `%LOCALAPPDATA%\SOMiniDashboard`.

## Troubleshooting

- **"Game not connected"**: start Stellar Odyssey; the dashboard finds it within a few seconds.
- **Port already in use**: run it with another port, for example `SO-Mini-Dashboard.exe --port 8777`.
- **Antivirus removed the file**: check the download against the `.sha256` file on the release
  page, or run it from source.

## Run from source

Needs Python 3.10 or newer.

```powershell
pip install -r requirements.txt
python -m stellar_dashboard --open
```

Options: `--port`, `--poll` (seconds between reads), `--no-market`,
`--game-port` / `--user-data` (if the game is not found), `--data` (history folder),
`--no-update-check`, `--no-shared-data`, `--version`.

Tests: `python -m pytest -q tests`. Build the exe: `python build_exe.py` (needs PyInstaller).
Pushing a tag like `v1.0.1` publishes a release. Extra panels: `stellar_dashboard/addons.py`.

Fan-made; not affiliated with the makers of Stellar Odyssey. MIT licence.
