# ADR-0001: Python core on OpenCASCADE (build123d/OCP), kernel isolated

Status: accepted (subject to spike S1/S2)

## Context
Owner is one developer writing code with AI help; knows Python and TypeScript. Needs a real B-rep kernel (booleans, fillets, shell, STEP). Writing a kernel is years of work. Commercial kernels (Parasolid/ACIS/CGM) are unaffordable.

## Decision
Core in Python 3.12 using build123d on OCP (OpenCASCADE). All kernel access is confined to `robocad/kernel/` behind our own wrapper types.

## Consequences
+ Fastest path to working CAD; AI writes Python/build123d well.
+ OCCT heavy work is native; Python is orchestration.
- OCCT fillet/boolean robustness is lower than Parasolid; need good error reporting.
- Large assemblies may stress Python; mitigate with caching, numpy, and moving proven hot paths to native code behind `kernel/`.

## Alternatives
C++ core + OCCT + Qt (fast but slow to develop, harder for AI-assisted work); Rust (immature CAD kernels); own kernel (rejected).
