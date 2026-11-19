# ADR-0003: One command layer for GUI and AI

Status: accepted

## Decision
Every model mutation is a typed command (`robocad/commands/`) with validation, atomic apply, undo, events, journal. GUI and AI call the same commands via the same server. No other code path mutates the model.

## Consequences
+ Anything a human can do, AI can do; one set of tests.
+ Natural place for locks, steps, stop, actor tracking.
- GUI interactions (dragging) must be expressed as commands with coalescing for undo.
