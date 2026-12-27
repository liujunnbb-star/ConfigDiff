"""ConfigDiff | strict experiment & deployment config drift auditor.

Offline, Python 3.9+ standard library only. Compares baseline and candidate
configs (JSON, .env, .ini, or flat/nested key-value YAML) with strict type
equality (`bool` vs `int`, `int` vs `str`), masks sensitive keys automatically,
flags locked-key mutations and type changes as ERROR, and reports added/removed/
changed keys. Writes drift.csv, report.json, and report.html.
"""
import argparse
import csv
import io
import json
import re
import sys
from html import escape
from pathlib import Path

SEV_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}
SENSITIVE_KEY_RE = re.compile(r"(?i)(?:api[_-]?key|token|secret|password|passwd|private[_-]?key|credential|auth)")


def issue(severity, code, key_path=None, message="", hint=""):
    return {
        "severity": severity,
        "code": code,
        "key": key_path,
        "message": message,
        "hint": hint,
    }


def _type_name(val):
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, str):
        return "str"
    if isinstance(val, list):
        return "list"
    return type(val).__name__


def _strict_equal(a, b):
    return type(a) is type(b) and a == b


def _flatten(obj, prefix="", out=None):
    if out is None:
        out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                _flatten(v, full, out)
            else:
                out[full] = v
    else:
        out[prefix or "root"] = obj
    return out


def _parse_scalar(raw):
    s = raw.strip()
    if s == "" or s.lower() in {"null", "none", "~"}:
        return None
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if re.match(r"^-?\d+$", s):
        return int(s)
    if re.match(r"^-?\d+\.\d+(?:[eE][+-]?\d+)?$", s):
        return float(s)
    return s


def _parse_simple_yaml(text, name):
    """Parse indentation-based key-value YAML mappings (stdlib only)."""
    flat = {}
    stack = []  # list of (indent, key)
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if ":" not in stripped:
            raise ValueError(f"{name}:{lineno}: expected 'key: value' mapping line")
        key, rest = stripped.split(":", 1)
        key = key.strip()
        rest = rest.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if rest == "":
            stack.append((indent, key))
        else:
            full = ".".join([k for _, k in stack] + [key])
            flat[full] = _parse_scalar(rest)
    return flat


def _parse_env(text):
    flat = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        if s.startswith("export "):
            s = s[len("export "):].strip()
        k, v = s.split("=", 1)
        flat[k.strip()] = _parse_scalar(v.strip())
    return flat


def _parse_ini(text):
    flat = {}
    section = ""
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith(("#", ";")):
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            key = f"{section}.{k.strip()}" if section else k.strip()
            flat[key] = _parse_scalar(v.strip())
    return flat


def load_config(path):
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise ValueError(f"config file not found: {p}")
    text = p.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError(f"config file is empty: {p}")
    ext = p.suffix.lower()
    if ext == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{p.name}: invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{p.name}: expected JSON object")
        return p.name, _flatten(data)
    if ext in {".yml", ".yaml"}:
        return p.name, _parse_simple_yaml(text, p.name)
    if ext == ".env" or p.name.startswith(".env"):
        return p.name, _parse_env(text)
    if ext in {".ini", ".cfg"}:
        return p.name, _parse_ini(text)
    raise ValueError(f"unsupported config extension '{ext}' (use .json, .yml/.yaml, .env, .ini/.cfg)")


def _display_val(key, val):
    if SENSITIVE_KEY_RE.search(key):
        return "<REDACTED>"
    return json.dumps(val, ensure_ascii=False)


