---- MODULE ManaflowCharges ----
EXTENDS Integers

\* Formal specification of Manaflow charge bank (Tear / Archangel's / Manamune / Winter's Approach)
\* Mirrors: src/calculator/manaflow_ledger.py
\*
\* Pre-fix bug: banked = 1 + (t \div Interval); available = Min(MaxCharges, banked - used).
\* Waiting multiple intervals lets banked grow unboundedly past MaxCharges, allowing
\* >MaxCharges rapid procs at a single timestamp!
\* Fixed model: explicit token bucket where charges refill up to MaxCharges as time advances.

CONSTANTS MaxCharges, ChargeInterval, MaxTime, UseTokenBucket

VARIABLES
    t,
    charges,       \* token bucket current charges (0..MaxCharges)
    nextRefillAt,  \* next charge refill timestamp
    used,          \* total procs spent
    burstCount,    \* procs spent at current timestamp t
    steps

vars == <<t, charges, nextRefillAt, used, burstCount, steps>>

Min(a, b) == IF a <= b THEN a ELSE b
Max(a, b) == IF a >= b THEN a ELSE b

Init ==
    /\ t = 0
    /\ charges = 1
    /\ nextRefillAt = ChargeInterval
    /\ used = 0
    /\ burstCount = 0
    /\ steps = 0

\* Advance time by dt >= 1 (discrete ticks)
AdvanceTime(dt) ==
    /\ t + dt <= MaxTime
    /\ LET nt == t + dt
       IN  /\ t' = nt
           /\ burstCount' = 0
           /\ IF UseTokenBucket THEN
                  IF charges = MaxCharges THEN
                      /\ charges' = MaxCharges
                      /\ nextRefillAt' = nt + ChargeInterval
                  ELSE IF nt >= nextRefillAt THEN
                      LET gained == 1 + ((nt - nextRefillAt) \div ChargeInterval)
                          newC   == Min(MaxCharges, charges + gained)
                      IN  /\ charges' = newC
                          /\ nextRefillAt' = IF newC = MaxCharges
                                             THEN nt + ChargeInterval
                                             ELSE nextRefillAt + gained * ChargeInterval
                  ELSE
                      /\ UNCHANGED <<charges, nextRefillAt>>
              ELSE
                  \* Pre-fix formula does not update token bucket; computes from t directly
                  /\ UNCHANGED <<charges, nextRefillAt>>
           /\ UNCHANGED <<used>>
           /\ steps' = steps + 1

\* Spend one Manaflow charge at current time t
SpendCharge ==
    /\ steps < 8
    /\ IF UseTokenBucket THEN
           /\ charges > 0
           /\ LET wasFull == (charges = MaxCharges)
              IN  /\ charges' = charges - 1
                  /\ nextRefillAt' = IF wasFull THEN t + ChargeInterval ELSE nextRefillAt
                  /\ used' = used + 1
                  /\ burstCount' = burstCount + 1
                  /\ UNCHANGED t
                  /\ steps' = steps + 1
       ELSE
           \* Pre-fix formula: banked = 1 + (t \div ChargeInterval); avail = Min(MaxCharges, banked - used)
           LET banked == 1 + (t \div ChargeInterval)
               avail  == Max(0, Min(MaxCharges, banked - used))
           IN  /\ avail > 0
               /\ used' = used + 1
               /\ burstCount' = burstCount + 1
               /\ UNCHANGED <<t, charges, nextRefillAt>>
               /\ steps' = steps + 1

Next ==
    \/ \E dt \in {1, 2, 4} : AdvanceTime(dt)
    \/ SpendCharge

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ t \in 0..MaxTime
    /\ charges \in 0..MaxCharges
    /\ used >= 0
    /\ burstCount >= 0

\* Invariant: You can NEVER spend more than MaxCharges at a single timestamp!
BurstBoundedByMaxCharges == burstCount <= MaxCharges

\* Invariant: Token bucket charges always stay in 0..MaxCharges
ChargesInBounds == charges >= 0 /\ charges <= MaxCharges
====
