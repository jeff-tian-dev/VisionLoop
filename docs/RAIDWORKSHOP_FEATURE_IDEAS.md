# Feature ideas from the RaidWorkshop fork

Compared on 2026-12-03 against this repo's `main`. RaidWorkshop forked from this codebase
about five months earlier, and its readable source is in
`RaidWorkshop_extracted/basepilot/app/`. That folder is gitignored and local only, so if it
gets deleted, re-extract `RaidWorkshop.exe`. All paths below are relative to that `app/`
folder unless noted.

This repo is already ahead on Builder Base: `_bb_attack_loop`, Night Witches, star chests
and the build-menu filter have no equivalent in the fork. Ranked attack fill also already
exists here.

Order is best value for the work first. Suggested path: 1 → 2 → 3, then 6, which sets up 7.

---

## 1. Reconnect after a disconnect (high value, small)

- **Fork code:** `core/bot.py` → `_find_gpg_dialog`, `_handle_disconnect`,
  `_check_disconnect`, `_is_inactivity_dialog`, `_find_reload_link`
- **Handles:** the Google Play Games "Anyone there? … RELOAD GAME" and "Connection lost …
  TRY AGAIN" dialogs.
- **Detection:** the dialogs are found by their flat background color `#191C1E` (BGR
  `30,28,25`, tolerance 6), not by a template, so it works at any window size. OCR on the
  box text then tells which dialog it is.
- **Leaves alone:** the "opened on another device" dialog, which keeps its grace period.
- **Throttling:** the check runs at most every 3 s from the wait loops.
- **This repo:** nothing equivalent.

## 2. Skip bases with too little loot (small, self-contained)

- **Fork code:** `core/scout_loot.py` (87 lines) and `core/bot.py` → `_skip_poor_bases`
- **What it does:** reads Available Loot at the top left while scouting and taps Next until
  the base meets the gold, elixir and dark minimums, or a skip limit is reached (default
  30). Then it attacks whatever is on screen.
- **How it reads loot:** each line is masked to bright, low-saturation pixels and cut at the
  first group of glyphs. Tesseract reads it three times (psm 7, 13 and 8), and the reading
  with the most digits wins.
- **Needs:** the `nextbase.png` template, which is in the fork's `templates/16_9/`.
- **UI:** "Only attack bases with at least…" plus "Max bases to skip".

## 3. Loot tracking and loot per hour (cheap)

- **Fork code:** `core/village_state.py` → `read_hud_triplet_stable`
- **Already here:** this repo has `VisionService.extract_top_right_hud_numbers` and
  `parse_hud_resources_triplet` (used in `app/core/bot.py`).
- **What to add:**
  - Accept a reading only when two consecutive frames agree. Single frames get corrupted
    by animations crossing the HUD, for example elixir read as "115M".
  - Sanity-check each gain against what one raid can plausibly yield.
  - Keep a session total and a loot-per-hour rate, and show them on the Run page.

## 4. Discord alerts (webhook easy, bot medium)

- **Fork code:** the web UI layer (`RaidWorkshop_extracted/web/index.html`,
  `raid_workshop_web.pyc` → `test_discord`, `discord_invite`)
- **Webhook alerts:** one message with a screenshot on a disconnect, a stuck bot, a frozen
  game, troops not found, or a run ending in an error.
- **Optional bot:** a token and channel ID enable slash commands from a phone (start, stop,
  status).

## 5. Acting more like a person

- **Fork code:** web UI settings
- **Breaks:** "Break every N / Break length", plus optional long breaks (every 2–4 h, 20–45
  min).
- **Schedule:** "Any time" or a weekly plan, with presets such as "Overnight 23:00 to
  07:00" and "Weekday evenings, weekends all day", plus days off.
- **Daily jitter:** a random shift of up to N minutes on each day's start and end.

## 6. Idle when storages are full, and stop at a goal (medium)

- **Fork code:** `core/village_state.py` (124 lines), `core/bot.py` → `_maybe_idle`,
  `_goal_full_reached`, `_idle_walls`
- **What it reads:**
  - free and total builders from the top-bar builder chip
  - free lab slots from the flask chip next to it
  - full gold and elixir storage via `find_active_hgoldfull` / `find_active_helixirfull`,
    which already exist here
- **Multi-frame merge:** the chips flicker, so up to 3 frames are merged. The first readable
  value wins, and the full-storage flags are OR'ed together.
- **Idle:** when both storages are full and no builder is free, it doesn't attack. It waits,
  rechecks every few minutes, and runs a wall pass if walls are on.
- **Stop at a goal:** "Stop after gold / elixir" (in millions) ends the run.
- **Limits:** dark elixir has no full-storage icon, and the Pet House shows nothing on the
  home screen.