def diff_configs(base_path, cand_path, locked_keys=None):
    b_name, base = load_config(base_path)
    c_name, cand = load_config(cand_path)
    locked = {k.strip() for k in (locked_keys or []) if k.strip()}

    issues = []
    rows = []
    all_keys = sorted(set(base) | set(cand))
    counts = {"added": 0, "removed": 0, "changed": 0, "type_changed": 0, "unchanged": 0}

    for k in all_keys:
        in_b = k in base
        in_c = k in cand
        if in_b and not in_c:
            status = "removed"
            counts["removed"] += 1
            sev = "ERROR" if k in locked else "WARN"
            code = "LOCKED_KEY_REMOVED" if k in locked else "KEY_REMOVED"
            issues.append(issue(
                sev, code, k,
                f"key '{k}' was removed (was {_display_val(k, base[k])})",
                "Restore removed setting or confirm intentional deprecation.",
            ))
            rows.append({"key": k, "status": status, "before": _display_val(k, base[k]), "after": "", "before_type": _type_name(base[k]), "after_type": ""})
        elif in_c and not in_b:
            status = "added"
            counts["added"] += 1
            issues.append(issue(
                "INFO", "KEY_ADDED", k,
                f"new key '{k}' added ({_display_val(k, cand[k])})",
                "Confirm the new parameter is documented and expected.",
            ))
            rows.append({"key": k, "status": status, "before": "", "after": _display_val(k, cand[k]), "before_type": "", "after_type": _type_name(cand[k])})
        else:
            bv, cv = base[k], cand[k]
            if _strict_equal(bv, cv):
                counts["unchanged"] += 1
                continue
            bt, ct = _type_name(bv), _type_name(cv)
            if bt != ct:
                status = "type_changed"
                counts["type_changed"] += 1
                issues.append(issue(
                    "ERROR", "TYPE_DRIFT", k,
                    f"key '{k}' changed type from {bt} ({_display_val(k, bv)}) to {ct} ({_display_val(k, cv)})",
                    "Fix silent type drift (e.g. int vs str or bool vs int).",
                ))
            else:
                status = "changed"
                counts["changed"] += 1
                if k in locked:
                    issues.append(issue(
                        "ERROR", "LOCKED_KEY_MODIFIED", k,
                        f"locked key '{k}' changed from {_display_val(k, bv)} to {_display_val(k, cv)}",
                        "Revert mutation to locked experiment/production key or update baseline.",
                    ))
                else:
                    issues.append(issue(
                        "WARN", "VALUE_CHANGED", k,
                        f"key '{k}' changed from {_display_val(k, bv)} to {_display_val(k, cv)}",
                        "Verify this parameter change was intentional.",
                    ))
            rows.append({"key": k, "status": status, "before": _display_val(k, bv), "after": _display_val(k, cv), "before_type": bt, "after_type": ct})

    issues.sort(key=lambda item: (SEV_ORDER[item["severity"]], item.get("key") or "", item["code"]))
    sev_counts = {sev: sum(1 for i in issues if i["severity"] == sev) for sev in SEV_ORDER}
    return {
        "summary": {
            "baseline": b_name,
            "candidate": c_name,
            "total_keys": len(all_keys),
            "unchanged": counts["unchanged"],
            "changed": counts["changed"],
            "type_changed": counts["type_changed"],
            "added": counts["added"],
            "removed": counts["removed"],
            "errors": sev_counts["ERROR"],
            "warnings": sev_counts["WARN"],
            "infos": sev_counts["INFO"],
        },
        "rows": rows,
        "issues": issues,
    }


def render_csv(report):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["key", "status", "before_type", "after_type", "before", "after"])
    for r in report["rows"]:
        writer.writerow([r["key"], r["status"], r["before_type"], r["after_type"], r["before"], r["after"]])
    return buf.getvalue()


