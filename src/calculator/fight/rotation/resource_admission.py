from ...ability_atoms import ability_field
from ..results import CastPlan
from ..state import FightState
from .energy_walk import _apply_energy_resource_limits
from .mana_walk import _apply_mana_resource_limits

def _apply_resource_limits(state: FightState, plan: CastPlan) -> CastPlan:
    if not state.enforce_resource_limits:
        return plan
    resource_types = {str(ability_field(info, "resource_type")) for info in state.ability_damages.values()}
    resource_types.discard("NONE")
    resource_types.discard("RAGE")
    if not resource_types:
        return plan
    if len(resource_types) != 1:
        state.notes.append("Resource limits unavailable: mixed resource types.")
        return plan
    resource_type = next(iter(resource_types))
    if resource_type not in {"MANA", "ENERGY"}:
        state.notes.append(f"Resource limits unavailable for {resource_type.lower().replace('_', ' ')}.")
        return plan
    if resource_type == "ENERGY":
        return _apply_energy_resource_limits(state, plan)
    if any(float(ability_field(info, "resource_maximum_bonus") or 0.0) > 0.0 for info in state.ability_damages.values()):
        raise ValueError(
            "temporary resource maximum bonus is not modeled for MANA; "
            "route the kit through the energy walk or extend the ledger"
        )
    return _apply_mana_resource_limits(state, plan)
