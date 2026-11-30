import ast
import contextlib
import logging
import math
import re
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from src.calculator.item_source import effect_text

logger = logging.getLogger(__name__)

def _find_template_end(text: str, start: int) -> int:
    depth = 0
    pos = start
    while pos < len(text) - 1:
        if text[pos : pos + 2] == "{{":
            depth += 1
            pos += 2
        elif text[pos : pos + 2] == "}}":
            depth -= 1
            pos += 2
            if depth == 0:
                return pos
        else:
            pos += 1
    return len(text)

def _split_template_args(text: str, start: int) -> list[str]:
    end = _find_template_end(text, start)
    inner = text[start + 2 : end - 2]

    args: list[str] = []
    current_start = 0
    depth = 0
    for i, ch in enumerate(inner):
        if inner[i : i + 2] == "{{":
            depth += 1
        elif inner[i : i + 2] == "}}":
            depth -= 1
        elif ch == "|" and depth == 0:
            args.append(inner[current_start:i])
            current_start = i + 1
    args.append(inner[current_start:])
    return args

def _resolve_simple_templates(text: str) -> str:
    text = re.sub(
        r"\{\{#vardefineecho:[^|]+\|([^}]+)\}\}",
        r"\1",
        text,
    )
    text = re.sub(r"\{\{fd\|(\d+(?:\.\d+)?)\}\}", r"\1", text)

    def _resolve_ap(match: re.Match) -> str:
        val = match.group(1).strip()
        if re.match(r"^\d+(?:\.\d+)?$", val):
            return val
        return match.group(0)

    return re.sub(r"\{\{ap\|([^}]+)\}\}", _resolve_ap, text)

