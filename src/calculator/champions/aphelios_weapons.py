from typing import Any, NamedTuple

from ..binary_roots import calculation_coefficient, data_value, spell_object
from .engine import BUFF, SlotCtx
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_value

class WeaponOptionKeys(NamedTuple):
    main_weapon: str
    calibrum_marks: str
    bonus_ad_points: str
    bonus_as_points: str
    lethality_points: str

OPTION_KEYS = WeaponOptionKeys(
    "aphelios_main_weapon",
    "aphelios_calibrum_marks",
    "aphelios_bonus_ad_points",
    "aphelios_bonus_as_points",
    "aphelios_lethality_points",
)

_WEAPON_INDEX = {"calibrum": 0, "severum": 1, "gravitum": 2, "infernum": 3, "crescendum": 4}

_WEAPON_LABELS = {"calibrum": "Calibrum", "severum": "Severum", "gravitum": "Gravitum", "infernum": "Infernum", "crescendum": "Crescendum"}

_Q_CC_BY_WEAPON = {"calibrum": "none", "gravitum": "root", "infernum": "none", "crescendum": "none", "severum": "none"}

_R_CC_BY_WEAPON = dict.fromkeys(_WEAPON_INDEX, "none") | {"gravitum": "slow"}

def _main_weapon(ctx: SlotCtx) -> str:
    value = str(ctx.option(OPTION_KEYS.main_weapon)).lower()
    return value if value in _WEAPON_INDEX else "calibrum"

_CALIBRUM_MARK_FLAT = 15.0

_APHELIOS_CALIBRUM_Q_SPELL = spell_object("Aphelios", "ApheliosCalibrumQ")

_CALIBRUM_MARK_BONUS_AD_RATIO = calculation_coefficient(_APHELIOS_CALIBRUM_Q_SPELL, "BonusDamagePerMark")

_INFERNUM_PRIMARY_AD_RATIO = data_value(spell_object("Aphelios", "ApheliosInfernumQ"), "InfernumDamageMultiplier")

_P_BRANCH_UNPRICED = {
    "severum": (
        "attacks heal, and the heal is priced by this module's healing rule "
        "off the cached Per-Level Scaling rows rather than as damage"
    ),
    "gravitum": (
        "attacks slow and deal no damage of their own; an auto-carried slow "
        "is not ability control (the Ashe Frost Shot reading)"
    ),
    "crescendum": (
        "UNPRICED — the cached Chakram effect states '0% : 138.5% (based on "
        "number of Chakrams) AD additional physical damage' in prose with an "
        "empty leveling list, so no per-Chakram row exists to price"
    ),
}

def _weapon_branch(ctx: SlotCtx, weapon: str) -> tuple[dict[str, Any] | None, str]:
    if weapon == "calibrum":
        marks = max(int(ctx.option(OPTION_KEYS.calibrum_marks)), 0)
        if not marks:
            return None, "no marks consumed, so the empowered attack is a plain one"
        per_mark = _CALIBRUM_MARK_FLAT + _CALIBRUM_MARK_BONUS_AD_RATIO * ctx.stat("bonus_attack_damage")
        return (
            {"name": "Calibrum mark (on-hit)", "damage_per_hit": per_mark * marks, "damage_type": "physical", "max_procs": 1},
            f"one empowered attack consumes {marks} mark(s) at {per_mark:.1f} each",
        )
    if weapon == "infernum":
        return (
            {
                "name": "Infernum (on-hit)",
                "damage_per_hit": (_INFERNUM_PRIMARY_AD_RATIO - 1.0)
                * ctx.stat("attack_damage"),
                "damage_type": "physical",
                "crit_effectiveness": 1.0,
            },
            f"every attack deals {_INFERNUM_PRIMARY_AD_RATIO:.0%} AD to the "
            "primary target (the cone's secondary targets need a roster and "
            "stay unpriced)",
        )
    return None, _P_BRANCH_UNPRICED[weapon]

def _weapon_master_grant(ability: dict[str, Any], attribute: str, points: int) -> float:
    return extract_value(ability, attribute, points) if points >= 1 else 0.0

def _weapon_master(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("P")
    if not ability:
        return None
    ad_points = max(int(ctx.option(OPTION_KEYS.bonus_ad_points)), 0)
    as_points = max(int(ctx.option(OPTION_KEYS.bonus_as_points)), 0)
    lethality_points = max(int(ctx.option(OPTION_KEYS.lethality_points)), 0)
    entry = damage_entry(ability_name(ability), 1, 0.0, 0.0, "physical")
    bonus_ad = _weapon_master_grant(ability, "Bonus Attack Damage", ad_points)
    bonus_as = _weapon_master_grant(ability, "Bonus Attack Speed", as_points)
    lethality = _weapon_master_grant(ability, "Lethality", lethality_points)
    if bonus_ad:
        ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
        ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    if bonus_as:
        ctx.stats["bonus_attack_speed"] = ctx.stat("bonus_attack_speed") + bonus_as
        ctx.stats["attack_speed"] = (ctx.stat("attack_speed") + ctx.stat("attack_speed_ratio") * bonus_as / 100.0)
    if lethality:
        ctx.stats["lethality"] = ctx.stat("lethality") + lethality
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad, "bonus_attack_speed": bonus_as}
    weapon = _main_weapon(ctx)
    on_hit, branch_detail = _weapon_branch(ctx, weapon)
    if on_hit is not None:
        entry["on_hit"] = on_hit
    entry["detail"] = (
        f"Weapon Master: {ad_points} AD / {as_points} AS / {lethality_points} "
        f"lethality points · {_WEAPON_LABELS[weapon]}: {branch_detail}"
    )
    return entry

_weapon_master.phase = BUFF
