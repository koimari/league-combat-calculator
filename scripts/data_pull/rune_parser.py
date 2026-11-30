import ast
import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

_PARAM_LINE = re.compile(r"^\|(\w+)\s*=\s?(.*)$")
_PP_TEMPLATE = re.compile(r"\{\{pp\|([^{}]+)\}\}")
_RD_TEMPLATE = re.compile(r"\{\{rd\|([^{}]+)\}\}")
_AS_RATIO = re.compile(
    r"\{\{as\|\(\+\s*([\d.]+)%\s*(?:('''bonus'''|bonus)\s*)?"
    r"(?:of your\s*)?(AD|AP)\)"
)
_AS_RATIO_PAIR = re.compile(
    r"\{\{as\|\(\+\s*\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}\s*"
    r"(?:('''bonus'''|bonus)\s*)?(AD|AP)\)"
)
_AS_QUANTITY_RATIO_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (
        "bonus_health_ratio",
        re.compile(
            r"\{\{as\|\(\+\s*([\d.]+)%\s*(?:of your\s*)?"
            r"(?:'''bonus'''|bonus)\s+health\)"
        ),
    ),
    (
        "shield_amount_ratio",
        re.compile(r"\{\{as\|\(\+\s*([\d.]+)%\s*shield amount\)"),
    ),
    (
        "max_health_heal_ratio",
        re.compile(
            r"\{\{tip\|heals\}\} you for "
            r"\{\{as\|([\d.]+)% of your '''maximum''' health\}\}"
        ),
    ),
    (
        "missing_health_heal_ratio",
        re.compile(r"\{\{as\|\(\+\s*([\d.]+)% of your '''missing''' health\)"),
    ),
)
_BONUS_RESISTANCE_RATIO = re.compile(
    r"\{\{as\|\(\+\s*([\d.]+)%\s*(?:'''bonus'''|bonus)\s+" r"(armor|magic resistance)\)"
)
_FLAT_RESISTANCE = re.compile(r"\{\{as\|([\d.]+)\|(armor|mr)\}\}")
_PAYOUT_DELAY = re.compile(r"after a ([\d.]+)-second delay")
_STACK_RULE = re.compile(r"Applying (\d+) stacks? to a target within a ([\d.]+) second")
_STACK_DURATION = re.compile(r"apply a \{\{tip\|stacks?\}\} for ([\d.]+) seconds")
_MAX_STACKS = re.compile(r"stacking (?:the effect )?up to (\d+) times")
_DAMAGE_AMP = re.compile(r"([\d.]+)% increased damage against champions")
_BONUS_TRUE_DAMAGE = re.compile(r"\{\{as\|([\d.]+)%\s*'''bonus'''\s*true damage\}\}")
_FLAT_GOLD = re.compile(r"\{\{g\|([\d.]+)\}\}")
_FLAT_STAT_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (
        "attack_speed_percent",
        re.compile(r"\{\{as\|([\d.]+)% '''bonus''' attack speed\}\}"),
    ),
    (
        "move_speed_percent",
        re.compile(r"\{\{as\|([\d.]+)% '''bonus(?: total)?''' movement speed\}\}"),
    ),
    ("bonus_health", re.compile(r"\{\{as\|([\d.]+) '''bonus''' health\}\}")),
    ("ability_haste", re.compile(r"([\d.]+) (?:\[\[ability haste\]\]|ability haste)")),
    (
        "summoner_spell_haste",
        re.compile(
            r"([\d.]+) "
            r"\[\[ability haste#Increasing summoner spell haste\|"
            r"summoner spell haste\]\]"
        ),
    ),
    (
        "item_haste",
        re.compile(
            r"([\d.]+) " r"\[\[ability haste#Increasing item haste\|item haste\]\]"
        ),
    ),
)
_PER_STACK_TAIL = r" per ''\w[^']*'' \{\{tip\|stack\}\}"
_ATTACK_SPEED_PER_STACK = re.compile(
    r"\{\{as\|([\d.]+)%\|attack speed\}\} \(\+ \{\{as\|([\d.]+)%\|attack speed\}\}"
    + _PER_STACK_TAIL
)
_PER_STACK_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (
        "basic_ability_haste_per_stack",
        re.compile(r"\{\{as\|([\d.]+) basic ability haste\}\}" + _PER_STACK_TAIL),
    ),
    (
        "life_steal_percent_per_stack",
        re.compile(r"\{\{fd\|([\d.]+)% life steal\}\}+" + _PER_STACK_TAIL),
    ),
)
_ULTIMATE_HASTE_PER_STACK = re.compile(
    r"Gain ([\d.]+) \(\+ ([\d.]+) per ''\w[^']*'' \[\[stack\]\]\) "
    r"\[\[ultimate haste\]\], up to ([\d.]+) at (\d+) stacks"
)
_STACK_CEILING = re.compile(r"stacks for every \d+ points earned, up to (\d+):")
_GRASP_DAMAGE_RATIO = re.compile(
    r"bonus''' magic damage\}\} equal to \{\{as\|"
    r"\{\{rd\|\{\{fd\|([\d.]+)\}\}%\|\{\{fd\|([\d.]+)\}\}%\}\}"
    r".*?maximum.*?health",
    re.DOTALL,
)
_GRASP_HEAL_RATIO = re.compile(
    r"heal\}\} you for \{\{as\|\(\+\s*"
    r"\{\{rd\|\{\{fd\|([\d.]+)\}\}%\|\{\{fd\|([\d.]+)\}\}%\}\}"
    r".*?maximum.*?health",
    re.DOTALL,
)
_GRASP_PERMANENT_HEALTH = re.compile(
    r"permanently grant you \{\{as\|\{\{rd\|([\d.]+)\|([\d.]+)\}\}"
    r"\s+'''bonus''' health"
)
_GRASP_COMBAT_STACKS = re.compile(
    r"generates? 1 .*? every (?:([\d.]+) )?seconds? for the next ([\d.]+) seconds?"
)
_GRASP_READY_WINDOW = re.compile(
    r"your next .*?basic attack.*?within ([\d.]+) seconds against an enemy .*?champion",
    re.DOTALL,
)
_GRASP_NAME = "Grasp of the Undying"
_DARK_HARVEST_NAME = "Dark Harvest"
_HAIL_ATTACK_SPEED = re.compile(
    r"gain \{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}" r".*?bonus''' attack speed",
    re.DOTALL,
)
_HAIL_INITIAL_STACKS = re.compile(
    r"gain (\d+) stacks? of the effect for ([\d.]+) seconds"
)
_HAIL_RESET_STACK_LIMIT = re.compile(
    r"generate an additional stack .*? up to (\d+) times",
    re.DOTALL,
)
_LETHAL_TEMPO_ATTACK_SPEED = re.compile(
    r"gain \{\{as\|\{\{rd\|([\d.]+)%\|\{\{ap\|([\d.]+)\*([\d.]+)\}\}%\}\}"
    r".*?bonus''' attack speed",
    re.DOTALL | re.IGNORECASE,
)
_LETHAL_TEMPO_BOLT_DAMAGE = re.compile(
    r"deals them \{\{rd\|([^|]+)\|([^|]+)\|pp=true\}\}",
    re.DOTALL,
)
_LETHAL_TEMPO_DAMAGE_AMP = re.compile(
    r"\{\{rd\|([\d.]+)%\|\{\{fd\|([\d.]+)" r"(?:\{\{recurring\|(\d)\}\})?%\}\}\}\} per",
    re.DOTALL,
)
_LETHAL_TEMPO_STACK_DURATION = re.compile(
    r"grant a .*?stack.*?for ([\d.]+) seconds", re.DOTALL | re.IGNORECASE
)
_LETHAL_TEMPO_EXPIRY_STEP = re.compile(
    r"expire one by one every \{\{fd\|([\d.]+)\}\} seconds",
    re.IGNORECASE,
)
_GLACIAL_RAY_COUNT = re.compile(
    r"will cause (\d+) glacial rays to emanate",
    re.IGNORECASE,
)
_GLACIAL_ZONE = re.compile(
    r"creating icy zones with a ([\d.]+) unit radius that last for "
    r"([\d.]+) \(\+ ([\d.]+)% of the",
    re.IGNORECASE,
)
_GLACIAL_ZONE_WIDTH = re.compile(
    r"icy zones, which have a width of ([\d.]+) units",
    re.IGNORECASE,
)
_GLACIAL_SLOW_BASE = re.compile(r"slowed\}\} by ([\d.]+)%", re.IGNORECASE)
_GLACIAL_SLOW_BONUS_AD = re.compile(
    r"\(\+ ([\d.]+)% per 100 (?:'''bonus'''|bonus) AD\)",
    re.IGNORECASE,
)
_GLACIAL_SLOW_AP = re.compile(
    r"\(\+ ([\d.]+)% per 100 AP\)",
    re.IGNORECASE,
)
_GLACIAL_SLOW_HEAL_SHIELD = re.compile(
    r"\(\+ ([\d.]+)% per 10% heal and shield power\)",
    re.IGNORECASE,
)
_GLACIAL_DAMAGE_REDUCTION = re.compile(
    r"damage reduced by ([\d.]+)% against your allies",
    re.IGNORECASE,
)
_STORMRAIDER_TRIGGER = re.compile(
    r"equal to \{\{as\|([\d.]+)% of their .*?maximum.*?health\}\}"
    r" within ([\d.]+) seconds",
    re.IGNORECASE,
)
_STORMRAIDER_DURATION = re.compile(
    r"grants you .*?for ([\d.]+) seconds",
    re.IGNORECASE | re.DOTALL,
)
_STORMRAIDER_MOVE_SPEED = re.compile(
    r"\{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}" r" .*?movement speed\}\}",
    re.IGNORECASE | re.DOTALL,
)
_STORMRAIDER_SLOW_RESIST = re.compile(
    r"and ([\d.]+)% \{\{tip\|slow resist\}\}",
    re.IGNORECASE,
)
_FLEET_HEAL_BASE = re.compile(
    r"\{\{rd\|([^|]+)\|([^|]+)\|color=heal",
    re.IGNORECASE,
)
_FLEET_HEAL_SCALING = re.compile(
    r"\(\+\s*\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}" r"\s*(?:'''bonus'''\s*)?(AD|AP)\)",
    re.IGNORECASE,
)
_FLEET_MOVE_SPEED = re.compile(
    r"\{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}\|ms\}\}",
    re.IGNORECASE,
)
_FLEET_MOVE_DURATION = re.compile(
    r"movement speed\}\}\}\}\s+for\s+([\d.]+)\s+second",
    re.IGNORECASE,
)
_FLEET_MINION_EFFECTIVENESS = re.compile(
    r"Against .*?healing is ([\d.]+)% effective", re.IGNORECASE | re.DOTALL
)
_FLEET_CHARGE_CAP = re.compile(r"Charges'', up to ([\d.]+)", re.IGNORECASE)
_CONQUEROR_ADAPTIVE = re.compile(
    r"\{\{adaptive\|([^|{}]+)\|([^{}]+)\}\}", re.IGNORECASE
)
_CONQUEROR_HEAL_RATIO = re.compile(
    r"at which you also .*?heal\}\} for \{\{rd\|([\d.]+)%\|([\d.]+)%\}\}",
    re.IGNORECASE | re.DOTALL,
)
_CONQUEROR_STACK_DURATION = re.compile(
    r"Conqueror.*?lasting for ([\d.]+) seconds", re.IGNORECASE | re.DOTALL
)
_CONQUEROR_CAST_INSTANCE_INTERVAL = re.compile(
    r"once every (?:\{\{fd\|)?([\d.]+)(?:\}\})? seconds per "
    r"(?:\{\{tip\|)?cast instance(?:\}\})?",
    re.IGNORECASE,
)
_CONQUEROR_STACKS_PER_APPLICATION = re.compile(r"Gain (\d+) stacks? for", re.IGNORECASE)
_DEATHFIRE_RATIO = re.compile(
    r"\{\{ap\|([^|{}]+)(?:\|[^{}]+)?\}\}%\s*" r"(?:'''bonus'''\s*)?(AD|AP)",
    re.IGNORECASE,
)
_DEATHFIRE_TICK = re.compile(
    r"every (?:\{\{fd\|)?([\d.]+)(?:\}\})? seconds", re.IGNORECASE
)
_DEATHFIRE_DURATION = re.compile(
    r"\{\{tip\|([^|{}]+)(?:\|[^{}]+)?\}\}:\s*([\d.]+) seconds?",
    re.IGNORECASE,
)
_DEATHFIRE_AMP_DELAY = re.compile(
    r"burn has lingered on a target for ([\d.]+) seconds", re.IGNORECASE
)
_DEATHFIRE_AMP_RATIO = re.compile(r"increased\{\{ft\|by ([\d.]+)%", re.IGNORECASE)
_FLAT_BONUS_ARMOR = re.compile(
    r"([\d.]+)\s*(?:\}\})?\s*'''bonus'''\s+armor", re.IGNORECASE
)
_FLAT_BONUS_MR = re.compile(
    r"([\d.]+)\s*(?:\}\})?\s*'''bonus'''\s+magic resistance", re.IGNORECASE
)
_FLAT_BONUS_MOVE_SPEED = re.compile(
    r"([\d.]+)\s*(?:\}\})?\s*'''bonus'''\s+movement speed", re.IGNORECASE
)
_MAX_MANA_PER_STACK = re.compile(r"'''maximum'''\s+mana by\s+([\d.]+)", re.IGNORECASE)
_MAX_MANA_CAP = re.compile(r"up to\s*\{\{as\|([\d.]+)\s*mana\}\}", re.IGNORECASE)
_MAX_HEALTH_PER_CONSUMABLE = re.compile(
    r"'''maximum''' health[}\s]*by \{\{as\|([\d.]+)", re.IGNORECASE
)
_MISSING_HEALTH_REGEN_RATIO = re.compile(
    r"\{\{as\|([\d.]+)% of your '''missing''' health\}\}", re.IGNORECASE
)
_MISSING_HEALTH_REGEN_DURATION = re.compile(
    r"'''missing''' health\}\} over ([\d.]+)\s*seconds", re.IGNORECASE
)
_INCOMING_HITS_REDUCED = re.compile(
    r"the next (\d+) spells or attacks you receive", re.IGNORECASE
)
_INCOMING_REDUCTION_WINDOW = re.compile(
    r"activate ''[^']+'' for \{\{fd\|([\d.]+)\}\} seconds", re.IGNORECASE
)
_CONSUMABLE_DELIVERY_TIMES = re.compile(r"\{\{sbc\|\d+:\d\d\}\}")
_TOTAL_RESIST_PERCENT = re.compile(
    r"'''total'''\s+armor\}\}\s+and\s+\{\{as\|'''total'''\s+magic resistance\}\}"
    r"\s+are increased by\s+([\d.]+)%",
    re.IGNORECASE,
)
_HEAL_AND_SHIELD_POWER = re.compile(
    r"([\d.]+)%\s*\[\[Heal and shield power\]\]", re.IGNORECASE
)
_LOW_HEALTH_RECOVERY_AMP = re.compile(
    r"increased by ([\d.]+)% on targets", re.IGNORECASE
)
_LOW_HEALTH_RECOVERY_GATE = re.compile(
    r"below ([\d.]+)% of their '''maximum''' health", re.IGNORECASE
)
_BUFF_WINDOW = re.compile(r"for ([\d.]+) seconds, causing")
_PROC_DELAY = re.compile(r"\{\{fd\|([\d.]+)\}\}-second delay")
_POUNCE_DELAY = re.compile(r"over \{\{fd\|([\d.]+)\}\} seconds, dealing")
_LANDING_DELAY = re.compile(r"lands after \{\{rutngt\|([\d.]+)\}\}")
_TICK_INTERVAL = re.compile(r"every \{\{fd\|([\d.]+)\}\} seconds")
_AFTER_DELAY = re.compile(r"damage(?:\}\})? after ([\d.]+) seconds?")
_CONDITIONAL_DAMAGE_AMP = re.compile(
    r"(?P<ratio>[\d.]+)% increased damage to champions (?P<subject>while )?"
    r"(?P<side>above|below) \{\{as\|(?P<health>[\d.]+)% '''maximum''' health\}\}"
)
_ESCALATED_DAMAGE_AMP = re.compile(
    r"up to (?P<ratio>[\d.]+)% increased damage (?:to champions )?"
    r"(?P<subject>while )?(?P<side>above|below) "
    r"\{\{as\|(?P<health>[\d.]+)% '''maximum''' health\}\}"
)
_SELF_HEALTH_GATE = re.compile(
    r"while (above|below) \{\{as\|([\d.]+)% of your '''maximum''' health\}\}"
)
_LEVEL_GATED_HASTE = re.compile(r"Level (\d+): \+ ([\d.]+) \[\[ability haste\]\]")
_STACK_THRESHOLD = re.compile(r"After reaching (\d+) stacks")
_ARMING_WINDOW = re.compile(r"within ([\d.]+) seconds of using a \{\{tip\|dash\}\}")
_ULTIMATE_DAMAGE_AMP = re.compile(
    r"ultimate has ([\d.]+)% increased damage \(reduced to ([\d.]+)% for "
    r"\[\[area of effect\]\] abilities\)"
)
_AMP_RAMP_ENDS: tuple[tuple[str, re.Pattern], ...] = (
    ("", _CONDITIONAL_DAMAGE_AMP),
    ("escalated_", _ESCALATED_DAMAGE_AMP),
)
_TT_TEMPLATE = re.compile(r"\{\{tt\|([^|}]+)")
_RANGE_SPEC = re.compile(r"^([\d.]+)\s+to\s+([\d.]+)(?:\s+by\s+([\d.]+))?$")
_FOR_SUFFIX = re.compile(r"^(.+?)\s+for\s+(\d+)$")
_PIECEWISE_MARK = "then"
_PIECEWISE_SEGMENT = re.compile(r"^then\s*\+\s*(.+?)(?:\s+for\s+(\d+))?$")
_COLUMN_SPAN = re.compile(r"^([\d.]+)\s+to\s+([\d.]+)\s+for\s+(\d+)$")
_UNBOUNDED_COLUMN = re.compile(r"\s*;\s*∞\s*$")
_KEY_WORD = re.compile(r"\W+")
_ADAPTIVE_FORCE = re.compile(r"\{\{adaptive\|([^{}|]+)\|(\d+)\}\}")
_ADAPTIVE_FLAT = re.compile(r"\{\{adaptive\|([\d.]+)\}\}")
_SOUL_DAMAGE = re.compile(r"deals ([\d.]+) \{\{as\|\(\+ ([\d.]+) per Soul\)\}\}")

