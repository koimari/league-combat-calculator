---- MODULE TimedStacksAndCleanse ----
EXTENDS Integers, Sequences

\* Formal specification of:
\*   1) TimedStackState (src/calculator/timed_stacks.py): apply_gain(amount), reset(to), expire
\*   2) Cleanse interval truncation (src/calculator/control_intervals.py): truncate_intervals
\*
\* Models pre-fix bugs (ClampGain=FALSE, FixReset=FALSE, PreserveFutureCC=FALSE) vs fixed explicit FSM.

CONSTANTS MaxStacks, ClampGain, FixReset, PreserveFutureCC

VARIABLES
    stacks,
    reportedStacks,
    futureCCPresent,
    futureCCDeleted,
    steps

vars == <<stacks, reportedStacks, futureCCPresent, futureCCDeleted, steps>>

Min(a, b) == IF a <= b THEN a ELSE b

Init ==
    /\ stacks = 0
    /\ reportedStacks = 0
    /\ futureCCPresent = TRUE
    /\ futureCCDeleted = FALSE
    /\ steps = 0

\* TimedStackState.apply_gain(amount) where amount \in {1, 2}
ApplyGain(amt) ==
    /\ steps < 4
    /\ stacks < MaxStacks
    /\ LET nextS == IF ClampGain THEN Min(MaxStacks, stacks + amt) ELSE stacks + amt
       IN  /\ stacks' = nextS
           /\ reportedStacks' = nextS
           /\ UNCHANGED <<futureCCPresent, futureCCDeleted>>
           /\ steps' = steps + 1

\* TimedStackState.reset(to=target) where target \in {0, 1, 2}
ResetTo(target) ==
    /\ steps < 4
    /\ target <= MaxStacks
    /\ stacks > 0
    /\ IF FixReset THEN
           /\ stacks' = target
           /\ reportedStacks' = target
       ELSE
           \* Pre-fix bug: wipes _entries to 0 while logging stacks_after=target
           /\ stacks' = 0
           /\ reportedStacks' = target
    /\ UNCHANGED <<futureCCPresent, futureCCDeleted>>
    /\ steps' = steps + 1

\* Cleanse at t=2 while a future CC interval [5, 7] exists in the list
CleanseNow ==
    /\ steps < 4
    /\ futureCCPresent
    /\ IF PreserveFutureCC THEN
           /\ futureCCPresent' = TRUE
           /\ futureCCDeleted' = FALSE
       ELSE
           \* Pre-fix bug: control_intervals.py:157 `start >= activation - EPS` deletes future CC!
           /\ futureCCPresent' = FALSE
           /\ futureCCDeleted' = TRUE
    /\ UNCHANGED <<stacks, reportedStacks>>
    /\ steps' = steps + 1

Next ==
    \/ \E amt \in {1, 2} : ApplyGain(amt)
    \/ \E target \in {0, 1, 2} : ResetTo(target)
    \/ CleanseNow

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ stacks >= 0
    /\ reportedStacks >= 0

StacksBounded == stacks <= MaxStacks
ResetMatchesState == stacks = reportedStacks
CleanseCreatesNoImmunity == ~futureCCDeleted
====
