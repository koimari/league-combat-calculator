from collections.abc import Callable, Mapping
from typing import Any

from ..ability_spec import Disposition
from ..rune_effects import (
    ULTIMATE_SLOT,
    RuneAmpContext,
    RuneEffect,
    RuneFlatAmpEffect,
    RuneOption,
    RuneOptionKind,
    RuneProcEffect,
    RuneStat,
    RuneStatContext,
    RuneStatGrantEffect,
    RuneTrigger,
    RuneValues,
    adaptive_force_attack_damage_ratio,
    at_level,
    breakdown_key,
    cached_effects,
    display_name,
    keyed_columns,
    no_damage_compiler,
    option_gated_level_grant,
    required_level_table,
    required_leveling,
    required_pair,
    stated_type,
    threshold_gates,
)

_ABOVE_THRESHOLD = "above_health_threshold"


def _compile_absolute_focus(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Absolute Focus"
    effects = RuneValues(name, entry.get("effects", {}))
    force_by_level = required_level_table(name, effects, "adaptive_force_leveling")
    gate = str(effects.value("self_health_gate"))
    threshold = effects.number("self_health_gate_ratio")
    if gate != "self_above":
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] states a {gate!r} health gate and this " "compiler prices the 'above' one — wiki description reordered"
        )

    amount = option_gated_level_grant(name, force_by_level, _ABOVE_THRESHOLD, 1.0)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ADAPTIVE_FORCE,
        amount=amount,
        disclosures=(
            f"{name} is priced with the holder above "
            f"{threshold * 100:g}% of maximum health, its default: the pair "
            "engine prices outgoing damage and carries no holder health, so "
            f"the gate is the {_ABOVE_THRESHOLD!r} option, not an inference.",
        ),
    )


def _compile_scorch(entry: Mapping[str, Any]) -> RuneProcEffect:
    name = "Scorch"
    effects = RuneValues(name, entry.get("effects", {}))
    base_by_level = required_leveling(name, effects)
    top = RuneValues(name, entry)
    delay = effects.number("proc_delay_seconds")

    def raw(inputs) -> float:
        return at_level(base_by_level, inputs.level)

    return RuneProcEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        stacks_required=1,
        stack_window_seconds=None,
        cooldown_seconds=top.number("cooldown"),
        proc_delay_seconds=delay,
        raw_damage=raw,
        damage_type=stated_type("magic"),
        trigger=RuneTrigger.DAMAGING_CASTS,
        disclosures=(
            f"{name} burns on the first damaging ability cast of each "
            f"cooldown window and lands {delay:g}s later; the cache states no "
            "ratios for it, so the damage is its level table alone.",
        ),
    )


_IN_RIVER = "in_river"
_GAME_MINUTE = "game_minute"

_MANAFLOW_STACKS = "manaflow_band_stacks"


def _compile_manaflow_band(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Manaflow Band"
    effects = RuneValues(name, entry.get("effects", {}))
    per_stack, cap = effects.numbers("max_mana_per_stack", "max_mana_cap")
    if per_stack <= 0 or cap < per_stack:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] states {per_stack:g} mana per stack "
            f"against a {cap:g} ceiling, which stacks to nothing — wiki "
            "parse degraded"
        )

    def amount(context: RuneStatContext) -> float:
        stacks = context.option(name, _MANAFLOW_STACKS, 0.0)
        return min(stacks * per_stack, cap)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.MAX_MANA,
        amount=amount,
        disclosures=(
            f"{name} grants {per_stack:g} maximum mana per banked stack up "
            f"to {cap:g}, read from the {_MANAFLOW_STACKS!r} option: a stack "
            "is one ability that has affected an enemy champion, earned over "
            "a game the fight model simulates no part of, so its default is "
            "the un-stacked zero.",
            f"{name}'s mana reaches damage only through an item that reads "
            "it: Manamune and Muramana buy bonus attack damage from maximum "
            "mana and Muramana's Shock prices its rows off the same total, "
            "Archangel's Staff buys ability power from bonus mana. A build "
            "holding none of them sees the stat card move and no damage row "
            "with it.",
            f"{name}'s second half — restoring a share of missing mana every "
            "five seconds once the ceiling is reached — is withheld: the "
            "fight's rotation is not gated by a resource, so nothing it "
            "refills would buy another cast.",
        ),
    )


