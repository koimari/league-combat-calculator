---- MODULE ResistanceOrder ----
EXTENDS Integers

\* Formal specification of League of Legends Resistance Reduction & Penetration Order
\* Source of truth: https://wiki.leagueoflegends.com/en-us/Armor_penetration
\*   1. Flat reduction (can go < 0)
\*   2. Percent reduction (multiplicative, only if R > 0)
\*   3. Percent penetration (multiplicative, only if R > 0)
\*   4. Flat penetration / Lethality (only if R > 0, floors at 0)
\*
\* Mirrors: src/calculator/resistance.py, src/calculator/survival/transitions.py
\*          (_apply_cross_participant_modifiers)
\*
\* Pre-fix bug: cross-ally flat shred is applied to `baseline_effective_armor`
\* (post-penetration!) instead of raw armor pre-penetration, allowing lethality
\* to drive effective armor negative!

CONSTANTS ApplyShredBeforePen

VARIABLES
    rawArmor,
    allyFlatShred,
    pctPenPct,       \* e.g. 0 or 30 (representing 30%)
    lethality,
    effectiveArmor,
    done

vars == <<rawArmor, allyFlatShred, pctPenPct, lethality, effectiveArmor, done>>

Max(a, b) == IF a >= b THEN a ELSE b

\* Integer arithmetic scaled by 100 for exactness
ApplyPen(r, pct, flat) ==
    IF r <= 0 THEN r
    ELSE Max(0, ((r * (100 - pct)) \div 100) - flat)

Init ==
    /\ rawArmor \in {10, 30, 50, 100}
    /\ allyFlatShred \in {0, 10, 20}
    /\ pctPenPct \in {0, 30}
    /\ lethality \in {0, 18, 40}
    /\ effectiveArmor = rawArmor
    /\ done = FALSE

Compute ==
    /\ ~done
    /\ done' = TRUE
    /\ IF ApplyShredBeforePen THEN
           LET reduced == rawArmor - allyFlatShred
           IN  effectiveArmor' = ApplyPen(reduced, pctPenPct, lethality)
       ELSE
           \* Pre-fix bug: compute pair baseline_effective_armor first, then subtract allyFlatShred!
           LET baseline == ApplyPen(rawArmor, pctPenPct, lethality)
           IN  effectiveArmor' = baseline - allyFlatShred
    /\ UNCHANGED <<rawArmor, allyFlatShred, pctPenPct, lethality>>

Next == Compute

Spec == Init /\ [][Next]_vars

TypeOK == done \in BOOLEAN

\* Fundamental League Invariant:
\* Penetration (lethality / % pen) can NEVER make effective armor negative!
\* Effective armor can ONLY be negative if (rawArmor - allyFlatShred) < 0,
\* and even then effectiveArmor must equal (rawArmor - allyFlatShred), never lower!
PenetrationNeverAmplifies ==
    done => (
        /\ ((rawArmor - allyFlatShred) >= 0 => effectiveArmor >= 0)
        /\ ((rawArmor - allyFlatShred) < 0 => effectiveArmor = rawArmor - allyFlatShred)
    )
====