_FD_NUMBER = re.compile(r"\{\{fd\|([\d.]+%?)\}\}")
_STI_WRAPPER = re.compile(r"\{\{sti\|([^{}|]*)\}\}")
_AP_ARITHMETIC = re.compile(r"\{\{ap\|([^{}|=]+)\}\}")
_RECURRING = re.compile(r"(\d+)\.(\d*)\{\{recurring\|(\d+)\}\}")
_VARDEFINEECHO = re.compile(r"\{\{#vardefineecho:[^{}|]+\|([^{}|]*)\}\}")

_MAXIMUM_RESTATEMENT = re.compile(
    r"up to (?:(?!up to).)*? at maximum (?:stacks|range)",
    re.IGNORECASE | re.DOTALL,
)

_ABILITY_HASTE_PER_STACK = re.compile(
    r"For each ''\w[^']*'' stack, gain \{\{as\|([\d.]+) ability haste\}\}"
)
_ADAPTIVE_STACK_GATE = re.compile(
    r"At (\d+) ''\w[^']*'' stacks, gain (?:an additional )?\{\{adaptive\|([\d.]+)\}\}"
)
_STACK_GATE_TOTAL = re.compile(
    r",? for a total of \{\{adaptive\|([\d.]+)\}\} at \d+ ''\w[^']*'' stacks"
)