def _compile_transcendence(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Transcendence"
    effects = RuneValues(name, entry.get("effects", {}))
    gates = threshold_gates(name, effects, "ability_haste_level_gates")
    granted = ", ".join(f"{bonus:g} at level {level}" for level, bonus in gates)

    def amount(context: RuneStatContext) -> float:
        return float(sum(bonus for level, bonus in gates if context.level >= level))

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ABILITY_HASTE,
        amount=amount,
        disclosures=(
            f"{name} grants ability haste {granted}, and nothing below the " "first of those levels.",
            f"{name}'s last gate — a takedown refunding a share of the basic "
            "abilities' current cooldowns — is withheld: the fight model has "
            "no takedowns to spend, and the cache carries the level but not "
            "the share.",
        ),
    )


def _compile_celerity(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Celerity"
    effects = RuneValues(name, entry.get("effects", {}))
    percent = effects.number("move_speed_percent")

    def amount(context: RuneStatContext) -> float:
        del context
        return percent

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.MOVE_SPEED_PERCENT,
        amount=amount,
        disclosures=(
            f"{name}'s {percent:g}% bonus movement speed reaches the stat "
            "card and Swiftmarch's conversion of movement speed into "
            "adaptive force, which prices the build's one published "
            "movement speed; no damage row reads movement speed itself.",
            f"{name}'s other half — every other movement-speed bonus made "
            "more effective — is withheld: it multiplies sources the rune "
            "stat block does not own, and the cache carries no share for it.",
        ),
    )


def _compile_waterwalking(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Waterwalking"
    effects = RuneValues(name, entry.get("effects", {}))
    force_by_level = required_level_table(name, effects, "adaptive_force_leveling")

    amount = option_gated_level_grant(name, force_by_level, _IN_RIVER, 0.0)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ADAPTIVE_FORCE,
        amount=amount,
        disclosures=(
            f"{name} is priced wherever its {_IN_RIVER!r} option says the "
            "holder is, out of the river by default: the fight model carries "
            "no terrain, so the river is asked for rather than inferred, and "
            "the grant is nothing until it is set.",
            f"{name}'s river movement speed is withheld: it is a flat grant "
            "and the rune stat channels carry movement speed as a percent.",
        ),
    )


_AREA_OF_EFFECT_ULTIMATE = "area_of_effect_ultimate"


def _compile_axiom_arcanist(entry: Mapping[str, Any]) -> RuneFlatAmpEffect:
    name = "Axiom Arcanist"
    effects = RuneValues(name, entry.get("effects", {}))
    single_target = effects.number("ultimate_damage_amp_ratio")
    area = effects.number("ultimate_aoe_damage_amp_ratio")
    if area >= single_target:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] states {area:g} as the area-of-effect "
            f"reduction of {single_target:g}, which is no reduction — wiki "
            "description reordered"
        )

    def amp_ratio(context: RuneAmpContext) -> float:
        if context.slot != ULTIMATE_SLOT:
            return 0.0
        if context.option(name, _AREA_OF_EFFECT_ULTIMATE, 1.0):
            return area
        return single_target

    return RuneFlatAmpEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        amp_ratio=amp_ratio,
        disclosures=(
            f"{name} amplifies the {ULTIMATE_SLOT} slot's own damage rows and "
            "nothing else; damage an ultimate triggered from an item or "
            "another rune belongs to that source and is not amplified.",
            f"{name} is priced at {area * 100:g}%, its area-of-effect rate: "
            "no champion contract states whether an ultimate is area of "
            f"effect, so the {_AREA_OF_EFFECT_ULTIMATE!r} option carries it "
            f"and its default takes the lower of the rune's two rates "
            f"({single_target * 100:g}% for a single-target ultimate).",
            f"{name}'s ultimate cooldown refund on takedown, and its "
            "amplified healing and shielding, are withheld: the fight has no "
            "takedown and the pair engine prices outgoing damage.",
        ),
    )


def _certify_adaptive_rendering(name: str, effects: RuneValues, force_by_mark: tuple[float, ...]) -> None:
    rendered = keyed_columns(name, effects, "leveling", 0)
    ratio = adaptive_force_attack_damage_ratio()
    if len(rendered) != len(force_by_mark) or any(
        abs(attack_damage - ratio * force) > 1e-6 for attack_damage, force in zip(rendered, force_by_mark, strict=False)
    ):
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] leveling is not the attack-damage "
            "rendering of the adaptive force followed by the force itself — "
            "wiki parse degraded or description reordered"
        )


def _minute_span(name: str, effects: RuneValues) -> tuple[float, float]:
    first, last = required_pair(name, effects, "minutes_range")
    if last <= first:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] minutes_range runs {first:g} to {last:g} " "and states no span — wiki parse degraded")
    return first, last


_STORM_MINUTES = _minute_span("Gathering Storm", cached_effects("Gathering Storm"))


