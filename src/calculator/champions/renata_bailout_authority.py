BAILOUT_AUTHORITY = {
    "runtime_available": False,
    "reason": "burn_authority_conflict",
    "wiki_burn_interval_seconds": 0.264,
    "gamefile_ticks_per_second": 4.0,
    "wiki_description_damage_class": "true",
    "wiki_notes_damage_class": "raw",
    "gamefile_path": "data/bin/characters/renata.bin.json",
    "gamefile_record": "Characters/Renata/Spells/RenataWAbility/RenataW",
    "gamefile_patch": "16.15.8024387",
    "gamefile_sha256": ("d05e6d6eabc614f8821be6ec4c01e09018f6606c6b94eee1712ca04f00e4211e"),
    "denied_survival_components": ("lethal_damage_restore", "maximum_health_burn", "resurrection_precedence",),
    "adjudication": {
        "precedent": "TRAPS.md, Champions, Gnar Mega-form game-file authority",
        "rule": "gamefile_wins_over_wiki",
        "fields": {
            "active_duration_seconds": {
                "gamefile": 5.0,
                "gamefile_field": "Duration",
                "wiki": 5.0,
                "chosen": 5.0,
                "basis": "sources_agree",
            },
            "takedown_window_seconds": {
                "gamefile": 6.0,
                "gamefile_field": "TagDuration",
                "wiki": 6.0,
                "chosen": 6.0,
                "basis": "sources_agree",
            },
            "takedown_health_ratio": {
                "gamefile": 0.20,
                "gamefile_field": "TriumphPercent",
                "wiki": 0.20,
                "chosen": 0.20,
                "basis": "sources_agree",
            },
            "burn_ticks": {"gamefile": 10, "gamefile_field": "TicksBeforeDeath", "wiki": 10, "chosen": 10, "basis": "sources_agree"},
            "burn_interval_seconds": {
                "gamefile": 0.25,
                "gamefile_field": "TicksPerSecond=4.0",
                "wiki": 0.264,
                "chosen": 0.25,
                "basis": "gamefile_wins_over_wiki",
                "corroboration": (
                    "spell calculation {85d7d7f0} = 0.25 x TicksBeforeDeath, "
                    "and the Wiki's own 'duration is reset every 0.25 "
                    "seconds' clause in the same sentence"
                ),
            },
            "burn_window_seconds": {
                "gamefile": 2.5,
                "gamefile_field": "TicksBeforeDeath/TicksPerSecond",
                "wiki": 2.64,
                "chosen": 2.5,
                "basis": "follows_burn_interval_adjudication",
            },
            "lethal_restore_ratio": {"gamefile": None, "wiki": 1.0, "chosen": 1.0, "basis": "wiki_single_source_unconflicted"},
            "burn_health_ratio_per_tick": {"gamefile": None, "wiki": 0.10, "chosen": 0.10, "basis": "wiki_single_source_unconflicted"},
            "resurrection_precedence": {
                "gamefile": None,
                "wiki": "over_all_resurrection_and_zombie_state_effects",
                "chosen": "over_all_resurrection_and_zombie_state_effects",
                "basis": "wiki_notes_single_source_unconflicted",
            },
            "burn_damage_class": {
                "gamefile": None,
                "wiki": ("true", "raw"),
                "chosen": None,
                "basis": "unresolved_wiki_self_conflict_binary_silent",
                "searched": {
                    "date": "2026-08-20",
                    "assets": (
                        (
                            "game/data/characters/renata/renata.bin.json",
                            "d05e6d6eabc614f8821be6ec4c01e09018f6606c6b94ee"
                            "e1712ca04f00e4211e",
                            "byte-identical to the tracked local evidence; "
                            "no burn effect object, no damage-class field",
                        ),
                        (
                            "game/data/characters/renata/skins/root.bin.json",
                            "e8e6fa554d10762b7508772e33a26c2f5cff540cf85847"
                            "0663a0591c5d5c5e89",
                            "skin/audio metadata only — RenataW appears as "
                            "sfx event names, zero 'damage' substrings",
                        ),
                        (
                            "game/data/characters/renata/skins/skin0.bin.json",
                            "6600c7d42a6e6007275969098af072dc48ace98c27a865"
                            "8cd896e7bc512e552c",
                            "vfx bin — zero 'damage' substrings; excluded by "
                            "the evidence bar in any case",
                        ),
                    ),
                    "directories": ("game/data/characters/renata/", "game/data/spells/", "game/data/shared/spells/",),
                    "keys_absent_everywhere": ("mDamageType", "mDamageDisplayTypes", "DamageResultType", "mPhysicalDamageRatio",),
                    "rejected_field": "BotData.DamageTag (RenataW = 1)",
                    "conclusion": "not_machine_decidable_from_shipped_data",
                },
                "blocker": (
                    "The class decides whether a shield or a damage-reduction "
                    "window absorbs a burn tick. Renata's own E shields the "
                    "participant Bailout covers, so the branch where the two "
                    "readings diverge is the common case. No local source "
                    "can decide it, so the lethal half stays withheld."
                ),
            },
        },
    },
}
