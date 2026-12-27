# ConfigDiff

**Silent type coercions (`1000` vs `"1000"`, `true` vs `1`) and accidental edits to locked seeds or splits break experiments without raising a syntax error.**

ConfigDiff is an agent skill and offline Python config auditor for `.json`, `.yml`/`.yaml`, `.env`, and `.ini`/`.cfg` files. It compares flattened keys with strict type equality, protects `--locked-keys` against mutation or removal, and automatically redacts sensitive key values (`*KEY/*TOKEN/*SECRET/*PASSWORD`).

## Try it locally

```sh
python skills/config-diff/scripts/config_diff.py diff demo/base.json demo/cand.json \
  --locked-keys seed,dataset.version --out demo/preview
```

The synthetic pair (`demo/base.json` -> `demo/cand.json`) catches a locked `seed` mutation (`42` -> `7`), two strict type drifts (`int 1000` -> `str "1000"`, `bool true` -> `int 1`), a removed `batch_size`, a changed `lr`, an added `warmup_steps`, and a redacted `api_token` change — **3 ERROR, 3 WARN, 1 INFO** (exit code `2`). Outputs: `drift.csv`, `report.json`, `report.html`.

## Use with an agent

Copy `skills/config-diff` into `$CODEX_HOME/skills`, `~/.codex/skills`, or `.claude/skills`. Then:

> Use $config-diff to compare baseline.json and candidate.json with --locked-keys seed,dataset.version and flag any type drift or missing keys.

## Scope and limitations

- Offline, Python 3.9+ standard library only (supports indentation-based key-value YAML mappings without PyYAML; complex YAML anchors/tags require a full YAML parser).
- Automatically masks sensitive key names as `<REDACTED>`; keep real configs local.

## License

MIT. All config values in `demo/` are synthetic.