def render_html(report):
    def h(val):
        return escape(str(val), quote=True)

    s = report["summary"]
    rows = "".join(
        f'<tr><td><span class="badge {h(i["severity"])}">{h(i["severity"])}</span></td>'
        f'<td><code>{h(i["code"])}</code></td><td><code>{h(i.get("key") or "—")}</code></td>'
        f'<td>{h(i["message"])}</td><td>{h(i["hint"])}</td></tr>'
        for i in report["issues"]
    ) or '<tr><td colspan="5">Configurations are identical.</td></tr>'
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>ConfigDiff · Configuration Drift Report</title><style>"
        "*{box-sizing:border-box}body{margin:0 auto;padding:5vw 4vw;max-width:1040px;"
        "font:15px/1.55 system-ui,sans-serif;color:#1e2a2d;background:#faf8f2}"
        "header{font:bold 13px/1.2 ui-monospace,Consolas,monospace;letter-spacing:2.4px;color:#0b6158}"
        "h1{font:normal clamp(28px,5vw,44px) Georgia,serif;margin:18px 0 6px}p{color:#58686b}"
        ".cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:22px 0}"
        ".card{background:#fff;border:1px solid #e2ded2;border-radius:10px;padding:14px 16px}"
        ".card b{display:block;font:700 26px/1.1 Georgia,serif;margin-bottom:4px}"
        ".card span{font:600 11px ui-monospace,Consolas,monospace;color:#6a787a}"
        ".card.ERROR b{color:#b23a2a}.card.WARN b{color:#9a6a00}section{margin:30px 0}"
        "h2{font:normal 24px Georgia,serif}"
        "table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2ded2;font-size:14px}"
        "th,td{padding:9px;border-bottom:1px solid #ece8dc;text-align:left;vertical-align:top}"
        "th{background:#f1eee4;font:600 11px ui-monospace,Consolas,monospace;text-transform:uppercase;color:#526265}"
        ".badge{display:inline-block;padding:2px 7px;border-radius:999px;font:700 11px ui-monospace,Consolas,monospace}"
        ".badge.ERROR{background:#f7dfd9;color:#9c2f20}.badge.WARN{background:#f6ecd0;color:#7c5600}"
        ".badge.INFO{background:#e1ebf5;color:#275278}"
        "code{font-family:ui-monospace,Consolas,monospace}"
        ".note{background:#fff;border-left:3px solid #0b6158;padding:12px 16px;margin:18px 0;color:#4c5c5f}"
        ".table-wrap{overflow-x:auto}</style>"
        "<header>◩ &nbsp; CONFIG DIFF &nbsp; / &nbsp; DRIFT REPORT</header>"
        "<h1>What changed between baseline and candidate configs?</h1>"
        f"<p><b>{h(s['baseline'])}</b> → <b>{h(s['candidate'])}</b> · keys <b>{s['total_keys']}</b> · "
        f"type drift <b>{s['type_changed']}</b> · changed <b>{s['changed']}</b></p>"
        f'<div class="cards"><div class="card ERROR"><b>{s["errors"]}</b><span>ERROR</span></div>'
        f'<div class="card WARN"><b>{s["warnings"]}</b><span>WARN</span></div>'
        f'<div class="card"><b>{s["type_changed"]}</b><span>TYPE DRIFT</span></div>'
        f'<div class="card"><b>{s["removed"]}</b><span>REMOVED</span></div></div>'
        '<section><h2>Findings</h2><div class="table-wrap"><table><thead><tr>'
        "<th>Severity</th><th>Code</th><th>Key</th><th>Finding</th><th>Fix Hint</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div></section>"
        '<div class="note">Sensitive keys (*KEY/*TOKEN/*SECRET/*PASSWORD) are automatically redacted in reports. '
        "Keep real configs local.<br><br>敏感键名已自动脱敏；真实配置文件与报告请留在本地。</div></html>"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    d_p = sub.add_parser("diff", help="compare two config files for value, type, and locked-key drift")
    d_p.add_argument("baseline", type=Path, help="baseline config (.json/.yml/.env/.ini)")
    d_p.add_argument("candidate", type=Path, help="candidate config (.json/.yml/.env/.ini)")
    d_p.add_argument("--locked-keys", default="", help="comma-separated dotted keys that must not change or be removed")
    d_p.add_argument("--out", type=Path, default=Path("out"), help="output report directory")
    args = parser.parse_args(argv)
    try:
        locked = [k.strip() for k in args.locked_keys.split(",") if k.strip()]
        report = diff_configs(args.baseline, args.candidate, locked_keys=locked)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "drift.csv").write_text(render_csv(report), encoding="utf-8")
        (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (args.out / "report.html").write_text(render_html(report), encoding="utf-8")
        s = report["summary"]
        print(
            f"CONFIG {s['baseline']} -> {s['candidate']}  KEYS {s['total_keys']}  "
            f"TYPE_DRIFT {s['type_changed']}  CHANGED {s['changed']}  ERROR {s['errors']}  WARN {s['warnings']}  INFO {s['infos']}"
        )
        for item in report["issues"]:
            print(f"  {item['severity']:<5} {item['code']} {item.get('key') or '-'} — {item['message']}")
        if s["errors"]:
            return 2
        if s["warnings"]:
            return 1
        return 0
    except (OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
