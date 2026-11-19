# ADR-0010: Migrate from Fusion via add-in export, not by reverse-engineering .f3d

Status: accepted

## Decision
A Fusion add-in exports bodies to STEP and structure (params, sketches, features, joints) to JSON using the official API. RoboCAD imports at L1 (geometry) or L2 (parametric rebuild, verified against exported metrics).

## Consequences
+ Reliable, repeatable, no format-reversing or legal gray area.
- Needs Fusion installed during export; unsupported features fall back to geometry-only.
