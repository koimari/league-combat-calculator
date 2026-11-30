from collections.abc import Callable, Mapping
from typing import Any

from ..ability_spec import Disposition
from ..item_effects import DamageInputs
from ..rune_effects import (
    RuneEffect,
    RuneHealEffect,
    RuneHealTrigger,
    RuneOption,
    RuneOptionKind,
    RuneProcEffect,
    RuneStat,
    RuneStatGrantEffect,
    RuneTrigger,
    RuneValues,
    adaptive_formula,
    armed_by_option,
    at_level,
    breakdown_key,
    display_name,
    leveled_damage,
    no_damage_compiler,
    per_stack_grant,
    required_leveling,
    stack_count_option,
    stated_type,
)

_QUOTED_LEVELS = (1, 18)


def _level_span(name: str, effects: RuneValues) -> tuple[float, float]:
    first, last = _QUOTED_LEVELS
    table = required_leveling(name, effects)
    return at_level(table, first), at_level(table, last)


def _compile_cheap_shot(entry: Mapping[str, Any]) -> RuneProcEffect:
    name = "Cheap Shot"
    effects = RuneValues(name, entry.get("effects", {}))
    raw = leveled_damage(name, effects)
    top = RuneValues(name, entry)

    return RuneProcEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        stacks_required=1,
        stack_window_seconds=None,
        cooldown_seconds=top.number("cooldown"),
        proc_delay_seconds=0.0,
        raw_damage=raw,
        damage_type=stated_type("true"),
        trigger=RuneTrigger.IMPAIRED_INSTANCES,
        disclosures=(
            f"{name} prices the casts whose own reviewed parts apply crowd "
            "control, one per cooldown. The engine carries no control "
            "*duration*, so the damage that lands inside a control an "
            "earlier cast applied is not counted and the proc count is a "
            "floor.",
            f"{name} reads the reviewed control marker a champion module "
            "authors, so a kit whose slots nobody reviewed procs nothing "
            "rather than being assumed to impair.",
        ),
    )


def _compile_taste_of_blood(entry: Mapping[str, Any]) -> RuneHealEffect:
    name = "Taste of Blood"
    effects = RuneValues(name, entry.get("effects", {}))
    formula = adaptive_formula(name, effects)
    top = RuneValues(name, entry)
    first, last = _level_span(name, effects)

    return RuneHealEffect(
        rune_name=name,
        trigger=RuneHealTrigger.DAMAGE_DEALT,
        cooldown_seconds=top.number("cooldown"),
        delay_seconds=0.0,
        amount=formula.price,
        disclosures=(
            f"{name} heals {first:g} at level 1 rising to {last:g} at level "
            f"18, plus {formula.bonus_ad_ratio * 100:g}% bonus AD and "
            f"{formula.ap_ratio * 100:g}% AP, once per {top.number('cooldown'):g}s "
            "cooldown on the fight's own damage events.",
            f"{name} does not trigger at full health, and the pair engine "
            "carries no holder health — so every window that lands damage is "
            "priced, which is a ceiling on the heal rather than a floor.",
        ),
    )


_DASHED = "dashed"


def _compile_sudden_impact(entry: Mapping[str, Any]) -> RuneProcEffect:
    name = "Sudden Impact"
    effects = RuneValues(name, entry.get("effects", {}))
    base_by_level = required_leveling(name, effects)
    window = effects.number("arming_window_seconds")
    top = RuneValues(name, entry)

    def raw(inputs: DamageInputs) -> float:
        return at_level(base_by_level, inputs.level)

    return RuneProcEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        stacks_required=1,
        stack_window_seconds=None,
        cooldown_seconds=float("inf"),
        proc_delay_seconds=0.0,
        raw_damage=raw,
        damage_type=stated_type("true"),
        armed=armed_by_option(name, _DASHED),
        disclosures=(
            f"{name} is priced with the holder opening the fight with a "
            f"dash, a blink or a stealth exit — its {_DASHED!r} option, "
            "whose default is that none happened: the fight's timeline "
            "carries damage rather than movement, so the arming event is "
            "asked for rather than inferred.",
            f"{name} prices exactly one empowered instance, the fight's "
            f"first, which is inside the {window:g}s window the rune states "
            "for an opening movement. A second proc would need a second "
            f"dash the option does not state, so its {top.number('cooldown'):g}s "
            "cooldown gates nothing here and the count is a floor of one.",
        ),
    )


