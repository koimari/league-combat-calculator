---- MODULE ShieldLifecycle ----
EXTENDS Integers, Sequences

\* Formal specification of ShieldPools + Lifeline (ThresholdShield) + Execute
\* Mirrors: src/calculator/shield_ledger.py, src/calculator/shield_pools.py,
\*          src/calculator/survival/transitions.py (_apply_damage execute branch)
\*
\* Constants:
\*   InitHP: starting & max health
\*   Threshold: Lifeline trigger HP threshold (e.g. 30% of InitHP)
\*   LifelineAmt: shield granted when Lifeline triggers
\*   DrainGeneralBeforeLifeline: TRUE (fixed) vs FALSE (buggy pre-fix code)
\*   ExecuteBooksHealthDamage: TRUE (fixed) vs FALSE (buggy pre-fix code)

CONSTANTS InitHP, Threshold, LifelineAmt, DrainGeneralBeforeLifeline, ExecuteBooksHealthDamage

VARIABLES
    hp,
    genShield,
    magicShield,
    lifelineArmed,
    lifelineTriggered,
    healthDamage,
    shieldAbsorbed,
    overkill,
    damageTaken,
    totalGranted,
    shieldExpired,
    prematureLifeline,
    steps

vars == <<hp, genShield, magicShield, lifelineArmed, lifelineTriggered,
          healthDamage, shieldAbsorbed, overkill, damageTaken,
          totalGranted, shieldExpired, prematureLifeline, steps>>

MaxSteps == 4

Min(a, b) == IF a <= b THEN a ELSE b
Max(a, b) == IF a >= b THEN a ELSE b

Init ==
    /\ hp = InitHP
    /\ genShield = 4
    /\ magicShield = 2
    /\ lifelineArmed = TRUE
    /\ lifelineTriggered = FALSE
    /\ healthDamage = 0
    /\ shieldAbsorbed = 0
    /\ overkill = 0
    /\ damageTaken = 0
    /\ totalGranted = 6
    /\ shieldExpired = 0
    /\ prematureLifeline = FALSE
    /\ steps = 0

\* Action: AbsorbDamage(dmg, dtype) — models shield_ledger.absorb()
AbsorbDamage(dmg, dtype) ==
    /\ steps < MaxSteps
    /\ hp > 0
    /\ IF DrainGeneralBeforeLifeline THEN
           LET usedTyped == IF dtype = "magic" THEN Min(magicShield, dmg) ELSE 0
               rem1      == dmg - usedTyped
               usedGen1  == Min(genShield, rem1)
               rem2      == rem1 - usedGen1
               shouldArm == lifelineArmed /\ ~lifelineTriggered /\ (hp - rem2 < Threshold)
               llGrant   == IF shouldArm THEN LifelineAmt ELSE 0
               usedLL    == IF shouldArm THEN Min(llGrant, rem2) ELSE 0
               rem3      == rem2 - usedLL
               hpDmg     == Min(rem3, hp)
               ovk       == rem3 - hpDmg
           IN  /\ magicShield' = magicShield - usedTyped
               /\ genShield' = (genShield - usedGen1) + (llGrant - usedLL)
               /\ lifelineArmed' = IF shouldArm THEN FALSE ELSE lifelineArmed
               /\ lifelineTriggered' = IF shouldArm THEN TRUE ELSE lifelineTriggered
               /\ hp' = hp - hpDmg
               /\ healthDamage' = healthDamage + hpDmg
               /\ shieldAbsorbed' = shieldAbsorbed + usedTyped + usedGen1 + usedLL
               /\ overkill' = overkill + ovk
               /\ damageTaken' = damageTaken + dmg
               /\ totalGranted' = totalGranted + llGrant
               /\ UNCHANGED <<shieldExpired, prematureLifeline>>
               /\ steps' = steps + 1
       ELSE
           \* Pre-fix bug: shield_ledger.py:103-126 checks Lifeline BEFORE draining general shield!
           LET usedTyped == IF dtype = "magic" THEN Min(magicShield, dmg) ELSE 0
               rem1      == dmg - usedTyped
               \* True post-general-shield HP would be hp - Max(0, rem1 - genShield)
               wouldCrossAfterGen == (hp - Max(0, rem1 - genShield)) < Threshold
               shouldArm == lifelineArmed /\ ~lifelineTriggered /\ (hp - rem1 < Threshold)
               llGrant   == IF shouldArm THEN LifelineAmt ELSE 0
               usedGen   == Min(genShield + llGrant, rem1)
               rem2      == rem1 - usedGen
               hpDmg     == Min(rem2, hp)
               ovk       == rem2 - hpDmg
           IN  /\ magicShield' = magicShield - usedTyped
               /\ genShield' = (genShield + llGrant) - usedGen
               /\ lifelineArmed' = IF shouldArm THEN FALSE ELSE lifelineArmed
               /\ lifelineTriggered' = IF shouldArm THEN TRUE ELSE lifelineTriggered
               /\ hp' = hp - hpDmg
               /\ healthDamage' = healthDamage + hpDmg
               /\ shieldAbsorbed' = shieldAbsorbed + usedTyped + usedGen
               /\ overkill' = overkill + ovk
               /\ damageTaken' = damageTaken + dmg
               /\ totalGranted' = totalGranted + llGrant
               /\ prematureLifeline' = (prematureLifeline \/ (shouldArm /\ ~wouldCrossAfterGen))
               /\ UNCHANGED shieldExpired
               /\ steps' = steps + 1

