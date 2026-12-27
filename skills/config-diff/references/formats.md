# ConfigDiff Formats & Rules

## Supported Configs

- Nested `.json` objects
- Indentation-based key-value `.yml` / `.yaml` mappings
- `.env` (`KEY=VALUE`) and `.ini` / `.cfg` sections

## Finding Codes

- **ERROR**: `TYPE_DRIFT` (`bool` vs `int`, `int` vs `str`, etc.), `LOCKED_KEY_MODIFIED`, `LOCKED_KEY_REMOVED`
- **WARN**: `VALUE_CHANGED`, `KEY_REMOVED`
- **INFO**: `KEY_ADDED`

## Exit Codes

- `0`: identical or INFO-only
- `1`: WARN only
- `2`: ERROR or invalid input
