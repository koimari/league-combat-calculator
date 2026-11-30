from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NamedTuple

from ..binary_roots import data_value, spell_object
from .source_receipts import state_receipt

_AURELION_SOL_Q_SPELL = spell_object("Aurelion Sol", "AurelionSolQ")
_Q_BURSTS_PER_CHANNEL = int(data_value(_AURELION_SOL_Q_SPELL, "MaxChannelDuration") // data_value(_AURELION_SOL_Q_SPELL, "BurstAfter"))

_Q_SPELL = spell_object("Aurelion Sol", "AurelionSolQ")

_E_SPELL = spell_object("Aurelion Sol", "AurelionSolE")

_Q_BURST_MAXHP_PCT_PER_STARDUST = (data_value(_Q_SPELL, "QMaxHealthTrueDamagePerStack") * 100.0)

_E_EXECUTE_BASE_PCT = data_value(_E_SPELL, "BaseExecutionThreshold")

_E_EXECUTE_PCT_PER_100_STARDUST = (data_value(_E_SPELL, "ExecutionGrowthPerBreakpoint") * 100.0)

_STARDUST_PER_Q_BURST = data_value(_Q_SPELL, "QMassStolen")

class _StardustRule(NamedTuple):
    per_stack_burst_maxhp_pct: float
    q_burst_maxhp_pct_per_100: float
    execute_base_pct: float
    execute_pct_per_100: float
    execute_pct_per_100_stacks: float
    e_execute_base_pct: float
    e_execute_pct_per_100: float
    stardust_per_q_burst: float
    bursts_per_q_channel: int
    execute_breakpoint_stacks: int
    max_stacks: int
    atom_ids: Mapping[str, Mapping[str, str]]
    certified_constants: Mapping[str, float]
    permanent: bool
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("Aurelion Sol — Cosmic Creator (Stardust)", self)

_PER_STACK_BURST_MAXHP_PCT = 0.031

AURELION_SOL_STARDUST_RULE = _StardustRule(
    per_stack_burst_maxhp_pct=_PER_STACK_BURST_MAXHP_PCT,
    q_burst_maxhp_pct_per_100=3.1,
    execute_base_pct=_E_EXECUTE_BASE_PCT,
    execute_pct_per_100=_E_EXECUTE_PCT_PER_100_STARDUST,
    execute_pct_per_100_stacks=_E_EXECUTE_PCT_PER_100_STARDUST,
    e_execute_base_pct=_E_EXECUTE_BASE_PCT,
    e_execute_pct_per_100=_E_EXECUTE_PCT_PER_100_STARDUST,
    stardust_per_q_burst=_STARDUST_PER_Q_BURST,
    bursts_per_q_channel=_Q_BURSTS_PER_CHANNEL,
    execute_breakpoint_stacks=100,
    max_stacks=999,
    atom_ids=MappingProxyType(
        {
            "per_stack_burst_maxhp_pct": MappingProxyType(
                {"atom_id": "ability.bonus _magic _damage.modifier_2", "hash": "d7b0a266cad8da3f"}
            ),
            "execute_base_pct": MappingProxyType({"atom_id": "binary:BaseExecutionThreshold", "hash": ""}),
            "execute_pct_per_100": MappingProxyType({"atom_id": "binary:ExecutionGrowthPerBreakpoint", "hash": ""}),
            "stardust_per_q_burst": MappingProxyType({"atom_id": "binary:QMassStolen", "hash": ""}),
        }
    ),
    certified_constants=MappingProxyType(
        {
            "per_stack_burst_maxhp_pct": _PER_STACK_BURST_MAXHP_PCT,
            "execute_base_pct": _E_EXECUTE_BASE_PCT,
            "execute_pct_per_100": _E_EXECUTE_PCT_PER_100_STARDUST,
            "stardust_per_q_burst": _STARDUST_PER_Q_BURST,
        }
    ),
    permanent=True,
    source=MappingProxyType(
        {
            "label": (
                "Local League Wiki cache — Aurelion Sol P (Cosmic Creator) "
                "Stardust prose; values binary-confirmed in the local "
                "Community Dragon cache (aurelionsol.bin.json 16.15.8024387)"
            ),
            "url": "https://wiki.leagueoflegends.com/en-us/Aurelion_Sol",
            "revision_id": 3952788,
            "revision_timestamp": "2025-09-10T01:55:29Z",
        }
    ),
)
