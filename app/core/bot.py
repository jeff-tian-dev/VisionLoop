import time
import random
import threading
from typing import Callable, Optional, Tuple

import numpy as np

from app.config import ASPECT_16_10, ASPECT_16_9, Config
from app.core.run_plan import BUILDER as RP_BUILDER
from app.core.run_plan import HOME as RP_HOME
from app.core.run_plan import RunPlan
from app.core.strategies import AttackStrategy, EdragStrategy, TroopSpamStrategy, _EDRAG_DELAY
from app.services.input import InputService
from app.services.vision import (
    BOTTOM_HALF_BOT_TEMPLATES,
    BOTTOM_LEFT_BOT_TEMPLATES,
    BOTTOM_RIGHT_BOT_TEMPLATES,
    BOTTOM_THIRD_BOT_TEMPLATES,
    TOP_HALF_BOT_TEMPLATES,
    TOP_LEFT_BOT_TEMPLATES,
    TOP_RIGHT_BOT_TEMPLATES,
    VisionService,
)
from app.services.window import WindowService
from app.utils.logger import get_actions_logger, setup_logger
from app.utils.profile_settings_store import EARTHQUAKE_METHOD_CURVE

logger = setup_logger("BotCore")
# actions.log (what the Logs page shows): for lines that aren't a status-bar message.
_actions_log = get_actions_logger()

# Default search region per template set (used when a caller passes no region / y_anchor).
_TEMPLATE_DEFAULT_REGIONS = (
    (TOP_HALF_BOT_TEMPLATES, VisionService.top_half_region),
    (BOTTOM_HALF_BOT_TEMPLATES, VisionService.bottom_half_region),
    (BOTTOM_THIRD_BOT_TEMPLATES, VisionService.bottom_third_region),
    (TOP_LEFT_BOT_TEMPLATES, VisionService.top_left_quadrant_region),
    (TOP_RIGHT_BOT_TEMPLATES, VisionService.top_right_quadrant_region),
    (BOTTOM_LEFT_BOT_TEMPLATES, VisionService.bottom_left_quadrant_region),
    (BOTTOM_RIGHT_BOT_TEMPLATES, VisionService.bottom_right_quadrant_region),
)

# Home Village attack names shown in the status bar (method id → label).
_HOME_METHOD_NAMES = {
    1: "Sneaky Goblins",
    2: "Super Minions",
    3: "Valkyries",
    4: "Edrags",
    7: "Barch",
}

# Home Village methods whose army is checked (and loaded from Saved Recipes if missing)
# before attacking: method id → (army name, army-screen template, saved-recipe row template).
_HOME_METHOD_RECIPES = {
    3: ("Valkyrie", "valkarmy.png", "valkrecipe.png"),
    7: ("Barch", "barcharmy.png", "barchrecipe.png"),
}

# Home Village builder portrait (bottom-right); some builds use ``gbuilder.png`` instead of ``builder.png``.
_HOME_VILLAGE_BUILDER_TEMPLATES = ("builder.png", "gbuilder.png")
# Builder Base builder portrait (bottom-right).
_BUILDER_BASE_BUILDER_TEMPLATE = "mbuilder.png"
# Pause between builder-portrait polls (builder / gbuilder / mbuilder).
_BUILDER_POLL_INTERVAL = 0.2
# After an attack (or star chest), keep looking for the Home Village builder this long.
_HOME_CONFIRM_TIMEOUT = 10.0

# Step-by-step list scrolling (Saved Recipes, builder upgrade list), see
# :meth:`Bot._scroll_list_down_until`: press low, drag up, hold, release, settle, look again.
# Lists are only ever scrolled down. Coordinates are baseline 2560×1440, scaled via
# :meth:`Config.scale_point`.
_LIST_DRAG_DURATION = 0.5
# Hold still at the end of the drag before releasing, so the list stops under the cursor
# instead of flinging on after release.
_LIST_HOLD = 0.4
# After release, let any leftover glide finish before screenshotting.
_LIST_SETTLE_WAIT = 0.4
# Mean grey-level change (0-255) in the list area below which a drag moved nothing: the
# bottom. A drag that moves the list measures ~40 on the live game.
_LIST_END_DIFF = 2.0

# Saved Recipes list (army check): drag at the screen's centre x. The end-of-list check
# looks at the middle half of the screen's width.
_RECIPE_LIST_X = 1280
_RECIPE_LIST_Y = (400, 1100)  # (top, bottom)
_RECIPE_LIST_SNAP_X = (640, 1920)
_RECIPE_LIST_MAX_DRAGS = 8

# Builder upgrade list (walls): the right-side panel.
_WALL_LIST_X = 2200
_WALL_LIST_Y = (200, 1100)  # (top, bottom)
_WALL_LIST_SNAP_X = (1900, 2540)
_WALL_LIST_MAX_DRAGS = 20
# Extra OCR reads at the bottom of the list before giving up (OCR can miss a frame).
_WALL_OCR_RETRIES_AT_BOTTOM = 2
# filterbutton.png matches the right edge of a selected filter button; click this many
# baseline px to its left so the click lands on the button itself.
_FILTER_BUTTON_CLICK_OFFSET_X = 50

# Builder Base troop deploy (troop-bar count → diamond front arc).
_BB_METHOD_BABY_DRAGONS = 5
_BB_METHOD_NIGHT_WITCHES = 6
_BB_BABY_DRAGON_TEMPLATE = "babydragon.png"
_BB_NIGHT_WITCH_TEMPLATE = "nightwitch.png"
_BB_BABY_DRAGON_RECLICK_WAIT = 10.0
_BB_NIGHT_WITCH_RECLICK_WAIT = 3.0
_BB_MACHINE_ABILITY_WAIT = 3.0
_BB_RETURN_HOME_TEMPLATE = "breturnhome.png"
_BB_RETURN_HOME_TEMPLATE_1080P = "breturnhome1920.png"
# Plain green swatch of the Return Home button; colour-checked (shape alone false-matches)
_BB_RETURN_HOME_FALLBACK_TEMPLATE = "breturnhomefallback.png"
_BB_1080P_CAPTURE_SIZE = (1920, 1080)
# Tighter non-overlap suppression for closely spaced BB troop-bar icons (default is 0.5).
_BB_TEMPLATE_SUPPRESS_PAD = 0.1
_BB_FULL_ELIXIR_CART_TEMPLATES = ("fullecart.png", "fullecart2.png", "fullecart3.png")
_BB_COLLECT_TEMPLATE = "collect.png"
_BB_CANCEL_SEARCH_TEMPLATE = "cancel.png"
# After Find Now: max wait for the troop card (base loaded) before cancelling the search
_BB_FIND_MATCH_TIMEOUT = 15
_BB_STAR_BONUS_TEMPLATE = "bstar.png"
# Second Builder Base wall pass: wall-word center must sit within this many px of any belixirwall.png center.
_BB_WALL_ELIXIR_Y_TOLERANCE_PX = 20.0
_BB_BATTLE_STAR_TEMPLATE = "bbstar.png"
_BB_BATTLE_MACHINE_TEMPLATE = "battlemachine.png"
_BB_FLYING_MACHINE_TEMPLATE = "flyingmachine.png"
_BB_GOLD_PRIORITISE_MIN_STARS = 2
_BB_RETURN_HOME_END_BATTLE_RETRIES = 5
# Max wait for a BB battle to end (End Battle / gold stars) before surrendering
_BB_BATTLE_SURRENDER_TIMEOUT = 45
# Gold/both: after this many seconds of waiting for End Battle, also look for Return Home.
# A weak army can lose with 0 stars; the game then ends the battle itself and End Battle never shows.
_BB_RETURN_HOME_DURING_BATTLE_DELAY = 15
_STAR_BONUS_THRESHOLD = 0.75
_RETURN_HOME_THRESHOLD = 0.75
# Plain green swatch of the Return Home button; colour-checked (shape alone false-matches)
_RETURN_HOME_FALLBACK_TEMPLATE = "returnhomefallback.png"
# Real green buttons measured ~28; home-village/wall UI false hits start at ~62
_RETURN_HOME_FALLBACK_MAX_COLOR_DIST = 50.0
# Home Village star bonus chest (after returning home from an attack)
_STAR_CHEST_TEMPLATE = "2xchest.png"
_STAR_CHEST_CLAIM_TEMPLATE = "claim5xchest.png"
_STAR_CHEST_CONTINUE_TEMPLATE = "starchestcontinue.png"
# Plain green swatch of the Continue button; colour-checked like the Return Home one
_STAR_CHEST_CONTINUE_FALLBACK_TEMPLATE = "starchestcontinuefallback.png"
_STAR_CHEST_CONTINUE_MAX_COLOR_DIST = 50.0
_STAR_CHEST_SETTLE_WAIT = 1.0
# After the settle wait: how long to keep looking before deciding the bonus isn't ready
_STAR_CHEST_DETECT_TIMEOUT = 3.0
_STAR_CHEST_OPEN_TIMEOUT = 10
_STAR_CHEST_CONTINUE_TIMEOUT = 15
_STAR_CHEST_TAPS = 5
_STAR_CHEST_TAP_INTERVAL = 0.3
_STAR_CHEST_CONTINUE_EXTRA_CLICKS = 2
_STAR_CHEST_CONTINUE_CLICK_INTERVAL = 0.3

# Event "choose reward" popup: can appear at any moment during a Home Village run, so it is
# checked before every click (see :meth:`Bot._check_event_popup`). Region is (x, y, w, h)
# in reference-resolution pixels (2560x1440 for 16:9), scaled to the capture.
_EVENT_POPUP_TEMPLATE = "choosereward.png"
_EVENT_POPUP_REGION_REF = (500, 100, 500, 300)
_EVENT_POPUP_THRESHOLD = 0.8
# Reward to pick on that popup (searched in the top-left quadrant).
_EVENT_REWARD_TEMPLATE = "suggestedeventreward.png"
_EVENT_REWARD_THRESHOLD = 0.8
# The popup may still be animating in: keep looking this long for the reward button.
_EVENT_REWARD_FIND_TIMEOUT = 3.0
# After picking the reward, let the popup close before the attack's next click.
_EVENT_REWARD_SETTLE = 0.5
# A popup seen again this soon after a claim is the same one still closing, not the next one.
_EVENT_POPUP_SAME_WINDOW = 3.0
# Timeout mode: event popups come at 30% and 70%; the battle ends once this many are claimed.
_TIMEOUT_END_AFTER_REWARDS = 2
# How long to look for End Battle / Surrender once it's time to end (Timeout mode, or
# again after an event popup closed the end-battle confirm).
_END_BATTLE_BUTTON_WAIT = 3.0
# An event popup closing the end-battle confirm this many times in a row: give up re-ending.
_END_BATTLE_MAX_RETRIES = 3


