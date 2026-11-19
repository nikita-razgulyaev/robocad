# Component library, inventory, preferences, decisions

**Summary:** AI picks real, parameterized components and fastener templates from the library, following the owner's inventory and preferences, and asks the owner (non-blocking) when a choice matters and no rule covers it.

## Component manifest (`library/components/<id>.json` + builder)
```json
{
  "id": "servo_mg90s",
  "kind": "servo",
  "verified": false,
  "source": null,
  "params": { "body_w": null, "body_d": null, "body_h": null },
  "ports": {
    "mount_hole.A": "axis,cyl,d=2.0 near=(...)",
    "output_axis": "axis"
  },
  "keepouts": { "horn_swing": "..." },
  "joints": { "output": { "type": "revolute", "axis": "output_axis", "limits": [-90, 90], "home": 0 } },
  "bom": { "name": "MG90S micro servo", "qty": 1 }
}
```
- **Never invent dimensions.** `verified: true` only when taken from a datasheet or measured by the owner; record `source`. Unverified components are usable but emit `W_UNVERIFIED`.
- Builder = Python function (build123d) producing the shape from params; ports are named refs on that shape.
- Library search: `lib.search(query, kind?, limit)` → compact list `id | kind | key dims | verified`.

## Fastener templates (seed data; ISO nominal values, verify against owner's actual hardware)

| Size | Head Ø (ISO 4762) | Head height | Nut AF (ISO 4032) | Nut thickness | Hex key |
|---|---|---|---|---|---|
| M2 | 3.8 | 2.0 | 4.0 | 1.6 | 1.5 |
| M2.5 | 4.5 | 2.5 | 5.0 | 2.0 | 2.0 |
| M3 | 5.5 | 3.0 | 5.5 | 2.4 | 2.5 |
| M4 | 7.0 | 4.0 | 7.0 | 3.2 | 3.0 |

Template = {id, screw, hole kind (clearance | tap | heatset | cbore | nutpocket), diameters from the print profile (hole_comp, fits), depths, access tool, keepout}. Examples of ids: `m3_clearance`, `m3_cbore`, `m3_nutpocket`, `m3_heatset`, `m3_selftap`. Heatset insert and self-tap hole diameters come from the owner's actual inserts/screws (placeholders until provided).
- A template instance creates: the hole feature, the fastener instance (BOM), the keep-out/access volume, and a `W_FIT` consistent tolerance.

## Inventory (`inventory.json`) — owner-filled
```json
{ "items": [ { "id": "screw_m3x10", "kind": "screw", "spec": "M3x10 ISO 4762", "qty": null } ] }
```
AI prefers inventory items; if it needs something not in inventory it says so (decision or note), never silently assumes.

## Preferences (`preferences.json`) — owner-filled / learned
Ranked options per joint type:
```json
{
  "cover_fastening":  ["m3_heatset", "m3_selftap"],
  "rotary_axis":      ["bearing_608", "printed_bushing"],
  "servo_mount":      ["bracket_screws_m2"],
  "separable_housing":["m3_heatset", "snap_fit"]
}
```
Rules:
- If a preference exists for the joint type → use first feasible option, no question.
- If none exists or none is feasible → create a decision.
- Answers can be remembered with scope `project` or `global`.

## Decision dialog
`decision.ask`:
```json
{
  "topic": "cover_fastening",
  "context": ["Base.face(top)", "Cover"],
  "options": [
    {"id": "heatset", "label": "4x M3 into heat-set inserts", "pros": "reusable, strong", "cons": "needs inserts", "recommended": true},
    {"id": "selftap", "label": "self-tapping screws", "pros": "simple", "cons": "3-4 disassemblies max"},
    {"id": "snap",    "label": "snap-fit", "pros": "no hardware", "cons": "brittle in PLA"}
  ],
  "default": "heatset"
}
```
- Non-blocking: the agent continues with `default`, marks affected features `provisional`, batches questions and presents them together at a convenient point.
- When answered, `decision.answer` updates affected features (agent or command re-applies) and optionally stores a preference.
- The UI shows pending decisions in the AI panel (see `ui.md`).
