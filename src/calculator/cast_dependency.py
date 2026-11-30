from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

BASE_CAST_SLOTS: tuple[str, ...] = ("P", "Q", "W", "E", "R")

DEPENDENCY_KINDS: frozenset[str] = frozenset({"cc_enabler", "damage_enabler", "resource_enabler", "recast_of"})

INFERRED_EDGE_KINDS: frozenset[str] = frozenset(
    {
        "dot_consume",
        "stack_consume",
        "mark_consume",
        "mark_applier",
        "detonate",
        "enhanced_consume",
        "execute",
        "recast",
        "shred",
        "buff",
        "cc_setup",
        "amp",
    }
)

class CastDependencyError(ValueError):
    pass

class ConflictingInferenceError(CastDependencyError):
    pass

class ResolvedCycleError(CastDependencyError):
    pass

class CustomOrderViolatesDependencyError(CastDependencyError):
    def __init__(self, dependency: "CastDependency", order: Sequence[str]) -> None:
        self.dependency = dependency
        self.order = tuple(order)
        super().__init__(
            f"cast order {list(order)} places {dependency.slot} before "
            f"{dependency.requires}, but {dependency.slot} requires "
            f"{dependency.requires} ({dependency.kind}): {dependency.reason} "
            f"[source: {dependency.source}]"
        )

@dataclass(frozen=True, slots=True)
class SuppressedInference:
    setup: str
    consume: str
    kind: str
    reason: str
    latent_reason: str | None = None

    @property
    def triple(self) -> tuple[str, str, str]:
        return (self.setup, self.consume, self.kind)

@dataclass(frozen=True, slots=True)
class CastDependency:
    slot: str
    requires: str
    kind: str
    reason: str
    source: str
    suppresses: tuple[SuppressedInference, ...] = ()

def validate_cast_dependencies(deps: Iterable[CastDependency], *, slot_surface: Collection[str], module: str,) -> None:
    declarations = tuple(deps)
    seen_pairs: set[tuple[str, str]] = set()
    for dep in declarations:
        _validate_endpoints(dep, slot_surface=slot_surface, module=module)
        if dep.kind not in DEPENDENCY_KINDS:
            raise CastDependencyError(
                f"{module}: {dep.slot} requires {dep.requires} declares kind "
                f"{dep.kind!r}, which is not one of "
                f"{sorted(DEPENDENCY_KINDS)}"
            )
        _validate_justification(dep, module=module)
        pair = (dep.slot, dep.requires)
        if pair in seen_pairs:
            raise CastDependencyError(f"{module}: {dep.slot} requires {dep.requires} is declared twice")
        seen_pairs.add(pair)
        _validate_suppressions(dep, module=module)

    cycle = _first_declared_cycle(declarations)
    if cycle is not None:
        raise CastDependencyError(f"{module}: declared dependencies are cyclic: {' -> '.join(cycle)}")

def validate_cast_order_declaration(
    order: Sequence[str],
    deps: Iterable[CastDependency],
    *,
    slot_surface: Collection[str],
    module: str,
) -> None:
    seen: set[str] = set()
    for slot in order:
        if slot not in slot_surface:
            raise CastDependencyError(
                f"{module}: CAST_ORDER names {slot!r}, which is not one of this "
                f"module's slots {sorted(slot_surface)}"
            )
        if slot in seen:
            raise CastDependencyError(f"{module}: CAST_ORDER repeats {slot!r}")
        seen.add(slot)
    check_order_satisfies_dependencies(order, deps, seen)

def active_dependencies(deps: Iterable[CastDependency], live_slots: Collection[str],) -> tuple[CastDependency, ...]:
    return tuple(dep for dep in deps if dep.slot in live_slots and dep.requires in live_slots)

def orderable_slots(slot_surface: Mapping[str, Mapping[str, Any]]) -> tuple[str, ...]:
    orderable: set[str] = set()
    for slot, entry in slot_surface.items():
        if slot == "P" or _recast_parent(entry):
            continue
        if slot not in BASE_CAST_SLOTS:
            raise CastDependencyError(
                f"slot {slot!r} is neither a base cast slot nor stamped "
                "recast_of; recast parentage has one authority and it is "
                "the parsed entry, never the slot's name"
            )
        orderable.add(slot)
    return tuple(slot for slot in BASE_CAST_SLOTS if slot in orderable)