class Bot:
    """Main Bot Logic."""
    
    def __init__(self):
        self.config = Config()
        self.window = WindowService()
        self.stop_event = threading.Event()
        self.input = InputService(self.window, self.stop_event)
        self.vision = VisionService()
        self.running = False
        self._status_callback: Optional[Callable[..., None]] = None
        self._last_status: Optional[str] = None
        self._earthquake_method = EARTHQUAKE_METHOD_CURVE
        # Session loot (reset each :meth:`start`); see :meth:`_loot_snapshot_before_attack`
        # (runs before wall upgrades when enabled, and again before Attack).
        self._loot_totals: Tuple[int, int, int] = (0, 0, 0)
        self._loot_prev_resources: Optional[Tuple[int, int, int]] = None
        self._loot_session_start_mono: float = 0.0
        self._loot_callback: Optional[Callable[[int, int, int, float], None]] = None
        self._suppress_loot_negative_error_once = False
        # Set per Builder Base step; read by the battle-end logic (_run_builder_base_loop).
        self._loot_prioritise = "both"
        # Event rewards claimed in the current Home Village battle (reset per battle).
        self._event_rewards_claimed = 0
        self._last_event_claim_mono = 0.0
        # "----- Battle N -----" numbering in actions.log (reset each run, see _log_battle_start).
        self._battle_number = 0
        self._battle_reached = False
        self._battle_village: Optional[str] = None

    def start(
        self,
        plan: RunPlan,
        status_callback=None,
        loot_callback: Optional[Callable[[int, int, int, float], None]] = None,
        earthquake_method: str = EARTHQUAKE_METHOD_CURVE,
    ):
        """Runs ``plan`` once per account (or once for the current account if not rotating)."""
        self._status_callback = status_callback
        self._last_status = None
        self._loot_callback = loot_callback
        self._earthquake_method = earthquake_method
        # Re-find window each time farming starts (hwnd changes when game is closed/reopened)
        if not self.window.find_window():
            raise RuntimeError("Clash of Clans window not found. Please ensure the game is open.")

        if plan.is_empty:
            raise RuntimeError("Run plan is empty — include a village or resource collection.")

        self._reset_loot_session()
        self._emit_loot_update()
        self._battle_number = 0
        self._battle_reached = False
        self._battle_village = None

        self.running = True
        self.stop_event.clear()

        logger.info(
            f"Bot started. Plan: {plan.describe()}, Earthquake: {earthquake_method}"
        )

        try:
            if not plan.rotating:
                self._run_account_session(plan)
            else:
                queue = plan.enabled_players
                if not queue:
                    raise RuntimeError("Multi-run: no players marked Run")
                self._ensure_correct_village(builder_base=False)
                # Home attacks and home collection are both off: a Builder Base login is the start.
                stay_in_builder_base = (
                    plan.step_for(RP_HOME) is None
                    and plan.step_for(RP_BUILDER) is not None
                    and not plan.collect_resources
                )
                for player in queue:
                    self._check_stop()
                    self._switch_account_and_load_home(
                        player.name, stay_in_builder_base=stay_in_builder_base
                    )
                    self._check_stop()
                    self._run_account_session(plan)
                    self._check_stop()
        except InterruptedError:
            pass
        except Exception as e:
            logger.error(f"Bot crashed: {e}", exc_info=True)
            raise
        finally:
            self.running = False
            self._earthquake_method = EARTHQUAKE_METHOD_CURVE
            logger.info("Bot stopped.")

    def _run_account_session(self, plan: RunPlan) -> None:
        """
        One account's turn through the plan:

        Home Village session → collect on home → boat → collect in Builder Base →
        Builder Base session → boat home.

        Steps the plan excludes are skipped, but the **boat trips are not part of
        collecting** — they are travel, and they still run whenever Builder Base is
        visited. Turning collection off must never strand the run in the wrong village.
        """
        home_step = plan.step_for(RP_HOME)
        builder_step = plan.step_for(RP_BUILDER)
        # Collecting also needs the trip: the builder resources are over there.
        visit_builder = builder_step is not None or plan.collect_resources
        # Nothing on home to do, so don't route through it — _ensure_correct_village
        # takes the boat only if we are not in Builder Base already.
        builder_only = home_step is None and not plan.collect_resources

        if builder_only:
            self._ensure_correct_village(builder_base=True)
        else:
            # Home Village is the hub — the boat to Builder Base leaves from there.
            self._ensure_correct_village(builder_base=False)

            if home_step is not None:
                self._loot_prioritise = home_step.loot_prioritise
                self._run_loop(
                    home_step.method,
                    home_step.duration_seconds,
                    home_step.star_bonus,
                    home_step.ranked_fill,
                    home_step.upgrade_walls,
                    home_step.upgrade_walls_always,
                    battle_timeout_seconds=(
                        home_step.battle_timeout_seconds if home_step.battle_timeout else None
                    ),
                )
                self._check_stop()

            if plan.collect_resources:
                self._collect_home_village_resources()
                self._check_stop()

            if not visit_builder:
                return

            if not self._go_to_builder_base_with_boat():
                msg = "Builder Base: boat not found — skipping the Builder Base leg"
                logger.warning(msg)
                self._set_status(msg, notice=True)
                return

        try:
            if plan.collect_resources:
                self._collect_builder_base_resources()
                self._check_stop()
            if builder_step is not None:
                self._loot_prioritise = builder_step.loot_prioritise
                self._run_builder_base_loop(
                    builder_step.duration_seconds,
                    star_bonus=builder_step.star_bonus,
                    method=builder_step.method,
                    upgrade_walls=builder_step.upgrade_walls,
                    upgrade_walls_always=builder_step.upgrade_walls_always,
                )
        finally:
            # Sail back even if the Builder Base leg failed: the next account switch
            # has to start from Home Village. On a user stop this re-raises
            # immediately without clicking. A single-account Builder-Base-only run
            # has no next account, so it stays put — as it did before this change.
            if not (builder_only and not plan.rotating):
                self._leave_builder_base_with_nboat(settle_before_drag=True)

    def stop(self):
        """Signals the bot to stop."""
        self.running = False
        self.stop_event.set()

    def _reset_loot_session(self) -> None:
        """Reset counters for a new :meth:`start` — no disk persistence."""
        self._loot_totals = (0, 0, 0)
        self._loot_prev_resources = None
        self._loot_session_start_mono = time.monotonic()
        self._suppress_loot_negative_error_once = False

    def _emit_loot_update(self) -> None:
        cb = self._loot_callback
        if not cb:
            return
        g, el, de = self._loot_totals
        elapsed = max(0.0, time.monotonic() - float(self._loot_session_start_mono))
        cb(g, el, de, elapsed)

    def _loot_snapshot_before_attack(self) -> None:
        """
        On home: OCR top‑right HUD, diff vs previous snapshot, accumulate non‑negative deltas,
        refresh the baseline.

        Called before wall upgrades (when storages full) **and** immediately before tapping
        Attack so post‑raid gains are recorded **before** wall spend can make the next snapshot
        look like a decrease on every resource vs that baseline (which would skip the add).

        When deltas vs the previous snapshot are not all non-negative, session totals are not
        incremented unless ``_suppress_loot_negative_error_once`` suppresses one skip (set after
        wall upgrades for the first pre-Attack snapshot that would otherwise count as an error).
        """
        frame = self.window.screenshot()
        if frame is None or frame.size == 0:
            self._emit_loot_update()
            return
        self._update_config_size(frame)
        groups = VisionService.extract_top_right_hud_numbers(frame)
        triplet = VisionService.parse_hud_resources_triplet(groups)
        if triplet is None:
            logger.debug("Loot tracker: could not parse top-right HUD (%d groups)", len(groups))
            self._emit_loot_update()
            return
        cur_g, cur_el, cur_de = triplet
        prev = self._loot_prev_resources
        skipped_due_to_negative_delta = False
        if prev is not None:
            lg, le, ld = prev
            dg = cur_g - lg
            d_el = cur_el - le
            d_de = cur_de - ld
            if dg >= 0 and d_el >= 0 and d_de >= 0:
                tg, te, td = self._loot_totals
                self._loot_totals = (tg + dg, te + d_el, td + d_de)
                logger.info(
                    "Loot tracker: +%s / +%s / +%s (G/E/DE) → session %s / %s / %s",
                    dg,
                    d_el,
                    d_de,
                    self._loot_totals[0],
                    self._loot_totals[1],
                    self._loot_totals[2],
                )
            else:
                skipped_due_to_negative_delta = True
                logger.warning(
                    "Loot tracker: negative delta — previous gold/elixir/dark=%s/%s/%s "
                    "current read=%s/%s/%s",
                    lg,
                    le,
                    ld,
                    cur_g,
                    cur_el,
                    cur_de,
                )
        self._loot_prev_resources = triplet
        self._emit_loot_update()

        if skipped_due_to_negative_delta:
            if self._suppress_loot_negative_error_once:
                self._suppress_loot_negative_error_once = False
        else:
            self._suppress_loot_negative_error_once = False

    def _set_status(self, msg: str, *, notice: bool = False) -> None:
        """Show what the bot is doing in the status bar. Repeats of the current text are dropped.

        ``notice`` marks something the user should get to read (a problem, or why a step was
        skipped): the UI keeps it up for a few seconds instead of letting the next step wipe it.
        Silent once Stop is pressed, so late steps can't overwrite "Stopping...".
        """
        cb = getattr(self, "_status_callback", None)
        if cb is None or self.stop_event.is_set():
            return
        if msg == getattr(self, "_last_status", None):
            return
        self._last_status = msg
        cb(msg, notice=notice)

    def _check_stop(self):
        if self.stop_event.is_set():
            raise InterruptedError("Bot stopped by user")

    def _log_battle_start(self, village: Optional[str] = None) -> None:
        """Write ``----- Battle N -----`` to actions.log as a battle starts (Home or Builder Base).

        Numbering runs across the whole run (accounts and villages). An attempt that never
        reached a base (no Attack / Find button, stalled search) keeps its number and isn't
        announced again; :meth:`_mark_battle_reached` marks a number as used.
        """
        if self._battle_number == 0 or self._battle_reached:
            self._battle_number += 1
        elif village == self._battle_village:
            return
        self._battle_reached = False
        self._battle_village = village
        suffix = f" ({village})" if village else ""
        _actions_log.info(f"----- Battle {self._battle_number}{suffix} -----")

    def _mark_battle_reached(self) -> None:
        """A base loaded: this battle number is used, the next attack gets a new one."""
        self._battle_reached = True

    def _check_event_popup(self) -> bool:
        """Fast pre-click check for the event ``choosereward.png`` popup in a fixed small region.

        Installed as :attr:`InputService.before_click` during Home Village battles only
        (from tapping Attack until Return Home). Costs one capture (~60 ms) plus a
        small-region match (~10 ms). Returns True if a popup was found and its reward claimed.
        """
        if self.stop_event.is_set():
            return False
        frame = self.window.screenshot()
        if frame is None or frame.size == 0:
            return False
        fh, fw = frame.shape[:2]
        rx, ry, rw, rh = _EVENT_POPUP_REGION_REF
        sx, sy = self.config.scale_factors((fw, fh))
        x0, y0 = int(round(rx * sx)), int(round(ry * sy))
        x1, y1 = min(fw, int(round((rx + rw) * sx))), min(fh, int(round((ry + rh) * sy)))
        if x1 <= x0 or y1 <= y0:
            return False
        cx, cy = self.vision.find_template(
            frame,
            _EVENT_POPUP_TEMPLATE,
            threshold=_EVENT_POPUP_THRESHOLD,
            region=(x0, y0, x1 - x0, y1 - y0),
        )
        if cx is None:
            return False
        self._on_event_popup(frame, cx, cy)
        return True

    def _poll_event_popup(self) -> bool:
        """Run the event-popup check from a wait loop (no clicks there to trigger it).
        Only while it is switched on, i.e. during a Home Village battle."""
        if self.input.before_click is None:
            return False
        return self._check_event_popup()

    def _on_event_popup(self, frame, x: int, y: int) -> None:
        """Pick the suggested reward on the event popup, then return so the attack carries on
        (the click that triggered the check goes ahead afterwards).

        If the reward button isn't found within :data:`_EVENT_REWARD_FIND_TIMEOUT`, the middle
        of the screen is clicked instead: that is the middle reward option, so a reward still gets claimed.
        """
        logger.info(f"Event popup ({_EVENT_POPUP_TEMPLATE}) found at ({x}, {y})")
        self._set_status("Event popup found, picking the suggested reward")
        fh, fw = frame.shape[:2]
        # Our own clicks below must not re-run this check (the popup is still up).
        hook = self.input.before_click
        self.input.before_click = None
        try:
            start = time.monotonic()
            rx = ry = None
            while True:
                if frame is not None and frame.size > 0:
                    fh, fw = frame.shape[:2]
                    rx, ry = self.vision.find_template(
                        frame,
                        _EVENT_REWARD_TEMPLATE,
                        threshold=_EVENT_REWARD_THRESHOLD,
                        region=VisionService.top_left_quadrant_region(frame),
                    )
                    if rx is not None:
                        break
                if time.monotonic() - start >= _EVENT_REWARD_FIND_TIMEOUT:
                    break
                if self.stop_event.wait(0.2):
                    raise InterruptedError("Bot stopped by user")
                frame = self.window.screenshot()

            if rx is not None:
                logger.info(f"Event popup: clicking {_EVENT_REWARD_TEMPLATE} at ({rx}, {ry})")
                self.input.click(rx, ry, pause=0.2, rand=False)
                self._set_status("Event reward picked, continuing the attack")
            else:
                mx, my = fw // 2, fh // 2
                # The suggested reward isn't offered when its storage is full.
                logger.info(
                    f"Event popup: {_EVENT_REWARD_TEMPLATE} not shown after "
                    f"{_EVENT_REWARD_FIND_TIMEOUT:.0f}s (storage full) — picking the middle reward ({mx}, {my})"
                )
                self.input.click(mx, my, pause=0.2, rand=False)
                self._set_status("Suggested event reward storage full, picked the middle reward")
            # Count rewards for Timeout mode (it ends the battle after the 70% one).
            now = time.monotonic()
            if now - self._last_event_claim_mono >= _EVENT_POPUP_SAME_WINDOW:
                self._event_rewards_claimed += 1
                logger.info(f"Event reward #{self._event_rewards_claimed} claimed this battle")
            else:
                logger.info("Event popup was still closing — same reward, not counted again")
            self._last_event_claim_mono = now
            if self.stop_event.wait(_EVENT_REWARD_SETTLE):
                raise InterruptedError("Bot stopped by user")
        finally:
            self.input.before_click = hook

    def _update_config_size(self, frame) -> None:
        """Reload aspect profile if screenshot size implies a different template folder."""
        self.config.set_target_size_from_frame(frame)

    def _scroll_point(self) -> Tuple[int, int]:
        """Scroll anchor in authoring space [1000,1000]; scaled to current capture."""
        x, y = self.config.scale_point([1000, 1000])
        return x, y

    def _nudge_view_to_reveal_attack(self) -> None:
        """Click ``empty`` (``data.json``) and scroll at anchor to nudge village until Attack is findable."""
        self.input.click(*self.config.get_point("empty"), pause=0.15)
        self.input.scroll(*self._scroll_point(), 5)

    def _find_home_village_builder(
        self, frame
    ) -> Tuple[Optional[int], Optional[int]]:
        """Match ``builder.png`` or ``gbuilder.png`` in the bottom-right quarter."""
        for name in _HOME_VILLAGE_BUILDER_TEMPLATES:
            x, y = self._find_on_frame(frame, name)
            if x:
                return x, y
        return None, None

    def _find_on_frame(
        self, frame, template: str, threshold: float = 0.8
    ) -> Tuple[Optional[int], Optional[int]]:
        """Match ``template`` in ``frame`` within its default region (see ``_TEMPLATE_DEFAULT_REGIONS``)."""
        region = self._search_region_for_template(frame, template)
        return self.vision.find_template(frame, template, threshold=threshold, region=region)

    def _find_builder_base_builder(
        self, frame
    ) -> Tuple[Optional[int], Optional[int]]:
        """Match ``mbuilder.png`` in the bottom-right quarter."""
        return self._find_on_frame(frame, _BUILDER_BASE_BUILDER_TEMPLATE)

    def _scroll_list_down_until(
        self,
        find: Callable[[np.ndarray], Optional[Tuple[int, int]]],
        *,
        x: int,
        y: Tuple[int, int],
        snap_x: Tuple[int, int],
        max_drags: int,
        status: str,
        label: str,
    ) -> Optional[Tuple[int, int]]:
        """Scroll a list down one drag at a time until ``find(frame)`` returns a point.

        Each drag presses at the bottom ``y``, drags up to the top ``y`` along ``x``, holds,
        releases and lets the list settle, then screenshots and calls ``find``. Stops at the
        bottom of the list: a drag that no longer changes the list area (``snap_x`` across,
        between the two ``y`` values) moved nothing. All coords are baseline 2560×1440.
        Returns ``None`` if ``max_drags`` drags or the bottom come first. The caller is expected
        to have checked the unscrolled list already.
        """
        prev = self._list_snapshot(None, snap_x, y)
        for i in range(max_drags):
            self._set_status(status)
            self._list_drag(x, y)
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)
            hit = find(frame)
            if hit:
                logger.info("%s found after scrolling down (%d drag(s))", label, i + 1)
                return hit
            snap = self._list_snapshot(frame, snap_x, y)
            if (
                prev is not None
                and snap is not None
                and prev.shape == snap.shape
                and float(np.mean(np.abs(snap - prev))) < _LIST_END_DIFF
            ):
                logger.info("%s not found: reached the bottom after %d drag(s)", label, i + 1)
                return None
            prev = snap
        logger.info("%s not found after %d drags", label, max_drags)
        return None

    def _list_drag(self, x_ref: int, y_ref: Tuple[int, int]) -> None:
        """Scroll a list down one step: press low, drag up, hold, release, settle.

        The hold before release stops the list under the cursor so it doesn't fling on.
        """
        x, y_top = self.config.scale_point([x_ref, y_ref[0]])
        _, y_bot = self.config.scale_point([x_ref, y_ref[1]])
        self.input.move(x, y_bot)
        self.input.mouse_down(x, y_bot)
        try:
            self.input.human_move(x, y_bot, x, y_top, duration=_LIST_DRAG_DURATION)
            self.stop_event.wait(_LIST_HOLD)
        finally:
            self.input.mouse_up(x, y_top)
        self.stop_event.wait(_LIST_SETTLE_WAIT)

    def _list_snapshot(
        self, frame, x_ref: Tuple[int, int], y_ref: Tuple[int, int]
    ) -> Optional[np.ndarray]:
        """Small greyscale copy of a list area, to tell whether a drag moved the list."""
        if frame is None:
            frame = self.window.screenshot()
            if frame is None:
                return None
            self._update_config_size(frame)
        h, w = frame.shape[:2]
        x0, y0 = self.config.scale_point([x_ref[0], y_ref[0]])
        x1, y1 = self.config.scale_point([x_ref[1], y_ref[1]])
        crop = frame[max(0, y0) : min(h, y1), max(0, x0) : min(w, x1)]
        if crop.size == 0:
            return None
        grey = crop.mean(axis=2) if crop.ndim == 3 else crop
        # Every 8th pixel is plenty for a "did it move" check and keeps this cheap.
        return grey[::8, ::8].astype(np.float32)

    def _should_upgrade_walls(self, *, builder_base: bool = False) -> bool:
        """True when either full gold or full elixir storage icon matches."""
        self._set_status("Checking if storages are full")
        frame = self.window.screenshot()
        if frame is None:
            return False
        self._update_config_size(frame)
        if builder_base:
            gx, gy = VisionService.find_active_bgoldfull(frame)
            ex, ey = VisionService.find_active_belixirfull(frame)
        else:
            gx, gy = VisionService.find_active_hgoldfull(frame)
            ex, ey = VisionService.find_active_helixirfull(frame)
        return gx is not None or ex is not None

    def _maybe_upgrade_walls(
        self, upgrade_walls: bool, *, always: bool = False, builder_base: bool = False
    ) -> None:
        """Upgrade walls when enabled and storages look full.

        ``always`` skips the full gold/elixir check (debug override from the Run page).
        Builder Base uses ``bgoldfull`` / ``belixirfull``; Home Village uses the hero-bar icons.
        """
        if not upgrade_walls:
            return
        if not always and not self._should_upgrade_walls(builder_base=builder_base):
            return
        # Record loot before wall spend so post-raid deltas stay non-negative.
        self._set_status("Reading loot")
        self._loot_snapshot_before_attack()
        for pass_index in range(2):
            self._check_stop()
            # Second Builder Base pass only: keep a "wall" hit when its center y
            # lines up with any belixirwall.png center.
            self._upgrade_walls(
                align_belixirwall=builder_base and pass_index == 1,
            )
            self.input.click(*self.config.get_point("empty"), pause=0.15)
            if self.stop_event.wait(1):
                return
        self._suppress_loot_negative_error_once = True

    def _upgrade_walls_pick_resource_and_okay(self) -> None:
        """Fresh frame → redness above multiupgrade → click affordable slot → Okay."""
        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        pair = VisionService.upgrade_cost_redness_by_resource_icons(frame)
        self._set_status("Upgrading walls: confirming")
        if pair.gold.redness < 0.2 and pair.gold.center:
            self.input.click(*pair.gold.center, pause=0.3)
        elif pair.elixir.redness < 0.2 and pair.elixir.center:
            self.input.click(*pair.elixir.center, pause=0.3)

        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        ox, oy = self._find_on_frame(frame, "okay.png")
        if ox:
            self.input.click(ox, oy, pause=0.3)

    def _set_build_menu_filter(self) -> None:
        """Reset the Build menu list filter before looking for Wall.

        Opens the filter (``filteron.png`` / ``filteroff.png``, same spot), turns off every
        selected filter button, picks the cost sort (``filtercost.png``), then clicks
        ``empty`` to close the popup. ``filterbutton.png`` is the right edge of a selected
        button, so each click lands :data:`_FILTER_BUTTON_CLICK_OFFSET_X` px left of it.
        If the filter can't be opened the list is searched as it is; nothing here aborts
        the wall upgrade.
        """
        self._set_status("Upgrading walls: setting the list filter")
        fx, fy = self._wait_for_any_image(
            ("filteron.png", "filteroff.png"), timeout=3, error=False
        )
        if not fx:
            logger.warning("Build menu filter button not found; searching the list unfiltered")
            self._set_status("Upgrading walls: filter button not found", notice=True)
            return
        self.input.click(fx, fy, pause=0.4)

        # The popup is open once its cost-sort button shows.
        cx, cy = self._wait_for_image("filtercost.png", timeout=3, error=False)
        if not cx:
            logger.warning("filtercost.png not found after opening the filter; closing it")
            self._set_status("Upgrading walls: filter options not found", notice=True)
            self.input.click(*self.config.get_point("empty"), pause=0.4)
            return

        self._check_stop()
        frame = self.window.screenshot()
        if frame is not None:
            self._update_config_size(frame)
            selected = VisionService.find_all_template_centers(
                frame, "filterbutton.png", threshold=0.8
            )
            dx = self.config.scale_point([_FILTER_BUTTON_CLICK_OFFSET_X, 0])[0]
            logger.info("Build menu filter: turning off %d selected filter(s)", len(selected))
            for x, y in selected:
                self._check_stop()
                self.input.click(x - dx, y, pause=0.25)

        # Re-find the cost sort after the clicks; fall back to where it was.
        x2, y2 = self._wait_for_image("filtercost.png", timeout=2, error=False)
        if x2:
            cx, cy = x2, y2
        self.input.click(cx, cy, pause=0.3)
        self.input.click(*self.config.get_point("empty"), pause=0.4)

    def _upgrade_walls(self, *, align_belixirwall: bool = False) -> None:
        """Open the Build menu, scroll the right-side list to Wall, add walls → remove if both red → Okay.

        ``align_belixirwall`` (second Builder Base pass) accepts a "wall" OCR hit only when
        its center y is within :data:`_BB_WALL_ELIXIR_Y_TOLERANCE_PX` of any ``belixirwall.png`` center.
        """
        self._set_status("Upgrading walls: opening the build menu")
        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        bx, by = self.vision.find_template(frame, "build.png")
        if not bx:
            self._set_status("Upgrading walls: build menu not found", notice=True)
            return
        self.input.click(bx, by, pause=0.4)
        self._set_build_menu_filter()
        # Read the list as it opens, then scroll down it a step at a time until Wall shows.
        self._set_status("Upgrading walls: looking for a wall")
        tolerance = _BB_WALL_ELIXIR_Y_TOLERANCE_PX if align_belixirwall else None

        def find_wall(frame) -> Optional[Tuple[int, int]]:
            return VisionService.find_wall_labels_top_center_ocr(
                frame, belixirwall_y_tolerance_px=tolerance
            )

        self._check_stop()
        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        wall_pt = find_wall(frame)
        if not wall_pt:
            wall_pt = self._scroll_list_down_until(
                find_wall,
                x=_WALL_LIST_X,
                y=_WALL_LIST_Y,
                snap_x=_WALL_LIST_SNAP_X,
                max_drags=_WALL_LIST_MAX_DRAGS,
                status="Upgrading walls: scrolling down to find a wall",
                label="Wall",
            )
        # OCR can miss a frame; re-read the bottom of the list a couple of times.
        for _ in range(_WALL_OCR_RETRIES_AT_BOTTOM):
            if wall_pt:
                break
            if self.stop_event.wait(0.3):
                return
            frame = self.window.screenshot()
            if frame is None:
                return
            self._update_config_size(frame)
            wall_pt = find_wall(frame)
        if not wall_pt:
            self._set_status("Upgrading walls: no wall to upgrade", notice=True)
            return
        self._set_status("Upgrading walls: wall selected")
        self.input.click(*wall_pt, pause=0.6)

        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        bot_roi = VisionService.bottom_half_region(frame)
        umx, umy = VisionService.find_active_upgrademore(frame, region=bot_roi)
        if not umx:
            # No usable Upgrade More: a single-upgrade click stands in for multiupgrade, then Okay.
            sx, sy = self.vision.find_template(
                frame, "singleupgrade.png", region=bot_roi
            )
            if not sx:
                return
            self._set_status("Upgrading walls: upgrading one wall")
            self.input.click(sx, sy, pause=0.4)
            frame = self.window.screenshot()
            if frame is None:
                return
            self._update_config_size(frame)
            ox, oy = self._find_on_frame(frame, "okay.png")
            if ox:
                self.input.click(ox, oy, pause=0.3)
            return
        self.input.click(umx, umy, pause=0.4)

        # Add walls while at least one cost is affordable.
        while True:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                return
            self._update_config_size(frame)
            pair = VisionService.upgrade_cost_redness_by_resource_icons(frame)
            gold_red = pair.gold.redness
            elixir_red = pair.elixir.redness
            if gold_red < 0.2 or elixir_red < 0.2:
                bot_roi = VisionService.bottom_third_region(frame)
                awx, awy = VisionService.find_active_addwall(frame, region=bot_roi)
                if awx:
                    self._set_status("Upgrading walls: adding more walls")
                    self.input.click(awx, awy, pause=0.3)
                else:
                    self._upgrade_walls_pick_resource_and_okay()
                    return
            else:
                break

        # Both red: keep removing until affordable or remove button gone (no more add-wall).
        while True:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                return
            self._update_config_size(frame)
            pair = VisionService.upgrade_cost_redness_by_resource_icons(frame)
            if pair.gold.redness < 0.2 or pair.elixir.redness < 0.2:
                self._upgrade_walls_pick_resource_and_okay()
                return

            bot_roi = VisionService.bottom_third_region(frame)
            rwx, rwy = VisionService.find_active_removewall(frame, region=bot_roi)
            if not rwx:
                self._upgrade_walls_pick_resource_and_okay()
                return

            self._set_status("Upgrading walls: removing a wall")
            self.input.click(rwx, rwy, pause=0.4)

    def _dismiss_okay_or_exit_on_frame(self, frame) -> bool:
        """If ``okay.png`` (bottom half) or ``exit.png`` (full frame) is visible, click it. Returns True if dismissed."""
        for name in ("okay.png", "exit.png"):
            x, y = self._find_on_frame(frame, name)
            if x:
                self._set_status("Dismissing a popup")
                self.input.click(x, y, pause=0.15)
                return True
        return False

    def _wait_for_attack_with_nudge(
        self, timeout: int = 10, error: bool = True
    ) -> Tuple[Optional[int], Optional[int]]:
        """Poll bottom-half ``attack.png``; dismiss ``okay`` / ``exit`` popups first; else empty + scroll."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            self._set_status("Looking for the Attack button")
            frame = self.window.screenshot()
            if frame is None:
                if self.stop_event.wait(0.5):
                    return None, None
                continue
            self._update_config_size(frame)
            if self._dismiss_okay_or_exit_on_frame(frame):
                if self.stop_event.wait(0.25):
                    return None, None
                continue
            search_region = self._search_region_for_template(
                frame, "attack.png", None, None, 200
            )
            ax, ay = self.vision.find_template(frame, "attack.png", region=search_region)
            if ax:
                return ax, ay
            self._nudge_view_to_reveal_attack()
            if self.stop_event.wait(0.35):
                return None, None
        if error:
            logger.warning("Timeout waiting for attack.png")
            self._set_status("Attack button not found, trying again", notice=True)
        return None, None

    def _run_loop(
        self,
        method_id: int,
        duration_seconds: int,
        star_bonus: bool = False,
        ranked_fill: bool = False,
        upgrade_walls: bool = False,
        upgrade_walls_always: bool = False,
        *,
        battle_timeout_seconds: Optional[int] = None,
    ):
        """Home Village farming loop. ``battle_timeout_seconds`` set = Timeout mode
        (see :meth:`_wait_for_battle_end_timed`)."""
        start_time = time.time()
        self._set_status("Getting ready to attack")

        # Initial setup
        if self.stop_event.wait(1):
            return
        frame = self.window.screenshot()
        self._update_config_size(frame)
        empty_pt = self.config.get_point("empty")
        self.input.click(*empty_pt, pause=0.2)

        self.input.scroll(*self._scroll_point(), 20)
        delay = random.uniform(0.1, 0.3)
        if self.stop_event.wait(delay):
            return

        # Star bonus: only farm if the empty-star icon is visible (bonus still to earn/claim).
        if star_bonus and self._is_star_bonus_claimed():
            logger.info(
                "Star bonus mode: no star bonus template matched on home — nothing to collect. Finishing without attacks."
            )
            self._set_status("Star bonus: nothing left to collect", notice=True)
            return

        # On home after initial scroll — before first attack (same slot as post-raid wall check).
        self._maybe_upgrade_walls(upgrade_walls, always=upgrade_walls_always)

        while time.time() - start_time < duration_seconds:
            self._check_stop()

            # Start Attack. Event popups can show up mid-battle: check before every click
            # from tapping Attack until Return Home (not on the home screen). That includes
            # the End Battle confirm, which a popup can close (see _wait_for_end_battle_okay).
            self.input.before_click = self._check_event_popup
            try:
                troop_failed = self._find_match_and_attack(
                    method_id, ranked_fill, battle_timeout_seconds=battle_timeout_seconds
                )

                # Return Home (clicks Okay, then Return Home or chest-claim flow)
                self._return_home()
            finally:
                self.input.before_click = None

            # Recover/Home Check (get to home screen - Attack button visible)
            home = self._home_screen_recovery()

            # Star bonus chest can pop up (or be claimable) as soon as we land on home
            self._maybe_collect_star_chest(home_confirmed=home)

            # Stop if troop was not found (after completing current cycle)
            if troop_failed:
                break

            # Upgrade walls while still on home, before nudging the camera out.
            self._maybe_upgrade_walls(upgrade_walls, always=upgrade_walls_always)

            self._set_status("Zooming out")
            # Scroll down/out a bit now that we're on home
            self.input.scroll(*self._scroll_point(), 5)
            if self.stop_event.wait(random.uniform(0.15, 0.25)):
                return

            # Star Bonus mode: stop when emptystar no longer matches on home
            if star_bonus and self._is_star_bonus_claimed():
                logger.info("Star bonus claimed (star icons no longer visible). Stopping.")
                self._set_status("Star bonus collected, stopping attacks", notice=True)
                break

    def _run_builder_base_loop(
        self,
        duration_seconds: int,
        star_bonus: bool = False,
        method: int = _BB_METHOD_BABY_DRAGONS,
        upgrade_walls: bool = False,
        upgrade_walls_always: bool = False,
    ) -> None:
        """Builder Base farming, then one last elixir-cart sweep before the session ends.

        The in-loop sweep only runs after a completed attack, so a session that ends on
        a retry path (no Attack button, Find Now missing, deploy failed) — or on the
        star-bonus early exit — would otherwise leave a full cart sitting there.
        """
        self._bb_attack_loop(
            duration_seconds,
            star_bonus=star_bonus,
            method=method,
            upgrade_walls=upgrade_walls,
            upgrade_walls_always=upgrade_walls_always,
        )

        if self.stop_event.is_set():
            return  # user pressed Stop; don't start another click sequence

        logger.info("Builder Base: session finished — final elixir cart check")
        self._bb_collect_elixir_cart_after_attack()

    def _bb_attack_loop(
        self,
        duration_seconds: int,
        star_bonus: bool = False,
        method: int = _BB_METHOD_BABY_DRAGONS,
        upgrade_walls: bool = False,
        upgrade_walls_always: bool = False,
    ) -> None:
        """Attack → Find Now → troop deploy → end battle or surrender → Return Home, until time is up."""
        troop_template = (
            _BB_NIGHT_WITCH_TEMPLATE
            if method == _BB_METHOD_NIGHT_WITCHES
            else _BB_BABY_DRAGON_TEMPLATE
        )
        self._set_status("Builder Base: getting ready to attack")
        start_time = time.time()

        if self.stop_event.wait(1):
            return
        frame = self.window.screenshot()
        if frame is not None:
            self._update_config_size(frame)
        empty_pt = self.config.get_point("empty")
        self.input.click(*empty_pt, pause=0.2)
        self.input.scroll(*self._scroll_point(), 20)
        if self.stop_event.wait(random.uniform(0.1, 0.3)):
            return

        if star_bonus and self._is_bb_star_bonus_finished():
            msg = (
                "Builder Base star bonus: bstar.png not visible — "
                "nothing to collect. Finishing without attacks."
            )
            logger.info(msg)
            self._set_status("Builder Base star bonus: nothing left to collect", notice=True)
            return

        self._maybe_upgrade_walls(
            upgrade_walls, always=upgrade_walls_always, builder_base=True
        )

        while time.time() - start_time < duration_seconds:
            self._check_stop()

            # Zoom out fully before each cycle
            self.input.scroll(*self._scroll_point(), 20)
            if self.stop_event.wait(random.uniform(0.1, 0.25)):
                return

            # Attack
            self._log_battle_start("Builder Base")
            self._set_status("Builder Base: looking for the Attack button")
            ax, ay = self._wait_for_image("attack.png", timeout=10)
            if not ax:
                logger.warning("Builder Base: attack.png not found")
                self._set_status(
                    "Builder Base: Attack button not found, trying again", notice=True
                )
                continue
            self.input.click(ax, ay, pause=0.15)

            # Find Now
            self._set_status("Builder Base: clicking Find Now")
            fx, fy = self._wait_for_image("findnow.png", timeout=10)
            if not fx:
                logger.warning("Builder Base: findnow.png not found")
                self._set_status(
                    "Builder Base: Find Now button not found, trying again", notice=True
                )
                continue
            self.input.click(fx, fy, pause=0.15)

            # Wait for base load via troop card (bottom half); cancel the search if it stalls
            self._set_status("Builder Base: searching for a base")
            bx, by = self._wait_for_image(
                troop_template, timeout=_BB_FIND_MATCH_TIMEOUT, error=False
            )
            if not bx:
                self._bb_cancel_stalled_search(troop_template)
                continue

            self._set_status("Builder Base: base found, zooming out")
            self._mark_battle_reached()
            # Zoom out a bit from center, then select troop and deploy on diamond edges
            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)
            h, w = frame.shape[:2]
            cx, cy = w // 2, h // 2
            self.input.move(cx, cy)
            if self.stop_event.wait(0.05):
                return
            self.input.scroll(cx, cy, 4)
            if self.stop_event.wait(0.15):
                return

            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)
            if method == _BB_METHOD_NIGHT_WITCHES:
                deployed = self._deploy_bb_night_witches(frame)
            else:
                deployed = self._deploy_bb_baby_dragons(frame)
            if not deployed:
                self._set_status("Builder Base: troops not found, trying again", notice=True)
                logger.warning(
                    "Builder Base: %s lost after zoom nudge / deploy failed",
                    troop_template,
                )
                continue

            if self._loot_prioritise == "elixir":
                self._bb_surrender_and_return_home()
            elif self._loot_prioritise == "gold":
                self._bb_gold_prioritise_end_battle_and_return_home()
            else:
                self._bb_end_battle_and_return_home()

            self._bb_collect_elixir_cart_after_attack()

            self._maybe_upgrade_walls(
                upgrade_walls, always=upgrade_walls_always, builder_base=True
            )

            if star_bonus and self._is_bb_star_bonus_finished():
                logger.info(
                    "Builder Base star bonus finished (bstar.png no longer visible). Stopping."
                )
                self._set_status(
                    "Builder Base star bonus collected, stopping attacks", notice=True
                )
                break

            if self.stop_event.wait(random.uniform(0.35, 0.6)):
                return

    def _bb_cancel_stalled_search(self, troop_template: str) -> None:
        """Find Now didn't load a base in time: click Cancel to return to BB so the loop retries."""
        self._set_status("Builder Base: no base yet, cancelling search")
        kx, ky = self._wait_for_image(_BB_CANCEL_SEARCH_TEMPLATE, timeout=5, error=False)
        if kx:
            self.input.click(kx, ky, pause=0.15)
            msg = (
                f"Builder Base: no base after {_BB_FIND_MATCH_TIMEOUT}s "
                f"({troop_template} not seen) — cancelled search, retrying"
            )
        else:
            msg = (
                f"Builder Base: no base after {_BB_FIND_MATCH_TIMEOUT}s and "
                f"{_BB_CANCEL_SEARCH_TEMPLATE} not found — retrying"
            )
        logger.warning(msg)
        self._set_status("Builder Base: search took too long, retrying", notice=True)

    def _bb_pan_down_left_from_center(self) -> None:
        """Pan BB view down-left from screen center (~500px) to reveal the boat / elixir cart."""
        self._check_stop()
        frame = self.window.screenshot()
        if frame is None or frame.size == 0:
            return
        self._update_config_size(frame)

        h, w = frame.shape[:2]
        cx = w // 2 + random.randint(-25, 25)
        cy = h // 2 + random.randint(-25, 25)
        cx = max(8, min(w - 8, cx))
        cy = max(8, min(h - 8, cy))

        self.input.move(cx, cy, 0)
        self.input.mouse_up(cx, cy)
        if self.stop_event.wait(0.06):
            self._check_stop()

        step = 500
        x2 = max(8, min(w - 8, cx - step))
        y2 = max(8, min(h - 8, cy + step))

        self.input.mouse_down(cx, cy)
        self.input.human_move(cx, cy, x2, y2, duration=random.uniform(0.35, 0.55))
        self.input.mouse_up(x2, y2)

        if self.stop_event.wait(0.45):
            self._check_stop()

    def _find_bb_full_elixir_cart(
        self, attempts: int = 3
    ) -> Tuple[Optional[int], Optional[int]]:
        """Up to ``attempts`` screenshots; try fullecart templates in order (right half)."""
        empty_pt = self.config.get_point("empty")
        for _ in range(attempts):
            self._check_stop()
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                roi = VisionService.right_half_region(frame)
                for template in _BB_FULL_ELIXIR_CART_TEMPLATES:
                    x, y = self.vision.find_template(
                        frame, template, threshold=0.8, region=roi
                    )
                    if x:
                        return x, y
            self.input.click(*empty_pt, pause=0.15)
        return None, None

    def _bb_collect_elixir_cart_after_attack(self) -> None:
        """After a BB raid: dismiss popups, pan to cart, collect full elixir cart if visible."""
        self._set_status("Builder Base: checking the elixir cart")
        if self.stop_event.wait(1.0):
            return

        self.input.click(*self.config.get_point("empty"), pause=0.15)
        if self.stop_event.wait(0.15):
            return

        self._bb_pan_down_left_from_center()

        cx, cy = self._find_bb_full_elixir_cart(attempts=3)
        if cx:
            self._set_status("Builder Base: collecting the elixir cart")
            self.input.click(cx, cy, pause=0.2)
            coll_x, coll_y = self._wait_for_image(
                _BB_COLLECT_TEMPLATE, timeout=8, error=False
            )
            if coll_x:
                self.input.click(coll_x, coll_y, pause=0.2)
            else:
                logger.warning("Builder Base: collect.png not found after elixir cart")
        else:
            logger.debug("Builder Base: fullecart not visible — skipping cart collect")

        self.input.click(*self.config.get_point("empty"), pause=0.15)

    def _deploy_bb_baby_dragons(self, frame) -> bool:
        """Find all Baby Dragon icons, deploy on diamond edges, wait, then re-click saved icons."""
        strategy = AttackStrategy(
            self.input, self.vision, self.config, self.stop_event
        )
        roi = VisionService.bottom_half_region(frame)
        centers = VisionService.find_all_template_centers(
            frame,
            _BB_BABY_DRAGON_TEMPLATE,
            region=roi,
            max_matches=12,
            suppress_pad_frac=_BB_TEMPLATE_SUPPRESS_PAD,
        )
        if not centers:
            return False

        deploy_count = len(centers)
        self._set_status("Builder Base: deploying Baby Dragons")
        self.input.click(centers[0][0], centers[0][1], pause=0.3, rand=False)
        if self.stop_event.wait(0.2):
            return True

        deploy_reverse = random.choice((False, True))
        logger.debug(
            "Builder Base: deploying %d baby dragons %s",
            deploy_count,
            "right→top→left" if deploy_reverse else "left→top→right",
        )
        for px, py in strategy._even_diamond_top_perimeter_points(
            frame,
            deploy_count,
            reserve_top_corner_slot=True,
            reverse=deploy_reverse,
        ):
            self._check_stop()
            self.input.click(px, py, pause=_EDRAG_DELAY, rand=False)

        self._deploy_bb_battle_or_flying_machine(strategy)

        self._set_status("Builder Base: troops are attacking")
        if self._loot_prioritise != "elixir":
            if self.stop_event.wait(_BB_BABY_DRAGON_RECLICK_WAIT):
                return True

            self._set_status("Builder Base: using troop abilities")
            for x, y in centers:
                self._check_stop()
                self.input.click(x, y, pause=0.15, rand=False)
        return True

    def _deploy_bb_night_witches(self, frame) -> bool:
        """Find all Night Witch icons, deploy randomly on diamond front arc, wait, re-click."""
        strategy = AttackStrategy(
            self.input, self.vision, self.config, self.stop_event
        )
        roi = VisionService.bottom_half_region(frame)
        centers = VisionService.find_all_template_centers(
            frame,
            _BB_NIGHT_WITCH_TEMPLATE,
            region=roi,
            max_matches=12,
            suppress_pad_frac=_BB_TEMPLATE_SUPPRESS_PAD,
        )
        if not centers:
            return False

        deploy_count = len(centers)
        self._set_status("Builder Base: deploying Night Witches")
        self.input.click(centers[0][0], centers[0][1], pause=0.3, rand=False)
        if self.stop_event.wait(0.2):
            return True

        logger.debug(
            "Builder Base: deploying %d night witches along left→top→right (random)",
            deploy_count,
        )
        for px, py in strategy._random_diamond_top_perimeter_points(frame, deploy_count):
            self._check_stop()
            self.input.click(px, py, pause=_EDRAG_DELAY, rand=False)

        self._deploy_bb_battle_or_flying_machine(strategy)

        self._set_status("Builder Base: troops are attacking")
        if self._loot_prioritise != "elixir":
            if self.stop_event.wait(_BB_NIGHT_WITCH_RECLICK_WAIT):
                return True

            self._set_status("Builder Base: using troop abilities")
            for x, y in centers:
                self._check_stop()
                self.input.click(x, y, pause=0.15, rand=False)
        return True

    def _deploy_bb_battle_or_flying_machine(self, strategy: AttackStrategy) -> None:
        """Deploy Battle Machine or Flying Machine, then re-tap its icon to activate ability."""
        frame = self.window.screenshot()
        if frame is None:
            return
        self._update_config_size(frame)
        roi = VisionService.bottom_half_region(frame)

        template_name = _BB_BATTLE_MACHINE_TEMPLATE
        tx, ty = self.vision.find_template(frame, template_name, region=roi)
        if not tx:
            template_name = _BB_FLYING_MACHINE_TEMPLATE
            tx, ty = self.vision.find_template(frame, template_name, region=roi)
        if not tx:
            logger.debug(
                "Builder Base: %s / %s not found on troop bar",
                _BB_BATTLE_MACHINE_TEMPLATE,
                _BB_FLYING_MACHINE_TEMPLATE,
            )
            return

        self._set_status("Builder Base: deploying the machine")
        icon_x, icon_y = tx, ty
        px, py = strategy._random_diamond_perimeter_point(frame)
        self.input.click(icon_x, icon_y, pause=0.3, rand=False)
        if self.stop_event.wait(0.2):
            return
        self.input.click(px, py, pause=_EDRAG_DELAY, rand=False)

        if self.stop_event.wait(_BB_MACHINE_ABILITY_WAIT):
            return
        logger.debug(
            "Builder Base: activating %s ability (re-tap troop icon)",
            template_name,
        )
        self._set_status("Builder Base: using the machine ability")
        self.input.click(icon_x, icon_y, pause=0.15, rand=False)

    def _bb_end_battle_and_return_home(self) -> None:
        """Wait for natural battle end, dismiss Okay, then tap BB Return Home.

        Surrenders if the battle hasn't ended within ``_BB_BATTLE_SURRENDER_TIMEOUT``.
        """
        self._set_status("Builder Base: waiting for the battle to end")
        kind, x, y = self._wait_for_bb_battle_end(
            lambda frame: self._find_on_frame(frame, "endbattle.png")
        )
        self._finish_bb_battle(kind, x, y, label="both")

    def _bb_gold_prioritise_end_battle_and_return_home(self) -> None:
        """Gold prioritise: wait for 2+ battle stars, then End Battle → Okay → Return Home.

        Surrenders if 2+ stars aren't reached within ``_BB_BATTLE_SURRENDER_TIMEOUT``.
        """
        self._set_status(
            f"Builder Base: waiting for {_BB_GOLD_PRIORITISE_MIN_STARS} stars"
        )

        def find_end_battle_after_stars(frame) -> Tuple[Optional[int], Optional[int]]:
            stars = VisionService.find_all_template_centers(
                frame,
                _BB_BATTLE_STAR_TEMPLATE,
                threshold=0.8,
                region=VisionService.bottom_half_region(frame),
                max_matches=3,
                suppress_pad_frac=0.35,
            )
            if len(stars) < _BB_GOLD_PRIORITISE_MIN_STARS:
                return None, None
            ex, ey = self._find_on_frame(frame, "endbattle.png")
            if ex:
                logger.info(
                    "Builder Base (gold): %d bbstar.png — clicking endbattle",
                    len(stars),
                )
            return ex, ey

        kind, x, y = self._wait_for_bb_battle_end(find_end_battle_after_stars)
        self._finish_bb_battle(kind, x, y, label="gold")

    def _wait_for_bb_battle_end(
        self, find_end_battle: Callable[[np.ndarray], Tuple[Optional[int], Optional[int]]]
    ) -> Tuple[Optional[str], Optional[int], Optional[int]]:
        """Poll ``find_end_battle`` each frame; from ``_BB_RETURN_HOME_DURING_BATTLE_DELAY`` s on,
        also look for any BB Return Home variant (the battle may have ended on its own).

        Returns ``("end", x, y)``, ``("return", x, y)``, or ``(None, None, None)`` after
        ``_BB_BATTLE_SURRENDER_TIMEOUT`` s. The colour-checked fallback swatch must hit on
        two frames in a row here, since the battlefield is still live and may be green.
        """
        start = time.time()
        fallback_hits = 0
        while (elapsed := time.time() - start) < _BB_BATTLE_SURRENDER_TIMEOUT:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                ex, ey = find_end_battle(frame)
                if ex:
                    return "end", ex, ey
                if elapsed >= _BB_RETURN_HOME_DURING_BATTLE_DELAY:
                    rx, ry, tpl = self._find_bb_return_home_on_frame(frame)
                    if rx and tpl != _BB_RETURN_HOME_FALLBACK_TEMPLATE:
                        return "return", rx, ry
                    fallback_hits = fallback_hits + 1 if rx else 0
                    if fallback_hits >= 2:
                        return "return", rx, ry
            if self.stop_event.wait(0.5):
                self._check_stop()
        return None, None, None

    def _finish_bb_battle(
        self, kind: Optional[str], x: Optional[int], y: Optional[int], *, label: str
    ) -> None:
        """Act on :meth:`_wait_for_bb_battle_end`: End Battle → Okay → Return Home,
        click Return Home directly (battle already over), or surrender on timeout."""
        if kind == "end":
            self._set_status("Builder Base: ending the battle")
            self.input.click(x, y, pause=0.15)
            self._bb_dismiss_okay_and_return_home()
            return
        if kind == "return":
            logger.info(
                "Builder Base (%s): battle ended without End Battle — clicking Return Home",
                label,
            )
            self._set_status("Builder Base: returning to the village")
            self.input.click(x, y, pause=0.2)
            return
        logger.info(
            "Builder Base (%s): battle did not end within %ds — surrendering",
            label,
            _BB_BATTLE_SURRENDER_TIMEOUT,
        )
        self._bb_surrender_and_return_home()

    def _find_bb_return_home_on_frame(
        self, frame
    ) -> Tuple[Optional[int], Optional[int], Optional[str]]:
        """One frame: ``breturnhome1920.png`` (16:9 only, scaled from 1920×1080),
        ``breturnhome.png``, then ``breturnhomefallback.png`` (colour-checked, bottom half).

        Returns ``(x, y, template)`` or ``(None, None, None)``.
        """
        search_region = self._search_region_for_template(frame, _BB_RETURN_HOME_TEMPLATE)
        candidates: list[tuple[str, Optional[Tuple[int, int]]]] = []
        if self.config.aspect_key == ASPECT_16_9:
            candidates.append((_BB_RETURN_HOME_TEMPLATE_1080P, _BB_1080P_CAPTURE_SIZE))
        candidates.append((_BB_RETURN_HOME_TEMPLATE, None))
        for template_name, scale_from in candidates:
            x, y = self.vision.find_template(
                frame,
                template_name,
                threshold=0.8,
                region=search_region,
                scale_from=scale_from,
            )
            if x:
                return x, y, template_name
        x, y = self.vision.find_color_checked_template(
            frame,
            _BB_RETURN_HOME_FALLBACK_TEMPLATE,
            threshold=0.8,
            region=VisionService.bottom_half_region(frame),
        )
        if x:
            return x, y, _BB_RETURN_HOME_FALLBACK_TEMPLATE
        return None, None, None

    def _wait_for_bb_return_home(
        self, timeout: int = 15
    ) -> Tuple[Optional[int], Optional[int], str]:
        """Wait for BB Return Home (see :meth:`_find_bb_return_home_on_frame` for the order)."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)
            x, y, template_name = self._find_bb_return_home_on_frame(frame)
            if x:
                return x, y, template_name
            if self.stop_event.wait(0.5):
                return None, None, _BB_RETURN_HOME_TEMPLATE
        return None, None, _BB_RETURN_HOME_TEMPLATE

    def _bb_dismiss_okay_and_return_home(
        self,
        *,
        retry_battle_template: str = "endbattle.png",
        max_retries: int = _BB_RETURN_HOME_END_BATTLE_RETRIES,
    ) -> None:
        """Dismiss Okay, tap Return Home; retry battle-end + Okay if Return Home stays hidden."""
        return_home_template = _BB_RETURN_HOME_TEMPLATE
        for attempt in range(max_retries + 1):
            self._check_stop()
            if attempt > 0:
                bx, by = self._wait_for_image(
                    retry_battle_template, timeout=3, error=False
                )
                if bx:
                    self.input.click(bx, by, pause=0.15)
                else:
                    logger.debug(
                        "Builder Base: %s retry %d/%d — control not visible",
                        retry_battle_template,
                        attempt,
                        max_retries,
                    )

            self._set_status("Builder Base: confirming the end of battle")
            okay_timeout = 10 if attempt == 0 else 5
            ox, oy = self._wait_for_image(
                "okay.png", timeout=okay_timeout, error=False
            )
            if ox:
                self.input.click(ox, oy, pause=0.15)
                # Let the Okay popup clear so the green fallback swatch can't match Okay
                if self.stop_event.wait(0.5):
                    return

            self._set_status("Builder Base: waiting for Return Home")
            rx, ry, return_home_template = self._wait_for_bb_return_home(timeout=15)
            if rx:
                if return_home_template == _BB_RETURN_HOME_FALLBACK_TEMPLATE:
                    logger.info(
                        "Builder Base: Return Home matched via %s",
                        _BB_RETURN_HOME_FALLBACK_TEMPLATE,
                    )
                self._set_status("Builder Base: returning to the village")
                self.input.click(rx, ry, pause=0.2)
                if attempt > 0:
                    logger.info(
                        "Builder Base: return home after %d %s retry(ies)",
                        attempt,
                        retry_battle_template,
                    )
                return

            if attempt < max_retries:
                logger.info(
                    "Builder Base: %s not found — retrying %s + okay (%d/%d)",
                    return_home_template,
                    retry_battle_template,
                    attempt + 1,
                    max_retries,
                )

        self._set_status("Builder Base: Return Home button not found", notice=True)
        logger.warning(
            "Builder Base: %s not found after %d %s retries",
            return_home_template,
            max_retries,
            retry_battle_template,
        )

    def _bb_surrender_and_return_home(self) -> None:
        """Surrender (elixir prioritise, or battle timeout), then Okay + Return Home.

        Falls back to ``endbattle.png`` when the battle ended on its own and the
        Surrender button is gone (the bar shows one or the other, never both).
        """
        self._set_status("Builder Base: surrendering")
        start = time.time()
        while time.time() - start < 10:
            for template in ("surrender.png", "endbattle.png"):
                bx, by = self._find_template_once(template)
                if bx:
                    if template == "endbattle.png":
                        logger.info(
                            "Builder Base: surrender.png gone, battle ended — "
                            "clicking endbattle.png"
                        )
                    self.input.click(bx, by, pause=0.15)
                    self._bb_dismiss_okay_and_return_home(
                        retry_battle_template=template
                    )
                    return
            if self.stop_event.wait(0.5):
                return

        logger.warning(
            "Builder Base: neither surrender.png nor endbattle.png found — "
            "trying Okay / Return Home once"
        )
        self._bb_dismiss_okay_and_return_home(max_retries=0)

    def _find_match_and_attack(
        self,
        method_id: int,
        ranked_fill: bool = False,
        *,
        battle_timeout_seconds: Optional[int] = None,
    ) -> bool:
        """Returns True if the bot should stop (troop not found, or ranked limit reached)."""
        self._event_rewards_claimed = 0
        self._last_event_claim_mono = 0.0
        self._log_battle_start()
        # Click Attack (wait with empty + scroll nudge when not visible)
        ax, ay = self._wait_for_attack_with_nudge()
        if not ax: return False
        self._set_status("Opening the attack menu")
        self.input.click(ax, ay, pause=0.1)

        # Farm Battle vs Ranked (Find a Match)
        battle_template = "rankedbattle.png" if ranked_fill else "farmbattle.png"
        self._set_status(
            "Choosing Ranked Battle" if ranked_fill else "Choosing Farm Battle"
        )
        fx, fy = self._wait_for_image(battle_template)
        if not fx:
            if ranked_fill:
                msg = "Ranked battle button not found — daily limit may be reached. Stopping."
                logger.info(msg)
                self._set_status(msg, notice=True)
                return True
            self._set_status("Farm Battle button not found, trying again", notice=True)
            return False
        self.input.click(fx, fy, pause=0.1)

        # Recipe-backed armies: verify army / load recipe before confirming attack (attack2.png)
        recipe = _HOME_METHOD_RECIPES.get(method_id)
        if recipe and not self._ensure_army_from_recipes(*recipe):
            return False

        self._set_status("Confirming the attack")
        # Click Attack (Confirm?)
        a2x, a2y = self._wait_for_image("attack2.png")  # Sometimes needed
        if a2x:
            self.input.click(a2x, a2y, pause=0.1)
            if ranked_fill:
                rx, ry = self._wait_for_image("rankedattackconfirm.png", timeout=10)
                if not rx:
                    logger.warning("rankedattackconfirm.png not found after attack2.png")
                else:
                    self.input.click(rx, ry, pause=0.1)

        self._set_status("Searching for a base")
        # Base loaded: in-battle bar shows Surrender or End Battle (never both)
        self._wait_for_any_image(("surrender.png", "endbattle.png"), timeout=30)

        self._set_status("Base loaded, getting into position")
        self._mark_battle_reached()
        # Base is visible: move cursor to center and nudge view (short wheel) before deploying
        frame = self.window.screenshot()
        if frame is None:
            return False
        self._update_config_size(frame)
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        self.input.move(cx, cy)
        if self.stop_event.wait(0.05):
            return False
        self.input.scroll(cx, cy, 3)

        # Fresh capture after input so strategy sees the settled view
        frame = self.window.screenshot()
        if frame is None:
            return False
        self._update_config_size(frame)

        self._set_status(
            f"Deploying {_HOME_METHOD_NAMES.get(method_id, _HOME_METHOD_NAMES[1])}"
        )
        strategy = self._get_strategy(method_id)
        # Timeout mode's timer starts with the deploy and keeps running through popups.
        battle_start = time.monotonic()
        result = strategy.execute(frame, self.stop_event)

        # Wait for battle end
        if battle_timeout_seconds:
            self._wait_for_battle_end_timed(battle_start, battle_timeout_seconds)
        else:
            self._wait_for_battle_end(is_sneaky=(method_id == 1))
        return result is False

    def _get_strategy(self, method_id: int):
        cb = self._set_status
        eq = getattr(self, "_earthquake_method", EARTHQUAKE_METHOD_CURVE)
        if method_id == 1:
            return TroopSpamStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                "sneaky",
                15,
                status_callback=cb,
                earthquake_method=eq,
            )
        elif method_id == 2:
            return TroopSpamStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                "superminion",
                3.1,
                status_callback=cb,
                earthquake_method=eq,
            )
        elif method_id == 3:
            return TroopSpamStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                "valkyrie",
                5.5,
                status_callback=cb,
                earthquake_method=eq,
            )
        elif method_id == 4:
            return EdragStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                status_callback=cb,
                earthquake_method=eq,
            )
        elif method_id == 7:  # 5 and 6 are Builder Base methods
            return TroopSpamStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                "barch",
                3.1,
                status_callback=cb,
                earthquake_method=eq,
            )
        else:
            return TroopSpamStrategy(
                self.input,
                self.vision,
                self.config,
                self.stop_event,
                "sneaky",
                15,
                status_callback=cb,
                earthquake_method=eq,
            )

    def _battle_already_over(self, frame) -> bool:
        """Results screen is up: the game ended the battle itself (troops all died, or 100%)."""
        x, _ = self.vision.find_template(frame, "returnhome.png", threshold=_RETURN_HOME_THRESHOLD)
        if x:
            return True
        x, _ = self.vision.find_template(frame, "chestclaim.png")
        return x is not None

    def _wait_for_battle_end_timed(self, battle_start: float, timeout_seconds: int) -> None:
        """Timeout mode: keep the battle going past 50% (End Battle is ignored) until either

        * ``timeout_seconds`` have passed since deploying started (popups don't pause it), or
        * the second event reward (70%) has been claimed,

        then click End Battle or Surrender (whichever the game shows). If the game already
        ended the battle itself, return straight away: :meth:`_return_home` clicks Return Home.
        """
        self._set_status(f"Timeout: waiting up to {timeout_seconds}s for the 70% event reward")
        while True:
            self._check_stop()
            # Claims any event popup (and counts it) — there are no clicks here to trigger it.
            self._poll_event_popup()
            if self._event_rewards_claimed >= _TIMEOUT_END_AFTER_REWARDS:
                reason = "70% event reward claimed"
                break
            elapsed = time.monotonic() - battle_start
            if elapsed >= timeout_seconds:
                reason = f"Timer ran out ({timeout_seconds}s)"
                break
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                if self._battle_already_over(frame):
                    logger.info(f"Timeout: battle ended by the game after {elapsed:.0f}s")
                    return
            if self.stop_event.wait(0.5):
                return

        logger.info(f"Timeout: ending the battle — {reason}")
        self._set_status(f"{reason}, ending the battle")
        if not self._click_end_battle_or_surrender(_END_BATTLE_BUTTON_WAIT):
            logger.warning("Timeout: End Battle / Surrender not found — leaving it to Return Home")

    def _click_end_battle_or_surrender(self, wait_seconds: float) -> bool:
        """Click End Battle (from 50%) or Surrender (under 50%) — the game shows one, never both.

        Looks for up to ``wait_seconds``. False if neither showed up, or the battle is already over.
        """
        start = time.monotonic()
        while True:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                for tpl, label in (("endbattle.png", "Ending the battle"), ("surrender.png", "Surrendering")):
                    x, y = self._find_on_frame(frame, tpl)
                    if x:
                        self._set_status(label)
                        self.input.click(x, y, pause=0.1)
                        return True
                if self._battle_already_over(frame):
                    return False
            if time.monotonic() - start >= wait_seconds:
                return False
            if self.stop_event.wait(0.3):
                return False

    def _wait_for_end_battle_okay(self, timeout: float = 10) -> Tuple[Optional[int], Optional[int]]:
        """Wait for Okay on the End Battle / Surrender confirm.

        An event popup that shows up right after End Battle *closes* that confirm, and the battle
        carries on. So each poll first claims any popup; if one was claimed, End Battle / Surrender
        is clicked again and the wait restarts for its Okay.
        """
        start = time.time()
        retries = 0
        while time.time() - start < timeout:
            self._check_stop()
            if self._poll_event_popup():
                if retries >= _END_BATTLE_MAX_RETRIES:
                    logger.warning("Event popups keep closing the end-battle confirm — giving up")
                    return None, None
                retries += 1
                logger.info("Event popup closed the end-battle confirm — ending the battle again")
                self._click_end_battle_or_surrender(_END_BATTLE_BUTTON_WAIT)
                start = time.time()
                continue
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                x, y = self._find_on_frame(frame, "okay.png")
                if x:
                    return x, y
            if self.stop_event.wait(0.5):
                return None, None
        logger.warning("Timeout waiting for okay.png")
        return None, None

    def _click_skipping_popup_check(self, x: int, y: int, pause: float = 0.1) -> None:
        """Click without the pre-click popup check: for a button just checked popup-free.

        Needed for Okay: if the check claimed a popup first, the confirm would already be gone
        and the click would land on the battlefield.
        """
        hook = self.input.before_click
        self.input.before_click = None
        try:
            self.input.click(x, y, pause=pause)
        finally:
            self.input.before_click = hook

    def _wait_for_battle_end(self, is_sneaky: bool):
        self._set_status("Waiting for the battle to end")
        if is_sneaky:
            if self.stop_event.wait(3):
                return

        start = time.time()
        timeout = 60
        while time.time() - start < timeout:
            self._check_stop()
            # No clicks happen while waiting, so the pre-click event-popup check wouldn't
            # run on its own: poll it here (it could be covering End Battle).
            self._poll_event_popup()

            if is_sneaky:
                sx, sy = self._find_template_once("surrender.png")
                if sx:
                    self._set_status("Surrendering")
                    self.input.click(sx, sy, pause=0.1)
                    return

            bx, by = self._find_template_once("endbattle.png")
            if bx:
                self._set_status("Ending the battle")
                self.input.click(bx, by, pause=0.1)
                return

            if self.stop_event.wait(0.5):
                return

        if not is_sneaky:
            sx, sy = self._wait_for_image("surrender.png", timeout=2, error=False)
            if sx:
                self._set_status("Surrendering")
                self.input.click(sx, sy, pause=0.1)

    def _return_home(self) -> bool:
        """Dismiss Okay if present, then wait for Return Home (incl. fallback swatch) or ``chestclaim.png`` (mutually exclusive)."""
        self._set_status("Confirming the end of battle")
        ox, oy = self._wait_for_end_battle_okay(timeout=10)
        if ox:
            self._click_skipping_popup_check(ox, oy, pause=0.1)
            # Let the Okay popup clear so the green fallback swatch can't match Okay
            if self.stop_event.wait(0.5):
                return True

        self._set_status("Waiting for Return Home")
        kind, hx, hy = self._wait_for_return_home_or_chest_claim(timeout=10)
        if kind == "return" and hx:
            self._set_status("Returning to Home Village")
            self.input.click(hx, hy, pause=0.1)
        elif kind == "chest" and hx:
            logger.info("Post-battle UI: chestclaim.png (replacing return home); running chest flow")
            self._set_status("Claiming the reward chest")
            self.input.click(hx, hy, pause=0.2)
            if self.stop_event.wait(0.35):
                return ox is not None
            self._tap_empty_until_chest_continue()

        return ox is not None

    def _wait_for_return_home_or_chest_claim(
        self, timeout: int = 10
    ) -> Tuple[Optional[str], Optional[int], Optional[int]]:
        """
        Poll one frame for ``returnhome.png`` (+ ``returnhome2.png`` on 16:10 only) then ``chestclaim.png`` (only one should match),
        then ``returnhomefallback.png`` (colour-checked).

        The fallback must come after ``chestclaim.png`` and hit on two polls in a row: Claim is green
        too, and clicking it as Return Home while it animates in would skip the chest flow.
        Returns (``\"return\"`` | ``\"chest\"``, x, y) or (None, None, None) on timeout.
        """
        start = time.time()
        fallback_hits = 0
        while time.time() - start < timeout:
            self._check_stop()
            # A late event popup could be covering Return Home (only while the check is on).
            self._poll_event_popup()
            frame = self.window.screenshot()
            if frame is None:
                if self.stop_event.wait(0.5):
                    return None, None, None
                continue
            self._update_config_size(frame)
            rx, ry = None, None
            returnhome_tpls = (
                ("returnhome.png", "returnhome2.png")
                if self.config.aspect_key == ASPECT_16_10
                else ("returnhome.png",)
            )
            for tpl in returnhome_tpls:
                rx, ry = self.vision.find_template(
                    frame, tpl, threshold=_RETURN_HOME_THRESHOLD
                )
                if rx:
                    break
            if rx:
                return "return", rx, ry
            cx, cy = self.vision.find_template(frame, "chestclaim.png")
            if cx:
                return "chest", cx, cy
            # Last in the same frame: colour-checked green swatch of the button (bottom half)
            fx, fy = self.vision.find_color_checked_template(
                frame,
                _RETURN_HOME_FALLBACK_TEMPLATE,
                threshold=0.8,
                region=VisionService.bottom_half_region(frame),
                max_color_dist=_RETURN_HOME_FALLBACK_MAX_COLOR_DIST,
            )
            fallback_hits = fallback_hits + 1 if fx else 0
            if fallback_hits >= 2:
                logger.info(
                    "Return Home matched via %s", _RETURN_HOME_FALLBACK_TEMPLATE
                )
                return "return", fx, fy
            if self.stop_event.wait(0.5):
                return None, None, None
        self._set_status("Return Home button not found", notice=True)
        logger.warning(
            "Timeout waiting for returnhome.png / returnhome2.png (16:10) / returnhomefallback.png or chestclaim.png"
        )
        return None, None, None

    def _random_point_chest_tap_through(self) -> Tuple[int, int]:
        """Random point near center-right of the capture for chest tap-through (±85 px from anchor)."""
        w, h = self.config.width, self.config.height
        if w <= 1 or h <= 1:
            w, h = self.config.ref_width, self.config.ref_height
        cx = int(w * 0.75)
        cy = h // 2
        j = 85
        return (
            max(0, min(w - 1, cx + random.randint(-j, j))),
            max(0, min(h - 1, cy + random.randint(-j, j))),
        )

    def _tap_empty_until_chest_continue(self) -> None:
        """After ``chestclaim`` was clicked: tap center-right (±85px) until ``chestcontinue.png``, then click it (home)."""
        self._set_status("Opening the reward chest")
        CHEST_TAP_TIMEOUT = 120.0
        deadline = time.time() + CHEST_TAP_TIMEOUT
        while time.time() < deadline:
            self._check_stop()
            nx, ny = self._random_point_chest_tap_through()
            self.input.click_at(nx, ny, rand=False)
            t0 = time.time()
            if self.stop_event.wait(0.15):
                return

            frame2 = self.window.screenshot()
            if frame2 is not None:
                self._update_config_size(frame2)
                tx, ty = self.vision.find_template(frame2, "chestcontinue.png")
                if tx:
                    self._set_status("Reward chest opened, continuing")
                    logger.info("Chest reward: chestcontinue.png found; clicking (expect home village)")
                    self.input.click(tx, ty, pause=0.25)
                    return

            elapsed = time.time() - t0
            to_wait = max(0.05, 0.5 - elapsed)
            if self.stop_event.wait(to_wait):
                return

        self._set_status("Reward chest Continue button not found", notice=True)
        logger.warning(
            f"chestcontinue.png not seen within {int(CHEST_TAP_TIMEOUT)}s after chest claim; continuing bot loop"
        )

    def _is_star_bonus_claimed(self) -> bool:
        """True if emptystar does not match strongly (bonus claimed / not shown)."""
        self._set_status("Checking the star bonus")
        frame = self.window.screenshot()
        if frame is None:
            return False
        self._update_config_size(frame)
        _, _, confidence = self.vision.find_template_with_confidence(
            frame, "emptystar.png", threshold=0.0
        )
        return confidence < _STAR_BONUS_THRESHOLD

    def _is_bb_star_bonus_finished(self) -> bool:
        """True when ``bstar.png`` is not visible in the bottom half (BB star bonus attacks done)."""
        self._set_status("Checking the Builder Base star bonus")
        frame = self.window.screenshot()
        if frame is None:
            return False
        self._update_config_size(frame)
        bot_roi = VisionService.bottom_half_region(frame)
        _, _, confidence = self.vision.find_template_with_confidence(
            frame, _BB_STAR_BONUS_TEMPLATE, threshold=0.0, region=bot_roi
        )
        return confidence < _STAR_BONUS_THRESHOLD

    def _maybe_collect_star_chest(self, *, home_confirmed: bool) -> None:
        """After an attack: if the empty star shows, open the star bonus chest when it's ready.

        Three outcomes: the 2x chest opened by itself, the 5x claim button must be clicked
        first (which opens the 2x chest), or the star isn't filled yet and nothing happens.
        When home was not confirmed the empty-star gate is skipped: the chest may already
        cover the village, hiding both the star and the builder portrait.
        """
        if home_confirmed:
            if self._is_star_bonus_claimed():
                return
            if self.stop_event.wait(_STAR_CHEST_SETTLE_WAIT):
                return

        self._set_status("Checking for a star bonus chest")
        kind, x, y = self._wait_for_star_chest_or_claim(_STAR_CHEST_DETECT_TIMEOUT)
        if kind is None:
            logger.info("Star bonus: no chest or claim button yet; continuing attacks")
            return

        if kind == "claim":
            self._set_status("Claiming the star bonus")
            logger.info("Star bonus: clicking %s", _STAR_CHEST_CLAIM_TEMPLATE)
            self.input.click(x, y, pause=0.2)
            x, y = self._wait_for_image(
                _STAR_CHEST_TEMPLATE, timeout=_STAR_CHEST_OPEN_TIMEOUT
            )
            if not x:
                logger.warning("Star bonus: chest did not open after claim")
                self._set_status("Star bonus chest not found after claiming", notice=True)
                return

        self._open_star_chest(x, y)
        self._home_screen_recovery()

    def _wait_for_star_chest_or_claim(
        self, timeout: float
    ) -> Tuple[Optional[str], Optional[int], Optional[int]]:
        """(``"chest"`` | ``"claim"``, x, y), or (None, None, None) on timeout. Looks at least once."""
        deadline = time.time() + timeout
        while True:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                for kind, template in (
                    ("chest", _STAR_CHEST_TEMPLATE),
                    ("claim", _STAR_CHEST_CLAIM_TEMPLATE),
                ):
                    x, y = self.vision.find_template(frame, template)
                    if x:
                        return kind, x, y
            if time.time() >= deadline or self.stop_event.wait(0.3):
                return None, None, None

    def _open_star_chest(self, x: int, y: int) -> None:
        """Tap the 2x chest at (x, y) until opened, then click Continue (back to home village)."""
        self._set_status("Opening the star bonus chest")
        logger.info("Star bonus: opening chest (%d taps)", _STAR_CHEST_TAPS)
        for _ in range(_STAR_CHEST_TAPS):
            self._check_stop()
            self.input.click_at(x, y, rand=True)
            if self.stop_event.wait(_STAR_CHEST_TAP_INTERVAL):
                return

        self._set_status("Star bonus: waiting for Continue")
        cx, cy, template = self._wait_for_star_chest_continue(_STAR_CHEST_CONTINUE_TIMEOUT)
        if not cx:
            self._set_status("Star bonus Continue button not found", notice=True)
            logger.warning(
                "Star bonus: %s / %s not found after opening chest",
                _STAR_CHEST_CONTINUE_TEMPLATE,
                _STAR_CHEST_CONTINUE_FALLBACK_TEMPLATE,
            )
            return
        self._set_status("Star bonus chest opened, continuing")
        logger.info("Star bonus: clicking %s (expect home village)", template)
        # Click Continue once, then twice more in case the first tap was eaten by the animation.
        for _ in range(1 + _STAR_CHEST_CONTINUE_EXTRA_CLICKS):
            self._check_stop()
            self.input.click_at(cx, cy, rand=True)
            if self.stop_event.wait(_STAR_CHEST_CONTINUE_CLICK_INTERVAL):
                return

    def _wait_for_star_chest_continue(
        self, timeout: float
    ) -> Tuple[Optional[int], Optional[int], Optional[str]]:
        """Each frame: ``starchestcontinue.png``, then the colour-checked fallback swatch (bottom half)."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                region = VisionService.bottom_half_region(frame)
                x, y = self.vision.find_template(
                    frame, _STAR_CHEST_CONTINUE_TEMPLATE, region=region
                )
                if x:
                    return x, y, _STAR_CHEST_CONTINUE_TEMPLATE
                x, y = self.vision.find_color_checked_template(
                    frame,
                    _STAR_CHEST_CONTINUE_FALLBACK_TEMPLATE,
                    threshold=0.8,
                    region=region,
                    max_color_dist=_STAR_CHEST_CONTINUE_MAX_COLOR_DIST,
                )
                if x:
                    return x, y, _STAR_CHEST_CONTINUE_FALLBACK_TEMPLATE
            if self.stop_event.wait(0.5):
                return None, None, None
        return None, None, None

    def _home_screen_recovery(self) -> bool:
        """Ensures we are back at home screen. Dismisses any Okay popup before considering home.

        Polls every ``_BUILDER_POLL_INTERVAL`` s for up to ``_HOME_CONFIRM_TIMEOUT`` s.
        Returns True once the home village is confirmed, False if it never showed.
        """
        deadline = time.time() + _HOME_CONFIRM_TIMEOUT
        while time.time() < deadline:
            self._check_stop()
            self._set_status("Checking for Home Village")
            frame = self.window.screenshot()
            if frame is None:
                if self.stop_event.wait(_BUILDER_POLL_INTERVAL):
                    return False
                continue
            self._update_config_size(frame)

            # Check Okay first - dismiss any popup before we consider ourselves home
            ox, oy = self._find_on_frame(frame, "okay.png")
            if ox:
                self._set_status("Dismissing a popup")
                self.input.click(ox, oy)
                if self.stop_event.wait(0.3):
                    return False
                continue

            # No popup; Home Village builder portrait means we're home
            hx, hy = self._find_home_village_builder(frame)
            if hx:
                return True

            if self.stop_event.wait(_BUILDER_POLL_INTERVAL):
                return False

        self._set_status("Home Village not found, carrying on", notice=True)
        return False

    def _switch_account_and_load_home(
        self, username: str, *, stay_in_builder_base: bool = False
    ) -> None:
        """Open profile → Change user, OCR-click username, wait for home. Raises on failure.

        Change user is expected after the upper-half profile button. If it is missing,
        click Settings once and look for Change user again.
        """
        msg = f"Multi-run: switching to {username!r}"
        logger.info(msg)
        self._set_status(f"Switching to {username}: opening profile")

        px, py = self._wait_for_image("profile.png")
        if not px:
            raise RuntimeError("Multi-run: profile button not found")
        self.input.click(px, py, pause=0.25)

        self._set_status(f"Switching to {username}: opening the account list")
        cux, cuy = self._wait_for_image("changeuser.png", timeout=1.5, error=False)
        if not cux:
            stx, sty = self._wait_for_image("settings.png", timeout=1.5)
            if not stx:
                raise RuntimeError("Multi-run: settings button not found")
            self.input.click(stx, sty, pause=0.25)
            cux, cuy = self._wait_for_image("changeuser.png", timeout=1.5, error=False)
        if not cux:
            raise RuntimeError("Multi-run: change user button not found")
        self.input.click(cux, cuy, pause=1.0)

        self._set_status(f"Switching to {username}: looking for the account")
        ucx, ucy = self._wait_for_player_name(
            username,
            timeout=25,
            min_confidence=70,
            tesseract_config="--psm 11",
            match_alnum_only=True,
            fuzzy_min_ratio=0.8,
            white_text=True,
        )
        if not ucx:
            err = f'Multi-run: could not find username "{username}" on screen (OCR)'
            logger.error(err)
            self._set_status(err, notice=True)
            raise RuntimeError(err)
        self._set_status(f"Switching to {username}: loading the account")
        self.input.click(ucx, ucy, pause=0.2)
        if self.stop_event.wait(1.0):
            self._check_stop()

        ax, ay = self._wake_home_and_wait_for_attack(
            timeout=30, stay_in_builder_base=stay_in_builder_base
        )
        if not ax:
            if stay_in_builder_base:
                err = (
                    f"Multi-run: village not ready after loading {username!r} "
                    "(builder.png|gbuilder.png|mbuilder.png timeout after login)"
                )
            else:
                err = (
                    f"Multi-run: Home Village not ready after loading {username!r} "
                    "(builder.png|gbuilder.png timeout after login / leaving Builder Base)"
                )
            logger.error(err)
            self._set_status(err, notice=True)
            raise RuntimeError(err)
        # New account: baseline must not carry over from the previous village's stash.
        self._loot_prev_resources = None

    def _wake_home_and_wait_for_attack(
        self, timeout: int = 30, *, stay_in_builder_base: bool = False
    ) -> Tuple[Optional[int], Optional[int]]:
        """
        After switching accounts: dismiss idle UI, then poll for village type
        (``mbuilder.png`` bottom-right = Builder Base; ``builder.png`` or ``gbuilder.png``
        bottom-right = Home Village). Home Village is ready as soon as its builder
        portrait matches. Builder Base normally sails home via :meth:`_leave_builder_base_with_nboat`;
        when ``stay_in_builder_base`` is set, a Builder Base portrait is ready as-is.
        Each iteration dismisses ``okay.png`` / ``exit.png`` if present, then village logic; else nudge.
        """
        frame = self.window.screenshot()
        self._update_config_size(frame)
        empty_pt = self.config.get_point("empty")
        self.input.click(*empty_pt, pause=0.2)
        self.input.scroll(*self._scroll_point(), 20)
        delay = random.uniform(0.1, 0.3)
        if self.stop_event.wait(delay):
            return None, None

        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            self._set_status("Waiting for the village to load")
            frame = self.window.screenshot()
            if frame is not None:
                self._update_config_size(frame)
                if self._dismiss_okay_or_exit_on_frame(frame):
                    if self.stop_event.wait(0.25):
                        return None, None
                    continue
                mx, my = self._find_builder_base_builder(frame)
                if mx:
                    if stay_in_builder_base:
                        logger.info(
                            "Account loaded in Builder Base (mbuilder.png); starting there"
                        )
                        return mx, my
                    logger.info(
                        "Account loaded in Builder Base (mbuilder.png); leaving to Home Village"
                    )
                    self._set_status("Account is in Builder Base, going to Home Village")
                    self._leave_builder_base_with_nboat(settle_before_drag=False)
                    if self.stop_event.wait(1.0):
                        return None, None
                    continue

                hx, hy = self._find_home_village_builder(frame)
                if hx:
                    return hx, hy

            self._nudge_view_to_reveal_attack()
            if self.stop_event.wait(_BUILDER_POLL_INTERVAL):
                return None, None
        return None, None

    def _detect_village_type(self, frame=None) -> Optional[str]:
        """Return ``\"home\"``, ``\"builder\"``, or ``None`` from the builder portraits."""
        if frame is None:
            frame = self.window.screenshot()
        if frame is None or frame.size == 0:
            return None
        self._update_config_size(frame)
        mx, my = self._find_builder_base_builder(frame)
        if mx:
            return "builder"
        hx, hy = self._find_home_village_builder(frame)
        if hx:
            return "home"
        return None

    def _go_to_builder_base_with_boat(self) -> bool:
        """Home Village → Builder Base via ``boat.png``."""
        self._check_stop()
        self._set_status("Going to Builder Base")
        bx, by = self._wait_for_image("boat.png", timeout=15, error=False)
        if not bx:
            logger.warning("boat.png not found — cannot switch to Builder Base")
            return False
        self.input.click(bx, by, pause=0.25)
        if self.stop_event.wait(1.0):
            return False
        mx, my = self._wait_for_image(
            _BUILDER_BASE_BUILDER_TEMPLATE,
            timeout=15,
            error=False,
            interval=_BUILDER_POLL_INTERVAL,
        )
        if not mx:
            logger.warning("mbuilder.png not found after boat — may still be in Home Village")
            return False
        return True

    def _ensure_correct_village(self, builder_base: bool) -> None:
        """Before farming: switch villages if the wrong builder portrait is showing."""
        self._check_stop()
        self._set_status("Checking which village is open")
        self.input.click(*self.config.get_point("empty"), pause=0.15)
        if self.stop_event.wait(0.2):
            return

        village = self._detect_village_type()
        if builder_base:
            if village == "builder":
                return
            if village == "home":
                logger.info(
                    "Startup: in Home Village but Builder Base was selected — taking boat"
                )
                self._go_to_builder_base_with_boat()
            else:
                logger.warning(
                    "Startup: could not detect village (expected Builder Base)"
                )
            return

        if village == "home":
            return
        if village == "builder":
            logger.info(
                "Startup: in Builder Base but Home Village was selected — leaving (nboat)"
            )
            self._leave_builder_base_with_nboat()
        else:
            logger.warning("Startup: could not detect village (expected Home Village)")

    def _leave_builder_base_with_nboat(self, settle_before_drag: bool = True) -> None:
        """
        Pan down-left from screen center (~500px), then click ``nboat.png`` to return to Home Village.
        Does not check ``mbuilder.png`` first — call only when a BB→HV trip is intended.

        ``settle_before_drag``: small delay after prior UI (e.g. collect clicks) before capturing
        dimensions and dragging.
        """
        self._check_stop()

        self._set_status("Returning to Home Village")
        if settle_before_drag:
            if self.stop_event.wait(0.75):
                self._check_stop()

        logger.info("Leaving Builder Base (drag + nboat)")

        # Clear whatever is on top before panning. The Home Village path gets this
        # for free from _nudge_view_to_reveal_attack, but callers reaching here have
        # already matched mbuilder.png and skipped that nudge — so a popup covering
        # the boat would make the nboat lookup fail on every retry (the login loop in
        # _wake_home_and_wait_for_attack spins its whole timeout that way).
        self.input.click(*self.config.get_point("empty"), pause=0.15)
        frame = self.window.screenshot()
        if frame is not None:
            self._update_config_size(frame)
            self._dismiss_okay_or_exit_on_frame(frame)
            self._set_status("Returning to Home Village")

        self._bb_pan_down_left_from_center()

        nx, ny = self._wait_for_image("nboat.png", timeout=12, error=False)
        if nx:
            self.input.click(nx, ny, pause=0.25)
        else:
            self._set_status("Boat to Home Village not found", notice=True)
            logger.warning("nboat.png not found after Builder Base drag — may still be in Builder Base")

    def _collect_home_village_resources(self) -> None:
        """Tap the Home Village collect bubbles if visible. Caller must already be on home."""
        logger.info("Collect: Home Village (hgold, helixir, hdelixir)")
        self._set_status("Collecting Home Village resources")
        for tpl in ("hgold.png", "helixir.png", "hdelixir.png"):
            self._check_stop()
            rx, ry = self._find_template_once(tpl, threshold=0.7)
            if rx:
                self.input.click(rx, ry, pause=0.15)

    def _collect_builder_base_resources(self) -> None:
        """
        Tap the Builder Base collect bubbles, then run the clock boost chain.

        Caller must already be in Builder Base — travel is the caller's job, so that
        turning collection off never removes a boat trip (see :meth:`_run_account_session`).

        The clock boost is counted as collecting: it costs nothing and is claimed on the
        same visit, so it follows the same toggle as the resource bubbles.
        """
        logger.info("Collect: Builder Base (bgold, belixir, bgem, clock boost)")
        self._set_status("Collecting Builder Base resources")

        for tpl in ("bgold.png", "belixir.png", "bgem.png"):
            self._check_stop()
            rx, ry = self._find_template_once(tpl, threshold=0.7)
            if rx:
                self.input.click(rx, ry, pause=0.15)

        self._check_stop()
        self._set_status("Builder Base: checking the clock tower boost")
        cx, cy = self._wait_for_image("bclock.png", timeout=2, error=False)
        if cx:
            self._set_status("Builder Base: starting the clock tower boost")
            self.input.click(cx, cy, pause=0.2)
            if self.stop_event.wait(1.0):
                self._check_stop()

            cbx, cby = self._wait_for_image("clockboost.png", timeout=10, error=False)
            if cbx:
                self.input.click(cbx, cby, pause=0.2)
            if self.stop_event.wait(1.0):
                self._check_stop()

            bux, buy = self._wait_for_image("boost.png", timeout=10, error=False)
            if bux:
                self.input.click(bux, buy, pause=0.15)

    def _frame_shows_supercell_login_prompt(self, frame) -> bool:
        """True if OCR sees the Supercell ID login line (list scroll won't help)."""
        if frame is None or frame.size == 0:
            return False
        words = self.vision.find_words_ocr(
            frame,
            query=None,
            min_confidence=20,
            preprocess=True,
            tesseract_config="--psm 11",
            white_text=True,
        )
        blob = " ".join(w.text for w in words).lower()
        if "supercell id" in blob:
            return True
        if "log in" in blob and "supercell" in blob:
            return True
        return False

    def _scroll_player_list_with_drag(self, frame) -> None:
        """Drag ~200px upward from lower-right (client coords) to scroll the change-user list."""
        if frame is None or frame.size == 0:
            return
        h, w = frame.shape[:2]
        x1 = int(w * 0.86) + random.randint(-15, 15)
        x1 = max(int(w * 0.72), min(w - 8, x1))
        y1 = int(h * 0.86) + random.randint(-12, 12)
        y1 = max(int(h * 0.55), min(h - 12, y1))
        y2 = max(int(h * 0.12), y1 - 200)
        x2 = x1
        self.input.mouse_down(x1, y1)
        self.input.human_move(x1, y1, x2, y2, duration=random.uniform(0.28, 0.42))
        self.input.mouse_up(x2, y2)

    def _wait_for_player_name(
        self,
        text: str,
        timeout: int = 25,
        error: bool = True,
        region: Optional[Tuple[int, int, int, int]] = None,
        **ocr_kwargs,
    ) -> Tuple[Optional[int], Optional[int]]:
        """
        Like :meth:`_wait_for_text`, but after each failed OCR pass drags upward in the lower-right
        to scroll the account list before trying again.

        OCR is limited to the right half of the window unless ``region`` is passed explicitly.
        """
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                if self.stop_event.wait(0.5):
                    return None, None
                continue
            self._update_config_size(frame)
            roi = region if region is not None else VisionService.right_half_region(frame)
            x, y = self.vision.find_word_on_screen(frame, text, region=roi, **ocr_kwargs)
            if x:
                return x, y
            if self._frame_shows_supercell_login_prompt(frame):
                msg = (
                    f'Multi-run: "Log in to Supercell ID" is showing and {text!r} was not found — '
                    "log in or dismiss that screen, then retry."
                )
                logger.warning(msg)
                self._set_status(msg, notice=True)
                raise RuntimeError(msg)
            self._scroll_player_list_with_drag(frame)
            if self.stop_event.wait(0.45):
                return None, None
        if error:
            logger.warning(f"Timeout waiting for player name OCR match: {text!r}")
        return None, None

    def _wait_for_text(
        self,
        text: str,
        timeout: int = 10,
        error: bool = True,
        region: Optional[Tuple[int, int, int, int]] = None,
        **ocr_kwargs,
    ) -> Tuple[Optional[int], Optional[int]]:
        """Poll screenshots until OCR finds ``text`` (substring match). Returns click center."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                if self.stop_event.wait(0.5):
                    return None, None
                continue
            self._update_config_size(frame)
            x, y = self.vision.find_word_on_screen(frame, text, region=region, **ocr_kwargs)
            if x:
                return x, y
            if self.stop_event.wait(0.5):
                return None, None
        if error:
            logger.warning(f"Timeout waiting for OCR text containing {text!r}")
        return None, None

    def _ensure_army_from_recipes(self, army: str, army_tpl: str, recipe_tpl: str) -> bool:
        """If ``army_tpl`` is missing, load ``recipe_tpl`` from Saved Recipes. Returns False on failure.

        ``army`` is the display name used in status/log messages (e.g. ``"Valkyrie"``).
        """
        self._set_status(f"Checking the {army} army")
        vx, vy = self._wait_for_image(army_tpl, timeout=3, error=False)
        if vx:
            return True

        self._set_status(f"Loading the {army} army from Saved Recipes")
        sx, sy = self._wait_for_image("savedrecipes.png")
        if not sx:
            logger.warning("Saved Recipes button not found while ensuring %s army", army)
            self._set_status("Saved Recipes button not found", notice=True)
            return False
        self.input.click(sx, sy, pause=0.2)

        rx, ry = self._find_saved_recipe(army, recipe_tpl)
        if not rx:
            logger.warning("%s recipe template (%s) not found", army, recipe_tpl)
            self._set_status(f"{army} recipe not found", notice=True)
            return False

        ux, uy = self._wait_for_image("use.png", y_anchor=ry, y_slop=200)
        if not ux:
            logger.warning("Use button not found near %s recipe row", army)
            self._set_status(f"Use button not found for the {army} recipe", notice=True)
            return False
        self.input.click(ux, uy, pause=0.2)

        if self.stop_event.wait(0.35):
            return False
        vx2, _ = self._wait_for_image(army_tpl, timeout=5, error=False)
        if not vx2:
            logger.warning("%s still not visible after applying saved recipe", army_tpl)
            self._set_status(f"{army} army not found after loading the recipe", notice=True)
            return False
        return True

    def _find_saved_recipe(
        self, army: str, recipe_tpl: str
    ) -> Tuple[Optional[int], Optional[int]]:
        """Find ``recipe_tpl`` in the open Saved Recipes list, scrolling down it if needed.

        Checks what is on screen first, then drags down the list one step at a time. Stops
        early once a drag no longer moves the list (the bottom).
        """
        # First look also covers the list opening, so give it a few seconds.
        rx, ry = self._wait_for_image(recipe_tpl, timeout=3, error=False)
        if rx:
            return rx, ry

        def find_recipe(frame) -> Optional[Tuple[int, int]]:
            x, y = self._find_on_frame(frame, recipe_tpl)
            return (x, y) if x else None

        hit = self._scroll_list_down_until(
            find_recipe,
            x=_RECIPE_LIST_X,
            y=_RECIPE_LIST_Y,
            snap_x=_RECIPE_LIST_SNAP_X,
            max_drags=_RECIPE_LIST_MAX_DRAGS,
            status=f"Looking for the {army} recipe: scrolling down",
            label=f"{army} recipe",
        )
        return hit if hit else (None, None)

    def _search_region_for_template(
        self,
        frame,
        template: str,
        region: Optional[Tuple[int, int, int, int]] = None,
        y_anchor: Optional[int] = None,
        y_slop: int = 200,
    ) -> Optional[Tuple[int, int, int, int]]:
        if region is not None:
            return region
        if y_anchor is not None:
            h, w = frame.shape[:2]
            y0 = max(0, y_anchor - y_slop)
            y1 = min(h, y_anchor + y_slop)
            return (0, y0, w, y1 - y0)
        for templates, region_fn in _TEMPLATE_DEFAULT_REGIONS:
            if template in templates:
                return region_fn(frame)
        return None

    def _find_template_once(
        self,
        template: str,
        region: Optional[Tuple[int, int, int, int]] = None,
        y_anchor: Optional[int] = None,
        y_slop: int = 200,
        threshold: float = 0.8,
    ) -> Tuple[Optional[int], Optional[int]]:
        """One screenshot; match template or return (None, None). No polling."""
        self._check_stop()
        frame = self.window.screenshot()
        if frame is None:
            return None, None
        self._update_config_size(frame)
        search_region = self._search_region_for_template(
            frame, template, region, y_anchor, y_slop
        )
        return self.vision.find_template(
            frame, template, threshold=threshold, region=search_region
        )

    def _wait_for_any_image(
        self,
        templates: Tuple[str, ...],
        timeout: int = 10,
        error: bool = True,
        threshold: float = 0.8,
        region: Optional[Tuple[int, int, int, int]] = None,
        region_from_frame: Optional[Callable[[object], Tuple[int, int, int, int]]] = None,
    ) -> Tuple[Optional[int], Optional[int]]:
        """First ordered template match wins (checked left-to-right each frame)."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)
            search_region = region
            if search_region is None and region_from_frame is not None:
                search_region = region_from_frame(frame)
            for template in templates:
                tpl_region = search_region
                if tpl_region is None:
                    tpl_region = self._search_region_for_template(
                        frame, template, None, None, 200
                    )
                x, y = self.vision.find_template(
                    frame, template, threshold=threshold, region=tpl_region
                )
                if x:
                    return x, y
            if self.stop_event.wait(0.5):
                return None, None
        if error:
            logger.warning(f"Timeout waiting for any of {templates}")
        return None, None

    def _wait_for_image(
        self,
        template: str,
        timeout: float = 10,
        error: bool = True,
        region: Optional[Tuple[int, int, int, int]] = None,
        y_anchor: Optional[int] = None,
        y_slop: int = 200,
        threshold: float = 0.8,
        interval: float = 0.5,
    ) -> Tuple[Optional[int], Optional[int]]:
        """Poll every ``interval`` s until ``template`` matches or ``timeout`` s pass."""
        start = time.time()
        while time.time() - start < timeout:
            self._check_stop()
            frame = self.window.screenshot()
            if frame is None:
                continue
            self._update_config_size(frame)

            search_region = self._search_region_for_template(
                frame, template, region, y_anchor, y_slop
            )
            x, y = self.vision.find_template(
                frame, template, threshold=threshold, region=search_region
            )
            if x:
                return x, y
            if self.stop_event.wait(interval):
                return None, None

        if error:
            logger.warning(f"Timeout waiting for {template}")
        return None, None
