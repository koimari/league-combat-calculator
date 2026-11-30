from collections.abc import Callable, Mapping
from typing import Any

from ..ability_spec import Disposition
from ..rune_effects import (
    RuneEffect,
    RuneMultiStatGrantEffect,
    RuneOption,
    RuneOptionKind,
    RuneStat,
    RuneStatContext,
    RuneStatGrantEffect,
    RuneValues,
    cached_effects,
    no_damage_compiler,
    threshold_gates,
)

_BISCUITS_CONSUMED = "biscuits_consumed"


def _biscuit_count() -> float:
    return cached_effects("Biscuit Delivery").number("consumable_deliveries")


_NEAR_IMPAIRED = "near_impaired_enemy"

_NO_DAMAGE: dict[str, tuple[Disposition, str, tuple[str, ...]]] = {
    "Hextech Flashtraption": (
        Disposition.STRUCTURAL_ZERO,
        "it replaces Flash with a charged blink while Flash is on cooldown, " "and no source states a combat number for it",
        (),
    ),
    "Cash Back": (
        Disposition.STRUCTURAL_ZERO,
        "it refunds a share of every legendary item's gold cost, and gold " "never joins the fight's damage total",
        (),
    ),
    "Time Warp Tonic": (
        Disposition.WITHHELD,
        "it adds a share of a consumed potion's restoration as an immediate "
        "heal, and the fight model consumes no potions — the heal channel "
        "exists and there is nothing to pay it on",
        (),
    ),
    "Triple Tonic": (
        Disposition.WITHHELD,
        "it grants three elixirs at fixed champion levels, and the engine "
        "prices no consumable — a build that means to hold one lists it",
        (),
    ),
}


def _compile_approach_velocity(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Approach Velocity"
    effects = RuneValues(name, entry.get("effects", {}))
    percent = effects.number("move_speed_percent")

    def amount(context: RuneStatContext) -> float:
        return percent if context.option(name, _NEAR_IMPAIRED, 0.0) else 0.0

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.MOVE_SPEED_PERCENT,
        amount=amount,
        disclosures=(
            f"{name} grants {percent:g}% bonus total movement speed while its "
            f"{_NEAR_IMPAIRED!r} option says a visible enemy champion is "
            "impaired in range, and nothing by default: the fight model "
            "carries no position, so where the holder stands is asked for "
            "rather than inferred.",
            f"{name}'s movement speed reaches the stat card and Swiftmarch's "
            "conversion of movement speed into adaptive force, which prices "
            "the build's one published movement speed; no damage row reads "
            "movement speed itself.",
        ),
    )


def _compile_magical_footwear(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Magical Footwear"
    effects = RuneValues(name, entry.get("effects", {}))
    flat = effects.number("flat_bonus_move_speed")

    def amount(context: RuneStatContext) -> float:
        del context
        return flat

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.MOVE_SPEED_FLAT,
        amount=amount,
        disclosures=(
            f"{name} grants {flat:g} flat bonus movement speed, priced as "
            "held: its free boots arrive on a clock the fight model carries "
            "no clock for, so the boots are the request's own to list and "
            "the rune's saved gold is not a fight number.",
            f"{name}'s movement speed reaches the stat card and Swiftmarch's "
            "conversion of movement speed into adaptive force, which prices "
            "the build's one published movement speed; no damage row reads "
            "movement speed itself.",
        ),
    )


def _compile_cosmic_insight(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Cosmic Insight"
    effects = RuneValues(name, entry.get("effects", {}))
    item_haste = effects.number("item_haste")
    summoner_haste = effects.number("summoner_spell_haste")

    def amount(context: RuneStatContext) -> float:
        del context
        return item_haste

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.ITEM_HASTE,
        amount=amount,
        disclosures=(
            f"{name} grants {item_haste:g} item haste, which shortens the "
            "empowered-auto stream's own cooldown through the shared haste "
            "formula: that stream walks Titanic Crescent's declared cooldown "
            "and counts one proc per window, so a shorter cooldown is more "
            "procs in a window that holds the extra one. An item active "
            "priced once per fight is unmoved by its own cooldown, so that "
            "stream reads no haste of any kind.",
            f"{name}'s {summoner_haste:g} summoner-spell haste is withheld: "
            "summoner spells are outside the damage model and the fight "
            "casts none, so nothing it shortens would buy another cast. It "
            "grants no ability haste either, so no ability cooldown is "
            "understated by withholding that half.",
        ),
    )