def expand_user_order(user_order: Sequence[str], live_slots: Mapping[str, Mapping[str, Any]],) -> list[str]:
    children: dict[str, list[str]] = {}
    for slot, entry in live_slots.items():
        parent = _recast_parent(entry)
        if parent:
            children.setdefault(parent, []).append(slot)
    for kids in children.values():
        kids.sort()

    placed = set(user_order)
    expanded: list[str] = []
    for slot in user_order:
        expanded.append(slot)
        pending = list(children.get(slot, ()))
        while pending:
            child = pending.pop(0)
            if child in placed:
                continue
            placed.add(child)
            expanded.append(child)
            pending = list(children.get(child, ())) + pending
    return expanded

def check_order_satisfies_dependencies(order: Sequence[str], deps: Iterable[CastDependency], live_slots: Collection[str],) -> None:
    position = {slot: index for index, slot in enumerate(order)}
    for dep in active_dependencies(deps, live_slots):
        if dep.slot not in position or dep.requires not in position:
            continue
        if position[dep.requires] > position[dep.slot]:
            raise CustomOrderViolatesDependencyError(dep, order)

def _recast_parent(entry: Mapping[str, Any]) -> str | None:
    parent = entry.get("recast_of")
    return parent if isinstance(parent, str) and parent else None

def _validate_endpoints(dep: CastDependency, *, slot_surface: Collection[str], module: str) -> None:
    for role, slot in (("slot", dep.slot), ("requires", dep.requires)):
        if slot not in slot_surface:
            raise CastDependencyError(f"{module}: dependency {role}={slot!r} is not one of this " f"module's slots {sorted(slot_surface)}")
    if dep.slot == dep.requires:
        raise CastDependencyError(f"{module}: {dep.slot} requires itself")

def _validate_justification(dep: CastDependency, *, module: str) -> None:
    if not dep.reason.strip():
        raise CastDependencyError(f"{module}: {dep.slot} requires {dep.requires} carries no reason")
    if not _is_sourced(dep.source):
        raise CastDependencyError(
            f"{module}: {dep.slot} requires {dep.requires} carries source "
            f"{dep.source!r}, which is not '<wiki url>@<revision_id>'"
        )

def _is_sourced(source: str) -> bool:
    url, separator, revision = source.rpartition("@")
    return bool(separator and url.startswith(("http://", "https://")) and len(url) > len("https://") and revision.isdigit())

def _validate_suppressions(dep: CastDependency, *, module: str) -> None:
    seen: set[tuple[str, str, str]] = set()
    for suppression in dep.suppresses:
        if suppression.setup != dep.slot or suppression.consume != dep.requires:
            raise CastDependencyError(
                f"{module}: {dep.slot} requires {dep.requires} suppresses "
                f"{suppression.setup}->{suppression.consume}, but a suppression "
                f"may only be its parent's exact reverse pair "
                f"{dep.slot}->{dep.requires}"
            )
        if suppression.kind not in INFERRED_EDGE_KINDS:
            raise CastDependencyError(
                f"{module}: suppression {suppression.setup}->"
                f"{suppression.consume} names inferred kind "
                f"{suppression.kind!r}, which is not one of "
                f"{sorted(INFERRED_EDGE_KINDS)}"
            )
        if not suppression.reason.strip():
            raise CastDependencyError(f"{module}: suppression {suppression.setup}->" f"{suppression.consume} carries no reason")
        if suppression.latent_reason is not None and not (suppression.latent_reason.strip()):
            raise CastDependencyError(
                f"{module}: suppression {suppression.setup}->"
                f"{suppression.consume} declares a blank latent_reason; either "
                "say why the inference is absent or leave it None"
            )
        triple = suppression.triple
        if triple in seen:
            raise CastDependencyError(
                f"{module}: suppression {suppression.setup}->"
                f"{suppression.consume} ({suppression.kind}) is declared twice"
            )
        seen.add(triple)

def _first_declared_cycle(deps: Sequence[CastDependency],) -> tuple[str, ...] | None:
    successors: dict[str, list[str]] = {}
    for dep in deps:
        successors.setdefault(dep.requires, []).append(dep.slot)

    visiting: set[str] = set()
    settled: set[str] = set()
    path: list[str] = []

    def walk(node: str) -> tuple[str, ...] | None:
        visiting.add(node)
        path.append(node)
        for successor in successors.get(node, ()):
            if successor in visiting:
                return (*path[path.index(successor) :], successor)
            if successor not in settled:
                found = walk(successor)
                if found is not None:
                    return found
        path.pop()
        visiting.discard(node)
        settled.add(node)
        return None

    for start in successors:
        if start not in settled:
            cycle = walk(start)
            if cycle is not None:
                return cycle
    return None
