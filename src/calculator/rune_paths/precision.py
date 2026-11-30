from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from ..ability_spec import Disposition
from ..champions.inputs import champion_stat
from ..item_effects import DamageInputs
from ..rune_effects import (
    RuneAmpContext,
    RuneConditionalAmpEffect,
    RuneEffect,
    RuneFlatAmpEffect,
    RuneHealEffect,
    RuneHealTrigger,
    RuneMultiStatGrantEffect,
    RuneOption,
    RuneOptionKind,
    RuneStat,
    RuneStatContext,
    RuneStatGrantEffect,
    RuneValues,
    at_level,
    breakdown_key,
    display_name,
    no_damage_compiler,
    per_stack_grant,
    required_leveling,
    stack_count_option,
)

_LEGEND_STACKS = "legend_stacks"


def _legend_stack_option(rune_name: str) -> RuneOption:
    return stack_count_option(
        rune_name,
        _LEGEND_STACKS,
        "Legend stacks",
        f"How many Legend stacks {rune_name} has banked when the fight "
        "opens; the engine simulates one fight and earns no stacks during it.",
    )


def _compile_legend_alacrity(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Legend: Alacrity"
    effects = RuneValues(name, entry.get("effects", {}))
    base, per_stack, ceiling = effects.numbers("attack_speed_percent", "attack_speed_percent_per_stack", "max_stacks")
    amount = per_stack_grant(name, base, per_stack, _LEGEND_STACKS)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ATTACK_SPEED_PERCENT,
        amount=amount,
        disclosures=(
            f"{name} grants {base:g}% bonus attack speed plus {per_stack:g}% "
            f"per Legend stack, {base + per_stack * ceiling:g}% at its "
            f"{ceiling:g}-stack maximum. The fight reads the "
            f"{_LEGEND_STACKS!r} option, whose default is no stacks.",
        ),
    )


def _compile_legend_bloodline(entry: Mapping[str, Any]) -> RuneMultiStatGrantEffect:
    name = "Legend: Bloodline"
    effects = RuneValues(name, entry.get("effects", {}))
    health, per_stack, ceiling = effects.numbers("bonus_health", "life_steal_percent_per_stack", "max_stacks")

    def amounts(context: RuneStatContext) -> Mapping[RuneStat, float]:
        stacks = context.option(name, _LEGEND_STACKS, 0.0)
        return {RuneStat.LIFESTEAL_PERCENT: per_stack * stacks, RuneStat.BONUS_HEALTH: health if stacks >= ceiling else 0.0}

    return RuneMultiStatGrantEffect(
        rune_name=name,
        stats=(RuneStat.LIFESTEAL_PERCENT, RuneStat.BONUS_HEALTH),
        amounts=amounts,
        disclosures=(
            f"{name} grants {per_stack:g}% life steal per Legend stack "
            f"({per_stack * ceiling:g}% at its {ceiling:g}-stack maximum), "
            "which the fight's life-steal walk turns into heal packets off "
            "the holder's own physical attack events.",
            f"{name} grants its {health:g} bonus health only at the "
            f"{ceiling:g}-stack maximum; the fight reads the "
            f"{_LEGEND_STACKS!r} option for both halves, and its default is "
            "no stacks.",
        ),
    )


def _compile_legend_haste(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Legend: Haste"
    effects = RuneValues(name, entry.get("effects", {}))
    per_stack = effects.number("basic_ability_haste_per_stack")
    ceiling = effects.number("max_stacks")

    def amount(context: RuneStatContext) -> float:
        return per_stack * context.option(name, _LEGEND_STACKS, 0.0)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.BASIC_ABILITY_HASTE,
        amount=amount,
        disclosures=(
            f"{name} grants {per_stack:g} basic ability haste per Legend "
            f"stack, {per_stack * ceiling:g} at its {ceiling:g}-stack "
            f"maximum; the fight reads the {_LEGEND_STACKS!r} option, whose "
            "default is no stacks.",
            f"{name} shortens the basic abilities' cooldowns and nothing "
            "else, so it moves a number only in a fight long enough to "
            "recast one: a single rotation casts each ability once.",
        ),
    )


def _target_health_amp(name: str) -> RuneConditionalAmpEffect:
    return RuneConditionalAmpEffect(rune_name=name, breakdown_key=breakdown_key(name), display_name=display_name(name))


_NO_DAMAGE: dict[str, tuple[Disposition, str, tuple[str, ...]]] = {
    "Presence of Mind": (
        Disposition.WITHHELD,
        "it restores mana or energy, and the fight's rotation is not gated by " "a resource — nothing it refills would buy another cast",
        ("Presence of Mind's takedown refund is withheld for a second " "reason as well: the simulated fight scores no takedown.",),
    )
}


def _compile_absorb_life(entry: Mapping[str, Any]) -> RuneHealEffect:
    name = "Absorb Life"
    effects = RuneValues(name, entry.get("effects", {}))
    by_level = required_leveling(name, effects)

    def amount(inputs: DamageInputs) -> float:
        return at_level(by_level, inputs.level)

    return RuneHealEffect(
        rune_name=name,
        trigger=RuneHealTrigger.TAKEDOWNS,
        cooldown_seconds=0.0,
        delay_seconds=0.0,
        amount=amount,
        disclosures=(
            f"{name} heals {at_level(by_level, 1):g} at level 1 rising to "
            f"{at_level(by_level, 18):g} at level 18 and "
            f"{at_level(by_level, 20):g} at level 20, on a kill the fight "
            "actually scored — the target ending at or below zero health — "
            "and nothing on a fight the target survives.",
            f"{name} pays on every kill in game, and the only one this "
            "fight holds is its own target: the minions and monsters a lane "
            "kills are outside the pair it prices, so the heal is a floor "
            "rather than the rune's full reading.",
        ),
    )