def _compile_gathering_storm(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Gathering Storm"
    effects = RuneValues(name, entry.get("effects", {}))
    force_by_mark = keyed_columns(name, effects, "leveling", 1)
    _certify_adaptive_rendering(name, effects, force_by_mark)
    first_minute, last_minute = _minute_span(name, effects)
    minutes_per_mark = (last_minute - first_minute) / (len(force_by_mark) - 1)

    def amount(context: RuneStatContext) -> float:
        minute = context.option(name, _GAME_MINUTE, first_minute)
        marks = int((minute - first_minute) // minutes_per_mark)
        return at_level(force_by_mark, marks + 1)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ADAPTIVE_FORCE,
        amount=amount,
        disclosures=(
            f"{name} is priced at the game minute its {_GAME_MINUTE!r} "
            f"option names, minute {first_minute:g} by default — where it "
            "grants nothing: the fight model carries no clock, so the minute "
            "is asked for rather than inferred.",
            f"{name} grows every {minutes_per_mark:g} minutes and its table "
            f"ends at minute {last_minute:g}; the rune keeps growing past it "
            "in game, and minutes beyond the table are refused by the option "
            "rather than extrapolated.",
        ),
    )


_NO_DAMAGE: dict[str, tuple[Disposition, str, tuple[str, ...]]] = {
    "Nimbus Cloak": (
        Disposition.WITHHELD,
        "its movement speed follows a summoner spell, and the fight model " "casts none",
        ("Nimbus Cloak deals no damage of its own, so nothing in the " "damage total is understated by withholding it.",),
    )
}

COMPILERS: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = {
    "Absolute Focus": _compile_absolute_focus,
    "Axiom Arcanist": _compile_axiom_arcanist,
    "Celerity": _compile_celerity,
    "Gathering Storm": _compile_gathering_storm,
    "Manaflow Band": _compile_manaflow_band,
    "Scorch": _compile_scorch,
    "Transcendence": _compile_transcendence,
    "Waterwalking": _compile_waterwalking,
    **{name: no_damage_compiler(name, *declaration) for name, declaration in _NO_DAMAGE.items()},
}


def _manaflow_stack_ceiling() -> float:
    name = "Manaflow Band"
    per_stack, cap = cached_effects(name).numbers("max_mana_per_stack", "max_mana_cap")
    stacks = cap / per_stack
    if stacks != int(stacks):
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] caps at {cap:g} mana in steps of "
            f"{per_stack:g}, which is not a whole number of stacks — wiki "
            "parse degraded"
        )
    return float(int(stacks))


OPTIONS: dict[str, tuple[RuneOption, ...]] = {
    "Manaflow Band": (
        RuneOption(
            key=_MANAFLOW_STACKS,
            label="Manaflow Band stacks",
            kind=RuneOptionKind.COUNT,
            default=0.0,
            bounds=(0.0, _manaflow_stack_ceiling()),
            disclosure=(
                "How many stacks Manaflow Band has banked when the fight "
                "opens; one is one ability that has affected an enemy "
                "champion, and the engine simulates one fight and banks none "
                f"during it. The count runs 0 to {_manaflow_stack_ceiling():g}"
                ", 0 by default."
            ),
        ),
    ),
    "Gathering Storm": (
        RuneOption(
            key=_GAME_MINUTE,
            label="Game minute",
            kind=RuneOptionKind.COUNT,
            default=_STORM_MINUTES[0],
            bounds=_STORM_MINUTES,
            disclosure=(
                "Which minute of the game the fight happens in; Gathering "
                "Storm grows one step every ten of them and grants nothing "
                "at its default."
            ),
        ),
    ),
    "Waterwalking": (
        RuneOption(
            key=_IN_RIVER,
            label="In the river",
            kind=RuneOptionKind.SWITCH,
            default=0.0,
            bounds=(0.0, 1.0),
            disclosure=(
                "1 prices Waterwalking with the holder in the river, where "
                "its adaptive force is live; 0, its default, is the rest of "
                "the map."
            ),
        ),
    ),
    "Axiom Arcanist": (
        RuneOption(
            key=_AREA_OF_EFFECT_ULTIMATE,
            label="Ultimate is area of effect",
            kind=RuneOptionKind.SWITCH,
            default=1.0,
            bounds=(0.0, 1.0),
            disclosure=(
                "1 prices Axiom Arcanist at the reduced rate its description "
                "gives area-of-effect ultimates, and is the default because "
                "no champion contract states which an ultimate is; 0 prices "
                "the single-target rate."
            ),
        ),
    ),
    "Absolute Focus": (
        RuneOption(
            key=_ABOVE_THRESHOLD,
            label="Above the health threshold",
            kind=RuneOptionKind.SWITCH,
            default=1.0,
            bounds=(0.0, 1.0),
            disclosure=("1 prices Absolute Focus with the holder above the health " "share its description names; 0 turns the grant off."),
        ),
    ),
}
