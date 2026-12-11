"""What one press of Start does: villages to visit, per-village settings, accounts to rotate.

Built by the Run page, executed by :meth:`app.core.bot.Bot.start`. Lives apart from
``bot.py`` so the UI can build a plan without importing the vision/window stack.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from app.utils.player_list_store import PlayerEntry

HOME = "home"
BUILDER = "builder"

VILLAGE_LABELS = {HOME: "Home Village", BUILDER: "Builder Base"}

# Home Village is the hub: the boat to Builder Base leaves from there, and an
# account switch starts there. So a plan is always executed in this order.
VILLAGE_ORDER = (HOME, BUILDER)


@dataclass(frozen=True)
class VillageStep:
    """One village's farming session. Absent from a plan = that village is skipped."""

    village: str
    method: int
    duration_seconds: int
    star_bonus: bool = False
    ranked_fill: bool = False
    upgrade_walls: bool = False
    upgrade_walls_always: bool = False
    loot_prioritise: str = "both"
    # Home Village "Timeout": don't end at End Battle; wait until the Timer runs out
    # (from the start of deploying) or the second event reward (70%) is claimed.
    battle_timeout: bool = False
    battle_timeout_seconds: int = 45

    @property
    def label(self) -> str:
        return VILLAGE_LABELS.get(self.village, self.village)


@dataclass(frozen=True)
class RunPlan:
    """A full run. ``players`` is ``None`` for the account already logged in."""

    steps: Tuple[VillageStep, ...] = ()
    collect_resources: bool = True
    players: Optional[Tuple[PlayerEntry, ...]] = None

    @property
    def rotating(self) -> bool:
        return self.players is not None

    def step_for(self, village: str) -> Optional[VillageStep]:
        for step in self.steps:
            if step.village == village:
                return step
        return None

    def includes(self, village: str) -> bool:
        return self.step_for(village) is not None

    @property
    def enabled_players(self) -> Tuple[PlayerEntry, ...]:
        if self.players is None:
            return ()
        return tuple(p for p in self.players if p.enabled and p.name.strip())

    @property
    def is_empty(self) -> bool:
        """Nothing to do — no village sessions and no collecting."""
        return not self.steps and not self.collect_resources

    def describe(self) -> str:
        """One-line summary for the log."""
        if self.players is None:
            who = "current account"
        else:
            who = f"{len(self.enabled_players)} accounts"
        parts = []
        for village in VILLAGE_ORDER:
            step = self.step_for(village)
            if step is None:
                continue
            when = "star bonus" if step.star_bonus else f"{step.duration_seconds // 60}m"
            if step.battle_timeout:
                when += f", timeout {step.battle_timeout_seconds}s"
            parts.append(f"{step.label}({step.method}, {when})")
        if self.collect_resources:
            parts.append("collect")
        return f"{who}: " + (" -> ".join(parts) if parts else "nothing")