def _compile_triumph(entry: Mapping[str, Any]) -> RuneHealEffect:
    name = "Triumph"
    effects = RuneValues(name, entry.get("effects", {}))
    max_health_ratio, missing_health_ratio, gold = effects.numbers("max_health_heal_ratio", "missing_health_heal_ratio", "flat_gold")

    def amount(inputs: DamageInputs) -> float:
        return max_health_ratio * champion_stat(inputs.champion_stats, "health")

    return RuneHealEffect(
        rune_name=name,
        trigger=RuneHealTrigger.TAKEDOWNS,
        cooldown_seconds=0.0,
        delay_seconds=effects.number("proc_delay_seconds"),
        amount=amount,
        disclosures=(
            f"{name} heals {max_health_ratio * 100:g}% of the holder's "
            "maximum health on a takedown the fight actually scored — the "
            "target ending at or below zero health — and nothing on a fight "
            "the target survives. The takedown is dated at the window's last "
            "damage instance, which is at or after the one that crossed "
            "zero, so the heal arrives no earlier than it should.",
            f"{name}'s other half ({missing_health_ratio * 100:g}% of the "
            "holder's *missing* health) is withheld: the pair engine prices "
            f"outgoing damage and carries no holder health. Its {gold:g} gold "
            "is not damage and never joins a total.",
        ),
    )


_SELF_HEALTH_PERCENT = "self_health_percent"
_FULL_HEALTH_PERCENT = 100.0


class _RampEnd(NamedTuple):
    health: float
    ratio: float


def _ramp_end(name: str, effects: RuneValues, prefix: str) -> _RampEnd:
    gate = str(effects.value(f"{prefix}damage_amp_health_gate"))
    if gate != "self_below":
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] states a {gate!r} gate for its "
            f"{prefix or 'first'} end and this compiler prices the one that "
            "arms below a share of the holder's own health — wiki "
            "description reordered"
        )
    return _RampEnd(health=effects.number(f"{prefix}damage_amp_health_ratio"), ratio=effects.number(f"{prefix}damage_amp_ratio"))


def _compile_last_stand(entry: Mapping[str, Any]) -> RuneFlatAmpEffect:
    name = "Last Stand"
    effects = RuneValues(name, entry.get("effects", {}))
    armed = _ramp_end(name, effects, "")
    peak = _ramp_end(name, effects, "escalated_")
    if peak.ratio <= armed.ratio or peak.health >= armed.health:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] states {peak.ratio:g} at {peak.health:g} "
            f"maximum health as the escalated end of {armed.ratio:g} at "
            f"{armed.health:g}, which is not a rise toward lower health — "
            "wiki description reordered"
        )
    span = armed.health - peak.health

    def amp_ratio(context: RuneAmpContext) -> float:
        health = context.option(name, _SELF_HEALTH_PERCENT, _FULL_HEALTH_PERCENT) / 100.0
        if health >= armed.health:
            return 0.0
        if health <= peak.health:
            return peak.ratio
        return armed.ratio + (peak.ratio - armed.ratio) * (armed.health - health) / span

    return RuneFlatAmpEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        amp_ratio=amp_ratio,
        disclosures=(
            f"{name} reads the holder's own health, which the pair engine "
            f"does not track: it is priced from the {_SELF_HEALTH_PERCENT!r} "
            "option, whose default of 100 is the un-triggered state.",
            f"{name} pays {armed.ratio * 100:g}% on arming below "
            f"{armed.health * 100:g}% maximum health and "
            f"{peak.ratio * 100:g}% at {peak.health * 100:g}%; between those "
            "two ends the wiki states only that it rises with missing "
            "health, so the rise is read as linear in the holder's health.",
        ),
    )


COMPILERS: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = {
    **{name: no_damage_compiler(name, *declaration) for name, declaration in _NO_DAMAGE.items()},
    "Absorb Life": _compile_absorb_life,
    "Triumph": _compile_triumph,
    "Legend: Alacrity": _compile_legend_alacrity,
    "Legend: Haste": _compile_legend_haste,
    "Legend: Bloodline": _compile_legend_bloodline,
    "Coup de Grace": lambda entry: _target_health_amp("Coup de Grace"),
    "Cut Down": lambda entry: _target_health_amp("Cut Down"),
    "Last Stand": _compile_last_stand,
}

OPTIONS: dict[str, tuple[RuneOption, ...]] = {
    **{name: (_legend_stack_option(name),) for name in ("Legend: Alacrity", "Legend: Bloodline", "Legend: Haste")},
    "Last Stand": (
        RuneOption(
            key=_SELF_HEALTH_PERCENT,
            label="Holder's health (% of maximum)",
            kind=RuneOptionKind.COUNT,
            default=_FULL_HEALTH_PERCENT,
            bounds=(0.0, _FULL_HEALTH_PERCENT),
            disclosure=(
                "The share of maximum health Last Stand's holder is on for "
                "the fight it prices. 100 is full health, where the rune "
                "amplifies nothing; the amplifier arms and rises below the "
                "shares its description names."
            ),
        ),
    ),
}
