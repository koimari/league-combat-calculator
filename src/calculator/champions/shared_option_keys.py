from __future__ import annotations

from types import MappingProxyType
from typing import NamedTuple


class DefenseWindowOptions(NamedTuple):
    active: str
    active_from: str
    active_seconds: str


W_WINDOW = DefenseWindowOptions("w_active", "w_active_from", "w_active_seconds")
E_WINDOW = DefenseWindowOptions("e_active", "e_active_from", "e_active_seconds")

WINDOW_OPTIONS = MappingProxyType({"W": W_WINDOW, "E": E_WINDOW})

W_BLOCKED_SKILLSHOTS = "w_blocked_skillshots"
W_BLOCKED_SOURCES = "w_blocked_sources"
W_BLOCKED_EVENT_IDS = "w_blocked_event_ids"
E_BLOCKED_SKILLSHOTS = "e_blocked_skillshots"
E_BLOCKED_EVENT_IDS = "e_blocked_event_ids"

PASSIVE_PROCS_OPTION = "passive_procs"

TARGET_MISSING_HP_OPTION = "target_missing_hp_pct"

GATHERING_STORM_OPTION = "q_gathering_storm"

SERAPHINE_ALREADY_SHIELDED = "w_already_shielded"

TAHM_KENCH_GREY_SHIELD = "e_convert_grey_shield"

LULU_WHIMSY_TARGET = "lulu_whimsy_target"
LULU_WILD_GROWTH_TARGET = "lulu_wild_growth_target"

ASHE_FOCUS_ACTIVE = "q_active"
ASHE_FOCUS_STACKS = "q_focus_stacks"
AURELION_SOL_STARDUST_STACKS = "stardust_stacks"
BARD_CHIMES = "chimes"
HEIMERDINGER_GRENADE_UPGRADE = "e_upgrade"
HEIMERDINGER_ROCKETS = "w_rockets"
KSANTE_ALL_OUT = "all_out"
KSANTE_PATH_MAKER_CHARGE = "w_charge"
RENGAR_FEROCITY = "p_ferocity"
SENNA_MIST_STACKS = "senna_mist_stacks"
