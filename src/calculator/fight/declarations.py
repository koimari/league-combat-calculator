from dataclasses import dataclass

from ..interpreters import (cast_proc, charged_strike, periodic, resistance_shred, secondary_target,)

@dataclass(frozen=True)
class BuildDeclarations:
    periodics: periodic.PeriodicSlots
    cast_procs: cast_proc.CastProcSlots
    charged_strikes: charged_strike.ChargedStrikeSlots
    armor_shred: resistance_shred.ShredSlot | None
    secondary_target_bolts: secondary_target.SecondaryTargetSlot | None
