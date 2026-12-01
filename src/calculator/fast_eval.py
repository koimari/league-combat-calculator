"""Canonical Rust compiled evaluator for uncoupled one-rotation optimizer searches."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import data_registry, item_effects, rust_kernel
from .champion_growth import get_champion_base_stats
from .champions import parse_champion_abilities
from .fight_params import FightParams
from .interpreters import delta_amp, resistance_shred
from .item_behavior import AmpChainSlot, FightFacts, Resistance
from .item_stat_block import get_item_stats
from .optimizer_candidates import item_gold
from .pipeline import run_fight
from .rune_effects import RunePage
from .stats import calculate_total_stats, champion_stat_conversion, item_mana_reaches_pool

_ITEM_ROW_CACHE: dict[tuple[Any, ...], tuple[Any, ...]] = {}

_kernel_backend: Any = rust_kernel if rust_kernel.is_available() else None

# Passive flag bits (must match kernel/src/one_rot.rs)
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
PF_WARMOG = 1 << 26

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
    coarse_sources_base: frozenset[str]
    base_complete: bool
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
        return _kernel_backend.eval_one_rot(self.ctx, idxs)

    def coverage_for(self, items: Sequence[Mapping[str, Any]]) -> tuple[set[str], set[str], bool]:
        exact = set(self.exact_sources_base)
        coarse = set(self.coarse_sources_base)
        complete = self.base_complete
        for it in items:
            name = str(it["name"])
            ex = self.item_exact_sources.get(name)
            if ex:
                exact.update(ex)
            co = self.item_coarse_sources.get(name)
            if co:
                coarse.update(co)
            if not self.item_complete.get(name, True):
                complete = False
        return exact, coarse, complete


def _item_row(
    item: Mapping[str, Any], *, level: int, is_melee: bool, fight_duration: float, target_bonus_health: float = 0.0
) -> tuple[Any, ...]:
    name = str(item["name"])
    ck = (data_registry.data_version(), name, level, is_melee, round(fight_duration, 6), round(target_bonus_health, 6))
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
    mmana_to_ad = float(eff.get("max_mana_to_ad_ratio", 0.0)) if name == "Muramana" else 0.0
    bhp_to_ad = float(eff.get("bonus_health_to_ad_ratio", 0.0))
    base_ad_to_ad = float(eff.get("base_ad_to_bonus_ad_ratio", 0.0)) if etype == "stat_conversion" else 0.0
    bmana_to_hp = float(eff.get("bonus_mana_to_health_ratio", 0.0))
    item_bhp_mult = float(eff.get("item_bonus_health_ratio", 0.0))
    flat_bonus_ap = 0.0
    flat_bonus_hp = 0.0
    flat_bonus_mana = 0.0
    ap_per_mr_unit = float(eff.get("ap_per_mana_regen_unit", 0.0))
    mr_unit_thresh = float(eff.get("mana_regen_threshold_percent", 100.0))
    blackfire_ap_amp = float(eff.get("ap_amp_per_target", 0.0))

    # Data-driven WHOLE_TOTAL amp directly from Python's canonical delta_amp interpreter
    facts = FightFacts(
        level=level, fight_duration_seconds=fight_duration, target_bonus_health=max(0.0, target_bonus_health), holder_is_melee=is_melee
    )
    wt_slot = delta_amp.resolve_slot([name], AmpChainSlot.WHOLE_TOTAL, facts=facts)
    whole_total_amp = float(wt_slot.bonus_fraction) if wt_slot is not None else 0.0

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
    # Items with 1v1 command/expose-weakness amps or coarse-coverage special cases stay on Python
    has_1v1_amp_override = (
        delta_amp.resolve_slot([name], AmpChainSlot.POST_IMMOBILIZE, facts=facts) is not None
        or delta_amp.resolve_slot([name], AmpChainSlot.EXPOSE_WEAKNESS, facts=facts) is not None
    )
    can_compile = 0 if (name in {"Fimbulwinter", "Winter's Approach"} or has_1v1_amp_override) else 1

    if ap_mult > 0.0:
        flags |= PF_RABADON
    if item_bhp_mult > 0.0:
        flags |= PF_WARMOG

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
    elif etype == "damage_amp" and name in {"Riftmaker", "Spear of Shojin", "Lord Dominik's Regards"}:
        # WHOLE_TOTAL amp already resolved cleanly via delta_amp.resolve_slot above
        if name == "Riftmaker":
            flags |= PF_RIFTMAKER
        elif name == "Spear of Shojin":
            flags |= PF_SHOJIN
    elif etype == "hypershot_amp":
        flags |= PF_HORIZON
        p1 = float(eff["amp"])
    elif etype == "mr_reduction_stacking":
        flags |= PF_BLOODLETTER
        p1 = float(eff["mr_reduction_per_stack"])
        p2 = float(eff["max_stacks"])
    elif etype == "armor_reduction":
        ar_slot = resistance_shred.resolve_slot([name], Resistance.ARMOR, facts=facts)
        if ar_slot is not None:
            flags |= PF_BLACK_CLEAVER
            p1 = float(ar_slot.average_reduction(0))
            p2 = float(ar_slot.max_stacks)
        else:
            can_compile = 0
    elif etype == "active" and name == "Hextech Gunblade":
        from .interpreters.active_cast import active_sources

        srcs = active_sources([name], facts=facts)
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
        if eff["formula"] == "bonus_hp_dps":
            p2 = float(eff["bonus_hp_ratio_per_second"])
    elif etype == "periodic_aoe":
        flags |= PF_UNENDING
        p1 = float(eff["bonus_hp_ratio"])
        p2 = float(eff["interval"])
    elif etype == "on_hit" and name == "Muramana":
        flags |= PF_MURAMANA
        p1 = float(eff["max_mana_ratio_ability_melee"] if is_melee else eff["max_mana_ratio_ability_ranged"])
    elif etype == "on_hit":
        pass
    elif etype == "max_hp_proc" and name == "Eclipse":
        flags |= PF_ECLIPSE
        p1 = float(eff["target_max_hp_ratio_melee"] if is_melee else eff["target_max_hp_ratio_ranged"])
    elif etype == "shaped_charge":
        flags |= PF_BASTION
        p1 = float(eff["base_melee"] if is_melee else eff["base_ranged"])
        p2 = float(eff["lethality_ratio_melee"] if is_melee else eff["lethality_ratio_ranged"])
    elif etype == "on_hit_once" and name == "Voltaic Cyclosword":
        # Voltaic's temporary lethality window reprices subsequent physical hits via resistance_windows; keep on Python
        can_compile = 0
    elif etype == "on_hit_once":
        pass
    elif etype == "execute":
        # Collector execute threshold interacts with target remaining HP; keep on Python for exact parity
        can_compile = 0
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
        item_bhp_mult,
        flat_bonus_ap,
        flat_bonus_hp,
        flat_bonus_mana,
        ap_per_mr_unit,
        mr_unit_thresh,
        blackfire_ap_amp,
        whole_total_amp,
        p1,
        p2,
        p3,
        p4,
        gold,
        1,
    )
    data_registry.store_for_generation(_ITEM_ROW_CACHE, ck, row)
    return row


def _extract_part_raws(
    ab: Mapping[str, Any], cast_order: Sequence[str], *, split_slots: frozenset[str] = frozenset()
) -> list[tuple[str, int, int, float]]:
    """Return [(slot, dmg_type_code, hit_count, raw_per_hit), ...] matching event_ledger & ability_rotation slot order."""
    out: list[tuple[str, int, int, float]] = []
    for slot in cast_order:
        entry = ab.get(slot)
        if not isinstance(entry, Mapping):
            continue
        casts = max(1, int(entry.get("cast_instances", 1) or 1))
        parts = entry.get("parts")
        emitted = False
        if parts and slot in split_slots:
            for p in parts:
                dt = _DMG_TYPE_CODE.get(str(p.damage_type))
                if dt is None:
                    continue
                cnt = int(getattr(p, "count", 1) or 1)
                amt = float(p.amount) * cnt
                if amt > 0.0:
                    out.append((slot, dt, casts, amt / casts))
                    emitted = True
        elif parts:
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
                emitted = True
        else:
            dt = _DMG_TYPE_CODE.get(str(entry.get("damage_type", "")))
            amt = float(entry.get("total_raw", 0.0) or 0.0)
            if dt is not None and amt > 0.0:
                out.append((slot, dt, casts, amt / casts))
                emitted = True
        # Preserve 0-damage magic/mixed/ult slots in cast_order so Bloodletter & Malignance accrue identically to ability_rotation.py
        if not emitted:
            slot_dt = str(entry.get("damage_type", ""))
            if slot_dt in ("magic", "mixed") or slot == "R":
                dt_code = _DMG_TYPE_CODE.get(slot_dt, 1)
                out.append((slot, dt_code, casts, 0.0))
    return out


def _has_unsupported_kit_features(ab: Mapping[str, Any], base_res: Mapping[str, Any], cast_order: Sequence[str]) -> bool:
    allowed_keys = set(cast_order) | {"auto_attacks"}
    breakdown = base_res.get("breakdown") or {}
    for key, row in breakdown.items():
        if key not in allowed_keys and isinstance(row, Mapping):
            if float(row.get("total_damage", 0.0) or 0.0) > 0.0:
                return True
    for entry in ab.values():
        if not isinstance(entry, Mapping):
            continue
        if (
            entry.get("stat_buff")
            or entry.get("target_debuff")
            or entry.get("stored_damage")
            or entry.get("applies_on_hit")
            or entry.get("on_hit_triggers")
            or entry.get("innate_grant")
            or entry.get("empowered_attacks")
        ):
            return True
        for part in entry.get("parts") or ():
            if getattr(part, "hp_scaled_damage", None) is not None or getattr(part, "applies_on_hit", False):
                return True
    return False


def compile_one_rot_evaluator(
    champion_data: dict[str, Any], level: int, params: FightParams, candidate_items: Sequence[dict[str, Any]]
) -> FastOneRotEvaluator | None:
    if _kernel_backend is None:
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
    raw_base = get_champion_base_stats(champion_data, level)
    takes_item_mana = item_mana_reaches_pool(champion_data)
    conv = champion_stat_conversion(champion_data)
    hp_to_ad_conv = float(conv.attack_damage_ratio) if conv is not None else 0.0
    is_melee = champion_data.get("attackType", "MELEE") == "MELEE"
    tstats = params.target_stats()
    copts = dict(params.champion_options or {})

    ab0 = parse_champion_abilities(
        champion_data,
        level,
        base_stats["ability_power"],
        ability_ranks=params.ability_ranks,
        champion_stats={**base_stats, "crit_damage_bonus": 0.0},
        target_stats=tstats,
        champion_options=copts,
    )
    if _has_unsupported_kit_features(ab0, base_res, cast_order):
        return None

    breakdown0 = base_res.get("breakdown") or {}
    # Slots whose multiple parts map 1-to-1 to timed damage_events get independent per-part linear probes
    split_slots_set: set[str] = set()
    for slot in cast_order:
        entry0 = ab0.get(slot)
        row0 = breakdown0.get(slot)
        if not isinstance(entry0, Mapping) or not isinstance(row0, Mapping):
            continue
        evs0 = [e for e in (row0.get("damage_events") or ()) if isinstance(e, Mapping)]
        if not any(float(e.get("time", 0.0) or 0.0) > 1e-9 for e in evs0):
            continue
        parts0 = [p for p in (entry0.get("parts") or ()) if float(p.amount) * int(getattr(p, "count", 1) or 1) > 0.0]
        if len(parts0) > 1 and len(parts0) == len(evs0):
            if all(
                abs(float(p.amount) * int(getattr(p, "count", 1) or 1) - float(e.get("raw_damage", 0.0) or 0.0)) <= 1e-3
                for p, e in zip(parts0, evs0, strict=False)
            ):
                split_slots_set.add(slot)
    split_slots = frozenset(split_slots_set)

    def probe(d_ap=0.0, d_ad=0.0, d_bad=0.0, d_hp=0.0, d_mana=0.0, d_armor=0.0, d_mr=0.0, d_leth=0.0, d_crit=0.0, d_as=0.0, d_ah=0.0):
        s = dict(base_stats)
        s["ability_power"] = base_stats["ability_power"] + d_ap
        s["attack_damage"] = base_stats["attack_damage"] + d_ad
        s["bonus_attack_damage"] = base_stats["bonus_attack_damage"] + d_bad
        s["health"] = base_stats["health"] + d_hp
        s["bonus_health"] = base_stats["bonus_health"] + d_hp
        s["max_mana"] = base_stats["max_mana"] + d_mana
        s["bonus_mana"] = base_stats["bonus_mana"] + d_mana
        s["armor"] = base_stats["armor"] + d_armor
        s["bonus_armor"] = base_stats["bonus_armor"] + d_armor
        s["magic_resistance"] = base_stats["magic_resistance"] + d_mr
        s["bonus_magic_resistance"] = base_stats["bonus_magic_resistance"] + d_mr
        s["lethality"] = base_stats["lethality"] + d_leth
        s["critical_strike_chance"] = base_stats["critical_strike_chance"] + d_crit
        s["bonus_attack_speed"] = base_stats["bonus_attack_speed"] + d_as
        s["ability_haste"] = base_stats["ability_haste"] + d_ah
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
        return _extract_part_raws(ab, cast_order, split_slots=split_slots)

    p0 = probe()
    if not p0 or len(p0) > 64:
        return None
    p_ap = probe(d_ap=100.0)
    p_ad = probe(d_ad=100.0)
    p_bad = probe(d_bad=100.0)
    p_hp = probe(d_hp=500.0)
    p_mana = probe(d_mana=500.0)
    p_arm = probe(d_armor=100.0)
    p_mr = probe(d_mr=100.0)
    p_leth = probe(d_leth=20.0)
    p_crit = probe(d_crit=50.0)
    p_as = probe(d_as=150.0)
    p_ah = probe(d_ah=100.0)
    # Two-point linearity check: mid-game AND late-game (650 AP, 320 AD, 2200 HP, 1600 Mana, 100% Crit)
    p_mid = probe(d_ap=137.0, d_ad=83.0, d_bad=83.0, d_hp=410.0, d_mana=350.0, d_armor=40.0, d_mr=30.0, d_leth=10.0, d_crit=25.0)
    p_hi = probe(d_ap=650.0, d_ad=320.0, d_bad=320.0, d_hp=2200.0, d_mana=1600.0, d_armor=200.0, d_mr=150.0, d_leth=60.0, d_crit=100.0)

    if any(len(x) != len(p0) for x in (p_ap, p_ad, p_bad, p_hp, p_mana, p_arm, p_mr, p_leth, p_crit, p_as, p_ah, p_mid, p_hi)):
        return None

    _CODE_TO_DMG_TYPE = {0: "physical", 1: "magic", 2: "true"}
    parts_rows: list[tuple[Any, ...]] = []
    split_cursor: dict[str, int] = {}
    for i, (slot, dt, cnt, v0) in enumerate(p0):
        # Bail out if ability raw damage depends on AS or AH (non-linear / unmodeled)
        if abs(p_as[i][3] - v0) > 1e-4 or abs(p_ah[i][3] - v0) > 1e-4:
            return None
        c_ap = (p_ap[i][3] - v0) / 100.0
        c_ad = (p_ad[i][3] - v0) / 100.0
        c_bad = (p_bad[i][3] - v0) / 100.0
        c_bhp = (p_hp[i][3] - v0) / 500.0
        c_bmana = (p_mana[i][3] - v0) / 500.0
        c_arm = (p_arm[i][3] - v0) / 100.0
        c_mr = (p_mr[i][3] - v0) / 100.0
        c_leth = (p_leth[i][3] - v0) / 20.0
        c_crit = (p_crit[i][3] - v0) / 50.0

        pred_mid = (
            v0
            + c_ap * 137.0
            + (c_ad + c_bad) * 83.0
            + c_bhp * 410.0
            + c_bmana * 350.0
            + c_arm * 40.0
            + c_mr * 30.0
            + c_leth * 10.0
            + c_crit * 25.0
        )
        pred_hi = (
            v0
            + c_ap * 650.0
            + (c_ad + c_bad) * 320.0
            + c_bhp * 2200.0
            + c_bmana * 1600.0
            + c_arm * 200.0
            + c_mr * 150.0
            + c_leth * 60.0
            + c_crit * 100.0
        )
        if abs(pred_mid - p_mid[i][3]) > 1e-4 or abs(pred_hi - p_hi[i][3]) > 1e-4:
            return None
        const_base = (
            v0
            - c_ap * base_stats["ability_power"]
            - c_ad * base_stats["attack_damage"]
            - c_bad * base_stats["bonus_attack_damage"]
            - c_bhp * base_stats["bonus_health"]
            - c_bmana * base_stats["bonus_mana"]
            - c_arm * base_stats["armor"]
            - c_mr * base_stats["magic_resistance"]
            - c_leth * base_stats["lethality"]
            - c_crit * base_stats["critical_strike_chance"]
        )
        row0 = breakdown0.get(slot)
        dt_name = _CODE_TO_DMG_TYPE.get(dt, "")
        if slot in split_slots and isinstance(row0, Mapping):
            evs_all = [e for e in (row0.get("damage_events") or ()) if isinstance(e, Mapping)]
            ev_idx = split_cursor.get(slot, 0)
            split_cursor[slot] = ev_idx + 1
            ev_time = float(evs_all[ev_idx].get("time", 0.0) or 0.0)
            parts_rows.append(
                (
                    _SLOT_IDX.get(slot, 1),
                    dt,
                    1 if (slot == "R" and ev_idx == 0) else 0,
                    1 if (slot != "P" and ev_idx == 0) else 0,
                    cnt,
                    ev_time,
                    const_base,
                    c_ap,
                    c_ad,
                    c_bad,
                    0.0,
                    c_bhp,
                    0.0,
                    c_bmana,
                    c_arm,
                    c_mr,
                    c_leth,
                    c_crit,
                )
            )
            continue
        slot_evs = [
            e
            for e in (row0.get("damage_events") or () if isinstance(row0, Mapping) else ())
            if isinstance(e, Mapping) and str(e.get("damage_type", "")) == dt_name
        ]
        has_timed_evs = any(float(e.get("time", 0.0) or 0.0) > 1e-9 for e in slot_evs)
        if has_timed_evs and v0 > 0.0:
            # Fail closed if multiple parts with differing stat ratios collapse onto distinct timestamps
            entry0 = ab0.get(slot)
            dt_parts0 = [
                p
                for p in (entry0.get("parts") or () if isinstance(entry0, Mapping) else ())
                if str(p.damage_type) == dt_name and float(p.amount) * int(getattr(p, "count", 1) or 1) > 0.0
            ]
            if len(dt_parts0) > 1 and len({round(float(e.get("time", 0.0) or 0.0), 6) for e in slot_evs}) > 1:
                return None
            total_ev_raw = sum(float(e.get("raw_damage", 0.0) or 0.0) for e in slot_evs)
            total_slot_raw = v0 * cnt
            if total_ev_raw <= 0.0 or abs(total_ev_raw - total_slot_raw) > 1e-3 * max(1.0, total_slot_raw):
                return None
            # Group events at identical timestamps to minimize AbilityPartDesc count while preserving exact ordering
            for ev_idx, ev in enumerate(slot_evs):
                ev_raw = float(ev.get("raw_damage", 0.0) or 0.0)
                if ev_raw <= 0.0:
                    continue
                scale = (ev_raw / total_ev_raw) * cnt
                parts_rows.append(
                    (
                        _SLOT_IDX.get(slot, 1),
                        dt,
                        1 if (slot == "R" and ev_idx == 0) else 0,
                        1 if (slot != "P" and ev_idx == 0) else 0,
                        1,
                        float(ev.get("time", 0.0) or 0.0),
                        const_base * scale,
                        c_ap * scale,
                        c_ad * scale,
                        c_bad * scale,
                        0.0,
                        c_bhp * scale,
                        0.0,
                        c_bmana * scale,
                        c_arm * scale,
                        c_mr * scale,
                        c_leth * scale,
                        c_crit * scale,
                    )
                )
        else:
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
                    c_ad,
                    c_bad,
                    0.0,
                    c_bhp,
                    0.0,
                    c_bmana,
                    c_arm,
                    c_mr,
                    c_leth,
                    c_crit,
                )
            )

    # Exact damaging cast counts matching muramana.py & eclipse_stack_gate.py
    damaging_slots = [
        s
        for s in cast_order
        if isinstance(ab0.get(s), Mapping)
        and (
            float((breakdown0.get(s) or {}).get("total_damage", 0.0) or 0.0) > 0.0
            or any(p.amount > 0.0 for p in (ab0.get(s, {}).get("parts") or ()))
        )
    ]
    muramana_procs = sum(max(1, int(ab0[s].get("cast_instances", 1) or 1)) for s in damaging_slots)
    damaging_ability_hits = sum(max(1, int(ab0[s].get("cast_instances", 1) or 1)) for s in damaging_slots if s != "P")
    r_cast_instances = max(1, int(ab0.get("R", {}).get("cast_instances", 1) or 1)) if "R" in cast_order else 0
    dot_tail = max((float(v.get("dot_duration", 0.0) or 0.0) for v in ab0.values() if isinstance(v, Mapping)), default=0.0)

    # Unrounded base mana from champion_data (matches stats.py:111)
    cdm = champion_data["stats"]
    from .stat_formulas import growth_stat

    raw_base_mana = float(growth_stat(cdm.get("mana", {}).get("flat", 0), cdm.get("mana", {}).get("perLevel", 0), level))

    cfg_tuple = (
        int(level),
        1 if is_melee else 0,
        1 if takes_item_mana else 0,
        hp_to_ad_conv,
        float(params.fight_duration_seconds),
        float(params.target_health),
        float(params.target_armor),
        float(params.target_magic_resistance),
        float(raw_base["attack_damage"]),
        float(raw_base["ability_power"]),
        float(raw_base["health"]),
        raw_base_mana,
        float(raw_base["armor"]),
        float(raw_base["magic_resistance"]),
        float(base_stats["ability_haste"]),
        float(base_stats["bonus_attack_speed"]),
        float(base_stats["critical_strike_chance"]),
        float(base_stats["lethality"]),
        float(base_stats["magic_penetration_flat"]),
        float(base_stats.get("mana_regen_percent", 0.0)),
        float(base_stats["armor_penetration_percent"]) / 100.0,
        float(base_stats["magic_penetration_percent"]) / 100.0,
        len(cast_order),
        muramana_procs,
        damaging_ability_hits,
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
        row = _item_row(
            it,
            level=level,
            is_melee=is_melee,
            fight_duration=float(params.fight_duration_seconds),
            target_bonus_health=float(params.target_bonus_health),
        )
        items_rows.append(row)
        if row[0]:
            compilable.add(name)

    ctx = _kernel_backend.create_one_rot_ctx(cfg_tuple, parts_rows, items_rows)

    # Verify empty build matches Python to < 1e-4
    c0 = _kernel_backend.eval_one_rot(ctx, [])
    if c0 is None or abs(c0 - float(base_res["total_damage"])) > 1e-4:
        return None

    base_cov = base_res.get("timeline_coverage") or {}
    exact_base = frozenset(base_cov.get("exact_sources", ()))
    coarse_base = frozenset(base_cov.get("coarse_sources", ()))
    base_complete = bool(base_cov.get("complete", False))

    item_exact_sources: dict[str, frozenset[str]] = {}
    item_coarse_sources: dict[str, frozenset[str]] = {}
    item_complete: dict[str, bool] = {}

    # Fail-closed single-item verification + exact coverage receipt extraction for all non-trivial items
    # (and one stat-only check to confirm stat-only items produce no extra coverage sources).
    stat_only_checked = False
    for idx, it in enumerate(candidate_items):
        name = str(it["name"])
        if name not in compilable:
            continue
        row = items_rows[idx]
        is_pure_stat = row[1] == 0 and row[30] == 0.0 and all(row[k] == 0.0 for k in range(16, 30))
        if is_pure_stat and stat_only_checked:
            item_complete[name] = True
            continue
        try:
            py_res = run_fight(champion_data, level, [it], params, score_only=True)
        except Exception:
            compilable.discard(name)
            continue
        c_val = _kernel_backend.eval_one_rot(ctx, [idx])
        if c_val is None or abs(c_val - float(py_res["total_damage"])) > 1e-3:
            compilable.discard(name)
            continue
        cov = py_res.get("timeline_coverage") or {}
        ex_delta = frozenset(cov.get("exact_sources", ())) - exact_base
        co_delta = frozenset(cov.get("coarse_sources", ())) - coarse_base
        if ex_delta:
            item_exact_sources[name] = ex_delta
        if co_delta:
            item_coarse_sources[name] = co_delta
        item_complete[name] = bool(cov.get("complete", False))
        if is_pure_stat:
            stat_only_checked = True

    return FastOneRotEvaluator(
        ctx=ctx,
        name_to_idx=name_to_idx,
        compilable_names=frozenset(compilable),
        exact_sources_base=exact_base,
        coarse_sources_base=coarse_base,
        base_complete=base_complete,
        item_exact_sources=item_exact_sources,
        item_coarse_sources=item_coarse_sources,
        item_complete=item_complete,
    )
