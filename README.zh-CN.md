# ConfigDiff · 实验与部署配置漂移严格对比器

实验或部署配置里最隐蔽的坑往往不报语法错：`1000` 变成字符串 `"1000"`、`true` 变成整数 `1`，或者本该锁死的 `seed` / 数据集版本被人顺手改掉了。

ConfigDiff 是一个智能体 Skill 加离线 Python 对比器：支持 `.json`、`.yml`/`.yaml`、`.env`、`.ini`/`.cfg`，展开嵌套键路径后按严格类型相等对比，支持 `--locked-keys` 锁定核心不可变键，并自动将敏感键名（`*KEY/*TOKEN/*SECRET/*PASSWORD`）脱敏为 `<REDACTED>`。

## 一分钟体验

```sh
python skills/config-diff/scripts/config_diff.py diff demo/base.json demo/cand.json \
  --locked-keys seed,dataset.version --out demo/preview
```

合成配置对（`demo/base.json` -> `demo/cand.json`）精准抓出锁定键 `seed` 被修改（`42` -> `7`）、两处严格类型漂移（`int 1000` -> `str "1000"`、`bool true` -> `int 1`）、被删除的 `batch_size`、修改的 `lr`、新增的 `warmup_steps` 以及自动脱敏的 `api_token` —— 共 **3 个 ERROR、3 个 WARN、1 个 INFO**（退出码 `2`）。输出：`drift.csv`、`report.json`、`report.html`。

## 让智能体使用

把 `skills/config-diff` 复制到 `$CODEX_HOME/skills`、`~/.codex/skills` 或 `.claude/skills`。然后：

> 用 $config-diff 对比 baseline.json 和 candidate.json，锁定 seed 与 dataset.version，找出所有类型漂移和增删项。

## 范围与限制

- 离线、只用 Python 3.9+ 标准库（无 PyYAML 依赖，支持常规缩进键值对 YAML；复杂锚点/标签语法需完整 YAML 解析器）。
- 敏感键名自动脱敏为 `<REDACTED>`；真实配置文件与报告请留在本地。

## 许可证

MIT。`demo/` 中所有配置均为合成数据。
