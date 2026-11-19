# Testing

**Summary:** Numeric golden tests (volume, bbox, DOF, distances) plus scenario specs in JSON that replay command sequences. Reference-stability and performance tests are first-class.

## Layers
1. **Unit:** expression evaluator, selector parser, id allocation, solver adapter.
2. **Spec scenarios** (`tests/spec/*.json`): list of commands with expected results after chosen steps. Runner replays them through the JSON-RPC layer (same path as AI/GUI).
3. **Golden numbers:** compare volume, area, bbox, centroid, DOF, joint limits, contact angles with tolerances. No image diffs for correctness.
4. **Reference stability:** build a model, apply N parameter edits/reorders, assert every stored binding resolves to the intended entity (fingerprint match) or fails loudly.
5. **Persistence:** save → load → recompute equals original (hash of numeric metrics). Format migrations tested with old fixtures.
6. **Mechanism:** analytic cases (4-bar, slider-crank) vs closed-form angles; sweep contact detection against known geometry.
7. **Performance:** benchmarks with budgets from `vision.md`; fail on > 30% regression.
8. **Protocol:** every method has a schema, a success example and an error example; `api.describe` output is generated from the same schemas.

## Scenario format
```json
{ "name": "...", "steps": [ {"method": "...", "params": {...}, "expect": {"text_contains": "...", "metrics": {"Plate": {"vol": [5959.79, 0.01]}}}} ] }
```
`metrics` entries are `[value, tolerance]`.

## Conventions
- Tests never depend on topology indices.
- Each bug fix adds a scenario or unit test first.
- Tolerances: volume 0.01 mm3 (analytic shapes), length 0.001 mm, angle 0.05 deg unless stated.