\* Action: ExpireGeneralShield — models shield_pools.expire_timed()
ExpireGeneralShield ==
    /\ steps < MaxSteps
    /\ genShield > 0
    /\ shieldExpired' = shieldExpired + genShield
    /\ genShield' = 0
    /\ steps' = steps + 1
    /\ UNCHANGED <<hp, magicShield, lifelineArmed, lifelineTriggered,
                   healthDamage, shieldAbsorbed, overkill, damageTaken,
                   totalGranted, prematureLifeline>>

\* Action: ExecuteTarget — models transitions.py:3716-3747 Collector execute below 5% HP
ExecuteTarget ==
    /\ steps < MaxSteps
    /\ hp > 0
    /\ hp <= 1
    /\ IF ExecuteBooksHealthDamage THEN
           /\ healthDamage' = healthDamage + hp
           /\ damageTaken' = damageTaken + hp
       ELSE
           \* Pre-fix bug: sets pools.health = 0.0 without updating health_damage/damage_taken
           /\ UNCHANGED <<healthDamage, damageTaken>>
    /\ hp' = 0
    /\ steps' = steps + 1
    /\ UNCHANGED <<genShield, magicShield, lifelineArmed, lifelineTriggered,
                   shieldAbsorbed, overkill, totalGranted, shieldExpired, prematureLifeline>>

Next ==
    \/ \E dmg \in {2, 5, 8} : \E dtype \in {"physical", "magic", "true"} : AbsorbDamage(dmg, dtype)
    \/ ExpireGeneralShield
    \/ ExecuteTarget

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ hp >= 0 /\ hp <= InitHP
    /\ genShield >= 0
    /\ magicShield >= 0
    /\ healthDamage >= 0
    /\ shieldAbsorbed >= 0
    /\ overkill >= 0
    /\ damageTaken >= 0

\* Invariant 1: Health Conservation (every lost HP is accounted for in healthDamage)
HealthConservation == (InitHP - hp) = healthDamage

\* Invariant 2: Total Damage Conservation (damageTaken == shieldAbsorbed + healthDamage + overkill)
DamageConservation == damageTaken = shieldAbsorbed + healthDamage + overkill

\* Invariant 3: Shield Conservation (totalGranted == shieldAbsorbed + shieldExpired + genShield + magicShield)
ShieldConservation == totalGranted = shieldAbsorbed + shieldExpired + genShield + magicShield

\* Invariant 4: Lifeline never arms prematurely when existing general shield prevents threshold crossing
NoPrematureLifeline == ~prematureLifeline

\* Invariant 5: Lifeline arms at most once
LifelineAtMostOnce == lifelineTriggered => ~lifelineArmed
====
