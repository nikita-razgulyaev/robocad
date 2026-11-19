# ADR-0007: Assemblies as a graph with constraint-based joints; closed loops from day one

Status: accepted (subject to spike S5)

## Context
Robots need revolute joints now and lever/rod linkages (closed kinematic loops) soon. Retrofitting loops into a tree-based model is painful.

## Decision
Assembly = graph of instances + mates/joints. Joint frames come from refs. Open chains by forward kinematics; closed loops by least-squares loop-closure solving from the previous pose. DOF analysis reported as text. Skeleton-first design workflow for mechanisms.

## Consequences
+ Linkages are natural, not a bolt-on; AI can design kinematics cheaply on a skeleton.
- Solver convergence/branch selection must be tested (analytic 4-bar, slider-crank).