def _eval_simple_expr(expr: str) -> float:
    expr = expr.strip()
    if len(expr) > 100:
        raise ValueError("Arithmetic expression is too long")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid arithmetic expression: {expr}") from exc

    def evaluate(node: ast.AST, depth: int = 0) -> float:
        if depth > 10:
            raise ValueError("Arithmetic expression is too deeply nested")
        if isinstance(node, ast.Constant):
            if type(node.value) not in (int, float):
                raise ValueError(f"Unsafe expression: {expr}")
            value = float(node.value)
        elif isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.UAdd, ast.USub)
        ):
            operand = evaluate(node.operand, depth + 1)
            value = operand if isinstance(node.op, ast.UAdd) else -operand
        elif isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)
        ):
            left = evaluate(node.left, depth + 1)
            right = evaluate(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                value = left + right
            elif isinstance(node.op, ast.Sub):
                value = left - right
            elif isinstance(node.op, ast.Mult):
                value = left * right
            else:
                value = left / right
        else:
            raise ValueError(f"Unsafe expression: {expr}")

        if not math.isfinite(value) or abs(value) > 1e12:
            raise ValueError("Arithmetic expression result is out of range")
        return value

    return evaluate(tree.body)

def _extract_number(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    return float(match.group(1)) if match else None

def _extract_percentage(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)%", text)
    return float(match.group(1)) / 100.0 if match else None

def _extract_rd_values(text: str) -> tuple[str, str] | None:
    idx = text.find("{{rd|")
    if idx == -1:
        return None
    args = _split_template_args(text, idx)
    if len(args) < 3:
        return None
    melee = _resolve_simple_templates(args[1].strip())
    ranged = _resolve_simple_templates(args[2].strip())
    return (melee, ranged)

def _extract_all_rd_values(text: str) -> list[tuple[str, str]]:
    results = []
    search_start = 0
    while True:
        idx = text.find("{{rd|", search_start)
        if idx == -1:
            break
        args = _split_template_args(text, idx)
        if len(args) >= 3:
            melee = _resolve_simple_templates(args[1].strip())
            ranged = _resolve_simple_templates(args[2].strip())
            results.append((melee, ranged))
        search_start = _find_template_end(text, idx)
    return results

def _extract_rd_percentages(text: str) -> tuple[float, float] | None:
    pair = _extract_rd_values(text)
    if pair:
        m_match = re.search(r"(\d+(?:\.\d+)?)%", pair[0])
        r_match = re.search(r"(\d+(?:\.\d+)?)%", pair[1])
        if m_match and r_match:
            return (float(m_match.group(1)) / 100.0, float(r_match.group(1)) / 100.0)
    return None

def _extract_rd_numbers(text: str) -> tuple[float, float] | None:
    pair = _extract_rd_values(text)
    if pair:
        m = _extract_number(pair[0])
        r = _extract_number(pair[1])
        if m is not None and r is not None:
            return (m, r)
    return None

def _extract_ft_parts(text: str) -> tuple[str, str] | None:
    idx = text.find("{{ft|")
    if idx == -1:
        return None
    args = _split_template_args(text, idx)
    if len(args) < 3:
        return None
    return (args[1], args[2])

_NUMBER = r"(\d+(?:\.\d+)?)"
_PERCENT = _NUMBER + "%"
_AP_RATIO = r"\+\s*(\d+(?:\.\d+)?)%\s*AP"
_SECOND_COOLDOWN = r"(\d+(?:\.\d+)?)\s+second\s+cooldown"
_FOR_SECONDS = r"for\s+(\d+(?:\.\d+)?)\s+seconds"
_WITHIN_SECONDS = r"within\s+(\d+(?:\.\d+)?)\s+seconds"
_AS_NUMBER = r"\{\{as\|(\d+(?:\.\d+)?)"
_AS_DAMAGE = r"\{\{as\|(\d+(?:\.\d+)?)\|?(?:magic )?damage\}"
_AS_NESTED = r"\{\{as\|(\d+(?:\.\d+)?)\s+\{\{as\|"
_BONUS_ATTACK_SPEED = r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+attack\s+speed"
_TOTAL_CRIT_DAMAGE = r"(\d+(?:\.\d+)?)%\s+'''total'''\s+critical\s+damage"

def _hundredth(raw: str) -> float:
    return float(raw) / 100.0

def _remaining(raw: str) -> float:
    return 1.0 - float(raw) / 100.0

def _field(cast: Callable[[str], Any], *patterns: str) -> tuple:
    return (cast, patterns)

_num = partial(_field, float)
_pct = partial(_field, _hundredth)
_count = partial(_field, int)

def _damage_type(text: str) -> str:
    return "magic" if "magic damage" in text.lower() else "physical"

def _read(text: str, **fields: Any) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, spec in fields.items():
        if isinstance(spec, tuple):
            cast, patterns = spec
            for pattern in patterns:
                match = re.search(pattern, text)
                if match:
                    found[key] = cast(match.group(1))
                    break
        elif callable(spec):
            found[key] = spec(text)
        else:
            found[key] = spec
    return found

def _field_parser(**fields: Any) -> Callable[..., dict[str, Any]]:

    def parse(text: str, cooldown_field: float | None = None) -> dict[str, Any]:
        found = _read(_resolve_simple_templates(text), **fields)
        if cooldown_field is not None:
            found["cooldown"] = cooldown_field
        return found

    return parse

def _find_passive_by_name(
    item_data: Mapping[str, Any],
    name: str,
) -> dict[str, Any] | None:
    unnamed = name.casefold() in {"none", "", "unnamed"}
    for passive in item_data.get("passives", []):
        if unnamed and not str(passive.get("name") or "").strip():
            return passive
        if str(passive.get("name") or "").casefold() == name.casefold():
            return passive
    return None

def _find_active_by_name(
    item_data: Mapping[str, Any],
    name: str,
) -> dict[str, Any] | None:
    for active in item_data.get("active", []):
        if str(active.get("name") or "").casefold() == name.casefold():
            return active
    return None

def _get_effect_text(
    item_data: dict[str, Any],
    source: str,
    name: str,
) -> str | None:
    if source == "passive":
        entry = _find_passive_by_name(item_data, name)
    elif source == "active":
        entry = _find_active_by_name(item_data, name)
    else:
        return None
    return effect_text(entry) if entry else None

def _get_cooldown_field(
    item_data: dict[str, Any],
    source: str,
    name: str,
) -> float | None:
    if source == "passive":
        entry = _find_passive_by_name(item_data, name)
    else:
        entry = _find_active_by_name(item_data, name)
    if entry and entry.get("cooldown") is not None:
        try:
            return float(entry["cooldown"])
        except (ValueError, TypeError):
            pass
    return None

_parse_simple_on_hit = _field_parser(
    damage_type=_damage_type,
    base=_num(r"\{\{as\|(\d+(?:\.\d+)?)(?:\||\s+)"),
    ap_ratio=_pct(_AP_RATIO),
    bonus_ad_ratio=_pct(r"(?i)\+\s*(\d+(?:\.\d+)?)%\s*'''bonus'''\s*AD"),
)

def _parse_current_hp_on_hit(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    rd_pcts = _extract_rd_percentages(text)
    if rd_pcts:
        result["current_hp_ratio_melee"] = rd_pcts[0]
        result["current_hp_ratio_ranged"] = rd_pcts[1]

    min_match = re.search(r"maximum\s+of\s+(\d+)", text)
    if min_match:
        result["min_damage"] = float(min_match.group(1))
    return result

def _parse_max_hp_on_hit(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    all_rds = _extract_all_rd_values(text)
    if all_rds:
        primary = all_rds[0]
        m = _extract_percentage(primary[0])
        r = _extract_percentage(primary[1])
        if m is not None and r is not None:
            result["max_hp_ratio_melee"] = m
            result["max_hp_ratio_ranged"] = r
    if len(all_rds) >= 2:
        secondary = all_rds[1]
        m = _extract_percentage(secondary[0])
        r = _extract_percentage(secondary[1])
        if m is not None and r is not None:
            result["secondary_max_hp_ratio_melee"] = m
            result["secondary_max_hp_ratio_ranged"] = r
    return result

def _parse_mana_on_hit(text: str) -> dict[str, Any]:
    text = _resolve_simple_templates(text)
    result: dict[str, Any] = {"damage_type": "physical"}

    ability_match = re.search(
        r"(\{\{rd\|[^{}]*\}\})\s*'''maximum'''\s+mana",
        text,
    )
    if ability_match:
        ratios = _extract_rd_percentages(ability_match.group(1))
        if ratios:
            result["max_mana_ratio_ability_melee"] = ratios[0]
            result["max_mana_ratio_ability_ranged"] = ratios[1]

    without_splits = re.sub(r"\{\{rd\|[^{}]*\}\}", "", text)
    mana_match = re.search(r"(\d+(?:\.\d+)?)%\s+'''maximum'''\s+mana", without_splits)
    if mana_match:
        result["max_mana_ratio_on_hit"] = float(mana_match.group(1)) / 100.0

    lockout_match = re.search(
        r"same target once every\s+(\d+(?:\.\d+)?)\s+seconds\s+"
        r"from the same cast instance",
        text,
        re.IGNORECASE,
    )
    if lockout_match:
        result["same_target_cast_lockout_seconds"] = float(lockout_match.group(1))
    return result

def _parse_spellblade(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    result["damage_type"] = "magic" if "magic damage" in text.lower() else "physical"

    base_ad_match = re.search(r"(\d+(?:\.\d+)?)%\s+'''base'''\s+AD", text_resolved)
    if base_ad_match:
        result["base_ad_ratio"] = float(base_ad_match.group(1)) / 100.0

    ap_match = re.search(r"\+\s*(\d+(?:\.\d+)?)%\s*AP", text_resolved)
    if ap_match:
        result["ap_ratio"] = float(ap_match.group(1)) / 100.0

    cd_match = re.search(r"(\d+(?:\.\d+)?)\s+second\s+cooldown", text_resolved)
    if cd_match:
        result["cooldown"] = float(cd_match.group(1))
        result["weave_delay"] = result["cooldown"]

    return result

def _parse_lich_bane_spellblade(text: str) -> dict[str, Any]:
    result = _parse_spellblade(text)
    match = re.search(
        r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+attack speed",
        _resolve_simple_templates(text),
    )
    if match:
        result["bonus_attack_speed_percent"] = float(match.group(1))
    return result

def _parse_essence_reaver_spellblade(text: str) -> dict[str, Any]:
    result = _parse_spellblade(text)
    crit_match = re.search(r"\{\{pp\|0\s+to\s+(\d+)", text)
    share_match = re.search(r"(\d+(?:\.\d+)?)%\s+of\s+that\s+amount", text)
    if crit_match and share_match and "base_ad_ratio" in result:
        result["crit_bonus_max"] = float(crit_match.group(1))
        share = float(share_match.group(1)) / 100.0
        result["mana_restore_base_ad_ratio"] = result["base_ad_ratio"] * share
        result["mana_restore_crit_ratio"] = result["crit_bonus_max"] * share
    return result

def _parse_bloodsong_spellblade(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    text_resolved = _resolve_simple_templates(text)

    base_ad_match = re.search(r"(\d+(?:\.\d+)?)%\s+'''base'''\s+AD", text_resolved)
    if base_ad_match:
        result["base_ad_ratio"] = float(base_ad_match.group(1)) / 100.0

    cd_match = re.search(r"(\d+(?:\.\d+)?)\s+second\s+cooldown", text_resolved)
    if cd_match:
        result["cooldown"] = float(cd_match.group(1))
        result["weave_delay"] = result["cooldown"]

    rd_pcts = _extract_rd_percentages(text)
    if rd_pcts:
        result["expose_weakness_melee"] = rd_pcts[0]
        result["expose_weakness_ranged"] = rd_pcts[1]

    return result

def _parse_dusk_dawn_spellblade(text: str) -> dict[str, Any]:
    result = _parse_spellblade(text)
    if "on-hit" in text.lower() and (
        "again" in text.lower() or "delay" in text.lower()
    ):
        result["double_on_hit"] = True
    heal_match = re.search(
        r"heals?.*?(\d+(?:\.\d+)?)%\s+AP.*?(\d+(?:\.\d+)?)%\s+'''bonus'''\s+health",
        _resolve_simple_templates(text),
        re.DOTALL,
    )
    if heal_match:
        result["self_heal_ap_ratio"] = float(heal_match.group(1)) / 100.0
        result["self_heal_bonus_health_ratio"] = float(heal_match.group(2)) / 100.0
    return result

def _parse_burn_max_hp(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "magic"}

    ft_parts = _extract_ft_parts(text)
    if ft_parts:
        total_text = _resolve_simple_templates(ft_parts[1])
        hp_match = re.search(
            r"(\d+(?:\.\d+)?)%\s+(?:of\s+)?(?:the\s+)?(?:target's\s+)?'''maximum'''\s+health",
            total_text,
        )
        if hp_match:
            result["max_hp_ratio_total"] = float(hp_match.group(1)) / 100.0
    else:
        text_resolved = _resolve_simple_templates(text)
        total_match = re.search(
            r"total.*?(\d+(?:\.\d+)?)%.*?'''maximum'''.*?health",
            text_resolved,
            re.DOTALL | re.IGNORECASE,
        )
        if total_match:
            result["max_hp_ratio_total"] = float(total_match.group(1)) / 100.0
        else:
            hp_match = re.search(
                r"(\d+(?:\.\d+)?)%\s+(?:of\s+)?(?:the\s+)?(?:target's\s+)?'''maximum'''\s+health",
                text_resolved,
            )
            if hp_match:
                result["max_hp_ratio_total"] = float(hp_match.group(1)) / 100.0

    dur_match = re.search(r"over\s+(\d+(?:\.\d+)?)\s+seconds", text)
    if dur_match:
        result["duration"] = float(dur_match.group(1))

    return result

def _parse_burn_flat_ap(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {"damage_type": "magic"}

    base_match = re.search(r"total\s+of\s+\{\{as\|(\d+(?:\.\d+)?)", text_resolved)
    if base_match:
        result["base_total"] = float(base_match.group(1))

    total_idx = text_resolved.lower().find("total of")
    if total_idx >= 0:
        after_total = text_resolved[total_idx:]
        ap_match = re.search(r"\+\s*(\d+(?:\.\d+)?)%\s*AP", after_total)
        if ap_match:
            result["ap_ratio_total"] = float(ap_match.group(1)) / 100.0

    dur_match = re.search(r"over\s+(\d+(?:\.\d+)?)\s+seconds", text)
    if dur_match:
        result["duration"] = float(dur_match.group(1))

    return result

_parse_immolate = _field_parser(
    damage_type="magic",
    base_per_second=_num(_AS_NESTED, r"[Dd]eal\s+\{\{as\|(\d+(?:\.\d+)?)"),
    bonus_hp_ratio_per_second=_pct(r"\+\s*(\d+(?:\.\d+)?)%\s+'''bonus'''\s+health"),
)

_parse_luden = _field_parser(
    damage_type="magic",
    base_per_charge=_num(_AS_DAMAGE, _AS_NUMBER),
    ap_ratio_per_charge=_pct(_AP_RATIO),
    charges=_count(r"[Gg]ain\s+(\d+)\s+"),
    single_target_multiplier=2.0,
)

def _parse_statikk_shiv(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {"damage_type": "magic"}

    base_match = re.search(
        r"\{\{as\|(\d+(?:\.\d+)?)\s+'''bonus'''\s+magic\s+damage",
        text_resolved,
    )
    if base_match:
        result["base"] = float(base_match.group(1))

    count_match = re.search(r"next\s+(\d+)\s+basic\s+attacks", text_resolved)
    if count_match:
        result["empowered_auto_count"] = int(count_match.group(1))
    elif re.search(r"next\s+basic\s+attack", text_resolved):
        result["empowered_auto_count"] = 1

    chain_match = re.search(
        r"strike\s+up\s+to\s+\{\{pp\|(\d+)\s+to\s+(\d+)",
        text_resolved,
    )
    if chain_match:
        result["chain_targets_min"] = int(chain_match.group(1))
        result["chain_targets_max"] = int(chain_match.group(2))

    stack_match = re.search(
        r"total\s+of\s+(\d+)\s+stacks\s+per\s+attack",
        text_resolved,
        re.IGNORECASE,
    )
    if stack_match:
        result["energized_attack_stacks"] = int(stack_match.group(1))
        result["energized_max_stacks"] = 100

    return result

_parse_runaan_winds_fury = _field_parser(
    secondary_ad_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+AD"),
    max_secondary_targets=_count(r"at\s+up\s+to\s+(\d+)\s+enemies"),
    applies_on_hit=lambda text: "on-hit" in text.lower(),
)

_parse_proc_flat_ap = _field_parser(
    damage_type="magic", base=_num(_AS_DAMAGE, _AS_NUMBER), ap_ratio=_pct(_AP_RATIO)
)

def _parse_proc_flat(
    text: str,
    cooldown_field: float | None = None,
) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {
        "damage_type": "magic" if "magic damage" in text.lower() else "physical",
    }

    base_match = re.search(r"deals?\s+\{\{as\|(\d+(?:\.\d+)?)", text_resolved)
    if base_match:
        result["base"] = float(base_match.group(1))

    if cooldown_field is not None:
        result["cooldown"] = cooldown_field

    return result

def _parse_thorns(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {
        "damage_type": "magic" if "magic damage" in text.lower() else "physical",
    }

    base_match = re.search(r"[Dd]eal\s+\{\{as\|(\d+(?:\.\d+)?)", text_resolved)
    if base_match:
        result["base"] = float(base_match.group(1))

    armor_match = re.search(
        r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+armor",
        text_resolved,
        re.IGNORECASE,
    )
    if armor_match:
        result["bonus_armor_ratio"] = float(armor_match.group(1)) / 100.0

    duration_match = re.search(
        r"Grievous\s+Wounds\}?\}?\s+for\s+(\d+(?:\.\d+)?)\s+seconds",
        text_resolved,
        re.IGNORECASE,
    )
    if duration_match:
        result["grievous_duration"] = float(duration_match.group(1))

    return result

_parse_bullseye = _field_parser(
    damage_type=_damage_type,
    base=_num(r"deals?\s+\{\{as\|(\d+(?:\.\d+)?)"),
    cooldown=_num(_SECOND_COOLDOWN),
    on_attack_cooldown_refund=_num(r"reduced\s+by\s+(\d+(?:\.\d+)?)\s+second"),
)

_parse_stormsurge_trigger = _field_parser(cooldown=_num(_SECOND_COOLDOWN))

def _parse_terminus_pen(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    pen_match = re.search(r"(\d+(?:\.\d+)?)%\s+\{\{as\|armor\s+penetration", text)
    if not pen_match:
        pen_match = re.search(
            r"''Dark''\s+hits\s+grant\s+(\d+(?:\.\d+)?)%",
            text,
        )
    if pen_match:
        result["dark_pen_per_stack"] = float(pen_match.group(1)) / 100.0

    stacks_match = re.search(r"up\s+to\s+(\d+)\s+times", text)
    if stacks_match:
        result["dark_max_stacks"] = int(stacks_match.group(1))

    light_match = re.search(
        r"''Light''\s+hits\s+grant\s+\{\{pp\|(\d+(?:\.\d+)?)\s+to\s+(\d+(?:\.\d+)?)\s+for",
        text,
    )
    if light_match:
        result["light_resist_min"] = float(light_match.group(1))
        result["light_resist_max"] = float(light_match.group(2))

    return result

_parse_zazzak = _field_parser(
    damage_type="magic",
    base=_num(_AS_DAMAGE, _AS_NUMBER),
    ap_ratio=_pct(_AP_RATIO),
    target_max_hp_ratio=_pct(
        r"(\d+(?:\.\d+)?)%\s+(?:of\s+)?(?:each\s+)?target's\s+'''maximum'''\s+health"
    ),
)

def _parse_malignance(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "magic"}

    ft_parts = _extract_ft_parts(text)
    if ft_parts:
        total_text = _resolve_simple_templates(ft_parts[1])

        base_match = re.search(r"\{\{as\|(\d+(?:\.\d+)?)", total_text)
        if base_match:
            result["base"] = float(base_match.group(1))

        ap_match = re.search(r"\+\s*(\d+(?:\.\d+)?)%\s*AP", total_text)
        if ap_match:
            result["ap_ratio"] = float(ap_match.group(1)) / 100.0

    mr_match = re.search(r"magic\s+resistance\s+by\s+(\d+(?:\.\d+)?)", text)
    if mr_match:
        result["mr_reduction"] = float(mr_match.group(1))

    return result

_parse_active_flat_ap = _field_parser(
    damage_type="magic", base=_num(_AS_NESTED, _AS_NUMBER), ap_ratio=_pct(_AP_RATIO)
)

def _parse_hydra_active(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {"damage_type": "physical"}

    ad_match = re.search(r"(\d+(?:\.\d+)?)%\s*AD", text_resolved)
    if ad_match:
        result["total_ad_ratio"] = float(ad_match.group(1)) / 100.0

    lifesteal_match = re.search(
        r"life\s*steal.*?(\d+(?:\.\d+)?)%\s*effectiveness",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if lifesteal_match:
        result["lifesteal_effectiveness"] = float(lifesteal_match.group(1)) / 100.0

    return result

def _parse_gunblade_active(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "magic"}

    pp_match = re.search(
        r"\{\{pp\|(\d+(?:\.\d+)?)\s*\+\s*\((\d+(?:\.\d+)?)-\1\)/(\d+(?:\.\d+)?)\*\(x-1\)\s+for\s+(\d+)",
        text,
    )
    if pp_match:
        min_val = float(pp_match.group(1))
        max_at_denom = float(pp_match.group(2))
        denom = float(pp_match.group(3))
        num_points = int(pp_match.group(4))
        result["base_min"] = min_val
        result["base_max"] = round(
            min_val + (max_at_denom - min_val) / denom * (num_points - 1),
            1,
        )

    ap_match = re.search(r"\+\s*(\d+(?:\.\d+)?)%\s*AP", text)
    if ap_match:
        result["ap_ratio"] = float(ap_match.group(1)) / 100.0

    return result

def _parse_damage_amp_per_second(
    text: str,
    key_prefix: str = "",
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    amp_match = re.search(
        r"(\d+(?:\.\d+)?)%\s+increased\s+damage.*?"
        r"stacking\s+up\s+to\s+(\d+)\s+times.*?"
        r"total\s+of\s+(\d+(?:\.\d+)?)%",
        text,
        re.DOTALL,
    )
    if amp_match:
        result[f"{key_prefix}amp_per_second"] = float(amp_match.group(1)) / 100.0
        result[f"{key_prefix}amp_max"] = float(amp_match.group(3)) / 100.0
    omnivamp_match = re.search(
        r"maximum\s+stacks,?\s*gain.*?" r"\{\{rd\|(\d+(?:\.\d+)?)%\|",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if omnivamp_match is None:
        omnivamp_match = re.search(
            r"maximum\s+stacks,?\s*gain.*?" r"(\d+(?:\.\d+)?)%[^\n%]*omnivamp",
            text,
            re.DOTALL | re.IGNORECASE,
        )
    if omnivamp_match:
        result[f"{key_prefix}max_stack_omnivamp"] = float(omnivamp_match.group(1))
    return result

def _parse_bonus_health_to_ap(text: str) -> dict[str, Any]:
    if "ability power" not in text.lower():
        return {}
    match = re.search(
        r"(\d+(?:\.\d+)?)%[^.\n]*bonus[^.\n]*health",
        text,
        re.IGNORECASE,
    )
    if not match:
        return {}
    return {"bonus_health_to_ap_ratio": float(match.group(1)) / 100.0}

def _parse_hubris_eminence(text: str) -> dict[str, Any]:
    match = re.search(
        r"grants.*?(\d+(?:\.\d+)?).*?\+\s*(\d+(?:\.\d+)?)\s+per\s+stack"
        r".*?for\s+(\d+(?:\.\d+)?)\s+seconds",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return {}
    return {
        "eminence_base_ad": float(match.group(1)),
        "eminence_ad_per_stack": float(match.group(2)),
        "eminence_duration": float(match.group(3)),
    }

def _parse_axiom_flux(text: str) -> dict[str, Any]:
    match = re.search(
        r"refunds\s+(\d+(?:\.\d+)?)%.*?([0-9]+(?:\.\d+)?)[^0-9%]*%\s+per\s+1\s+Lethality",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return {}
    window = re.search(r"within\s+(\d+(?:\.\d+)?)\s+seconds", text, re.IGNORECASE)
    return {
        "ultimate_refund_base_ratio": float(match.group(1)) / 100.0,
        "ultimate_refund_per_lethality_ratio": float(match.group(2)) / 100.0,
        "ultimate_refund_trigger_window": float(window.group(1)) if window else 3.0,
    }

_parse_ultimate_haste = _field_parser(
    ultimate_haste=_num(
        r"(?i)(\d+(?:\.\d+)?)\s+(?:\[\[Haste#[^\]]+\|)?ultimate\s+haste"
    )
)

def _parse_manaflow(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    interval = re.search(r"charge every\s+(\d+(?:\.\d+)?)\s+seconds", text_resolved)
    charges = re.search(r"up to\s+(\d+)\s+charges", text_resolved)
    if interval:
        result["manaflow_charge_interval"] = float(interval.group(1))
    if charges:
        result["manaflow_max_charges"] = int(charges.group(1))
    mana_values = re.findall(
        r"(?:grant|increased\s+to)\s+\{\{as\|(\d+(?:\.\d+)?)"
        r"|(?:grant|increased\s+to)\s+(\d+(?:\.\d+)?)\s+bonus\s+mana",
        text_resolved,
        re.IGNORECASE,
    )
    flat_values = [float(first or second) for first, second in mana_values]
    if flat_values:
        result["manaflow_bonus_mana_per_trigger"] = flat_values[0]
    if len(flat_values) > 1:
        result["manaflow_bonus_mana_per_champion"] = flat_values[1]
    maximum = re.search(
        r"maximum(?:'''|\s+of\s+)?[^\d]*(\d+(?:\.\d+)?)\s*(?:'''bonus'''\s+)?mana",
        text_resolved,
        re.IGNORECASE,
    )
    if maximum:
        result["manaflow_bonus_mana_max"] = float(maximum.group(1))
    return result

_parse_manaflow_transform = _field_parser(
    manaflow_transform_bonus_mana=_num(
        r"(?i)at\s+(?:\{\{as\|)?(\d+(?:\.\d+)?)\s*(?:'''bonus'''\s+)?mana"
    )
)

def _parse_rod_timeless(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    values = re.search(
        r"gains\s+\{\{as\|(\d+(?:\.\d+)?).*?health\}\},\s*"
        r"\{\{as\|(\d+(?:\.\d+)?).*?mana\}\},\s*and\s*"
        r"\{\{as\|(\d+(?:\.\d+)?).*?ability\s+power\}\}",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if values:
        result.update(
            {
                "timeless_bonus_health_per_stack": float(values.group(1)),
                "timeless_bonus_mana_per_stack": float(values.group(2)),
                "timeless_bonus_ap_per_stack": float(values.group(3)),
            }
        )
    maximum = re.search(r"up\s+to\s+(\d+)\s+times", text_resolved, re.IGNORECASE)
    if maximum:
        result["timeless_max_stacks"] = int(maximum.group(1))
    if re.search(
        r"reaching\s+maximum\s+stacks.*?gain\s+a\s+level",
        text_resolved,
        re.IGNORECASE | re.DOTALL,
    ):
        result["timeless_level_gain_at_max"] = True
    return result

def _parse_swiftmarch_fervor(text: str) -> dict[str, Any]:
    match = re.search(
        r"adaptive\s+force\}\}\s+equal\s+to\s+\{\{as\|(\d+(?:\.\d+)?)%\s+of\s+your\s+'''total'''\s+movement\s+speed",
        text,
        re.IGNORECASE,
    )
    return (
        {"adaptive_force_per_total_move_speed": float(match.group(1)) / 100.0}
        if match
        else {}
    )

_parse_endless_hunger_feast = _field_parser(
    feast_omnivamp_percent=_num(
        r"(?i)grants?\s+.*?\{\{as\|(\d+(?:\.\d+)?)%\s+omnivamp"
    ),
    feast_duration=_num("(?i)" + _FOR_SECONDS),
    feast_trigger_window=_num("(?i)" + _WITHIN_SECONDS),
)

def _parse_harmony(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    match = re.search(
        r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+mana",
        text_resolved,
        re.IGNORECASE,
    )
    return (
        {"bonus_mana_to_heal_shield_power_ratio": float(match.group(1)) / 100.0}
        if match
        else {}
    )

_parse_zeke_frostfire = _field_parser(
    damage_type="magic",
    base=_field(
        lambda raw: float(raw) * 5.0,
        r"\{\{ap\|(\d+(?:\.\d+)?)\s*\*\s*5",
        r"\{\{ap\|(\d+(?:\.\d+)?)\s*/\s*4",
    ),
    tick_interval=_num(r"(?i)every\s+(\d+(?:\.\d+)?)\s+seconds"),
    duration=_num("(?i)" + _FOR_SECONDS),
    cooldown=_num("(?i)" + _SECOND_COOLDOWN),
    slow_percent=_num(r"(?i)slows?(?:\}\})?\s+them\s+by\s+(\d+(?:\.\d+)?)%"),
)

def _parse_blackfire_amp(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    amp_match = re.search(
        r"(?:ability\s+power)\}\}\s+by\s+(\d+(?:\.\d+)?)%",
        text,
        re.IGNORECASE,
    )
    if not amp_match:
        amp_match = re.search(
            r"(?:ability\s+power|AP)\s+by\s+(\d+(?:\.\d+)?)%",
            text,
            re.IGNORECASE,
        )
    if amp_match:
        result["ap_amp_per_target"] = float(amp_match.group(1)) / 100.0
    return result

def _pp_zero_to_parser(cap_key: str) -> Callable[[str], dict[str, Any]]:

    def parse(text: str) -> dict[str, Any]:
        match = re.search(
            r"\{\{pp\|0\s+to\s+(\d+(?:\.\d+)?)\s+for\s+\d+\|0\s+to\s+(\d+(?:\.\d+)?)",
            text,
        )
        if not match:
            return {}
        return {
            "max_amp": float(match.group(1)) / 100.0,
            cap_key: float(match.group(2)),
        }

    return parse

_parse_lord_dominik = _pp_zero_to_parser("bonus_hp_cap")

_parse_hexoptics_magnification = _pp_zero_to_parser("max_distance")

_parse_horizon_focus = _field_parser(
    amp=_pct(r"increasing\s+your\s+damage\s+dealt\s+to\s+them\s+by\s+(\d+(?:\.\d+)?)%")
)

def _skipper_ratio(side: str) -> float | None:
    expr = re.search(r"\{\{ap\|([^}]+)\}\}", side)
    if not expr:
        return _extract_percentage(side)
    with contextlib.suppress(ValueError):
        return _eval_simple_expr(expr.group(1)) / 100.0
    return None

def _parse_hullbreaker(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    stems = ("base_ad_ratio", "max_hp_ratio")
    for stem, pair in zip(stems, _extract_all_rd_values(text), strict=False):
        for side, raw in zip(("melee", "ranged"), pair, strict=True):
            value = _skipper_ratio(raw)
            if value is not None:
                result[f"{stem}_{side}"] = value
    hits = _count(r"stacking\s+up\s+to\s+(\d+)\s+times")
    result.update(_read(text, hits_required=hits))
    return result

_parse_spear_of_shojin = _field_parser(
    amp_per_stack=_pct(r"(\d+(?:\.\d+)?)%\s+increased\s+damage"),
    max_stacks=_count(r"stacking\s+up\s+to\s+(\d+)\s+times"),
)

_parse_abyssal_mask = _field_parser(
    magic_amp=_pct(r"(\d+(?:\.\d+)?)%\s+increased\s+magic\s+damage")
)

def _parse_actualizer(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}

    amp_match = re.search(
        r"gain\s+(\d+(?:\.\d+)?)%\s+(?:\{\{as\|)?\(?",
        text_resolved,
        re.IGNORECASE,
    )
    if amp_match:
        result["base_amp"] = float(amp_match.group(1)) / 100.0

    per_mana_match = re.search(
        r"(\d+(?:\.\d+)?)%\s+per\s+100\s+'''bonus'''\s+mana",
        text_resolved,
    )
    if per_mana_match:
        result["amp_per_100_bonus_mana"] = float(per_mana_match.group(1)) / 100.0

    duration_match = re.search(
        r"for\s+(\d+(?:\.\d+)?)\s+seconds", text_resolved, re.IGNORECASE
    )
    if duration_match:
        result["mana_made_real_duration"] = float(duration_match.group(1))
    if re.search(r"cost\s+100%\s+more\s+mana", text_resolved, re.IGNORECASE):
        result["mana_cost_multiplier"] = 2.0
    cooldown_match = re.search(
        r"(\d+(?:\.\d+)?)\s+second\s+cooldown", text_resolved, re.IGNORECASE
    )
    if cooldown_match:
        result["mana_made_real_cooldown"] = float(cooldown_match.group(1))
    if re.search(
        r"cooldowns?\s+progress\s+(\d+(?:\.\d+)?)%\s+faster",
        text_resolved,
        re.IGNORECASE,
    ):
        speed_match = re.search(
            r"cooldowns?\s+progress\s+(\d+(?:\.\d+)?)%\s+faster",
            text_resolved,
            re.IGNORECASE,
        )
        if speed_match:
            result["basic_cooldown_progress_multiplier"] = (
                1.0 + float(speed_match.group(1)) / 100.0
            )

    return result

def _parse_eclipse(
    text: str,
    cooldown_field: float | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    rd_pairs = _extract_all_rd_values(text)
    if rd_pairs:
        damage_pair = rd_pairs[0]
        damage_melee = _extract_percentage(damage_pair[0])
        damage_ranged = _extract_percentage(damage_pair[1])
        if damage_melee is not None and damage_ranged is not None:
            result["target_max_hp_ratio_melee"] = damage_melee
            result["target_max_hp_ratio_ranged"] = damage_ranged
    if len(rd_pairs) >= 2:
        shield_pair = _extract_rd_numbers("{{{{rd|{}|{}}}}}".format(*rd_pairs[1]))
        if shield_pair is not None:
            result["shield_melee_base"] = shield_pair[0]
            result["shield_ranged_base"] = shield_pair[1]
    if len(rd_pairs) >= 3:
        ratio_pair = rd_pairs[2]
        ratio_melee = _extract_percentage(ratio_pair[0])
        ratio_ranged = _extract_percentage(ratio_pair[1])
        if ratio_melee is not None and ratio_ranged is not None:
            result["shield_melee_bonus_ad_ratio"] = ratio_melee
            result["shield_ranged_bonus_ad_ratio"] = ratio_ranged
    duration_match = re.search(
        r"grants?.*?shield.*?for\s+(\d+(?:\.\d+)?)\s+seconds",
        _resolve_simple_templates(text),
        re.IGNORECASE | re.DOTALL,
    )
    if duration_match:
        result["shield_duration"] = float(duration_match.group(1))
    if cooldown_field is not None:
        result["cooldown"] = cooldown_field
    return result

def _parse_deaths_dance(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    resolved = _resolve_simple_templates(text)
    deferral = _extract_rd_percentages(text)
    if deferral is not None and "stores" in resolved.lower():
        result["damage_deferral_melee"] = deferral[0]
        result["damage_deferral_ranged"] = deferral[1]
        duration_match = re.search(
            r"over\s+(\d+(?:\.\d+)?)\s+seconds", resolved, re.IGNORECASE
        )
        if duration_match:
            result["damage_deferral_duration"] = float(duration_match.group(1))
    if "remaining stored damage" in resolved.lower():
        window_match = re.search(
            r"within\s+(\d+(?:\.\d+)?)\s+seconds", resolved, re.IGNORECASE
        )
        heal_match = re.search(
            r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+AD", text, re.IGNORECASE
        )
        duration_match = re.search(
            r"over\s+(\d+(?:\.\d+)?)\s+seconds", resolved, re.IGNORECASE
        )
        if window_match:
            result["defy_window"] = float(window_match.group(1))
        if heal_match:
            result["defy_heal_bonus_ad_ratio"] = float(heal_match.group(1)) / 100.0
        if duration_match:
            result["defy_heal_duration"] = float(duration_match.group(1))
    return result

def _parse_bastionbreaker(
    text: str,
    cooldown_field: float | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    all_rds = _extract_all_rd_values(text)

    if len(all_rds) >= 1:
        m = _extract_number(all_rds[0][0])
        r = _extract_number(all_rds[0][1])
        if m is not None and r is not None:
            result["base_melee"] = m
            result["base_ranged"] = r

    if len(all_rds) >= 2:
        m = _extract_number(all_rds[1][0])
        r = _extract_number(all_rds[1][1])
        if m is not None and r is not None:
            result["lethality_ratio_melee"] = m
            result["lethality_ratio_ranged"] = r

    if cooldown_field is not None:
        result["cooldown"] = cooldown_field

    return result

_parse_overlord_tyranny = _field_parser(
    bonus_health_to_ad_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+health")
)

def _parse_overlord_retribution(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    pp_match = re.search(
        r"\{\{pp\|0\s+to\s+\d+(?:\.\d+)?\s+by.*?\|0\s+to\s+(\d+(?:\.\d+)?)\|key=%.*?missing",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if pp_match:
        return {
            "retribution_missing_health_min": 0.0,
            "retribution_missing_health_max": float(pp_match.group(1)) / 100.0,
        }
    match = re.search(
        r"(\d+(?:\.\d+)?)\s+to\s+(\d+(?:\.\d+)?).*?missing.*?health",
        text_resolved,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return {}
    return {
        "retribution_missing_health_min": float(match.group(1)) / 100.0,
        "retribution_missing_health_max": float(match.group(2)) / 100.0,
    }

_parse_mana_to_ap_awe = _field_parser(
    bonus_mana_to_ap_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+mana")
)

_parse_mana_to_health_awe = _field_parser(
    bonus_mana_to_health_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+'''bonus'''\s+mana")
)

def _parse_rabadons_opus(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    amp_match = re.search(
        r"(?:ability\s+power)\}\}\s+by\s+(\d+(?:\.\d+)?)%",
        text,
        re.IGNORECASE,
    )
    if amp_match:
        result["ap_percent_increase"] = float(amp_match.group(1)) / 100.0
    return result

_parse_dawncore_first_light = _field_parser(
    ap_per_mana_regen_unit=_num(r"(\d+(?:\.\d+)?)\s+ability\s+power"),
    mana_regen_threshold_percent=_num(
        r"(\d+(?:\.\d+)?)%\s+'''base'''\s+mana\s+regeneration"
    ),
)

def _parse_bandlepipes_fanfare(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    all_rds = _extract_all_rd_values(text)
    for melee_text, ranged_text in all_rds:
        m = _extract_number(melee_text)
        r = _extract_number(ranged_text)
        if m is not None and r is not None and m > r and m >= 20:
            result["bonus_attack_speed_melee"] = m
            result["bonus_attack_speed_ranged"] = r
            break
    return result

_parse_muramana_awe = _field_parser(
    max_mana_to_ad_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+'''maximum'''\s+mana")
)

def _parse_shojin_dragonforce(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    haste_match = re.search(
        r"(\d+)\s+.*?basic\s+ability\s+haste",
        text_resolved,
        re.IGNORECASE,
    )
    if haste_match:
        result["basic_ability_haste"] = float(haste_match.group(1))
    return result

def _parse_endless_hunger_famine(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    haste_match = re.search(r"\{\{as\|(\d+(?:\.\d+)?)\|ah\}\}", text, re.IGNORECASE)
    if not haste_match:
        haste_match = re.search(
            r"gain\s+(\d+(?:\.\d+)?)\s+.*?ability\s+haste",
            text_resolved,
            re.IGNORECASE,
        )
    if haste_match:
        result["famine_base_ability_haste"] = float(haste_match.group(1))
    rd_pcts = _extract_rd_percentages(text)
    if rd_pcts:
        result["famine_bonus_ad_to_ability_haste_melee"] = rd_pcts[0]
        result["famine_bonus_ad_to_ability_haste_ranged"] = rd_pcts[1]
    return result

_parse_flowing_water_rapids = _field_parser(
    rapids_bonus_ap=_num(r"(\d+)\s+ability\s+power")
)

_parse_steraks_claws = _field_parser(
    base_ad_to_bonus_ad_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+'''base'''\s+AD")
)

_parse_warmogs_vitality = _field_parser(
    item_bonus_health_ratio=_pct(
        r"(?i)(\d+(?:\.\d+)?)%\s+'''bonus'''\s+health\s+'''from items'''"
    )
)

_parse_kaenic_magebane = _field_parser(
    magic_shield_max_health_ratio=_pct(
        r"(?i)(\d+(?:\.\d+)?)%\s+of\s+'''maximum'''\s+health"
    )
)

def _parse_spirit_visage_vitality(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    increase_match = re.search(
        r"(?:shielding|health regeneration).*?by\s+(\d+(?:\.\d+)?)%",
        text_resolved,
        re.IGNORECASE,
    )
    if not increase_match:
        return {}
    return {"shield_received_multiplier": 1.0 + float(increase_match.group(1)) / 100.0}

_parse_plating = _field_parser(basic_damage_multiplier=_field(_remaining, _PERCENT))

def _parse_rock_solid(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    flat_match = re.search(
        r"reduced[^\d]*(\d+(?:\.\d+)?)",
        text_resolved,
        re.IGNORECASE,
    )
    cap_match = re.search(
        r"maximum[^\d]*(\d+(?:\.\d+)?)%",
        text_resolved,
        re.IGNORECASE,
    )
    if not flat_match or not cap_match:
        return {}
    return {
        "basic_damage_flat_reduction": float(flat_match.group(1)),
        "basic_damage_flat_reduction_cap": float(cap_match.group(1)) / 100.0,
    }

_parse_critical_resilience = _field_parser(
    critical_strike_damage_multiplier=_field(_remaining, _PERCENT)
)

def _parse_shieldbow_lifeline(text: str) -> dict[str, Any]:
    threshold_match = re.search(r"below[^\d]*(\d+(?:\.\d+)?)%", text, re.IGNORECASE)
    shield_match = re.search(
        r"\{\{rd\|(\d+(?:\.\d+)?) to (\d+(?:\.\d+)?) for \d+[^}]*"
        r"levels=1;(\d+) to (\d+)",
        text,
        re.IGNORECASE,
    )
    duration_match = re.search(
        r"damage for\s+(\d+(?:\.\d+)?)\s+seconds",
        text,
        re.IGNORECASE,
    )
    if not threshold_match or not shield_match or not duration_match:
        return {}
    return {
        "health_threshold": float(threshold_match.group(1)) / 100.0,
        "shield_base": float(shield_match.group(1)),
        "shield_max": float(shield_match.group(2)),
        "shield_scale_start_level": int(shield_match.group(3)),
        "shield_scale_end_level": int(shield_match.group(4)),
        "duration": float(duration_match.group(1)),
    }

def _parse_stormrazor_bolt(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {"damage_type": "magic"}
    dmg_match = re.search(
        r"(\d+)\s+'''bonus'''\s+magic\s+damage",
        text_resolved,
    )
    if dmg_match:
        result["base"] = float(dmg_match.group(1))
    return result

def _parse_titanic_active(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    all_rds = _extract_all_rd_values(text)
    if len(all_rds) >= 1:
        m = _extract_percentage(all_rds[0][0])
        r = _extract_percentage(all_rds[0][1])
        if m is not None and r is not None:
            result["active_max_hp_ratio_melee"] = m
            result["active_max_hp_ratio_ranged"] = r
    if len(all_rds) >= 2:
        m = _extract_percentage(all_rds[1][0])
        r = _extract_percentage(all_rds[1][1])
        if m is not None and r is not None:
            result["active_secondary_max_hp_ratio_melee"] = m
            result["active_secondary_max_hp_ratio_ranged"] = r
    return result

def _parse_hydra_cleave(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}
    rd_pcts = _extract_rd_percentages(text)
    if rd_pcts:
        result["secondary_ad_ratio_melee"] = rd_pcts[0]
        result["secondary_ad_ratio_ranged"] = rd_pcts[1]

    lifesteal_match = re.search(
        r"life\s*steal.*?(\d+(?:\.\d+)?)%\s*effectiveness",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if lifesteal_match:
        result["lifesteal_effectiveness"] = float(lifesteal_match.group(1)) / 100.0
    return result

_parse_armor_reduction = _field_parser(
    reduction_per_stack=_pct(r"(\d+(?:\.\d+)?)%\s+armor\s+reduction"),
    max_stacks=_count(r"at\s+(\d+)\s+stacks"),
)

_parse_mr_reduction = _field_parser(
    mr_reduction_per_stack=_pct(r"(\d+(?:\.\d+)?)%\s+magic\s+resistance\s+reduction"),
    max_stacks=_count(r"stacking\s+up\s+to\s+(\d+)\s+times"),
)

_parse_execute = _field_parser(
    threshold=_pct(r"(\d+(?:\.\d+)?)%\s+of\s+their\s+'''maximum'''\s+health")
)

_parse_navori = _field_parser(cd_refund_percent=_pct(r"by\s+(\d+(?:\.\d+)?)%"))

_parse_shadowflame = _field_parser(
    crit_multiplier=_pct(
        r"(\d+(?:\.\d+)?)%\}\}\s*damage",
        r"critically?\s+strike.*?for\s+\{\{as\|(\d+(?:\.\d+)?)%",
    ),
    health_threshold=_pct(r"below\s+(\d+(?:\.\d+)?)%\s+'''maximum'''\s+health"),
)

_parse_dead_mans_plate = _field_parser(
    damage_type="physical",
    base=_num(r"\{\{as\|\{\{pp\|0\s+to\s+(\d+(?:\.\d+)?)\s+for"),
    base_ad_ratio=_pct(r"\+\s*\{\{pp\|0\s+to\s+(\d+(?:\.\d+)?)\s+for"),
)

_parse_heartsteel = _field_parser(
    damage_type="physical",
    base=_num(r"\{\{as\|(\d+(?:\.\d+)?)\|physical\s+damage\}\}"),
    max_hp_ratio=_pct(r"\+\s*(\d+(?:\.\d+)?)%\s+'''maximum'''\s+health"),
    permanent_bonus_health_ratio=_pct(
        r"(?is)(?:grant|grants).*?(\d+(?:\.\d+)?)%\s+of\s+that\s+amount"
    ),
    cooldown=_num(r"(\d+)\s+second\s+cooldown"),
)

def _parse_kraken_slayer(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}

    rd_pair = _extract_rd_values(text)
    if rd_pair:
        melee_formula, ranged_formula = rd_pair

        melee_base_match = re.search(r"^(\d+(?:\.\d+)?)", melee_formula.strip())
        if melee_base_match:
            result["base_melee"] = float(melee_base_match.group(1))

        melee_scale = re.search(
            r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)/(\d+(?:\.\d+)?)",
            melee_formula,
        )
        if melee_scale:
            max_val = float(melee_scale.group(1))
            min_val = float(melee_scale.group(2))
            denom = float(melee_scale.group(3))
            result["per_level_melee"] = (max_val - min_val) / denom

        ranged_base_match = re.search(r"^(\d+(?:\.\d+)?)", ranged_formula.strip())
        if ranged_base_match:
            ranged_base = float(ranged_base_match.group(1))
            if "*0.8" in ranged_formula or "* 0.8" in ranged_formula:
                result["base_ranged"] = ranged_base * 0.8
                if "per_level_melee" in result:
                    result["per_level_ranged"] = result["per_level_melee"] * 0.8
            else:
                result["base_ranged"] = ranged_base
                ranged_scale = re.search(
                    r"\((\d+(?:\.\d+)?)\*0\.8-(\d+(?:\.\d+)?)\*0\.8\)/(\d+(?:\.\d+)?)",
                    ranged_formula,
                )
                if ranged_scale:
                    max_r = float(ranged_scale.group(1)) * 0.8
                    min_r = float(ranged_scale.group(2)) * 0.8
                    denom_r = float(ranged_scale.group(3))
                    result["per_level_ranged"] = (max_r - min_r) / denom_r

    levels_match = re.search(r"levels=\d+;(\d+)\s+to\s+(\d+)", text)
    if levels_match:
        result["scaling_start_level"] = int(levels_match.group(1))

    missing_match = re.search(r"\{\{pp\|0\s+to\s+(\d+(?:\.\d+)?)\s+by", text)
    if missing_match:
        result["missing_hp_bonus_max"] = float(missing_match.group(1)) / 100.0

    hits_match = re.search(r"At\s+(\d+)\s+stacks", text)
    if hits_match:
        result["hits_required"] = int(hits_match.group(1)) + 1

    return result

def _parse_hexplate(text: str) -> dict[str, Any]:
    text_resolved = _resolve_simple_templates(text)
    result: dict[str, Any] = {}
    as_match = re.search(
        r"(\{\{rd\|[^{}]*\}\})\s*'''bonus'''\s+attack\s+speed", text_resolved
    )
    split = _extract_rd_numbers(as_match.group(1)) if as_match else None
    if split:
        result["bonus_attack_speed_melee"], result["bonus_attack_speed_ranged"] = split
    result.update(
        _read(
            text_resolved, duration=_num(_FOR_SECONDS), cooldown=_num(_SECOND_COOLDOWN)
        )
    )
    return result

_parse_fiendhunter = _field_parser(
    bonus_attack_speed_percent=_num(_BONUS_ATTACK_SPEED),
    empowered_auto_count=_count(r"next\s+(\d+)\s+basic\s+attacks"),
    reduced_crit_ratio=_pct(_TOTAL_CRIT_DAMAGE),
    natural_crit_true_damage_ratio=_pct(
        r"equal\s+to\s+(\d+(?:\.\d+)?)%\s+of\s+the\s+triggering"
    ),
    duration=_num(_WITHIN_SECONDS),
)

def _parse_guinsoo_phantom(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    text_resolved = _resolve_simple_templates(text)

    stack_match = re.search(
        r"stacking\s+up\s+to\s+(\d+)\s+times",
        text_resolved,
    )
    if stack_match:
        max_stacks = int(stack_match.group(1))
        result["stacking_autos"] = max_stacks + 1

    as_match = re.search(
        r"(\d+(?:\.\d+)?)%.*?bonus.*?attack speed.*?for\s+(\d+(?:\.\d+)?)\s+seconds",
        text_resolved,
    )
    if as_match:
        result["seething_attack_speed_per_stack"] = float(as_match.group(1)) / 100.0
        result["seething_duration"] = float(as_match.group(2))
    total_match = re.search(
        r"stacking\s+up\s+to\s+(\d+)\s+times\s+for\s+a\s+total\s+of.*?(\d+(?:\.\d+)?)%",
        text_resolved,
    )
    if total_match:
        result["seething_max_stacks"] = int(total_match.group(1))

    phantom_match = re.search(
        r"''Phantom''\s+stack.*?up\s+to\s+(\d+)\s+stacks.*?"
        r"At\s+(\d+)\s+''Phantom''",
        text_resolved,
        re.DOTALL,
    )
    if phantom_match:
        phantom_needed = int(phantom_match.group(2))
        result["phantom_interval"] = phantom_needed + 1
    phantom_duration = re.search(
        r"Phantom.*?stacks?\s+for\s+(\d+(?:\.\d+)?)\s+seconds",
        text_resolved,
        re.DOTALL,
    )
    if phantom_duration:
        result["phantom_duration"] = float(phantom_duration.group(1))
    required_match = re.search(
        r"At\s+(\d+)\s+''Phantom''",
        text_resolved,
    )
    if required_match:
        result["phantom_stacks_required"] = int(required_match.group(1))

    return result

_parse_sundered_sky = _field_parser(
    reduced_crit_ratio=_pct(_TOTAL_CRIT_DAMAGE), cooldown=_num(_SECOND_COOLDOWN)
)

def _parse_voltaic_firmament(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {"damage_type": "physical"}

    for melee_txt, ranged_txt in _extract_all_rd_values(text):
        m_match = re.search(r"(\d+(?:\.\d+)?)%", melee_txt)
        r_match = re.search(r"(\d+(?:\.\d+)?)%", ranged_txt)
        if m_match and r_match:
            result["current_hp_ratio_melee"] = float(m_match.group(1)) / 100.0
            result["current_hp_ratio_ranged"] = float(r_match.group(1)) / 100.0
            break
        m_flat = re.search(r"(\d+(?:\.\d+)?)", melee_txt)
        r_flat = re.search(r"(\d+(?:\.\d+)?)", ranged_txt)
        if m_flat and r_flat:
            result["temporary_lethality_melee"] = float(m_flat.group(1))
            result["temporary_lethality_ranged"] = float(r_flat.group(1))

    duration_match = re.search(
        r"grants?.*?lethality.*?for\s+(\d+(?:\.\d+)?)\s+seconds",
        _resolve_simple_templates(text),
        re.DOTALL,
    )
    if duration_match:
        result["temporary_lethality_duration"] = float(duration_match.group(1))

    cap_match = re.search(r"capped\s+at\s+(\d+(?:\.\d+)?)", text)
    if cap_match:
        result["damage_cap"] = float(cap_match.group(1))

    return result

_parse_unending_despair = _field_parser(
    damage_type="magic",
    interval=_num(r"[Ee]very\s+(\d+(?:\.\d+)?)\s+seconds"),
    range_units=_num(r"(?i)within\s+.*?(\d+(?:\.\d+)?)\s+units"),
    bonus_hp_ratio=_pct(r"(\d+(?:\.\d+)?)%\s+of\s+your\s+'''bonus'''\s+health"),
    self_heal_post_mitigation_multiplier=_pct(
        r"(?i)heal\}\}\s+yourself\s+equal\s+to\s+"
        r"(\d+(?:\.\d+)?)%\s+of\s+the\s+\{\{tt\|post-mitigation"
    ),
)

_parse_yun_tal_flurry = _field_parser(
    bonus_attack_speed_percent=_num(_BONUS_ATTACK_SPEED),
    duration=_num(_FOR_SECONDS),
    cooldown=_num(_SECOND_COOLDOWN),
    attack_refund_base=_num(
        r"(?i)(?:attacks\s+reduce(?:\s+this\s+cooldown)?\s+by|reduced\s+by)\s+"
        r"(\d+(?:\.\d+)?)\s+second"
    ),
    attack_refund_crit=_num(
        r"(?is)(?:increased\s+to\s+|and\s+)(\d+(?:\.\d+)?)\s+seconds?\s+"
        r"(?:for\s+Critical\s+Strikes|if\s+the\s+attack\s+.*?critically\s+strikes)"
    ),
)

def _parse_yun_tal_crit_stacks(text: str) -> dict[str, Any]:
    resolved = _resolve_simple_templates(text)
    ratio = re.search(r"rd\|([0-9.]+)%\|([0-9.]+)%", resolved)
    stacks = re.search(r"stacking\s+up\s+to.*?rd\|(\d+)\|(\d+)", resolved)
    cap = re.search(r"capped\s+at.*?(\d+(?:\.\d+)?)%\s+critical", resolved)
    if not ratio or not stacks or not cap:
        return {}
    return {
        "crit_chance_per_stack_melee": float(ratio.group(1)) / 100.0,
        "crit_chance_per_stack_ranged": float(ratio.group(2)) / 100.0,
        "crit_stack_max_melee": int(stacks.group(1)),
        "crit_stack_max_ranged": int(stacks.group(2)),
        "crit_chance_cap": float(cap.group(1)) / 100.0,
    }

_NAME_ALIASES: dict[str, str] = {
}
_REVERSE_ALIASES: dict[str, str] = {v: k for k, v in _NAME_ALIASES.items()}

_ITEM_PARSE_CONFIG: dict[str, list[tuple]] = {
    "Nashor's Tooth": [("passive", "Icathian Bite", _parse_simple_on_hit, {})],
    "Recurve Bow": [("passive", "Sting", _parse_simple_on_hit, {})],
    "Blade of the Ruined King": [
        ("passive", "Mist's Edge", _parse_current_hp_on_hit, {})
    ],
    "Wit's End": [("passive", "Fray", _parse_simple_on_hit, {})],
    "Terminus": [
        ("passive", "Shadow", _parse_simple_on_hit, {}),
        ("passive", "Juxtaposition", _parse_terminus_pen, {}),
    ],
    "Titanic Hydra": [
        ("passive", "Cleave", _parse_max_hp_on_hit, {}),
        ("active", "Titanic Crescent", _parse_titanic_active, {}),
    ],
    "Profane Hydra": [
        ("passive", "Cleave", _parse_hydra_cleave, {}),
        ("active", "Heretical Cleave", _parse_hydra_active, {}),
    ],
    "Ravenous Hydra": [
        ("passive", "Cleave", _parse_hydra_cleave, {}),
        ("active", "Ravenous Crescent", _parse_hydra_active, {}),
    ],
    "Tiamat": [
        ("passive", "Cleave", _parse_hydra_cleave, {}),
        ("active", "Crescent", _parse_hydra_active, {}),
    ],
    "Stridebreaker": [
        ("passive", "Cleave", _parse_hydra_cleave, {}),
        ("active", "Breaking Shockwave", _parse_hydra_active, {}),
    ],
    "Guinsoo's Rageblade": [
        ("passive", "Wrath", _parse_simple_on_hit, {}),
        ("passive", "Seething Strike", _parse_guinsoo_phantom, {}),
    ],
    "Muramana": [
        ("passive", "Shock", _parse_mana_on_hit, {}),
        ("passive", "Awe", _parse_muramana_awe, {}),
    ],
    "Endless Hunger": [
        ("passive", "Famine", _parse_endless_hunger_famine, {}),
        ("passive", "Feast", _parse_endless_hunger_feast, {}),
    ],
    "Sheen": [("passive", "Spellblade", _parse_spellblade, {})],
    "Trinity Force": [("passive", "Spellblade", _parse_spellblade, {})],
    "Lich Bane": [("passive", "Spellblade", _parse_lich_bane_spellblade, {})],
    "Essence Reaver": [("passive", "Spellblade", _parse_essence_reaver_spellblade, {})],
    "Iceborn Gauntlet": [("passive", "Spellblade", _parse_spellblade, {})],
    "Bloodsong": [("passive", "Spellblade", _parse_bloodsong_spellblade, {})],
    "Dusk and Dawn": [("passive", "Spellblade", _parse_dusk_dawn_spellblade, {})],
    "Liandry's Torment": [
        ("passive", "Torment", _parse_burn_max_hp, {}),
        (
            "passive",
            "Suffering",
            _parse_damage_amp_per_second,
            {"key_prefix": "damage_"},
        ),
    ],
    "Blackfire Torch": [
        ("passive", "Baleful Blaze", _parse_burn_flat_ap, {}),
        ("passive", "Blackfire", _parse_blackfire_amp, {}),
    ],
    "Fated Ashes": [("passive", "Inflame", _parse_burn_flat_ap, {})],
    "Sunfire Aegis": [("passive", "Immolate", _parse_immolate, {})],
    "Hollow Radiance": [("passive", "Immolate", _parse_immolate, {})],
    "Bami's Cinder": [("passive", "Immolate", _parse_immolate, {})],
    "Luden's Echo": [("passive", "Echo", _parse_luden, {"use_cooldown_field": True})],
    "Statikk Shiv": [
        ("passive", "Electroshock", _parse_statikk_shiv, {}),
        ("passive", "Electrospark", _parse_statikk_shiv, {}),
    ],
    "Runaan's Hurricane": [
        ("passive", "Wind's Fury", _parse_runaan_winds_fury, {}),
    ],
    "Stormsurge": [
        ("passive", "Squall", _parse_proc_flat_ap, {}),
        ("passive", "Stormraider", _parse_stormsurge_trigger, {}),
    ],
    "Zaz'Zak's Realmspike": [
        ("passive", "Void Explosion", _parse_zazzak, {"use_cooldown_field": True})
    ],
    "Hextech Alternator": [
        ("passive", "Revved", _parse_proc_flat, {"use_cooldown_field": True})
    ],
    "Scout's Slingshot": [("passive", "Bullseye", _parse_bullseye, {})],
    "Malignance": [
        ("passive", "Scorn", _parse_ultimate_haste, {}),
        ("passive", "Hatefog", _parse_malignance, {}),
    ],
    "Hextech Rocketbelt": [("active", "Supersonic", _parse_active_flat_ap, {})],
    "Hextech Gunblade": [("active", "Lightning Bolt", _parse_gunblade_active, {})],
    "Riftmaker": [
        ("passive", "Void Corruption", _parse_damage_amp_per_second, {}),
        ("passive", "Void Infusion", _parse_bonus_health_to_ap, {}),
    ],
    "Hubris": [("passive", "Eminence", _parse_hubris_eminence, {})],
    "Axiom Arc": [("passive", "Flux", _parse_axiom_flux, {})],
    "Haunting Guise": [("passive", "Madness", _parse_damage_amp_per_second, {})],
    "Lord Dominik's Regards": [("passive", "Giant Slayer", _parse_lord_dominik, {})],
    "Spear of Shojin": [
        ("passive", "Focused Will", _parse_spear_of_shojin, {}),
        ("passive", "Dragonforce", _parse_shojin_dragonforce, {}),
    ],
    "Abyssal Mask": [("passive", "Unmake", _parse_abyssal_mask, {})],
    "Actualizer": [("active", "Mana Made Real", _parse_actualizer, {})],
    "Hexoptics C44": [("passive", "Magnification", _parse_hexoptics_magnification, {})],
    "Horizon Focus": [("passive", "Hypershot", _parse_horizon_focus, {})],
    "Experimental Hexplate": [
        ("passive", "Hexcharged", _parse_ultimate_haste, {}),
        ("passive", "Overdrive", _parse_hexplate, {}),
    ],
    "Fiendhunter Bolts": [
        ("passive", "Night Vigil", _parse_ultimate_haste, {}),
        ("passive", "Opening Barrage", _parse_fiendhunter, {}),
    ],
    "Zeke's Convergence": [
        ("passive", "Cryocombustion", _parse_ultimate_haste, {}),
        ("passive", "Frostfire Tempest", _parse_zeke_frostfire, {}),
    ],
    "Eclipse": [
        ("passive", "Ever Rising Moon", _parse_eclipse, {"use_cooldown_field": True})
    ],
    "Death's Dance": [
        ("passive", "Ignore Pain", _parse_deaths_dance, {}),
        ("passive", "Defy", _parse_deaths_dance, {}),
    ],
    "Bastionbreaker": [
        (
            "passive",
            "Shaped Charge",
            _parse_bastionbreaker,
            {"use_cooldown_field": True},
        )
    ],
    "Black Cleaver": [("passive", "Carve", _parse_armor_reduction, {})],
    "Bloodletter's Curse": [("passive", "Vile Decay", _parse_mr_reduction, {})],
    "The Collector": [("passive", "Death", _parse_execute, {})],
    "Infinity Edge": [],
    "Navori Flickerblade": [("passive", "Transcendence", _parse_navori, {})],
    "Shadowflame": [("passive", "Cinderbloom", _parse_shadowflame, {})],
    "Overlord's Bloodmail": [
        ("passive", "Tyranny", _parse_overlord_tyranny, {}),
        ("passive", "Retribution", _parse_overlord_retribution, {}),
    ],
    "Seraph's Embrace": [("passive", "Awe", _parse_mana_to_ap_awe, {})],
    "Archangel's Staff": [
        ("passive", "Awe", _parse_mana_to_ap_awe, {}),
        ("passive", "Manaflow", _parse_manaflow, {}),
        ("passive", "None", _parse_manaflow_transform, {}),
    ],
    "Manamune": [
        ("passive", "Awe", _parse_muramana_awe, {}),
        ("passive", "Manaflow", _parse_manaflow, {}),
        ("passive", "None", _parse_manaflow_transform, {}),
    ],
    "Fimbulwinter": [("passive", "Awe", _parse_mana_to_health_awe, {})],
    "Winter's Approach": [
        ("passive", "Awe", _parse_mana_to_health_awe, {}),
        ("passive", "Manaflow", _parse_manaflow, {}),
        ("passive", "None", _parse_manaflow_transform, {}),
    ],
    "Whispering Circlet": [
        ("passive", "Harmony", _parse_harmony, {}),
        ("passive", "Manaflow", _parse_manaflow, {}),
        ("passive", "None", _parse_manaflow_transform, {}),
    ],
    "Rod of Ages": [
        ("passive", "Timeless", _parse_rod_timeless, {}),
    ],
    "Rabadon's Deathcap": [("passive", "Magical Opus", _parse_rabadons_opus, {})],
    "Dawncore": [("passive", "First Light", _parse_dawncore_first_light, {})],
    "Bandlepipes": [("passive", "Fanfare", _parse_bandlepipes_fanfare, {})],
    "Swiftmarch": [("passive", "Noxian Fervor", _parse_swiftmarch_fervor, {})],
    "Staff of Flowing Water": [("passive", "Rapids", _parse_flowing_water_rapids, {})],
    "Sterak's Gage": [("passive", "The Claws that Catch", _parse_steraks_claws, {})],
    "Warmog's Armor": [("passive", "Warmog's Vitality", _parse_warmogs_vitality, {})],
    "Kaenic Rookern": [("passive", "Magebane", _parse_kaenic_magebane, {})],
    "Spirit Visage": [
        ("passive", "Boundless Vitality", _parse_spirit_visage_vitality, {})
    ],
    "Plated Steelcaps": [("passive", "Plating", _parse_plating, {})],
    "Warden's Mail": [("passive", "Rock Solid", _parse_rock_solid, {})],
    "Randuin's Omen": [("passive", "Resilience", _parse_critical_resilience, {})],
    "Immortal Shieldbow": [("passive", "Lifeline", _parse_shieldbow_lifeline, {})],
    "Rapid Firecannon": [("passive", "Sharpshooter", _parse_simple_on_hit, {})],
    "Stormrazor": [("passive", "Bolt", _parse_stormrazor_bolt, {})],
    "Voltaic Cyclosword": [("passive", "Firmament", _parse_voltaic_firmament, {})],
    "Sundered Sky": [("passive", "Lightshield Strike", _parse_sundered_sky, {})],
    "Unending Despair": [("passive", "Anguish", _parse_unending_despair, {})],
    "Yun Tal Wildarrows": [
        ("passive", "Practice Makes Lethal", _parse_yun_tal_crit_stacks, {}),
        ("passive", "Flurry", _parse_yun_tal_flurry, {}),
    ],
    "Bramble Vest": [("passive", "Thorns", _parse_thorns, {})],
    "Thornmail": [("passive", "Thorns", _parse_thorns, {})],
    "Dead Man's Plate": [("passive", "Shipwrecker", _parse_dead_mans_plate, {})],
    "Heartsteel": [("passive", "Colossal Consumption", _parse_heartsteel, {})],
    "Kraken Slayer": [("passive", "Bring It Down", _parse_kraken_slayer, {})],
    "Hullbreaker": [("passive", "Skipper", _parse_hullbreaker, {})],
}

def _find_item_data_by_name(
    items_data: Mapping[str, Any],
    item_name: str,
) -> dict[str, Any] | None:
    json_name = _REVERSE_ALIASES.get(item_name, item_name)
    for item_data in items_data.values():
        if item_data.get("name", "").lower() == json_name.lower():
            return item_data
    return None

def parse_item_effect(
    item_name: str,
    items_data: dict[str, Any],
) -> dict[str, Any] | None:
    config = _ITEM_PARSE_CONFIG.get(item_name)
    if config is None:
        return None

    item_data = _find_item_data_by_name(items_data, item_name)
    if not item_data:
        logger.debug("Item '%s' not found in JSON data", item_name)
        return None

    merged: dict[str, Any] = {}

    for source, entry_name, parser_func, extra in config:
        text = _get_effect_text(item_data, source, entry_name)
        if text is None:
            logger.debug(
                "No %s '%s' found for item '%s'",
                source,
                entry_name,
                item_name,
            )
            continue

        kwargs: dict[str, Any] = {}
        if extra.get("use_cooldown_field"):
            kwargs["cooldown_field"] = _get_cooldown_field(
                item_data,
                source,
                entry_name,
            )
        if "key_prefix" in extra:
            kwargs["key_prefix"] = extra["key_prefix"]

        parsed = parser_func(text, **kwargs) if kwargs else parser_func(text)

        merged.update(parsed)

    stats = item_data.get("stats", {})
    crit_dmg = stats.get("criticalStrikeDamage", {})
    if crit_dmg.get("percent", 0) > 0:
        merged["bonus_crit_damage"] = crit_dmg["percent"] / 100.0

    return merged or None

def parse_all_item_effects(
    items_data: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for item_name in _ITEM_PARSE_CONFIG:
        parsed = parse_item_effect(item_name, items_data)
        if not parsed:
            raise KeyError(
                f"{item_name}: configured in _ITEM_PARSE_CONFIG but parsed no "
                "effect values — check the cached item entry and its parsers"
            )
        results[item_name] = parsed
    return results
