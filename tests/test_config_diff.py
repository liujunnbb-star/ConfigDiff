"""Tests for ConfigDiff strict configuration drift auditor."""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "config-diff" / "scripts" / "config_diff.py"
spec = importlib.util.spec_from_file_location("config_diff", SCRIPT)
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


def run(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cd.main(args)
    return code, out.getvalue(), err.getvalue()


def write(root, name, content):
    p = root / name
    p.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return p


class ConfigDiffTests(unittest.TestCase):
    def test_identical_configs_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"seed": 42, "nested": {"lr": 0.001}})
            b = write(root, "b.json", {"seed": 42, "nested": {"lr": 0.001}})
            out = root / "out"
            code, stdout, _ = run(["diff", str(a), str(b), "--out", str(out)])
            self.assertEqual(code, 0, stdout)
            for fname in ("drift.csv", "report.json", "report.html"):
                self.assertTrue((out / fname).exists(), fname)

    def test_strict_type_drift_int_vs_str_and_bool_vs_int(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"n": 10, "flag": True})
            b = write(root, "b.json", {"n": "10", "flag": 1})
            rep = cd.diff_configs(a, b)
            td = [i for i in rep["issues"] if i["code"] == "TYPE_DRIFT"]
            self.assertEqual(len(td), 2)

    def test_locked_key_modified_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"seed": 1, "split": "heldout"})
            b = write(root, "b.json", {"seed": 2})
            rep = cd.diff_configs(a, b, locked_keys=["seed", "split"])
            codes = {i["code"] for i in rep["issues"]}
            self.assertIn("LOCKED_KEY_MODIFIED", codes)
            self.assertIn("LOCKED_KEY_REMOVED", codes)

    def test_sensitive_keys_redacted_in_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s1 = "secret_" + "alpha_123456"
            s2 = "secret_" + "beta_987654"
            a = write(root, "a.json", {"service_token": s1})
            b = write(root, "b.json", {"service_token": s2})
            rep = cd.diff_configs(a, b)
            dumped = json.dumps(rep)
            self.assertNotIn(s1, dumped)
            self.assertNotIn(s2, dumped)
            self.assertIn("<REDACTED>", dumped)

    def test_yaml_env_and_ini_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            y1 = write(root, "a.yml", "train:\n  lr: 0.001\n  epochs: 10\n")
            y2 = write(root, "b.yml", "train:\n  lr: 0.002\n  epochs: 10\n")
            self.assertEqual(cd.diff_configs(y1, y2)["summary"]["changed"], 1)

            e1 = write(root, "a.env", "PORT=8080\nDEBUG=true\n")
            e2 = write(root, "b.env", "PORT=9090\nDEBUG=true\n")
            self.assertEqual(cd.diff_configs(e1, e2)["summary"]["changed"], 1)

            i1 = write(root, "a.ini", "[app]\nworkers = 4\n")
            i2 = write(root, "b.ini", "[app]\nworkers = 8\n")
            self.assertEqual(cd.diff_configs(i1, i2)["summary"]["changed"], 1)

    def test_warn_only_exits_one_and_info_only_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"lr": 0.001})
            b = write(root, "b.json", {"lr": 0.002})
            self.assertEqual(run(["diff", str(a), str(b), "--out", str(root / "o1")])[0], 1)
            c = write(root, "c.json", {"lr": 0.001, "warmup": 100})
            self.assertEqual(run(["diff", str(a), str(c), "--out", str(root / "o2")])[0], 0)

    def test_html_escaping_and_csv_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"k": "<script>a</script>"})
            b = write(root, "b.json", {"k": "<script>b</script>"})
            rep = cd.diff_configs(a, b)
            html = cd.render_html(rep)
            self.assertIn("&lt;script&gt;a&lt;/script&gt;", html)
            self.assertNotIn("<script>a</script>", html)
            self.assertIn("key,status,before_type", cd.render_csv(rep))

    def test_invalid_inputs_return_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok = write(root, "ok.json", {"a": 1})
            bad = write(root, "bad.json", "{broken")
            txt = write(root, "x.txt", "a=1")
            self.assertEqual(run(["diff", str(root / "missing.json"), str(ok)])[0], 2)
            self.assertEqual(run(["diff", str(bad), str(ok)])[0], 2)
            self.assertEqual(run(["diff", str(txt), str(ok)])[0], 2)

    def test_demo_reproduces_expected_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            code, stdout, _ = run([
                "diff", str(ROOT / "demo" / "base.json"),
                str(ROOT / "demo" / "cand.json"),
                "--locked-keys", "seed,dataset.version",
                "--out", str(out),
            ])
            self.assertEqual(code, 2, stdout)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            codes = {i["code"] for i in rep["issues"]}
            for expected in ("LOCKED_KEY_MODIFIED", "TYPE_DRIFT", "VALUE_CHANGED", "KEY_REMOVED", "KEY_ADDED"):
                self.assertIn(expected, codes)

    def test_removed_key_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.json", {"a": 1, "b": 2})
            b = write(root, "b.json", {"a": 1})
            rep = cd.diff_configs(a, b)
            self.assertIn("KEY_REMOVED", [i["code"] for i in rep["issues"]])

    def test_yaml_invalid_line_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = write(Path(tmp), "bad.yml", "not_a_mapping_line\n")
            with self.assertRaises(ValueError):
                cd.load_config(bad)

    def test_export_prefix_in_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = write(root, "a.env", "export MODE=dev\n")
            b = write(root, "b.env", "MODE=prod\n")
            rep = cd.diff_configs(a, b)
            self.assertEqual(rep["summary"]["changed"], 1)


if __name__ == "__main__":
    unittest.main()
