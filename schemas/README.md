# schemas/

Source of truth for command parameters will be the pydantic models in `robocad/commands/`. JSON Schemas are generated into `schemas/generated/` (`make schemas`) and used by `api.describe`.

Hand-written schemas here cover shared formats that must exist before the code does:
- `error.schema.json` — error payload (`error.data`)
- `ref.schema.json` — stored reference binding
- `print_profile.schema.json` — `rules.json` → `print`