## 7. Auto upgrade: Maxer, Rusher, Dry run (largest, highest value)

- **Fork code:** `core/upgrader.py` (2,033 lines), `core/upgrade_menu.py` (501),
  `core/upgrade_policy.py` (146), `core/build_panel_nov2026.py`
- **`upgrade_policy.py`:** clean and could be lifted almost unchanged.
  - **Maxer:** Town Hall last, only once nothing else is left (walls and research
    included). Priciest first by default, or cheapest first if set.
  - **Rusher:** takes the Town Hall the moment it's affordable.
  - Dark elixir rows (heroes) always get first claim.
  - Keeps `reserve_builders` free (default 1) and a 50k gold buffer for match entry fees.
- **`upgrader.py`:**
  - Scrolls the builder menu and parses each row with OCR (label, cost, resource).
  - Finds the chosen row by fuzzy label plus exact cost. Two frames must agree on its
    position before the click.
  - Then looks for the "Upgrade" word and follows it, at most two hops, to the confirm.
- **Safety checks to keep:**
  - Never confirm when the cost shows red.
  - The building name must match before clicking.
  - Confirm success by the builder count dropping.
  - Escape unknown dialogs with exit or an empty-ground tap, never a blind OK.
  - Bench an upgrade it couldn't verify.
- **Also in this file:** `research_pass` (lab research), `place_new_building`,
  `place_free_walls_nov2026`.
- **Called from:** `bot.py` → `_maybe_auto_upgrade` (every 10 min, or forced when storages
  fill) and `_maybe_research`.

## 8. Smarter attacks

- **Fork code:** `core/strategies.py` → `FillArmyStrategy`
- **Any army, no per-troop images:** scans the bottom bar for card-shaped blobs and sorts
  them by header color (HSV): troop light blue H≈105, spell violet H≈125, hero lavender
  H≈131. A card counts as empty when it turns grey (S=0).
- **Loot-targeted lanes** (`_loot_points`, `_plan_attack_side`, `_attack_lanes`):
  - Groups loot into clusters around storages.
  - Gives each cluster its own drop spot just outside the base.
  - Picks the edge nearest the most loot, chosen at random among close scores so every
    battle differs.
- **Air defense zapping** (`_find_air_defenses`, `_zap_air_defenses`): needs the `airdef`
  and `zapcard.png` templates.

---

## Smaller items

- **Troops-landed check** (`bot.py` → `_ensure_troops_landed`, `_troops_left`): if the main
  troop card is still in color after the drop, zoom out and deploy again, up to twice.
- **Event screens** (`bot.py` → `_handle_bake_reward`, `core/battle_rewards.py`): the
  "Battle Bake" box and Continue screens, and the timed reward choice during battle.
  Without this the bot waits out every timeout on those screens.
- **Problem screenshots** (`utils/debug_frames.py`): at most one per reason per minute,
  saved as JPG, with the folder capped by file count and size. Saving every step needs a
  `debug_all` flag file.
- **Ultrawide fix** (`services/display.py`): switch the main display to 16:9, relaunch the
  game, switch back, and restore the display at startup if the app was closed mid-switch.
  Low priority, since only 16:9 is supported.
- **Saved configs:** named configs plus import/export (`export_config`, `import_config`,
  `save_config`, `load_config`).
- **Pause and resume**, separate from stop.
- **In-app updater:** `check_update`, `download_update`, `install_update`.
- **Account switching by name** (`core/account_list.py`): OCR the Supercell ID "Switch ID"
  panel and fuzzy-match the typed name, either the ID name or the village name.
- **Town Hall picture** per account on the Accounts page (`_save_town_hall_picture`).
- **Command-line autostart**, for example
  `--autostart --minutes 0 --walls --upgrades maxer`, where `--minutes 0` means run until
  maxed.

## Possible template updates

- The fork has `__nov2026` and `__bp120` versions of many templates: attack, boat, nboat,
  okay, exit, builder, reload, savedrecipes, bstar, chestclaim, and others. These may
  reflect a November 2026 game UI update. If matches here get flaky, compare against
  `RaidWorkshop_extracted/templates/16_9/`.
- **Templates only the fork has:** `airdef`, `zapcard.png`, `nextbase.png`, `reload.png`,
  `reloadinactive.png`, `rewardcontinue.png`, `bakebox.png`, `travel.png`,
  `research_tab.png`, `buildings_tab.png`, `placeok.png`, `placecancel.png`,
  `switchaccount.png`, `collect_gold/elixir/dark.png`, `dailyreward_x.png`,
  `needgold_x.png`.
