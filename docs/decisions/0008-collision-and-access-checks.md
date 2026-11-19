# ADR-0008: Sweep-based collision and tiered detection

Status: accepted (method choice finalized by spike S4)

## Decision
Mechanism validation samples the joint range (default 2 deg step), solves the pose, checks limits and collisions, then refines contact angles by bisection (0.1 deg). Detection is tiered: pair filtering from the joint graph, AABB broad phase, narrow phase by mesh BVH if S4 proves it, otherwise OCCT common/min-distance. Access checks use generated keep-out solids intersected with the assembly state.

## Consequences
+ Cheap, deterministic, reports exact contact angles in text.
- Thin features between samples could be missed; mitigated by bisection on sign changes and by an optional finer step.