_RD_SPLIT_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (
        "attack_speed_ratios",
        re.compile(
            r"\{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}[^{}|]*attack speed\|as\}\}"
        ),
    ),
    (
        "move_speed_ratios",
        re.compile(
            r"\{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\}"
            r"(?:\|ms\}\}|[^{}|]*movement speed\}\})"
        ),
    ),
    (
        "gold_conversion_ratios",
        re.compile(
            r"gold\}?\}? equal to \{\{rd\|([\d.]+)%\|([\d.]+)%\}\} of all "
            r"(?:'''bonus'''|bonus) damage"
        ),
    ),
    (
        "heal_share_ratios",
        re.compile(
            r"\{\{tip\|heal\}\} for \{\{rd\|([\d.]+)%\|([\d.]+)%\}\} of the "
            r"\{\{tt\|post-mitigation damage"
        ),
    ),
    (
        "max_health_damage_ratios",
        re.compile(
            r"equal to \{\{as\|\{\{rd\|([\d.]+)%\|([\d.]+)%\}\} of your "
            r"'''maximum''' health\}\}"
        ),
    ),
    (
        "max_health_heal_ratios",
        re.compile(
            r"\{\{tip\|heal\}\} you for \{\{as\|\(\+ \{\{rd\|([\d.]+)%\|([\d.]+)%\}\} "
            r"of your '''maximum''' health\)\}\}"
        ),
    ),
    (
        "damage_per_bonus_attack_speed_ratios",
        re.compile(
            r"increased by \{\{rd\|([\d.]+)%\|([\d.]+)%\}\} per "
            r"\{\{as\|1% '''bonus''' attack speed\}\}"
        ),
    ),
)

_RD_FLAT_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (
        "basic_damage_stacks",
        re.compile(
            r"Gain \{\{rd\|([\d.]+)\|([\d.]+)\}\} stacks for \{\{tip\|basic damage\}\}"
        ),
    ),
    (
        "permanent_bonus_health",
        re.compile(
            r"permanently grant you \{\{as\|\{\{rd\|([\d.]+)\|([\d.]+)\}\} "
            r"'''bonus''' health\}\}"
        ),
    ),
)

_UNCLAIMED_RD = re.compile(r"\{\{rd\|(?:[^{}]|\{\{(?:[^{}]|\{\{[^{}]*\}\})*\}\})*\}\}")

DEFAULT_LEVEL_COUNT = 18
_FULL_LEVEL_COUNT = 20
_AERY_DAMAGE_FLIGHT = re.compile(
    r"signal ''Aery'' to pounce at them over \{\{fd\|([\d.]+)\}\} seconds"
)
_AERY_SHIELD_FLIGHT = re.compile(
    r"signals? ''Aery'' to leap to their side over \{\{fd\|([\d.]+)\}\} seconds"
)
_AERY_SHIELD_DURATION = re.compile(
    r"shield\|shielding\}\} them for .*? for ([\d.]+) seconds", re.DOTALL
)
_AERY_LINGER = re.compile(r"lingers on the target for \{\{tt\|([\d.]+) seconds")
_DARK_HARVEST_DAMAGE = re.compile(
    r"deals\s+([\d.]+)\s+\{\{as\|\(\+\s*([\d.]+)\s+per\s+Soul\)\}\}"
)
_DARK_HARVEST_THRESHOLD = re.compile(
    r"below\s+\{\{as\|([\d.]+)%\s+of their .*?maximum.*?health\}\}",
    re.DOTALL,
)
_DARK_HARVEST_TAKEDOWN_RESET = re.compile(r"resetting to ([\d.]+) second")
_GUARDIAN_TRIGGER_WINDOW = re.compile(
    r"would take .*?damage within \{\{fd\|([\d.]+)\}\} seconds",
    re.DOTALL,
)
_GUARDIAN_SHIELD_DURATION = re.compile(
    r"gain a \{\{tip\|shield\}\}.*?for ([\d.]+) seconds", re.DOTALL
)
_AFTERSHOCK_DURATION = re.compile(
    r"grants? .*?for \{\{fd\|([\d.]+)\}\} seconds", re.DOTALL
)
_AFTERSHOCK_RADIUS = re.compile(r"\}\}\s*([\d.]+)\s+radius")

