---
name: config-diff
description: "Compare baseline and candidate experiment or deployment configs (JSON, .yml/.yaml, .env, .ini) offline with strict type equality (catching int vs str or bool vs int drift), locked-key protection, and automatic secret-key redaction. Use for 配置漂移对比、超参对比、环境变量检查、config diff, hyperparameter drift, locked config audit."
---

# ConfigDiff

Catch silent type coercions, mutated locked hyperparameters, and missing keys between baseline and candidate configs.

1. Identify the baseline and candidate config files (`.json`, `.yml`/`.yaml`, `.env`, `.ini`/`.cfg`) and any `--locked-keys` (e.g. `seed,dataset.version,eval.split`) that must stay invariant.
2. Run the offline diff:

   ```sh
   python "<skill>/scripts/config_diff.py" diff base.json cand.json --locked-keys seed,dataset.version --out "<report-dir>"
   ```

   Outputs: `drift.csv`, `report.json`, `report.html`.
   Exit codes: `0` identical or INFO-only additions, `1` WARN (value changed or key removed), `2` ERROR (`TYPE_DRIFT`, `LOCKED_KEY_MODIFIED`, `LOCKED_KEY_REMOVED`) or invalid input.
3. Resolve ERROR items first, then confirm every WARN value change or key removal with the user. Values for sensitive keys (`*KEY/*TOKEN/*SECRET/*PASSWORD`) are automatically masked as `<REDACTED>`. Keep real configs local.

See [the format guide](references/formats.md).
