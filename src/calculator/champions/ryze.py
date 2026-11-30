from .contract_vocabulary import coverage
from .packet_module import build_packet_module

PACKET_SHA256 = "9da3638ceb40ffff52f60102f737c9576d5d5c13e67a3149499cf273105ff4f2"

MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Ryze",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "W", "E", "R"}),
    cc_kinds=MODULE_CC,
    assumption_overrides=(
        "P (Arcane Mastery) has no enemy-damage formula: its one cached effect has an "
        "empty leveling row.",
        "That effect 'increases his maximum mana by 10% per 100 AP'.",
        "The slot is emitted, so MODULE_COVERAGE records a sourced no-damage rather "
        "than an unmodeled gap.",
    ),
)

MODULE_COVERAGE = coverage(no_damage="P")
