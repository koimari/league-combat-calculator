from dataclasses import dataclass
from enum import Enum

IMMOBILIZING_CC_KINDS = frozenset(
    {
        "immobilize",
        "airborne",
        "charm",
        "fear",
        "flee",
        "knockback",
        "knockup",
        "pull",
        "root",
        "sleep",
        "snare",
        "stasis",
        "stun",
        "suppression",
        "taunt",
    }
)

NON_IMMOBILIZING_CC_KINDS = frozenset({"slow", "cripple", "silence", "blind", "polymorph", "berserk"})

NO_CONTROL_KIND = "none"

CC_KIND_VOCABULARY = IMMOBILIZING_CC_KINDS | NON_IMMOBILIZING_CC_KINDS | frozenset({NO_CONTROL_KIND})

DISPLACEMENT_CC_KINDS = frozenset({"airborne", "knockback", "knockup", "pull"})


def cc_kind_reviewed(kind: str | None) -> bool:
    return kind is not None and str(kind).lower().strip() in CC_KIND_VOCABULARY


HARD_CONTROL_CC_KINDS = IMMOBILIZING_CC_KINDS | frozenset({"polymorph", "berserk"})

ACTION_BLOCKING_CC_KINDS = HARD_CONTROL_CC_KINDS - frozenset({"root", "snare"})

NON_BLOCKING_CC_KINDS = frozenset({"blind", "cripple", "root", "silence", "slow", "snare"})


class ControlScope(Enum):
    EVERY_TARGET = "every_target"
    ONE_TARGET = "one_target"

    def reaches(self, roster_target_index: int) -> bool:
        return self is ControlScope.EVERY_TARGET or roster_target_index == 0


@dataclass(frozen=True)
class ControlEvent:
    kind: str
    duration: float
    magnitude: float = 0.0
    time_offset: float | None = 0.0
    count: int = 1
    hit_interval: float | None = None
    skillshot: bool = False
    scope: ControlScope = ControlScope.EVERY_TARGET

    def __post_init__(self) -> None:
        if not self.kind.strip():
            raise ValueError("ControlEvent kind must be a non-empty string")
        if self.duration <= 0.0:
            raise ValueError("ControlEvent duration must be positive")
        if self.magnitude < 0.0:
            raise ValueError("ControlEvent magnitude cannot be negative")
        if self.time_offset is not None and self.time_offset < 0.0:
            raise ValueError("ControlEvent time_offset cannot be negative")
        if self.count < 1:
            raise ValueError("ControlEvent count must be positive")
        if self.hit_interval is not None and self.hit_interval < 0.0:
            raise ValueError("ControlEvent hit_interval cannot be negative")
        if self.count > 1 and self.hit_interval is None:
            raise ValueError("Repeated ControlEvent requires hit_interval")

    def __repr__(self) -> str:
        extras = ""
        if self.magnitude:
            extras += f", magnitude={self.magnitude}"
        if self.time_offset is not None:
            extras += f", time_offset={self.time_offset}"
        if self.count != 1:
            extras += f", count={self.count}"
        if self.hit_interval is not None:
            extras += f", hit_interval={self.hit_interval}"
        if self.skillshot:
            extras += ", skillshot=yes"
        if self.scope is not ControlScope.EVERY_TARGET:
            extras += f", scope={self.scope.value}"
        return f"ControlEvent({self.kind!r}, duration={self.duration}" f"{extras})"
