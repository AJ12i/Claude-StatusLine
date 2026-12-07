# Claude Code Status Line (cost in €)

A single-file, stdlib-only Python status line for Claude Code, based on the
[official docs](https://code.claude.com/docs/en/statusline) and
[OzzyCzech/claude-code-statusline](https://github.com/OzzyCzech/claude-code-statusline).
The session cost is shown in **Euros**.

```
Opus 5.5 medium │ ━━━━━━━━━━ 67% │ €2.19 │ ⏱ 12m │ 5h:31% (1h23m) │ 7d:18% │ my-project (main) ✗ ↑1 │ +42 -3
```

| Segment | Source | Notes |
|---|---|---|
| Model | `model.display_name`, `effort.level`, `fast_mode` | |
| Context | `context_window.used_percentage` (falls back to token counts) | green < 50 %, yellow < 80 %, red ≥ 80 % |
| Cost | `cost.total_cost_usd` × USD→EUR rate | green < €1, yellow < €5, red ≥ €5 |
| Duration | `cost.total_duration_ms` | |
| Limits | `rate_limits.five_hour` / `seven_day` | Pro/Max only, with reset countdown |
| Project + git | `workspace.*`, `git status --porcelain=v2` | branch, `✗` dirty, `↑`/`↓` ahead/behind |
| Lines | `cost.total_lines_added/removed` | |

When the terminal is narrow (`COLUMNS`), it drops lines → duration → 7-day limit,
then moves the project/git segment to a second line.

## Exchange rate

The USD→EUR rate comes from the ECB-based [Frankfurter API](https://www.frankfurter.app/),
fetched at most once a day and cached in `~/.cache/claude-statusline/usd_eur.json`.
If the fetch fails, it uses the stale cached rate (or 0.92) and retries after an hour.

## Configuration (env vars, e.g. in the `env` block of `~/.claude/settings.json`)

- `STATUSLINE_USD_EUR=0.92` — fixed rate, no network calls
- `STATUSLINE_CACHE_DIR` — cache location
- `STATUSLINE_NO_GIT=1` — skip the git segment

## Install

```json
{
  "statusLine": {
    "type": "command",
    "command": "python3 /path/to/statusline.py",
    "refreshInterval": 30
  }
}
```

## Test

```sh
python3 -m unittest test_statusline.py
```
