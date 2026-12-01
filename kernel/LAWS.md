# League of Legends Wiki `LAWS` Index

Executable mathematical and behavioral laws verified directly against the single canonical Rust combat kernel (`kernel/src/`). Run with:

```bash
cargo test --manifest-path kernel/Cargo.toml
```

| Law ID | Wiki Reference | Invariant Enforced | Rust Proof (`kernel/src/laws.rs`) |
| --- | --- | --- | --- |
| `LAW-STAT-01` | [Champion_statistic#Increasing_Statistics](https://wiki.leagueoflegends.com/en-us/Champion_statistic#Increasing_Statistics) | Exact L1/L18/L20 growth formula, monotonicity, convex increments | `law_stat_01_stat_growth_exact_and_convex` |
| `LAW-STAT-02` | [Attack_speed](https://wiki.leagueoflegends.com/en-us/Attack_speed) | Bounded in `[0, cap]`, monotone in bonus AS% | `law_stat_02_attack_speed_cap_and_monotonicity` |
| `LAW-STAT-03` | [Haste](https://wiki.leagueoflegends.com/en-us/Haste) | `cd = base * 100 / (100 + AH)`, linear cast-rate scaling | `law_stat_03_ability_haste_linear_cast_rate` |
| `LAW-STAT-04` | [Movement_speed#Movement_speed_caps](https://wiki.leagueoflegends.com/en-us/Movement_speed#Movement_speed_caps) | Continuity at 220/415/490 knots, 110 hard floor, monotonicity | `law_stat_04_move_speed_soft_caps_continuous_and_monotone` |
| `LAW-STAT-05` | [Penetration](https://wiki.leagueoflegends.com/en-us/Armor_penetration) | Multiplicative stacking `1-(1-a)(1-b)` commutative, associative, sub-additive | `law_stat_05_multiplicative_stacking_algebra` |
| `LAW-RES-01` | [Armor](https://wiki.leagueoflegends.com/en-us/Armor) / [Magic_resistance](https://wiki.leagueoflegends.com/en-us/Magic_resistance) | Continuous at 0, symmetric `m(r)+m(-r)=2`, strictly decreasing in `(0,2)` | `law_res_01_resist_multiplier_symmetry_and_monotonicity` |
| `LAW-RES-02` | [Armor_penetration](https://wiki.leagueoflegends.com/en-us/Armor_penetration) | Exact 4-step order: flat shred → `%` shred → `%` pen → flat pen/lethality | `law_res_02_four_step_wiki_order` |
| `LAW-RES-03` | [Magic_penetration](https://wiki.leagueoflegends.com/en-us/Magic_penetration) | Flat shred CAN go `< 0`; penetration NEVER makes positive resist `< 0` | `law_res_03_pen_never_amps_positive_resist_but_flat_shred_can` |
| `LAW-RES-04` | [Lethality](https://wiki.leagueoflegends.com/en-us/Armor_penetration#Lethality) | 1:1 flat armor pen (V14.1+), monotone in every shred & pen input | `law_res_04_resistance_monotonicity_in_all_shreds_and_pens` |
| `LAW-RES-05` | [Bonus_armor_penetration](https://wiki.leagueoflegends.com/en-us/Armor_penetration) | Proportional bonus armor scaling clamped to `0` at `reduced <= 0` | `law_res_05_bonus_armor_clamps_to_zero_when_reduced_le_zero` |
| `LAW-RES-06` | [True_damage](https://wiki.leagueoflegends.com/en-us/True_damage) | True damage ignores positive/negative resistance, Rock Solid, magic amp | `law_res_06_true_damage_ignores_all_resistances_and_amps` |
| `LAW-RES-07` | [Warden's_Mail](https://wiki.leagueoflegends.com/en-us/Warden%27s_Mail) | Rock Solid capped flat physical reduction applies pre-armor | `law_res_07_rock_solid_capped_flat_physical_reduction` |
| `LAW-RES-08` | [Abyssal_Mask](https://wiki.leagueoflegends.com/en-us/Abyssal_Mask) | Magic amp multiplies post-MR magic damage only | `law_res_08_magic_amp_only_affects_magic` |
| `LAW-RES-09` | [Armor#Stacking_armor](https://wiki.leagueoflegends.com/en-us/Armor#Stacking_armor) | Linear EHP `HP*(1 + r/100)` for `r >= 0` (zero diminishing returns) | `law_res_09_linear_effective_health_no_diminishing_returns` |
| `LAW-CRIT-01..02` | [Critical_strike](https://wiki.leagueoflegends.com/en-us/Critical_strike) / [Randuin's_Omen](https://wiki.leagueoflegends.com/en-us/Randuin%27s_Omen) | 200% base + IE bonus; Randuin reduces Phys/Magic crits, NOT True crits | `law_crit_01_02_base_ie_and_randuin_true_exemption` |
| `LAW-CRIT-03` | [Critical_strike](https://wiki.leagueoflegends.com/en-us/Critical_strike) | Expected auto multiplier affine in `crit_chance ∈ [0,1]` | `law_crit_03_expected_crit_multiplier_affine` |
| `LAW-REC-01..02` | [Heal_and_shield_power](https://wiki.leagueoflegends.com/en-us/Heal_and_shield_power) / [Grievous_Wounds](https://wiki.leagueoflegends.com/en-us/Grievous_Wounds) | HSP amplifies heals & shields ONLY (never vamp/regen); GW never stacks, never cuts shields | `law_rec_01_02_hsp_and_grievous_partition` |
| `LAW-REC-03..04` | [Omnivamp](https://wiki.leagueoflegends.com/en-us/Vamp) / [Life_steal](https://wiki.leagueoflegends.com/en-us/Life_steal) | Omnivamp heals off Phys/Magic/True; Lifesteal heals ONLY off Phys basic/on-hit | `law_rec_03_04_omnivamp_vs_lifesteal` |
| `LAW-SHIELD-01` | [Shield](https://wiki.leagueoflegends.com/en-us/Shield) | Exact HP, damage_taken, overkill, and shield pool conservation (2,000 fuzzed traces) | `law_shield_01_universal_conservation_fuzz` |
| `LAW-SHIELD-02` | [Shield](https://wiki.leagueoflegends.com/en-us/Shield) | Typed shields drain before General; True damage bypasses typed shields | `law_shield_02_typed_before_general_and_true_bypass` |
| `LAW-SHIELD-03..04` | [Lifeline](https://wiki.leagueoflegends.com/en-us/Lifeline) | Existing General shield drains before Lifeline threshold; triggers at most once | `law_shield_03_04_lifeline_after_existing_shield_and_once` |
| `LAW-SHIELD-05` | [The_Collector](https://wiki.leagueoflegends.com/en-us/The_Collector) | Execute books exact remaining HP into `health_damage` & `damage_taken` | `law_shield_05_collector_execute_exact_conservation` |
| `LAW-SHIELD-06` | [Morgana#Black_Shield](https://wiki.leagueoflegends.com/en-us/Morgana) | CC-immunity shield skips expired/depleted grants and finds active grant | `law_shield_06_black_shield_skips_depleted_finds_active` |
| `LAW-CC-01` | [Crowd_control](https://wiki.leagueoflegends.com/en-us/Crowd_control) | Root/Snare are hard CC yet allow attacks & casts | `law_cc_01_blocking_vs_non_blocking_partition` |
| `LAW-CC-02` | [Tenacity](https://wiki.leagueoflegends.com/en-us/Tenacity) | 0.3s floor for reducible CC; Airborne/Suppression/Stasis/Nearsight exempt | `law_cc_02_tenacity_floor_and_exemptions` |
| `LAW-CC-03..04` | [Cleanse](https://wiki.leagueoflegends.com/en-us/Cleanse) / [Quicksilver_Sash](https://wiki.leagueoflegends.com/en-us/Quicksilver_Sash) | Truncates active CC, preserves history & future (no immunity); QSS removes Suppression | `law_cc_03_04_cleanse_preserves_history_and_future_and_qss_suppression` |
| `LAW-CC-05` | [Crowd_control#Immunity](https://wiki.leagueoflegends.com/en-us/Crowd_control) | Active CC immunity blocks CC and expires cleanly | `law_cc_05_cc_immunity_window` |
| `LAW-FSM-01` | [Guardian_Angel](https://wiki.leagueoflegends.com/en-us/Guardian_Angel) | `Alive → ReviveStasis → Revived → Dead`; revives at most once | `law_fsm_01_life_revive_once_and_stasis` |
| `LAW-FSM-02` | [Braum#Unbreakable](https://wiki.leagueoflegends.com/en-us/Braum) / [Banshee's_Veil](https://wiki.leagueoflegends.com/en-us/Banshee%27s_Veil) | Braum E full-block precedes Banshee's Veil without spending spell shield | `law_fsm_02_braum_e_before_banshee_veil` |
| `LAW-FSM-03` | [Celestial_Opposition](https://wiki.leagueoflegends.com/en-us/Celestial_Opposition) | `Ready → Active (no refresh) → Cooldown → Ready` | `law_fsm_03_celestial_opposition_no_refresh` |
| `LAW-FSM-04` | [Bone_Plating](https://wiki.leagueoflegends.com/en-us/Bone_Plating) | 1st hit arms unreduced, next 3 reduced, 5th unreduced | `law_fsm_04_bone_plating_lifecycle` |
| `LAW-FSM-05..06` | [Doran's_Shield](https://wiki.leagueoflegends.com/en-us/Doran%27s_Shield) / [Serpent's_Fang](https://wiki.leagueoflegends.com/en-us/Serpent%27s_Fang) | Doran's refreshes without N-stacking; Serpent's Fang non-refreshing, stronger wins | `law_fsm_05_06_regen_refresh_and_venom_non_refresh` |
| `LAW-FSM-07` | [Manaflow_Band](https://wiki.leagueoflegends.com/en-us/Manaflow_Band) | Pure `available_at`, bounded token bucket, timed stack cap & expiry | `law_fsm_07_manaflow_purity_and_timed_stacks` |
| `LAW-WORLD-01` | [Ardent_Censer](https://wiki.leagueoflegends.com/en-us/Ardent_Censer) / [Staff_of_Flowing_Water](https://wiki.leagueoflegends.com/en-us/Staff_of_Flowing_Water) | Time-indexed stat buffs strictly on `[start, end)`, unique group dedup | `law_world_01_stat_buffs_strictly_time_indexed` |
| `LAW-WORLD-02..03` | [Black_Cleaver](https://wiki.leagueoflegends.com/en-us/Black_Cleaver) / [Bloodletter's_Curse](https://wiki.leagueoflegends.com/en-us/Bloodletter%27s_Curse) | Unique shred dedup + impact-time 4-step Wiki order (no retroactive rescaling) | `law_world_02_03_unique_shred_dedup_and_impact_time_wiki_order` |
| `LAW-WORLD-04..06` | [Death's_Dance](https://wiki.leagueoflegends.com/en-us/Death%27s_Dance) / [Damage_over_time](https://wiki.leagueoflegends.com/en-us/Damage) | Dead/CC'd packet never consumes Braum E/Banshee; DoTs persist; blocked parent cancels DD bleed | `law_world_04_05_06_gate_order_dot_persistence_and_dd_linkage` |
| `LAW-WORLD-07` | Multi-Actor Conservation | 5v5 randomized traces satisfy exact trace & pool conservation | `law_world_07_5v5_trace_and_pool_conservation_fuzz` |
| `LAW-WORLD-08` | Symmetry & Monotonicity | Ally/Enemy side-swap invariance; armor monotonicity | `law_world_08_side_swap_symmetry_and_armor_monotonicity` |
| `LAW-TRUE-01` | [True_damage](https://wiki.leagueoflegends.com/en-us/True_damage) | Exempt from Braum wall, Celestial Opposition, Bone Plating; absorbed by General shield | `law_true_01_true_damage_immune_to_damage_reduction_but_absorbed_by_general_shield` |
| `LAW-SLOW-01` | [Slow](https://wiki.leagueoflegends.com/en-us/Slow) | Strongest slow wins (never stacks), slow resist multiplicative, 110 MS floor | `law_slow_01_strongest_slow_never_stacks_and_slow_resist` |
| `LAW-STEEL-01` | [Plated_Steelcaps](https://wiki.leagueoflegends.com/en-us/Plated_Steelcaps) | 12% basic-attack reduction; exempts spells and True damage | `law_steel_01_plated_steelcaps_basic_only_and_true_exempt` |
| `LAW-DD-01` | [Death's_Dance](https://wiki.leagueoflegends.com/en-us/Death%27s_Dance) | Immediate + deferred bleed conservation; True damage never deferred | `law_dd_01_deaths_dance_conservation_and_true_exemption` |
| `LAW-HP-01` | [Health#Damage_based_on_health](https://wiki.leagueoflegends.com/en-us/Health) | `%max` invariant, `%current` falls with HP, `%missing` rises with HP | `law_hp_01_percent_health_damage_monotonicity` |
| `LAW-CONV-01` | [Rabadon's_Deathcap](https://wiki.leagueoflegends.com/en-us/Rabadon%27s_Deathcap) / [Seraph's_Embrace](https://wiki.leagueoflegends.com/en-us/Seraph%27s_Embrace) | Flat → Conversion passives → `%AP` multipliers (no circular amplification) | `law_conv_01_conversion_feeds_into_rabadon_not_vice_versa` |
| `LAW-ONEROT-01..04` | Fast One-Rotation Kernel | >350-event memory safety, Malignance negative MR, Shadowflame/Horizon order, bounds | `law_onerot_01..04` |
