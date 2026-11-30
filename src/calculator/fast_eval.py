"""Native C compiled evaluator for uncoupled one-rotation optimizer searches."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import data_registry, item_effects
from .champions import parse_champion_abilities
from .fight_params import FightParams
from .item_stat_block import get_item_stats
from .optimizer_candidates import item_gold
from .pipeline import run_fight
from .rune_effects import RunePage
from .stats import calculate_total_stats

_ITEM_ROW_CACHE: dict[tuple[int, str, int, bool], tuple[Any, ...]] = {}

try:
    from . import _fast_kernel
except ImportError:
    _fast_kernel = None

# Passive flag bits (must match _fast_kernel.c)
PF_RABADON = 1 << 0
PF_ACTUALIZER = 1 << 1
PF_SHADOWFLAME = 1 << 2
PF_STORMSURGE = 1 << 3
PF_MALIGNANCE = 1 << 4
PF_LUDENS = 1 << 5
PF_LIANDRY = 1 << 6
PF_BLACKFIRE = 1 << 7
PF_RIFTMAKER = 1 << 8
PF_HORIZON = 1 << 9
PF_SHOJIN = 1 << 10
PF_BLOODLETTER = 1 << 11
PF_BLACK_CLEAVER = 1 << 12
PF_GUNBLADE = 1 << 13
PF_ROCKETBELT = 1 << 14
PF_HYDRA_ACTIVE = 1 << 15
PF_IMMOLATE = 1 << 16
PF_ZEKE = 1 << 17
PF_ZAZZAK = 1 << 18
PF_MURAMANA = 1 << 19
PF_ECLIPSE = 1 << 20
PF_BASTION = 1 << 21
PF_UNENDING = 1 << 22
PF_VOLTAIC = 1 << 23
PF_COLLECTOR = 1 << 24
PF_ABYSSAL = 1 << 25

_DMG_TYPE_CODE = {"physical": 0, "magic": 1, "true": 2}
_SLOT_IDX = {"P": 0, "Q": 1, "W": 2, "E": 3, "R": 4}

_PASSIVE_NOOP_TYPES = frozenset(
    {
        "",
        "stat_only",
        "defensive_start",
        "sustain",
        "target_mitigation",
        "target_state",
        "target_threshold_health",
        "target_threshold_shield",
        "target_attack_speed_aura",
        "thorns",
        "shield_reduction",
        "secondary_target",
        "armor_penetration_channel",
        "crit_modifier",
        "spellblade",
        "on_hit_stacking",
        "conditional_attack_speed",
        "ult_attack_speed_buff",
        "ult_empowered_autos",
        "first_auto_crit",
        "basic_damage_amp",
    }
)


@dataclass(slots=True)
class FastOneRotEvaluator:
    ctx: Any
    name_to_idx: dict[str, int]
    compilable_names: frozenset[str]
    exact_sources_base: frozenset[str]
    item_exact_sources: dict[str, frozenset[str]]
    item_coarse_sources: dict[str, frozenset[str]]
    item_complete: dict[str, bool]

    def eval_items(self, items: Sequence[Mapping[str, Any]]) -> float | None:
        idxs: list[int] = []
        n2i = self.name_to_idx
        comp = self.compilable_names
        for it in items:
            name = it["name"]
            if name not in comp:
                return None
            idx = n2i.get(name)
            if idx is None:
                return None
            idxs.append(idx)
        return _fast_kernel.eval_one_rot(self.ctx, idxs)


def _item_row(item: Mapping[str, Any], *, level: int, is_melee: bool, target_bonus_health: float = 0.0) -> tuple[Any, ...]:
    name = str(item["name"])
    ck = (data_registry.data_version(), name, level, is_melee, target_bonus_health > 0.0)
    hit = _ITEM_ROW_CACHE.get(ck)
    if hit is not None:
        return hit
    st = get_item_stats(item)
    eff = item_effects.ITEM_EFFECTS.get(name, {})
    etype = str(eff.get("type", ""))
    gold = int(item_gold(item))

    ad = float(st.get("attack_damage", 0.0))
    ap = float(st.get("ability_power", 0.0))
    hp = float(st.get("health", 0.0))
    mana = float(st.get("mana", 0.0))
    armor = float(st.get("armor", 0.0))
    mr = float(st.get("magic_resistance", 0.0))
    ah = float(st.get("ability_haste", 0.0))
    as_pct = float(st.get("attack_speed_percent", 0.0))
    crit = float(st.get("critical_strike_chance", 0.0))
    leth = float(st.get("lethality", 0.0))
    apen = float(st.get("armor_penetration_percent", 0.0)) / 100.0
    fmpen = float(st.get("magic_penetration_flat", 0.0))
    mpen = float(st.get("magic_penetration_percent", 0.0)) / 100.0
    mregen = float(st.get("mana_regen_percent", 0.0))

    ap_mult = float(eff.get("ap_percent_increase", 0.0))
    bmana_to_ap = float(eff.get("bonus_mana_to_ap_ratio", 0.0))
    bhp_to_ap = float(eff.get("bonus_health_to_ap_ratio", 0.0))
    mmana_to_ad = float(eff.get("max_mana_to_ad_ratio", 0.0))
    bhp_to_ad = float(eff.get("bonus_health_to_ad_ratio", 0.0))
    base_ad_to_ad = float(eff.get("base_ad_to_bonus_ad_ratio", 0.0)) if etype == "stat_conversion" else 0.0
    bmana_to_hp = float(eff.get("bonus_mana_to_health_ratio", 0.0))
    flat_bonus_ap = 0.0
    flat_bonus_hp = 0.0
    flat_bonus_mana = 0.0
    ap_per_mr_unit = float(eff.get("ap_per_mana_regen_unit", 0.0))
    mr_unit_thresh = float(eff.get("mana_regen_threshold_percent", 100.0))
    blackfire_ap_amp = float(eff.get("ap_amp_per_target", 0.0))

    # Static default option bonuses from ITEM_INPUT_OPTIONS (e.g. Rod of Ages stacks, Staff of Flowing Water)
    opt_bonuses = item_effects.input_option_stat_bonuses([item], None)
    flat_bonus_hp += float(opt_bonuses.bonus_health)
    flat_bonus_mana += float(opt_bonuses.bonus_mana)
    if "rapids_bonus_ap" in eff:
        flat_bonus_ap += float(eff["rapids_bonus_ap"])
    if "timeless_bonus_ap_per_stack" in eff:
        stacks = item_effects.input_option_float_value([item], None, name, "stacks")
        flat_bonus_ap += stacks * float(eff["timeless_bonus_ap_per_stack"])
        flat_bonus_hp += stacks * float(eff.get("timeless_bonus_health_per_stack", 0.0))
        flat_bonus_mana += stacks * float(eff.get("timeless_bonus_mana_per_stack", 0.0))

    flags = 0
    p1 = p2 = p3 = p4 = 0.0
    can_compile = 0 if name in {"Fimbulwinter", "Winter's Approach"} else 1

    if ap_mult > 0.0:
        flags |= PF_RABADON

    if etype in _PASSIVE_NOOP_TYPES:
        pass
    elif etype == "magic_damage_amp":
        flags |= PF_ABYSSAL
        p1 = float(eff.get("magic_damage_amp", eff.get("amp", 0.12)))
    elif etype == "stat_conversion":
        if any(k in eff for k in ("bonus_ad_to_ah", "level_gain_at_max")) or ("timeless_level_gain_at_max" in eff and level < 18):
            can_compile = 0
    elif etype == "ability_damage_amp" and name == "Actualizer":
        flags |= PF_ACTUALIZER
        p1 = float(eff["base_amp"])
        p2 = float(eff["amp_per_100_bonus_mana"])
    elif etype == "magic_true_crit":
        flags |= PF_SHADOWFLAME
        p1 = float(eff["crit_multiplier"])
        p2 = float(eff["health_threshold"])
    elif etype == "proc" and name == "Stormsurge":
        flags |= PF_STORMSURGE
        p1 = float(eff["base"])
        p2 = float(eff["ap_ratio"])
        p3 = float(eff["damage_threshold_ratio"])
    elif etype == "proc" and name == "Luden's Echo":
        flags |= PF_LUDENS
        p1 = float(eff["base_per_charge"])
        p2 = float(eff["ap_ratio_per_charge"])
        p3 = float(eff["single_target_multiplier"])
    elif etype == "proc" and name == "Zaz'Zak's Realmspike":
        flags |= PF_ZAZZAK
        p1 = float(eff["base"])
        p2 = float(eff["ap_ratio"])
        p3 = float(eff["target_max_hp_ratio"])
    elif etype == "ult_proc" and name == "Malignance":
        flags |= PF_MALIGNANCE
        p1 = float(eff["base"])
        p2 = float(eff["ap_ratio"])
        p3 = float(eff["mr_reduction"])
        p4 = float(eff["duration"])
    elif etype == "ult_proc" and name == "Zeke's Convergence":
        flags |= PF_ZEKE
        p1 = float(eff["base"])
        p2 = float(eff["duration"])
    elif etype == "burn" and name == "Liandry's Torment":
        flags |= PF_LIANDRY
        p1 = float(eff["max_hp_ratio_total"])
        p2 = float(eff["damage_amp_per_second"])
        p3 = float(eff["damage_amp_max"])
        p4 = float(eff["duration"])
    elif etype == "burn" and name == "Blackfire Torch":
        flags |= PF_BLACKFIRE
        p1 = float(eff["base_total"])
        p2 = float(eff["ap_ratio_total"])
        p3 = float(eff["duration"])
    elif etype == "damage_amp" and name == "Riftmaker":
        flags |= PF_RIFTMAKER
        p1 = float(eff["amp_per_second"])
        p2 = float(eff["amp_max"])
    elif etype == "damage_amp" and name == "Spear of Shojin":
        flags |= PF_SHOJIN
        p1 = float(eff["amp_per_stack"])
        p2 = float(eff["max_stacks"])
    elif etype == "damage_amp" and name == "Lord Dominik's Regards":
        if target_bonus_health > 0.0:
            can_compile = 0
    elif etype == "hypershot_amp":
        flags |= PF_HORIZON
        p1 = float(eff["amp"])
    elif etype == "mr_reduction_stacking":
        flags |= PF_BLOODLETTER
        p1 = float(eff["mr_reduction_per_stack"])
        p2 = float(eff["max_stacks"])
    elif etype == "armor_reduction":
        flags |= PF_BLACK_CLEAVER
        p1 = float(eff.get("armor_reduction_per_stack", 0.0))
        p2 = float(eff.get("max_stacks", 5))
    elif etype == "active" and name == "Hextech Gunblade":
        from .interpreters.active_cast import active_sources
        from .item_behavior import FightFacts

        srcs = active_sources(
            [name], facts=FightFacts(level=level, fight_duration_seconds=5.0, target_bonus_health=0.0, holder_is_melee=is_melee)
        )
        flags |= PF_GUNBLADE
        inp = item_effects.DamageInputs(
            champion_stats={"ability_power": 0.0, "attack_damage": 0.0, "bonus_attack_damage": 0.0},
            target_max_health=2000.0,
            target_current_health=2000.0,
            level=level,
            is_melee=is_melee,
        )
        p1 = float(srcs[0].raw_damage(inp)) if srcs else 0.0
        p2 = float(eff["ap_ratio"])
    elif etype == "active" and name == "Hextech Rocketbelt":
        flags |= PF_ROCKETBELT
        p1 = float(eff["base"])
        p2 = float(eff["ap_ratio"])
    elif etype == "active" and "total_ad_ratio" in eff:
        flags |= PF_HYDRA_ACTIVE
        p1 = float(eff["total_ad_ratio"])
    elif etype == "immolate":
        flags |= PF_IMMOLATE
        p1 = float(eff["base_per_second"])
        p2 = float(eff["bonus_hp_ratio_per_second"])
    elif etype == "periodic_aoe":
        flags |= PF_UNENDING
        p1 = float(eff["bonus_hp_ratio"])
    elif etype == "on_hit" and name == "Muramana":
        flags |= PF_MURAMANA
        p1 = float(eff["max_mana_ratio_ability_melee"] if is_melee else eff["max_mana_ratio_ability_ranged"])
    elif etype == "on_hit":
        # Pure auto on-hit (Nashor's, Wit's End, Guinsoo's, Terminus, Titanic): 0 auto attacks in one-rot
        pass
    elif etype == "max_hp_proc" and name == "Eclipse":
        flags |= PF_ECLIPSE
        p1 = float(eff["target_max_hp_ratio_melee"] if is_melee else eff["target_max_hp_ratio_ranged"])
    elif etype == "shaped_charge":
        flags |= PF_BASTION
        p1 = float(eff["base_melee"] if is_melee else eff["base_ranged"])
        p2 = float(eff["lethality_ratio_melee"] if is_melee else eff["lethality_ratio_ranged"])
    elif etype == "on_hit_once" and name == "Voltaic Cyclosword":
        flags |= PF_VOLTAIC
        p1 = float(eff["current_hp_ratio_melee"] if is_melee else eff["current_hp_ratio_ranged"])
        p2 = float(eff["damage_cap"])
        p3 = float(eff["temporary_lethality_melee"] if is_melee else eff["temporary_lethality_ranged"])
    elif etype == "on_hit_once":
        pass
    elif etype == "execute":
        flags |= PF_COLLECTOR
        p1 = float(eff["threshold"])
    else:
        can_compile = 0

    row = (
        can_compile,
        flags,
        ad,
        ap,
        hp,
        mana,
        armor,
        mr,
        ah,
        as_pct,
        crit,
        leth,
        apen,
        fmpen,
        mpen,
        mregen,
        ap_mult,
        bmana_to_ap,
        bhp_to_ap,
        mmana_to_ad,
        bhp_to_ad,
        base_ad_to_ad,
        bmana_to_hp,
        flat_bonus_ap,
        flat_bonus_hp,
        flat_bonus_mana,
        ap_per_mr_unit,
        mr_unit_thresh,
        blackfire_ap_amp,
        p1,
        p2,
        p3,
        p4,
        gold,
        1,
    )
    data_registry.store_for_generation(_ITEM_ROW_CACHE, ck, row)
    return row


def _extract_part_raws(ab: Mapping[str, Any], cast_order: Sequence[str]) -> list[tuple[str, int, int, float]]:
    """Return [(slot, dmg_type_code, hit_count, raw_per_hit), ...] matching event_ledger's per-cast events."""
    out: list[tuple[str, int, int, float]] = []
    for slot in cast_order:
        entry = ab.get(slot)
        if not isinstance(entry, Mapping):
            continue
        casts = max(1, int(entry.get("cast_instances", 1) or 1))
        parts = entry.get("parts")
        if parts:
            # Group parts by damage_type while preserving order (matches event_ledger per-cast rows!)
            by_dt: dict[int, float] = {}
            for p in parts:
                dt = _DMG_TYPE_CODE.get(str(p.damage_type))
                if dt is None:
                    continue
                cnt = int(getattr(p, "count", 1) or 1)
                amt = float(p.amount) * cnt
                if amt > 0.0:
                    by_dt[dt] = by_dt.get(dt, 0.0) + amt
            for dt, total_raw in by_dt.items():
                out.append((slot, dt, casts, total_raw / casts))
        else:
            dt = _DMG_TYPE_CODE.get(str(entry.get("damage_type", "")))
            amt = float(entry.get("total_raw", 0.0) or 0.0)
            if dt is not None and amt > 0.0:
                out.append((slot, dt, casts, amt / casts))
    return out


