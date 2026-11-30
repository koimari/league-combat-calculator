---- MODULE SurvivalActorLifecycle ----
EXTENDS Integers

\* Formal specification of the explicit Survival Actor state machines:
\*   1) LifePhase: Alive -> ReviveStasis -> Revived -> Dead
\*   2) CelestialOppositionFSM: Ready -> Lingering -> Cooldown -> Ready
\*   3) RegenWindowFSM (Doran's Shield): single active window (no N-times stacking!)
\*   4) ProjectileDefense (Braum): only checked AFTER attacker-alive/CC gate
\*   5) DamageDeferral (Death's Dance): deferred bleed linked to parent hit outcome
\*
\* Mirrors: src/calculator/state_machines.py & src/calculator/survival/transitions.py

CONSTANTS FixedFSM

VARIABLES
    t,
    lifePhase,          \* "Alive" | "ReviveStasis" | "Revived" | "Dead"
    reviveAvailable,
    celestialPhase,     \* "Ready" | "Lingering" | "Cooldown"
    celestialUntil,
    celestialReadyAt,
    doransActiveCount,  \* number of concurrent Doran's Shield regen schedules
    braumUses,          \* 0..1
    attackerDead,
    parentBlocked,
    deferredBleedLanded,
    steps

vars == <<t, lifePhase, reviveAvailable, celestialPhase, celestialUntil,
          celestialReadyAt, doransActiveCount, braumUses, attackerDead,
          parentBlocked, deferredBleedLanded, steps>>

MaxTime == 6

Init ==
    /\ t = 0
    /\ lifePhase = "Alive"
    /\ reviveAvailable = TRUE
    /\ celestialPhase = "Ready"
    /\ celestialUntil = 0
    /\ celestialReadyAt = 0
    /\ doransActiveCount = 0
    /\ braumUses = 1
    /\ attackerDead = FALSE
    /\ parentBlocked = FALSE
    /\ deferredBleedLanded = FALSE
    /\ steps = 0

Tick ==
    /\ t < MaxTime
    /\ steps < 8
    /\ LET nt == t + 1
       IN  /\ t' = nt
           /\ IF FixedFSM THEN
                  IF celestialPhase = "Lingering" /\ nt >= celestialUntil THEN
                      /\ celestialPhase' = "Cooldown"
                      /\ UNCHANGED <<celestialUntil, celestialReadyAt>>
                  ELSE IF celestialPhase = "Cooldown" /\ nt >= celestialReadyAt THEN
                      /\ celestialPhase' = "Ready"
                      /\ UNCHANGED <<celestialUntil, celestialReadyAt>>
                  ELSE
                      /\ UNCHANGED <<celestialPhase, celestialUntil, celestialReadyAt>>
              ELSE
                  /\ UNCHANGED <<celestialPhase, celestialUntil, celestialReadyAt>>
           /\ UNCHANGED <<lifePhase, reviveAvailable, doransActiveCount,
                          braumUses, attackerDead, parentBlocked, deferredBleedLanded>>
           /\ steps' = steps + 1

\* Incoming hit at current time t (arms Celestial Opposition + Doran's Shield)
TakeHit ==
    /\ steps < 8
    /\ lifePhase \in {"Alive", "Revived"}
    /\ ~attackerDead
    /\ IF FixedFSM THEN
           /\ IF celestialPhase = "Ready" THEN
                  /\ celestialPhase' = "Lingering"
                  /\ celestialUntil' = t + 2
                  /\ celestialReadyAt' = t + 5
              ELSE
                  /\ UNCHANGED <<celestialPhase, celestialUntil, celestialReadyAt>>
           \* Single active Doran's Shield window (refresh, never stack!)
           /\ doransActiveCount' = 1
       ELSE
           \* Pre-fix bug 1: Celestial refreshes linger on every hit & ignores cooldown!
           /\ celestialPhase' = "Lingering"
           /\ celestialUntil' = t + 2
           /\ celestialReadyAt' = t + 5
           \* Pre-fix bug 2: Doran's Shield schedules a brand new stack on every hit!
           /\ doransActiveCount' = doransActiveCount + 1
    /\ UNCHANGED <<t, lifePhase, reviveAvailable, braumUses, attackerDead,
                   parentBlocked, deferredBleedLanded>>
    /\ steps' = steps + 1

\* Attacker dies, then a queued projectile packet from dead attacker reaches defender
AttackerDiesAndPacketArrives ==
    /\ steps < 8
    /\ ~attackerDead
    /\ braumUses = 1
    /\ attackerDead' = TRUE
    /\ IF FixedFSM THEN
           \* Attacker-dead gate runs BEFORE Braum full-block consumption!
           /\ braumUses' = braumUses
       ELSE
           \* Pre-fix bug: _prepare_full_block ran BEFORE attacker_dead gate!
           /\ braumUses' = braumUses - 1
    /\ UNCHANGED <<t, lifePhase, reviveAvailable, celestialPhase, celestialUntil,
                   celestialReadyAt, doransActiveCount, parentBlocked, deferredBleedLanded>>
    /\ steps' = steps + 1

\* Parent hit is blocked by Spell Shield/Stasis, then its Death's Dance deferred tick arrives
BlockedParentDeferredTick ==
    /\ steps < 8
    /\ ~parentBlocked
    /\ parentBlocked' = TRUE
    /\ IF FixedFSM THEN
           \* Trigger-linked: blocked parent skips deferred bleed!
           /\ deferredBleedLanded' = FALSE
       ELSE
           \* Pre-fix bug: deferred ticks had no _trigger_event_id and still landed!
           /\ deferredBleedLanded' = TRUE
    /\ UNCHANGED <<t, lifePhase, reviveAvailable, celestialPhase, celestialUntil,
                   celestialReadyAt, doransActiveCount, braumUses, attackerDead>>
    /\ steps' = steps + 1

\* Lethal damage -> ReviveStasis (if GA/Zilean available) or Dead
TakeLethal ==
    /\ steps < 8
    /\ lifePhase \in {"Alive", "Revived"}
    /\ IF reviveAvailable THEN
           /\ lifePhase' = "ReviveStasis"
           /\ reviveAvailable' = FALSE
       ELSE
           /\ lifePhase' = "Dead"
           /\ UNCHANGED reviveAvailable
    /\ UNCHANGED <<t, celestialPhase, celestialUntil, celestialReadyAt,
                   doransActiveCount, braumUses, attackerDead, parentBlocked,
                   deferredBleedLanded>>
    /\ steps' = steps + 1

CompleteRevive ==
    /\ steps < 8
    /\ lifePhase = "ReviveStasis"
    /\ lifePhase' = "Revived"
    /\ UNCHANGED <<t, reviveAvailable, celestialPhase, celestialUntil,
                   celestialReadyAt, doransActiveCount, braumUses, attackerDead,
                   parentBlocked, deferredBleedLanded>>
    /\ steps' = steps + 1

Next ==
    \/ Tick
    \/ TakeHit
    \/ AttackerDiesAndPacketArrives
    \/ BlockedParentDeferredTick
    \/ TakeLethal
    \/ CompleteRevive

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ lifePhase \in {"Alive", "ReviveStasis", "Revived", "Dead"}
    /\ celestialPhase \in {"Ready", "Lingering", "Cooldown"}
    /\ braumUses \in 0..1

\* Invariant 1: Doran's Shield NEVER stacks more than 1 concurrent regen window
DoransSingleWindow == doransActiveCount <= 1

\* Invariant 2: A dead attacker's skipped packet NEVER consumes Braum's block
DeadAttackerNeverConsumesBlock == attackerDead => (braumUses = 1)

\* Invariant 3: A blocked parent hit NEVER deals Death's Dance deferred bleed
BlockedParentNeverBleeds == parentBlocked => ~deferredBleedLanded

\* Invariant 4: Celestial Opposition cannot linger past its initial t0+2 window (i.e. t=3+ if hit at t=0..1)
\* More generally: once lingering, celestialUntil never exceeds celestialReadyAt - 3
CelestialDoesNotExtendForever ==
    (celestialPhase = "Lingering") => (t < celestialUntil \/ t = 0)

\* Invariant 5: Revive can happen at most once
ReviveAtMostOnce == (lifePhase = "Revived") => ~reviveAvailable
====