_AFTERSHOCK_IMPLICIT_LEVEL_RANGE = "1 to 20 by 1"
_IMPLICIT_LEVEL_RANGES: Mapping[str, str] = MappingProxyType(
    {"Aftershock": _AFTERSHOCK_IMPLICIT_LEVEL_RANGE}
)

def parse_rune_effects(name: str, description: str) -> tuple[dict[str, Any], list[str]]:
    return parse_effects(
        description,
        implicit_level_range=_IMPLICIT_LEVEL_RANGES.get(name),
        rune_name=name,
    )

_ALLOWED_PP_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.USub,
    ast.Constant,
    ast.Name,
    ast.Load,
)

def parse_rune_template(wikitext: str) -> dict[str, str]:
    params: dict[str, str] = {}
    current_key: str | None = None
    lines = wikitext.splitlines()
    for line in lines[1:]:
        if line.strip() == "}}":
            current_key = None
            continue
        match = _PARAM_LINE.match(line)
        if match:
            current_key = match.group(1)
            params[current_key] = match.group(2).strip()
        elif current_key is not None:
            params[current_key] = f"{params[current_key]}\n{line}".strip()
    return {key: _strip_unbalanced_close(value) for key, value in params.items()}

def _strip_unbalanced_close(value: str) -> str:
    while value.endswith("}}") and value.count("}}") > value.count("{{"):
        value = value[:-2].rstrip()
    return value

def evaluate_pp(formula: str, range_spec: str | None) -> list[float]:
    formula = _drop_unbounded_column(formula)
    range_spec = _drop_unbounded_column(range_spec) if range_spec else range_spec
    if _PIECEWISE_MARK in formula:
        return _evaluate_piecewise(formula, _column_count(formula, range_spec))
    for_suffix = _FOR_SUFFIX.match(formula)
    if for_suffix:
        formula = for_suffix.group(1).strip()
        if not range_spec:
            range_spec = f"1 to {for_suffix.group(2)} by 1"
    if ";" in formula and "x" not in formula:
        return [float(part) for part in formula.split(";") if part.strip()]
    shorthand = _RANGE_SPEC.match(formula)
    if shorthand and shorthand.group(3):
        return _enumerate_range(shorthand)
    if shorthand:
        return _interpolate_endpoints(shorthand, range_spec)
    if not range_spec:
        raise ValueError(f"pp formula {formula!r} has no level range")
    columns = _COLUMN_SPAN.match(range_spec.strip())
    if columns:
        expression = _safe_pp_expression(formula)
        return [
            _evaluate_pp_node(expression.body, float(column))
            for column in range(1, int(columns.group(3)) + 1)
        ]
    range_match = _RANGE_SPEC.match(range_spec.strip())
    if not range_match:
        raise ValueError(f"Unsupported pp range spec {range_spec!r}")
    expression = _safe_pp_expression(formula)
    return [
        _evaluate_pp_node(expression.body, x) for x in _enumerate_range(range_match)
    ]

def _column_count(formula: str, range_spec: str | None) -> int:
    if not range_spec:
        return DEFAULT_LEVEL_COUNT
    columns = _COLUMN_SPAN.match(range_spec.strip())
    if columns:
        return int(columns.group(3))
    range_match = _RANGE_SPEC.match(range_spec.strip())
    if not range_match:
        raise ValueError(f"Unsupported pp range spec {range_spec!r} for {formula!r}")
    return len(_enumerate_range(range_match))

def _evaluate_piecewise(formula: str, columns: int) -> list[float]:
    parts = [part.strip() for part in formula.split(";") if part.strip()]
    values = [float(parts[0])]
    for index, part in enumerate(parts[1:], start=1):
        segment = _PIECEWISE_SEGMENT.match(part)
        if not segment:
            raise ValueError(f"Unparseable pp progression run {part!r} in {formula!r}")
        last = index == len(parts) - 1
        span = (
            int(segment.group(2))
            if segment.group(2)
            else (columns - len(values) if last else 1)
        )
        if span < 1:
            raise ValueError(
                f"pp progression {formula!r} overruns its {columns}-column table"
            )
        expression = _safe_pp_expression(segment.group(1))
        base = values[-1]
        values.extend(
            base + _evaluate_pp_node(expression.body, float(step))
            for step in range(1, span + 1)
        )
    if len(values) != columns:
        raise ValueError(
            f"pp progression {formula!r} renders {len(values)} columns and its "
            f"table has {columns}"
        )
    return values

def _drop_unbounded_column(spec: str) -> str:
    return _UNBOUNDED_COLUMN.sub("", spec.strip())

def _enumerate_range(match: re.Match) -> list[float]:
    start, stop, step = (
        float(match.group(1)),
        float(match.group(2)),
        float(match.group(3) or 1),
    )
    if step <= 0:
        raise ValueError(f"pp range {match.group(0)!r} has a non-positive step")
    if start > stop:
        step = -step
    values = []
    value = start
    while (value <= stop + 1e-9) if step > 0 else (value >= stop - 1e-9):
        values.append(value)
        value += step
    return values

def _interpolate_endpoints(match: re.Match, range_spec: str | None) -> list[float]:
    start_value, finish_value = float(match.group(1)), float(match.group(2))
    if range_spec:
        spec = _RANGE_SPEC.match(range_spec.strip())
        if not spec:
            raise ValueError(f"Unsupported pp range spec {range_spec!r}")
        count = len(_enumerate_range(spec))
    else:
        count = DEFAULT_LEVEL_COUNT
    if count < 2:
        raise ValueError(f"pp span {match.group(0)!r} needs at least two levels")
    span = DEFAULT_LEVEL_COUNT - 1 if count == _FULL_LEVEL_COUNT else count - 1
    step = (finish_value - start_value) / span
    return [start_value + step * index for index in range(count)]

