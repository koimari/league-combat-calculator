"""Reviewed crowd control for Xayah (MODULE_CC) — and the slot that still
withholds.

Q, W and R only damage.  Bladecaller's root rides a feather count with no
sourced cadence, so its row never reaches the ledger and this kit stays
coarse.
"""

from src.calculator.champions import parse_champion_abilities, xayah
from tests import cc_review


class TestReviewedCrowdControl:
    """Xayah's reviewed crowd control, and the slot that still withholds.

    The roster-wide half of this review lives in ``test_module_cc_census.py``.
    """

    def test_declared_kinds_are_the_ones_the_cached_kit_gives(self):
        data = cc_review.kit("Xayah")
        assert xayah.MODULE_CC == {"Q": "none", "W": "none", "R": "none", "P": "none", "E": "per_part"}
        for slot in ("Q", "W", "R"):
            assert cc_review.control_words(cc_review.slot_text(data, slot)) == [], slot

    def test_bladecaller_stamps_root_when_three_or_more_feathers(self):
        data = cc_review.kit("Xayah")
        assert xayah.MODULE_CC["E"] == "per_part"
        assert "rooted for 1.25 seconds" in cc_review.slot_text(data, "E")
        parsed = parse_champion_abilities(data, 18, 0.0, {"Q": 5, "W": 5, "E": 5, "R": 3})
        (part,) = parsed["E"]["parts"]
        assert part.count > 1
        assert part.time_offset == 0.0
        assert part.hit_interval == 0.0
        assert part.cc_kind == "root"

    def test_all_slots_certify_fimbulwinter_cleanly(self):
        assert cc_review.unreviewed_ability_slots("Xayah") == []
        coverage = cc_review.fimbulwinter_coverage("Xayah")
        assert coverage["complete"] is True
        assert "fimbulwinter_everlasting" not in coverage["coarse_sources"]
