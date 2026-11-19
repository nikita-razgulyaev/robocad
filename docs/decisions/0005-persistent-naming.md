# ADR-0005: Persistent naming via roles, selectors and bindings

Status: accepted (subject to spike S1)

## Context
Topological naming breaks parametric models when upstream edits change face/edge indices (known FreeCAD issue). AI and human both need stable references.

## Decision
References are role refs (`f12:top`), named refs, or selector expressions. A used selector is stored as a binding (provenance + selector + fingerprint). Re-resolution: OCCT history maps, then selector re-evaluation, then fingerprint match. Disagreement → warning; no match → error and suspended feature. Never silent rebinding. Raw topology indices are never persisted.

## Consequences
+ Robust, explainable references; AI-friendly semantics.
- More work per feature (role maps); needs dedicated stability tests.