def _compile_biscuit_delivery(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
    name = "Biscuit Delivery"
    effects = RuneValues(name, entry.get("effects", {}))
    per_biscuit = effects.number("max_health_per_consumable")
    biscuits = effects.number("consumable_deliveries")

    def amount(context: RuneStatContext) -> float:
        consumed = min(context.option(name, _BISCUITS_CONSUMED, 0.0), biscuits)
        return consumed * per_biscuit

    return RuneStatGrantEffect(
        rune_name=name,
        stat=RuneStat.BONUS_HEALTH,
        amount=amount,
        disclosures=(
            f"{name} grants {per_biscuit:g} permanent maximum health per "
            f"biscuit consumed, read from the {_BISCUITS_CONSUMED!r} option "
            f"and capped at the {biscuits:g} biscuits it hands out. The "
            "default is zero, the state a fight before the first delivery is "
            "in; the health is kept whether the biscuit is drunk or sold.",
            f"{name}'s restore — the health and mana one biscuit gives back "
            "when it is drunk — is withheld: the biscuits arrive at fixed "
            "game minutes and are consumed between fights, and the fight "
            "model carries no clock to place either on.",
        ),
    )


def _compile_jack_of_all_trades(entry: Mapping[str, Any]) -> RuneMultiStatGrantEffect:
    name = "Jack Of All Trades"
    effects = RuneValues(name, entry.get("effects", {}))
    haste_per_stack = effects.number("ability_haste_per_stack")
    gates = threshold_gates(name, effects, "adaptive_force_stack_gates")
    granted = ", ".join(f"{force:g} at {stacks} stacks" for stacks, force in gates)

    def amounts(context: RuneStatContext) -> Mapping[RuneStat, float]:
        stacks = context.item_stat_types
        return {
            RuneStat.ABILITY_HASTE: haste_per_stack * stacks,
            RuneStat.ADAPTIVE_FORCE: float(sum(force for gate, force in gates if stacks >= gate)),
        }

    return RuneMultiStatGrantEffect(
        rune_name=name,
        stats=(RuneStat.ABILITY_HASTE, RuneStat.ADAPTIVE_FORCE),
        amounts=amounts,
        disclosures=(
            f"{name} grants {haste_per_stack:g} ability haste per stack plus "
            f"adaptive force {granted}, and its stacks are counted off the "
            "build: one per distinct stat type the equipped items' stat "
            "blocks grant.",
            f"{name} counts the stat blocks alone: a stat an item passive "
            "grants conditionally is not one the build holds when the fight "
            "opens, so the stack count is a floor.",
        ),
    )


COMPILERS: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = {
    "Approach Velocity": _compile_approach_velocity,
    "Magical Footwear": _compile_magical_footwear,
    "Biscuit Delivery": _compile_biscuit_delivery,
    "Cosmic Insight": _compile_cosmic_insight,
    "Jack Of All Trades": _compile_jack_of_all_trades,
    **{name: no_damage_compiler(name, *declaration) for name, declaration in _NO_DAMAGE.items()},
}

OPTIONS: dict[str, tuple[RuneOption, ...]] = {
    "Biscuit Delivery": (
        RuneOption(
            key=_BISCUITS_CONSUMED,
            label="Biscuits consumed",
            kind=RuneOptionKind.COUNT,
            default=0.0,
            bounds=(0.0, _biscuit_count()),
            disclosure=(
                "How many of Biscuit Delivery's biscuits have been consumed "
                "or sold before the fight opens; each one kept its maximum "
                f"health. The count runs 0 to {_biscuit_count():g}, 0 by "
                "default, which is a fight before the first delivery."
            ),
        ),
    ),
    "Approach Velocity": (
        RuneOption(
            key=_NEAR_IMPAIRED,
            label="Near an impaired enemy",
            kind=RuneOptionKind.SWITCH,
            default=0.0,
            bounds=(0.0, 1.0),
            disclosure=(
                "1 prices Approach Velocity with a visible enemy champion "
                "impaired in range and the holder facing them, where its "
                "movement speed is live; 0, its default, is the rest of the "
                "fight."
            ),
        ),
    ),
}
