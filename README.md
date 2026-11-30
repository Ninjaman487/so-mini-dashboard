# SO Mini Dashboard

It shows your resources, lab queues, market prices, skills, leaderboards and the best solo dungeons to run today.

It never performs any action in game.

## Install and run (Windows)

1. Download `SO-Mini-Dashboard.exe` from the
   [latest release](https://github.com/Ninjaman487/so-mini-dashboard/releases/latest).
2. Start Stellar Odyssey.
3. Double-click `SO-Mini-Dashboard.exe`. The dashboard opens in your browser.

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
- **Market**: prices, spread, depth and trend for each resource you look at in the game's Market.
- **Progress**: net worth, income per hour, and the minigame leaderboards you open in the game.
- **Dungeons**: the solo dungeon entrances that pay the most relics today, an upgrade what-if,
  a relic tracker and a replay player. Open **Dungeons > Solo** in the game first.
- **Squad Bonuses**: what every squadron gives its members, by source.

## Data sources

The dashboard works the same whether you play in the Steam app or in a browser:

- **Game API (app or browser):** with your personal key, the official read-only Steam API every 30 minutes:
  your account (resources, lab queue, skills, pets), solo dungeon entrances (with which ones you ran, where you
  are, your stations and wallet), market prices, the minigame rankings and your squadron.
- **Game window (Steam app only):** read from the app's own window, without requests to the game server, for
  what the API does not have: live (every few seconds) resources and timers, solo dungeon stats, Dungeon Setup,
  runs today, relics held, dungeon logs and replays, market order depth, leaderboard wave and kill details, and
  the squadron list (also available from the shared list). The last read is kept, so the Dungeons tab still
  plans when you play in a browser.

To add your key: in the game open **Profile > API Key > Generate**, then in the dashboard press **Data sources**, paste it and
press **Save key**. It reads the Steam game's API (steamapi.stellarodyssey.app), so use the key from your Steam account.
The key is kept encrypted for your Windows account in `%LOCALAPPDATA%\SOMiniDashboard`, never in this folder, and is sent
only to the game's API. Each kind of data may be read 50 times a day (UTC); the dashboard uses at most 48, reuses answers
that have not changed (those are free), never retries after the limit, and stops if the game suspends the key.
The **Data sources** panel shows the calls used today and what each source last answered.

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