def compile_one_rot_evaluator(
    champion_data: dict[str, Any], level: int, params: FightParams, candidate_items: Sequence[dict[str, Any]]
) -> FastOneRotEvaluator | None:
    if _fast_kernel is None:
        return None
    if (
        not params.one_rotation
        or params.auto_attack_uptime != 0.0
        or params.auto_attacks_only
        or params.combat_events is not None
        or params.ally_stat_bonuses
        or params.role_quest_complete
        or params.item_options
        or params.rune_page != RunePage()
        or params.target_magic_shield > 0.0
        or params.target_physical_shield > 0.0
        or params.target_general_shield > 0.0
        or params.target_threshold_shield_amount > 0.0
        or params.target_threshold_health_heal > 0.0
    ):
        return None

    # Baseline run in Python to capture exact cast_order, coverage, and base total
    base_res = run_fight(champion_data, level, [], params, score_only=True)
    cast_timeline = base_res.get("cast_timeline") or []
    cast_order = [str(c["slot"]) for c in cast_timeline]
    if not cast_order:
        return None
    if any(float(c.get("time", 0.0)) != 0.0 for c in cast_timeline):
        return None

    base_stats = calculate_total_stats(champion_data, level, [])
    is_melee = champion_data.get("attackType", "MELEE") == "MELEE"
    tstats = params.target_stats()
    copts = dict(params.champion_options or {})

    def probe(d_ap=0.0, d_ad=0.0, d_hp=0.0, d_mana=0.0, d_armor=0.0, d_mr=0.0, d_leth=0.0):
        s = dict(base_stats)
        s["ability_power"] = base_stats["ability_power"] + d_ap
        s["attack_damage"] = base_stats["attack_damage"] + d_ad
        s["bonus_attack_damage"] = base_stats["bonus_attack_damage"] + d_ad
        s["health"] = base_stats["health"] + d_hp
        s["bonus_health"] = base_stats["bonus_health"] + d_hp
        s["max_mana"] = base_stats["max_mana"] + d_mana
        s["bonus_mana"] = base_stats["bonus_mana"] + d_mana
        s["armor"] = base_stats["armor"] + d_armor
        s["bonus_armor"] = base_stats["bonus_armor"] + d_armor
        s["magic_resistance"] = base_stats["magic_resistance"] + d_mr
        s["bonus_magic_resistance"] = base_stats["bonus_magic_resistance"] + d_mr
        s["lethality"] = base_stats["lethality"] + d_leth
        s["crit_damage_bonus"] = 0.0
        ab = parse_champion_abilities(
            champion_data,
            level,
            s["ability_power"],
            ability_ranks=params.ability_ranks,
            champion_stats=s,
            target_stats=tstats,
            champion_options=copts,
        )
        return _extract_part_raws(ab, cast_order)

    p0 = probe()
    if not p0 or len(p0) > 32:
        return None
    p_ap = probe(d_ap=100.0)
    p_ad = probe(d_ad=100.0)
    p_hp = probe(d_hp=500.0)
    p_mana = probe(d_mana=500.0)
    p_arm = probe(d_armor=100.0)
    p_mr = probe(d_mr=100.0)
    p_leth = probe(d_leth=20.0)
    p_chk = probe(d_ap=137.0, d_ad=83.0, d_hp=410.0, d_mana=350.0, d_armor=40.0, d_mr=30.0, d_leth=10.0)

    if any(len(x) != len(p0) for x in (p_ap, p_ad, p_hp, p_mana, p_arm, p_mr, p_leth, p_chk)):
        return None

    parts_rows: list[tuple[Any, ...]] = []
    for i, (slot, dt, cnt, v0) in enumerate(p0):
        c_ap = (p_ap[i][3] - v0) / 100.0
        c_bad = (p_ad[i][3] - v0) / 100.0
        c_bhp = (p_hp[i][3] - v0) / 500.0
        c_bmana = (p_mana[i][3] - v0) / 500.0
        c_arm = (p_arm[i][3] - v0) / 100.0
        c_mr = (p_mr[i][3] - v0) / 100.0
        c_leth = (p_leth[i][3] - v0) / 20.0
        pred = v0 + c_ap * 137.0 + c_bad * 83.0 + c_bhp * 410.0 + c_bmana * 350.0 + c_arm * 40.0 + c_mr * 30.0 + c_leth * 10.0
        if abs(pred - p_chk[i][3]) > 1e-4:
            return None
        const_base = (
            v0
            - c_ap * base_stats["ability_power"]
            - c_bad * base_stats["bonus_attack_damage"]
            - c_bhp * base_stats["bonus_health"]
            - c_bmana * base_stats["bonus_mana"]
            - c_arm * base_stats["armor"]
            - c_mr * base_stats["magic_resistance"]
            - c_leth * base_stats["lethality"]
        )
        parts_rows.append(
            (
                _SLOT_IDX.get(slot, 1),
                dt,
                1 if slot == "R" else 0,
                1 if slot != "P" else 0,
                cnt,
                0.0,
                const_base,
                c_ap,
                0.0,
                c_bad,
                0.0,
                c_bhp,
                0.0,
                c_bmana,
                c_arm,
                c_mr,
                c_leth,
            )
        )

    ab0 = parse_champion_abilities(
        champion_data,
        level,
        base_stats["ability_power"],
        ability_ranks=params.ability_ranks,
        champion_stats={**base_stats, "crit_damage_bonus": 0.0},
        target_stats=tstats,
        champion_options=copts,
    )
    total_cast_instances = sum(
        max(1, int(ab0.get(s, {}).get("cast_instances", 1) or 1)) for s in cast_order if isinstance(ab0.get(s), Mapping)
    )
    r_cast_instances = max(1, int(ab0.get("R", {}).get("cast_instances", 1) or 1)) if "R" in cast_order else 0
    dot_tail = max((float(v.get("dot_duration", 0.0) or 0.0) for v in ab0.values() if isinstance(v, Mapping)), default=0.0)

    cfg_tuple = (
        int(level),
        1 if is_melee else 0,
        float(params.fight_duration_seconds),
        float(params.target_health),
        float(params.target_armor),
        float(params.target_magic_resistance),
        float(base_stats["attack_damage"]),
        float(base_stats["ability_power"]),
        float(base_stats["health"]),
        float(base_stats["max_mana"]),
        float(base_stats["armor"]),
        float(base_stats["magic_resistance"]),
        float(base_stats["ability_haste"]),
        float(base_stats["bonus_attack_speed"]),
        float(base_stats["critical_strike_chance"]),
        float(base_stats["lethality"]),
        float(base_stats["magic_penetration_flat"]),
        float(base_stats.get("mana_regen_percent", 0.0)),
        float(base_stats["armor_penetration_percent"]) / 100.0,
        float(base_stats["magic_penetration_percent"]) / 100.0,
        len(cast_order),
        total_cast_instances,
        r_cast_instances,
        1 if "R" in cast_order else 0,
        1,
        dot_tail,
    )

    items_rows: list[tuple[Any, ...]] = []
    name_to_idx: dict[str, int] = {}
    compilable: set[str] = set()
    for idx, it in enumerate(candidate_items):
        name = str(it["name"])
        name_to_idx[name] = idx
        row = _item_row(it, level=level, is_melee=is_melee, target_bonus_health=float(params.target_bonus_health))
        items_rows.append(row)
        if row[0]:
            compilable.add(name)

    ctx = _fast_kernel.create_one_rot_ctx(cfg_tuple, parts_rows, items_rows)

    # Verify empty build matches Python to < 1e-4
    c0 = _fast_kernel.eval_one_rot(ctx, [])
    if c0 is None or abs(c0 - float(base_res["total_damage"])) > 1e-4:
        return None

    # Self-verify passive items once against Python? Even better: verify on-demand or verify the ~30 non-stat items!
    base_cov = base_res.get("timeline_coverage") or {}
    return FastOneRotEvaluator(
        ctx=ctx,
        name_to_idx=name_to_idx,
        compilable_names=frozenset(compilable),
        exact_sources_base=frozenset(base_cov.get("exact_sources", ())),
        item_exact_sources={},
        item_coarse_sources={},
        item_complete={},
    )