def _safe_pp_expression(formula: str) -> ast.Expression:
    try:
        expression = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Unparseable pp formula {formula!r}") from exc
    for node in ast.walk(expression):
        if not isinstance(node, _ALLOWED_PP_NODES):
            raise ValueError(f"Unsupported pp syntax in {formula!r}")
        if isinstance(node, ast.Name) and node.id != "x":
            raise ValueError(f"Unknown pp variable {node.id!r} in {formula!r}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise ValueError(f"Non-numeric pp constant in {formula!r}")
    return expression

def _evaluate_pp_node(node: ast.AST, x: float) -> float:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return x
    if isinstance(node, ast.UnaryOp):
        return -_evaluate_pp_node(node.operand, x)
    if isinstance(node, ast.BinOp):
        left = _evaluate_pp_node(node.left, x)
        right = _evaluate_pp_node(node.right, x)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        return left / right
    raise ValueError("Unreachable pp node")

def parse_cooldown(value: str | None) -> float | list[float] | None:
    if not value:
        return None
    pp_match = _PP_TEMPLATE.search(value)
    if pp_match:
        parts = [part for part in pp_match.group(1).split("|") if "=" not in part]
        if not parts:
            return None
        try:
            return evaluate_pp(parts[0], parts[1] if len(parts) > 1 else None)
        except ValueError:
            return None
    tt_match = _TT_TEMPLATE.search(value)
    text = tt_match.group(1) if tt_match else value
    try:
        return float(text.strip())
    except ValueError:
        return None

def _recurring_decimal(value: str, recurring_digit: str | None) -> float:
    if not recurring_digit:
        return float(value)
    text = value.strip()
    whole, separator, fraction = text.partition(".")
    if not separator or not fraction:
        raise ValueError(f"invalid recurring decimal {value!r}")
    nonrecurring = fraction[:-1]
    base = float(f"{whole}.{nonrecurring}") if nonrecurring else float(whole)
    place = 10 ** len(nonrecurring)
    return base + float(recurring_digit) / (9.0 * place)

class _EffectRecorder:

    def __init__(self) -> None:
        self.effects: dict[str, Any] = {}
        self.warnings: list[str] = []
        self._conflicted: set[str] = set()

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def record(self, key: str, value: Any) -> None:
        if key in self._conflicted:
            self.warn(f"{key} matched again after a conflict: {value!r}")
            return
        if key in self.effects and self.effects[key] != value:
            self.warn(
                f"{key} matched conflicting values, dropped: "
                f"{self.effects[key]!r}, {value!r}"
            )
            del self.effects[key]
            self._conflicted.add(key)
            return
        self.effects[key] = value

def parse_effects(
    description: str,
    *,
    implicit_level_range: str | None = None,
    rune_name: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    recorder = _EffectRecorder()
    _parse_leveling(description, recorder, implicit_level_range)
    _parse_scalar_templates(description, recorder, rune_name)
    _parse_prose_rules(description, recorder, rune_name)
    return recorder.effects, recorder.warnings

def _resolve_ap_arithmetic(match: re.Match) -> str:
    try:
        expression = _safe_pp_expression(match.group(1).strip())
    except ValueError:
        return match.group(0)
    if any(isinstance(node, ast.Name) for node in ast.walk(expression)):
        return match.group(0)
    return f"{_evaluate_pp_node(expression.body, 0.0):g}"

def _resolve_recurring(match: re.Match) -> str:
    integer, fixed, repeating = match.groups()
    scale = 10 ** len(fixed)
    period = 10 ** len(repeating)
    value = (int(integer + fixed + repeating) - int(integer + fixed)) / (
        scale * period - scale
    )
    return repr(value)

def _first_group(match: re.Match) -> str:
    return match.group(1)

def _percent_ratio(value: str) -> float:
    return float(value) / 100.0

def _resolve_display_templates(text: str) -> str:
    for _ in range(4):
        resolved = _RECURRING.sub(_resolve_recurring, text)
        resolved = _VARDEFINEECHO.sub(_first_group, resolved)
        resolved = _FD_NUMBER.sub(_first_group, resolved)
        resolved = _STI_WRAPPER.sub(_first_group, resolved)
        resolved = _AP_ARITHMETIC.sub(_resolve_ap_arithmetic, resolved)
        if resolved == text:
            break
        text = resolved
    return text

def _parse_leveling(
    description: str,
    recorder: _EffectRecorder,
    implicit_level_range: str | None = None,
) -> None:
    leveling = []
    for pp_body in _PP_TEMPLATE.findall(description):
        parts = pp_body.split("|")
        named = dict(part.split("=", 1) for part in parts if "=" in part)
        positional = [part for part in parts if "=" not in part]
        formula = positional[0] if positional else ""
        range_spec = positional[1] if len(positional) > 1 else None
        if (
            range_spec is None
            and implicit_level_range is not None
            and _RANGE_SPEC.fullmatch(formula.strip())
        ):
            range_spec = implicit_level_range
        try:
            values = evaluate_pp(formula, range_spec)
        except ValueError as exc:
            recorder.warn(str(exc))
            continue
        if named.get("type", "").startswith("distance"):
            span = _RANGE_SPEC.match((range_spec or "").strip())
            if not span:
                recorder.warn(f"distance pp has no distance span: {pp_body!r}")
                continue
            recorder.record(
                "distance_scaling",
                {
                    "values": values,
                    "distance_range": [float(span.group(1)), float(span.group(2))],
                },
            )
        else:
            _record_key_span(named, range_spec, recorder)
            leveling.append(values)
    if leveling:
        recorder.effects["leveling"] = leveling
    _parse_split_leveling(description, recorder)

def _record_key_span(
    named: Mapping[str, str], range_spec: str | None, recorder: _EffectRecorder
) -> None:
    span = _COLUMN_SPAN.match(_drop_unbounded_column(range_spec or ""))
    if not span or not named.get("type"):
        return
    key = _KEY_WORD.sub("_", named["type"].strip().lower()).strip("_")
    recorder.record(f"{key}_range", [float(span.group(1)), float(span.group(2))])

def _parse_split_leveling(description: str, recorder: _EffectRecorder) -> None:
    for rd_body in _RD_TEMPLATE.findall(description):
        parts = rd_body.split("|")
        named = dict(part.split("=", 1) for part in parts if "=" in part)
        if named.get("pp") != "true":
            continue
        positional = [part for part in parts if "=" not in part]
        if len(positional) != 2:
            recorder.warn(f"rd pp pair needs melee and ranged formulas: {rd_body!r}")
            continue
        try:
            pair = [evaluate_pp(formula, None) for formula in positional]
        except ValueError as exc:
            recorder.warn(str(exc))
            continue
        key = (
            "heal_melee_ranged_leveling"
            if named.get("color") == "heal"
            else "melee_ranged_leveling"
        )
        recorder.record(key, pair)

def _claim_split_pairs(
    text: str,
    recorder: _EffectRecorder,
    *,
    skip_keys: frozenset[str] = frozenset(),
) -> str:

    def claim(key: str):
        def _claim(match: re.Match) -> str:
            recorder.record(
                key,
                [float(match.group(1)) / 100.0, float(match.group(2)) / 100.0],
            )
            return " "

        return _claim

    def claim_flat(key: str):
        def _claim(match: re.Match) -> str:
            recorder.record(key, [float(match.group(1)), float(match.group(2))])
            return " "

        return _claim

    for key, pattern in _RD_SPLIT_RULES:
        text = pattern.sub(" " if key in skip_keys else claim(key), text)
    for key, pattern in _RD_FLAT_RULES:
        text = pattern.sub(" " if key in skip_keys else claim_flat(key), text)

    def claim_ratio_pair(match: re.Match) -> str:
        melee_percent, ranged_percent, bonus_marker, stat = match.groups()
        if stat == "AP":
            key = "ap_ratios"
        elif bonus_marker:
            key = "bonus_ad_ratios"
        else:
            key = "ad_ratios"
        recorder.record(
            key, [float(melee_percent) / 100.0, float(ranged_percent) / 100.0]
        )
        return " "

    return _AS_RATIO_PAIR.sub(claim_ratio_pair, text)

def _claim_stack_gated_grants(text: str, recorder: _EffectRecorder) -> str:
    text = _ABILITY_HASTE_PER_STACK.sub(
        lambda match: recorder.record("ability_haste_per_stack", float(match.group(1)))
        or " ",
        text,
    )
    gates = [
        [int(stacks), float(force)]
        for stacks, force in _ADAPTIVE_STACK_GATE.findall(text)
    ]
    text = _ADAPTIVE_STACK_GATE.sub(" ", text)
    total_match = _STACK_GATE_TOTAL.search(text)
    text = _STACK_GATE_TOTAL.sub(" ", text)
    if not gates:
        return text
    if (
        total_match
        and abs(sum(force for _, force in gates) - float(total_match.group(1))) > 1e-9
    ):
        recorder.warn(
            f"stack-gated adaptive force {gates!r} does not add up to the "
            f"stated total {total_match.group(1)}; dropped"
        )
        return text
    recorder.record("adaptive_force_stack_gates", gates)
    return text

def _parse_per_stack_grants(text: str, recorder: _EffectRecorder) -> None:
    base_and_step = _ATTACK_SPEED_PER_STACK.search(text)
    if base_and_step:
        recorder.record("attack_speed_percent", float(base_and_step.group(1)))
        recorder.record("attack_speed_percent_per_stack", float(base_and_step.group(2)))
    _parse_ultimate_haste_stacks(text, recorder)
    for key, pattern in _PER_STACK_RULES:
        for amount in pattern.findall(text):
            recorder.record(key, float(amount))

def _parse_ultimate_haste_stacks(text: str, recorder: _EffectRecorder) -> None:
    match = _ULTIMATE_HASTE_PER_STACK.search(text)
    if not match:
        return
    base, step, total, ceiling = (float(value) for value in match.groups())
    if abs(base + step * ceiling - total) > 1e-9:
        recorder.warn(
            f"ultimate haste states {base:g} + {step:g} per stack up to "
            f"{total:g} at {ceiling:g} stacks, which do not agree; dropped"
        )
        return
    recorder.record("ultimate_haste", base)
    recorder.record("ultimate_haste_per_stack", step)
    recorder.record("max_stacks", int(ceiling))

def _parse_scalar_templates(
    description: str,
    recorder: _EffectRecorder,
    rune_name: str | None = None,
) -> None:
    text = _MAXIMUM_RESTATEMENT.sub(" ", _resolve_display_templates(description))
    text = _claim_split_pairs(
        text,
        recorder,
        skip_keys=(
            frozenset(
                {
                    "max_health_damage_ratios",
                    "max_health_heal_ratios",
                    "permanent_bonus_health",
                }
            )
            if rune_name == _GRASP_NAME
            else frozenset()
        ),
    )
    text = _claim_stack_gated_grants(text, recorder)

    for percent, bonus_marker, stat in _AS_RATIO.findall(text):
        if stat == "AP":
            key = "ap_ratio"
        elif bonus_marker:
            key = "bonus_ad_ratio"
        else:
            key = "ad_ratio"
        recorder.record(key, float(percent) / 100.0)

    for key, pattern in _AS_QUANTITY_RATIO_RULES:
        for percent in pattern.findall(text):
            recorder.record(key, float(percent) / 100.0)
    for percent, resistance in _BONUS_RESISTANCE_RATIO.findall(description):
        key = (
            "bonus_magic_resistance_ratio"
            if resistance == "magic resistance"
            else "bonus_armor_ratio"
        )
        recorder.record(key, float(percent) / 100.0)

    for amount, resistance in _FLAT_RESISTANCE.findall(description):
        key = "flat_magic_resistance" if resistance == "mr" else "flat_armor"
        recorder.record(key, float(amount))

    for percent in _BONUS_TRUE_DAMAGE.findall(text):
        recorder.record("bonus_true_damage_ratio", float(percent) / 100.0)

    for amount in _FLAT_GOLD.findall(text):
        recorder.record("flat_gold", float(amount))

    for key, pattern in _FLAT_STAT_RULES:
        for amount in pattern.findall(text):
            recorder.record(key, float(amount))

    _parse_per_stack_grants(text, recorder)

    for formula, levels in _ADAPTIVE_FORCE.findall(text):
        try:
            values = evaluate_pp(formula, f"1 to {levels} by 1")
        except ValueError as exc:
            recorder.warn(str(exc))
            continue
        recorder.record("adaptive_force_leveling", values)

    for amount in _ADAPTIVE_FLAT.findall(text):
        recorder.record("adaptive_force", float(amount))

    for base, per_soul in _SOUL_DAMAGE.findall(text):
        recorder.record("base_damage", float(base))
        recorder.record("damage_per_soul", float(per_soul))

    text = _RD_TEMPLATE.sub(
        lambda match: " " if "pp=true" in match.group(1) else match.group(0), text
    )
    for leftover in _UNCLAIMED_RD.findall(text):
        recorder.warn(f"unclassified melee/ranged split: {leftover}")

    grasp_damage = (
        _GRASP_DAMAGE_RATIO.search(description) if rune_name == _GRASP_NAME else None
    )
    if grasp_damage:
        recorder.record(
            "grasp_damage_melee_ranged_ratios",
            [float(value) / 100.0 for value in grasp_damage.groups()],
        )

    grasp_heal = (
        _GRASP_HEAL_RATIO.search(description) if rune_name == _GRASP_NAME else None
    )
    if grasp_heal:
        recorder.record(
            "grasp_heal_melee_ranged_ratios",
            [float(value) / 100.0 for value in grasp_heal.groups()],
        )

    grasp_health = (
        _GRASP_PERMANENT_HEALTH.search(description)
        if rune_name == _GRASP_NAME
        else None
    )
    if grasp_health:
        recorder.record(
            "grasp_bonus_health_melee_ranged",
            [float(value) for value in grasp_health.groups()],
        )

    hail_attack_speed = _HAIL_ATTACK_SPEED.search(description)
    if hail_attack_speed:
        recorder.record(
            "hail_bonus_attack_speed_melee_ranged",
            [float(value) for value in hail_attack_speed.groups()],
        )

    lethal_attack_speed = _LETHAL_TEMPO_ATTACK_SPEED.search(description)
    if lethal_attack_speed:
        melee, ranged_base, ranged_multiplier = lethal_attack_speed.groups()
        recorder.record(
            "lethal_tempo_attack_speed_percent_melee_ranged",
            [float(melee), float(ranged_base) * float(ranged_multiplier)],
        )

    lethal_damage = _LETHAL_TEMPO_BOLT_DAMAGE.search(description)
    if lethal_damage:
        try:
            recorder.record(
                "lethal_tempo_bolt_damage_melee_by_level",
                evaluate_pp(lethal_damage.group(1), None),
            )
            recorder.record(
                "lethal_tempo_bolt_damage_ranged_by_level",
                evaluate_pp(lethal_damage.group(2), None),
            )
        except ValueError as exc:
            recorder.warn(f"Lethal Tempo bolt damage: {exc}")

    lethal_damage_amp = _LETHAL_TEMPO_DAMAGE_AMP.search(description)
    if lethal_damage_amp:
        melee, ranged_base, recurring_digit = lethal_damage_amp.groups()
        ranged = _recurring_decimal(ranged_base, recurring_digit)
        recorder.record(
            "lethal_tempo_bolt_damage_increase_ratio_melee_ranged",
            [float(melee) / 100.0, ranged / 100.0],
        )

    glacial_fields = (
        (_GLACIAL_RAY_COUNT, "glacial_ray_count", int),
        (_GLACIAL_ZONE_WIDTH, "glacial_zone_width_units", float),
        (
            _GLACIAL_SLOW_BASE,
            "glacial_slow_base_ratio",
            _percent_ratio,
        ),
        (
            _GLACIAL_SLOW_BONUS_AD,
            "glacial_slow_bonus_ad_ratio_per_100",
            _percent_ratio,
        ),
        (
            _GLACIAL_SLOW_AP,
            "glacial_slow_ap_ratio_per_100",
            _percent_ratio,
        ),
        (
            _GLACIAL_SLOW_HEAL_SHIELD,
            "glacial_slow_heal_shield_ratio_per_10",
            _percent_ratio,
        ),
        (
            _GLACIAL_DAMAGE_REDUCTION,
            "glacial_damage_reduction_ratio",
            _percent_ratio,
        ),
    )
    for pattern, key, converter in glacial_fields:
        match = pattern.search(description)
        if match:
            recorder.record(key, converter(match.group(1)))

    glacial_zone = _GLACIAL_ZONE.search(description)
    if glacial_zone:
        recorder.record("glacial_zone_radius_units", float(glacial_zone.group(1)))
        recorder.record(
            "glacial_zone_base_duration_seconds", float(glacial_zone.group(2))
        )
        recorder.record(
            "glacial_zone_duration_cc_ratio",
            float(glacial_zone.group(3)) / 100.0,
        )

    stormraider_trigger = _STORMRAIDER_TRIGGER.search(description)
    if stormraider_trigger:
        recorder.record(
            "stormraider_damage_threshold_ratio",
            float(stormraider_trigger.group(1)) / 100.0,
        )
        recorder.record(
            "stormraider_damage_window_seconds",
            float(stormraider_trigger.group(2)),
        )

    stormraider_duration = _STORMRAIDER_DURATION.search(description)
    if stormraider_duration:
        recorder.record(
            "stormraider_duration_seconds", float(stormraider_duration.group(1))
        )

    stormraider_move_speed = _STORMRAIDER_MOVE_SPEED.search(description)
    if stormraider_move_speed:
        recorder.record(
            "stormraider_bonus_move_speed_melee_ranged",
            [float(value) for value in stormraider_move_speed.groups()],
        )

    stormraider_slow_resist = _STORMRAIDER_SLOW_RESIST.search(description)
    if stormraider_slow_resist:
        recorder.record(
            "stormraider_slow_resist_ratio",
            float(stormraider_slow_resist.group(1)) / 100.0,
        )

    fleet_heal = _FLEET_HEAL_BASE.search(description)
    if fleet_heal:
        try:
            recorder.record(
                "fleet_heal_melee_by_level",
                evaluate_pp(fleet_heal.group(1).strip(), None),
            )
            recorder.record(
                "fleet_heal_ranged_by_level",
                evaluate_pp(fleet_heal.group(2).strip(), None),
            )
        except ValueError as exc:
            recorder.warn(f"Fleet Footwork healing: {exc}")

    for percent_melee, percent_ranged, stat in _FLEET_HEAL_SCALING.findall(description):
        key = (
            "fleet_bonus_ad_ratio_melee_ranged"
            if stat.upper() == "AD"
            else "fleet_ap_ratio_melee_ranged"
        )
        recorder.record(
            key,
            [float(percent_melee) / 100.0, float(percent_ranged) / 100.0],
        )

    fleet_move_speed = _FLEET_MOVE_SPEED.search(description)
    if fleet_move_speed:
        recorder.record(
            "fleet_bonus_move_speed_melee_ranged",
            [float(value) for value in fleet_move_speed.groups()],
        )

    fleet_move_duration = _FLEET_MOVE_DURATION.search(description)
    if fleet_move_duration:
        recorder.record(
            "fleet_move_speed_duration_seconds",
            float(fleet_move_duration.group(1)),
        )

    fleet_minion = _FLEET_MINION_EFFECTIVENESS.search(description)
    if fleet_minion:
        recorder.record(
            "fleet_minion_heal_effectiveness",
            float(fleet_minion.group(1)) / 100.0,
        )

    fleet_charge_cap = _FLEET_CHARGE_CAP.search(description)
    if fleet_charge_cap:
        recorder.record("fleet_charge_cap", float(fleet_charge_cap.group(1)))

    conqueror_adaptive = _CONQUEROR_ADAPTIVE.findall(description)
    if conqueror_adaptive:
        for index, (formula, level_span) in enumerate(conqueror_adaptive[:2]):
            try:
                level_count = int(float(level_span.strip()))
                values = evaluate_pp(formula.strip(), f"1 to {level_count} by 1")
            except ValueError as exc:
                recorder.warn(f"Conqueror adaptive force: {exc}")
                continue
            key = (
                "conqueror_adaptive_force_by_level"
                if index == 0
                else "conqueror_adaptive_force_max_by_level"
            )
            recorder.record(key, values)

    conqueror_heal = _CONQUEROR_HEAL_RATIO.search(description)
    if conqueror_heal:
        recorder.record(
            "conqueror_heal_melee_ranged_ratios",
            [float(value) / 100.0 for value in conqueror_heal.groups()],
        )

    deathfire_ratios: dict[str, list[float]] = {"AD": [], "AP": []}
    for formula, stat in _DEATHFIRE_RATIO.findall(description):
        try:
            value = evaluate_pp(f"{formula.strip()} for 1", None)[0] / 100.0
        except ValueError as exc:
            recorder.warn(f"Deathfire Touch ratio: {exc}")
            continue
        deathfire_ratios[stat.upper()].append(value)
    if deathfire_ratios["AD"]:
        recorder.record(
            "deathfire_bonus_ad_ratios_by_state", deathfire_ratios["AD"][:2]
        )
    if deathfire_ratios["AP"]:
        recorder.record("deathfire_ap_ratios_by_state", deathfire_ratios["AP"][:2])

def _record_scalars(
    recorder: _EffectRecorder, description: str, rules: Iterable[tuple]
) -> None:
    for key, cast, *patterns in rules:
        for pattern in patterns:
            match = pattern.search(description)
            if match:
                recorder.record(key, cast(match.group(1)))
                break

def _parse_prose_rules(
    description: str,
    recorder: _EffectRecorder,
    rune_name: str | None = None,
) -> None:
    _record_scalars(
        recorder, description, (("buff_duration_seconds", float, _BUFF_WINDOW),)
    )

    stack_match = _STACK_RULE.search(description)
    if stack_match:
        recorder.record("stacks_required", int(stack_match.group(1)))
        recorder.record("stack_window_seconds", float(stack_match.group(2)))

    _record_scalars(
        recorder,
        description,
        (
            ("stack_duration_seconds", float, _STACK_DURATION),
            ("conqueror_stack_duration_seconds", float, _CONQUEROR_STACK_DURATION),
            (
                "conqueror_cast_instance_interval_seconds",
                float,
                _CONQUEROR_CAST_INSTANCE_INTERVAL,
            ),
            (
                "conqueror_stacks_per_application",
                int,
                _CONQUEROR_STACKS_PER_APPLICATION,
            ),
            ("deathfire_tick_interval_seconds", float, _DEATHFIRE_TICK),
            ("deathfire_amp_delay_seconds", float, _DEATHFIRE_AMP_DELAY),
            ("deathfire_amp_ratio", _percent_ratio, _DEATHFIRE_AMP_RATIO),
            ("flat_bonus_armor", float, _FLAT_BONUS_ARMOR),
            ("flat_bonus_magic_resistance", float, _FLAT_BONUS_MR),
            ("flat_bonus_move_speed", float, _FLAT_BONUS_MOVE_SPEED),
            ("max_mana_per_stack", float, _MAX_MANA_PER_STACK),
            ("max_mana_cap", float, _MAX_MANA_CAP),
            ("max_health_per_consumable", float, _MAX_HEALTH_PER_CONSUMABLE),
            ("incoming_hits_reduced", int, _INCOMING_HITS_REDUCED),
            (
                "incoming_reduction_window_seconds",
                float,
                _INCOMING_REDUCTION_WINDOW,
            ),
            (
                "missing_health_regen_ratio",
                _percent_ratio,
                _MISSING_HEALTH_REGEN_RATIO,
            ),
            (
                "missing_health_regen_duration_seconds",
                float,
                _MISSING_HEALTH_REGEN_DURATION,
            ),
            ("total_resist_percent", _percent_ratio, _TOTAL_RESIST_PERCENT),
            ("heal_and_shield_power_percent", float, _HEAL_AND_SHIELD_POWER),
            ("low_health_recovery_amp_ratio", _percent_ratio, _LOW_HEALTH_RECOVERY_AMP),
            (
                "low_health_recovery_gate_ratio",
                _percent_ratio,
                _LOW_HEALTH_RECOVERY_GATE,
            ),
        ),
    )

    deathfire_durations = {
        category.strip().lower().replace(" ", "_"): float(duration)
        for category, duration in _DEATHFIRE_DURATION.findall(description)
    }
    if deathfire_durations:
        recorder.record("deathfire_duration_seconds", deathfire_durations)

    deliveries = _CONSUMABLE_DELIVERY_TIMES.findall(description)
    if deliveries:
        recorder.record("consumable_deliveries", len(deliveries))

    _record_scalars(
        recorder, description, (("max_stacks", int, _MAX_STACKS, _STACK_CEILING),)
    )

    if rune_name == _GRASP_NAME:
        grasp_stacks = _GRASP_COMBAT_STACKS.search(description)
        if grasp_stacks:
            recorder.record(
                "combat_stack_cadence_seconds", float(grasp_stacks.group(1) or 1.0)
            )
            recorder.record(
                "combat_stack_generation_seconds", float(grasp_stacks.group(2))
            )
        _record_scalars(
            recorder,
            description,
            (("ready_window_seconds", float, _GRASP_READY_WINDOW),),
        )

    hail_stacks = _HAIL_INITIAL_STACKS.search(description)
    if hail_stacks:
        recorder.record("hail_initial_stacks", int(hail_stacks.group(1)))
        recorder.record("hail_stack_duration_seconds", float(hail_stacks.group(2)))

    _record_scalars(
        recorder,
        description,
        (
            ("hail_reset_stack_limit", int, _HAIL_RESET_STACK_LIMIT),
            (
                "lethal_tempo_stack_duration_seconds",
                float,
                _LETHAL_TEMPO_STACK_DURATION,
            ),
            ("lethal_tempo_expiry_step_seconds", float, _LETHAL_TEMPO_EXPIRY_STEP),
            ("stack_threshold", int, _STACK_THRESHOLD),
            ("arming_window_seconds", float, _ARMING_WINDOW),
        ),
    )

    level_gates = [
        [int(level), float(bonus)]
        for level, bonus in _LEVEL_GATED_HASTE.findall(description)
    ]
    if level_gates:
        recorder.record("ability_haste_level_gates", level_gates)

    _parse_conditional_amp(description, recorder, rune_name)

    _record_scalars(
        recorder,
        description,
        (
            (
                "proc_delay_seconds",
                float,
                _PROC_DELAY,
                _POUNCE_DELAY,
                _LANDING_DELAY,
                _AFTER_DELAY,
                _PAYOUT_DELAY,
            ),
            ("tick_interval_seconds", float, _TICK_INTERVAL),
        ),
    )

def _parse_conditional_amp(
    description: str,
    recorder: _EffectRecorder,
    rune_name: str | None = None,
) -> None:
    _record_scalars(
        recorder, description, (("damage_amp_ratio", _percent_ratio, _DAMAGE_AMP),)
    )

    for prefix, pattern in _AMP_RAMP_ENDS:
        gate_match = pattern.search(description)
        if not gate_match:
            continue
        recorder.record(
            f"{prefix}damage_amp_ratio", float(gate_match.group("ratio")) / 100.0
        )
        recorder.record(
            f"{prefix}damage_amp_health_ratio",
            float(gate_match.group("health")) / 100.0,
        )
        subject = "self" if gate_match.group("subject") else "target"
        recorder.record(
            f"{prefix}damage_amp_health_gate", f"{subject}_{gate_match.group('side')}"
        )

    ultimate_match = _ULTIMATE_DAMAGE_AMP.search(description)
    if ultimate_match:
        recorder.record(
            "ultimate_damage_amp_ratio", float(ultimate_match.group(1)) / 100.0
        )
        recorder.record(
            "ultimate_aoe_damage_amp_ratio", float(ultimate_match.group(2)) / 100.0
        )

    self_gate = _SELF_HEALTH_GATE.search(description)
    if self_gate:
        recorder.record("self_health_gate", f"self_{self_gate.group(1)}")
        recorder.record("self_health_gate_ratio", float(self_gate.group(2)) / 100.0)

    if rune_name == _DARK_HARVEST_NAME:
        dark_harvest_damage = _DARK_HARVEST_DAMAGE.search(description)
        if dark_harvest_damage:
            recorder.record("base_damage", float(dark_harvest_damage.group(1)))
            recorder.record("soul_damage", float(dark_harvest_damage.group(2)))
        _record_scalars(
            recorder,
            description,
            (
                ("health_threshold_ratio", _percent_ratio, _DARK_HARVEST_THRESHOLD),
                ("takedown_reset_seconds", float, _DARK_HARVEST_TAKEDOWN_RESET),
            ),
        )

    _record_scalars(
        recorder,
        description,
        (
            ("trigger_window_seconds", float, _GUARDIAN_TRIGGER_WINDOW),
            ("shield_duration_seconds", float, _GUARDIAN_SHIELD_DURATION),
            ("resistance_duration_seconds", float, _AFTERSHOCK_DURATION),
            ("shockwave_radius", float, _AFTERSHOCK_RADIUS),
            ("damage_flight_seconds", float, _AERY_DAMAGE_FLIGHT),
            ("shield_flight_seconds", float, _AERY_SHIELD_FLIGHT),
            ("shield_duration_seconds", float, _AERY_SHIELD_DURATION),
            ("linger_seconds", float, _AERY_LINGER),
        ),
    )

def rune_payload(
    name: str, wikitext: str, icon: str = "", *, path: str, row: int
) -> dict[str, Any]:
    params = parse_rune_template(wikitext)
    description_keys = ["description"]
    description_keys.extend(
        sorted(
            (key for key in params if re.fullmatch(r"description\d+", key)),
            key=lambda key: int(key.removeprefix("description")),
        )
    )
    description = "\n".join(params.get(key, "") for key in description_keys).strip()
    effects, warnings = parse_rune_effects(name, description)
    warnings = _certify_roster_agreement(params, path, row) + warnings
    payload: dict[str, Any] = {
        "name": name,
        "path": path,
        "row": row,
        "cooldown": parse_cooldown(params.get("cooldown")),
        "icon": icon,
        "description": description,
        "effects": effects,
    }
    if warnings:
        payload["parse_warnings"] = warnings
    return payload

def _certify_roster_agreement(
    params: Mapping[str, str], path: str, row: int
) -> list[str]:
    warnings: list[str] = []
    template_path = params.get("path", "").strip()
    if template_path and template_path.casefold() != path.casefold():
        warnings.append(
            f"roster path {path!r} disagrees with the template's {template_path!r}"
        )
    template_slot = params.get("slot", "").strip()
    expected_slot = "Keystone" if row == 0 else str(row)
    if template_slot and template_slot.casefold() != expected_slot.casefold():
        warnings.append(
            f"roster row {row} expects slot {expected_slot!r} and the template "
            f"says {template_slot!r}"
        )
    return warnings

_RUNE_TABLE_ROW = re.compile(r"\{\{Rune table row\|(\w+)\}\}")

def path_order(wikitext: str) -> list[str]:
    order = _RUNE_TABLE_ROW.findall(wikitext)
    if not order:
        raise ValueError("Rune page lists no rune paths")
    return order

_SHARD_SECTION = re.compile(r"===\s*Shards\s*===(.*?)(?=\n==)", re.DOTALL)
_SHARD_ROW = re.compile(r"^!.*?\|\s*Slot (\d+)<br />\{\{sbc\|(\w+)\}\}\s*$")
_SHARD_OPTION = re.compile(
    r"^\|\s*\[\[File:Rune shard (.+?)\.png\|[^\]]*\]\]<br />(.*)$"
)

def shard_payload(wikitext: str, *, source: str, revision: int) -> dict[str, Any]:
    section = _SHARD_SECTION.search(wikitext)
    if section is None:
        raise ValueError("Rune page has no Shards section")
    rows: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in section.group(1).splitlines():
        row_match = _SHARD_ROW.match(line.strip())
        if row_match:
            current = {
                "row": int(row_match.group(1)),
                "name": row_match.group(2),
                "options": [],
            }
            rows.append(current)
            continue
        option_match = _SHARD_OPTION.match(line.strip())
        if option_match is None or current is None:
            continue
        description = option_match.group(2).strip()
        effects, warnings = parse_effects(description)
        option: dict[str, Any] = {
            "name": option_match.group(1),
            "description": description,
            "effects": effects,
        }
        if warnings:
            option["parse_warnings"] = warnings
        current["options"].append(option)
    if not rows:
        raise ValueError("Rune page's Shards section holds no shard rows")
    return {"source": source, "revision": revision, "slots": rows}

_ADAPTIVE_CONVERSION = re.compile(
    r"\{\{#vardefine:af\|\{\{#ifeq:\{\{\{wr\|\}\}\}\|true\|[\d.]+\|([\d.]+)\}\}\}\}"
)

def adaptive_force_payload(
    wikitext: str, *, source: str, revision: int
) -> dict[str, Any]:
    match = _ADAPTIVE_CONVERSION.search(wikitext)
    if match is None:
        raise ValueError("Template:Adaptive states no Summoner's Rift af conversion")
    return {
        "attack_damage_ratio": float(match.group(1)),
        "source": source,
        "revision": revision,
    }

SHARDS_KEY = "shards"
ADAPTIVE_FORCE_KEY = "adaptive_force"
RESERVED_CACHE_KEYS: tuple[str, ...] = (SHARDS_KEY, ADAPTIVE_FORCE_KEY)