_HUNTER_STACKS = "hunter_stacks"


def _compile_ultimate_hunter(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Ultimate Hunter"
    effects = RuneValues(name, entry.get("effects", {}))
    base, per_stack, ceiling = effects.numbers("ultimate_haste", "ultimate_haste_per_stack", "max_stacks")
    amount = per_stack_grant(name, base, per_stack, _HUNTER_STACKS)

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ULTIMATE_HASTE,
        amount=amount,
        disclosures=(
            f"{name} grants {base:g} ultimate haste plus {per_stack:g} per "
            f"Bounty Hunter stack, {base + per_stack * ceiling:g} at its "
            f"{ceiling:g}-stack maximum. The fight reads the "
            f"{_HUNTER_STACKS!r} option, whose default is no stacks: a stack "
            "is a takedown against a champion this engine never scores.",
            f"{name} shortens the ultimate's cooldown and nothing else. "
            "The timed scheduler recasts the ultimate on its hasted "
            "cooldown only for modules that certify ULTIMATE_RECASTS; for "
            "every other kit the ultimate is cast exactly once, so there "
            "the grant reaches the stat card and no damage row.",
        ),
    )


_NO_DAMAGE: dict[str, tuple[Disposition, str, tuple[str, ...]]] = {
    "Sixth Sense": (Disposition.STRUCTURAL_ZERO, "it tracks and reveals enemy wards, which no source prices as damage", ()),
    "Grisly Mementos": (
        Disposition.WITHHELD,
        "it grants trinket haste, and the engine reads no trinket — the only "
        "haste it walks is the ability haste that shortens cooldowns",
        ("Grisly Mementos grants no ability haste, so nothing in the " "fight's cooldowns is understated by withholding it.",),
    ),
    "Deep Ward": (
        Disposition.STRUCTURAL_ZERO,
        "it lengthens deep wards and toughens them by a point of health, and "
        "nothing it touches belongs to the champion the fight prices",
        (),
    ),
    "Treasure Hunter": (
        Disposition.WITHHELD,
        "it pays gold per unique champion takedown, the simulated fight " "scores none, and gold is not damage and never joins a total",
        (),
    ),
    "Relentless Hunter": (
        Disposition.STRUCTURAL_ZERO,
        "its bonus movement speed applies only while out of combat, and the " "fight prices combat",
        (),
    ),
}

COMPILERS: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = {
    "Cheap Shot": _compile_cheap_shot,
    "Taste of Blood": _compile_taste_of_blood,
    "Sudden Impact": _compile_sudden_impact,
    "Ultimate Hunter": _compile_ultimate_hunter,
    **{name: no_damage_compiler(name, *declaration) for name, declaration in _NO_DAMAGE.items()},
}

OPTIONS: dict[str, tuple[RuneOption, ...]] = {
    "Sudden Impact": (
        RuneOption(
            key=_DASHED,
            label="Opened with a dash, blink or stealth exit",
            kind=RuneOptionKind.SWITCH,
            default=0.0,
            bounds=(0.0, 1.0),
            disclosure=(
                "1 prices Sudden Impact with the holder opening the fight "
                "with a dash, a blink or an exit from stealth, which arms "
                "its bonus true damage; 0, its default, is the fight in "
                "which none happened."
            ),
        ),
    ),
    "Ultimate Hunter": (
        stack_count_option(
            "Ultimate Hunter",
            _HUNTER_STACKS,
            "Bounty Hunter stacks",
            "How many unique enemy champions Ultimate Hunter's holder has "
            "taken down when the fight opens; the engine simulates one fight "
            "and scores no takedown in it.",
        ),
    ),
}
