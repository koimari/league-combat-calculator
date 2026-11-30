from dataclasses import dataclass

from .ability_spec import Disposition

class StarvedSignal(RuntimeError):
    disposition = Disposition.STARVED

    def __init__(self, message: str, field_name: str, producer: str, reason: str) -> None:
        super().__init__(message)
        self.field = field_name
        self.producer = producer
        self.reason = reason

class ProjectionStarvation(StarvedSignal):
    pass

def projection_starvation(field_name: str, producer: str, reason: str) -> ProjectionStarvation:
    return ProjectionStarvation(
        f"STARVED: {producer or '<unnamed holder>'} asked for the "
        f"{field_name} stream — {reason}",
        field_name,
        producer,
        reason,
    )

class _QuantityAlgebra:
    __slots__ = ()

    def __add__(self, other: object) -> "Quantity":
        if not isinstance(other, _QuantityAlgebra):
            return NotImplemented
        operands = (self, other)
        for operand in operands:
            if isinstance(operand, Starved):
                operand.read()
        receipts: list[str] = []
        for operand in operands:
            if isinstance(operand, Withheld):
                receipts.extend(receipt for receipt in operand.receipts if receipt not in receipts)
        if receipts:
            return Withheld(receipts=tuple(receipts))
        return Measured(amount=self.read() + other.read())

    def read(self) -> float:
        raise NotImplementedError

@dataclass(frozen=True, slots=True)
class Measured(_QuantityAlgebra):
    amount: float

    @property
    def disposition(self) -> Disposition:
        return Disposition.MEASURED

    def read(self) -> float:
        return float(self.amount)

@dataclass(frozen=True, slots=True)
class StructuralZero(_QuantityAlgebra):
    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("StructuralZero needs a reason; it is the receipt")

    @property
    def disposition(self) -> Disposition:
        return Disposition.STRUCTURAL_ZERO

    def read(self) -> float:
        return 0.0

@dataclass(frozen=True, slots=True)
class Withheld(_QuantityAlgebra):
    receipts: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.receipts or not all(receipt.strip() for receipt in self.receipts):
            raise ValueError("Withheld needs at least one non-empty receipt")

    @property
    def disposition(self) -> Disposition:
        return Disposition.WITHHELD

    def read(self) -> float:
        raise ValueError(f"withheld quantity has no value; its receipts are {list(self.receipts)}")

@dataclass(frozen=True, slots=True)
class Starved(_QuantityAlgebra):
    field: str
    producer: str
    reason: str

    @property
    def disposition(self) -> Disposition:
        return Disposition.STARVED

    def read(self) -> float:
        raise projection_starvation(self.field, self.producer, self.reason)

Quantity = Measured | StructuralZero | Withheld | Starved
