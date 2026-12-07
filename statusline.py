#!/usr/bin/env python3
"""Claude Code status line with session cost shown in Euros.

Reads the status line JSON payload from stdin and prints one or two lines.
Stdlib only. Always exits 0 so Claude Code never blanks the line.

Env vars:
  STATUSLINE_USD_EUR      fixed USD->EUR rate (skips network lookup)
  STATUSLINE_CACHE_DIR    where the exchange-rate cache lives
                          (default ~/.cache/claude-statusline)
  STATUSLINE_NO_GIT       set to 1 to skip the git segment
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

FALLBACK_RATE = 0.92
RATE_TTL = 24 * 3600        # refresh live rate once a day
RETRY_AFTER_FAIL = 3600     # after a failed fetch, wait 1h before retrying
RATE_URL = "https://api.frankfurter.app/latest?from=USD&to=EUR"
WIDTH_RESERVE = 4

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"

SEP = f" {DIM}│{RESET} "
ANSI_RE = re.compile(r"\033\[[0-9;]*m|\033\]8;;[^\033]*\033\\")


def c(color, text):
    return f"{color}{text}{RESET}"


def visible_len(s):
    return len(ANSI_RE.sub("", s))


def get(d, *path, default=None):
    for key in path:
        if not isinstance(d, dict):
            return default
        d = d.get(key)
        if d is None:
            return default
    return d


def num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- EUR rate

def _cache_path():
    base = os.environ.get("STATUSLINE_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "claude-statusline")
    return os.path.join(base, "usd_eur.json")


def _read_cache(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass


def _fetch_rate():
    req = urllib.request.Request(RATE_URL, headers={"User-Agent": "statusline"})
    with urllib.request.urlopen(req, timeout=1.5) as resp:
        data = json.load(resp)
    rate = num(get(data, "rates", "EUR"))
    if not rate or rate <= 0:
        raise ValueError("no EUR rate in response")
    return rate


def get_usd_eur_rate(now=None, fetch=_fetch_rate):
    override = num(os.environ.get("STATUSLINE_USD_EUR"))
    if override and override > 0:
        return override

    now = time.time() if now is None else now
    path = _cache_path()
    cache = _read_cache(path)
    cached_rate = num(cache.get("rate"))
    fetched_at = num(cache.get("fetched_at"), 0)
    attempted_at = num(cache.get("attempted_at"), 0)

    if cached_rate and now - fetched_at < RATE_TTL:
        return cached_rate
    if now - attempted_at < RETRY_AFTER_FAIL:
        return cached_rate or FALLBACK_RATE

    try:
        rate = fetch()
        _write_cache(path, {"rate": rate, "fetched_at": now, "attempted_at": now})
        return rate
    except Exception:
        cache["attempted_at"] = now
        _write_cache(path, cache)
        return cached_rate or FALLBACK_RATE


# ---------------------------------------------------------------- formatting

def pct_color(p):
    if p < 50:
        return GREEN
    if p < 80:
        return YELLOW
    return RED


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d{h:02d}h"
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m"
    return f"{seconds}s"


def seg_model(data):
    name = get(data, "model", "display_name") or get(data, "model", "id") or "Claude"
    out = c(BOLD, name)
    effort = get(data, "effort", "level")
    if effort:
        out += " " + c(DIM, effort)
    if data.get("fast_mode") is True:
        out += " " + c(YELLOW, "fast")
    return out


def context_percent(data):
    cw = data.get("context_window") or {}
    p = num(cw.get("used_percentage"))
    if p is not None:
        return p
    size = num(cw.get("context_window_size"))
    usage = cw.get("current_usage")
    if size and isinstance(usage, dict):
        tokens = sum(num(usage.get(k), 0) for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        return tokens * 100 / size
    return None


def seg_context(data, bar=True):
    p = context_percent(data)
    if p is None:
        return None
    p = max(0.0, min(100.0, p))
    color = pct_color(p)
    label = f"{p:.0f}%"
    if not bar:
        return c(color, f"ctx {label}")
    filled = int(round(p / 10))
    bar_s = c(color, "━" * filled) + c(DIM, "━" * (10 - filled))
    return f"{bar_s} {c(color, label)}"


def seg_cost(data, rate):
    usd = num(get(data, "cost", "total_cost_usd"))
    if usd is None:
        return None
    eur = usd * rate
    color = GREEN if eur < 1 else YELLOW if eur < 5 else RED
    return c(color, f"€{eur:.2f}")


def seg_duration(data):
    ms = num(get(data, "cost", "total_duration_ms"))
    if not ms:
        return None
    return c(DIM, "⏱ ") + fmt_duration(ms / 1000)


def seg_limit(data, key, label, now):
    lim = get(data, "rate_limits", key)
    if not isinstance(lim, dict):
        return None
    p = num(lim.get("used_percentage"))
    if p is None:
        return None
    out = c(pct_color(p), f"{label}:{p:.0f}%")
    resets = num(lim.get("resets_at"))
    if resets and resets > now:
        out += " " + c(DIM, f"({fmt_duration(resets - now)})")
    return out


def seg_lines(data):
    added = int(num(get(data, "cost", "total_lines_added"), 0))
    removed = int(num(get(data, "cost", "total_lines_removed"), 0))
    if not added and not removed:
        return None
    return f"{c(GREEN, f'+{added}')} {c(RED, f'-{removed}')}"


def git_info(cwd):
    if os.environ.get("STATUSLINE_NO_GIT") == "1" or not cwd or not os.path.isdir(cwd):
        return None
    try:
        res = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain=v2", "--branch"],
            cwd=cwd, capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    branch, oid, ahead, behind, dirty = None, None, 0, 0, False
    for line in res.stdout.splitlines():
        if line.startswith("# branch.head "):
            branch = line.split(" ", 2)[2]
        elif line.startswith("# branch.oid "):
            oid = line.split(" ", 2)[2]
        elif line.startswith("# branch.ab "):
            for part in line.split()[2:]:
                if part.startswith("+"):
                    ahead = int(part[1:])
                elif part.startswith("-"):
                    behind = int(part[1:])
        elif line and not line.startswith("#"):
            dirty = True
    if branch == "(detached)":
        branch = (oid or "")[:7] or "detached"
    return {"branch": branch or "?", "ahead": ahead, "behind": behind, "dirty": dirty}


def seg_project(data):
    cwd = get(data, "workspace", "current_dir") or data.get("cwd") or ""
    project = get(data, "workspace", "project_dir") or cwd
    if not project:
        return None
    name = os.path.basename(os.path.normpath(project)) or project
    out = c(BOLD + CYAN, name)
    if cwd and project and os.path.normpath(cwd) != os.path.normpath(project):
        rel = os.path.relpath(cwd, project)
        if not rel.startswith(".."):
            out += c(CYAN, "/" + rel)
    g = git_info(cwd or project)
    if g:
        out += " " + c(BLUE, "(") + c(MAGENTA, g["branch"]) + c(BLUE, ")")
        if g["dirty"]:
            out += " " + c(YELLOW, "✗")
        if g["ahead"]:
            out += " " + c(CYAN, f"↑{g['ahead']}")
        if g["behind"]:
            out += " " + c(CYAN, f"↓{g['behind']}")
    return out


# ---------------------------------------------------------------- layout

def build(data, columns=None, rate=None, now=None):
    now = time.time() if now is None else now
    if columns is None:
        columns = int(num(os.environ.get("COLUMNS"), 120))
    width = max(20, columns - WIDTH_RESERVE)
    if rate is None:
        rate = get_usd_eur_rate(now=now)

    segs = {
        "model": seg_model(data),
        "context": seg_context(data),
        "cost": seg_cost(data, rate),
        "duration": seg_duration(data),
        "five_hour": seg_limit(data, "five_hour", "5h", now),
        "seven_day": seg_limit(data, "seven_day", "7d", now),
        "project": seg_project(data),
        "lines": seg_lines(data),
    }
    order = ["model", "context", "cost", "duration", "five_hour",
             "seven_day", "project", "lines"]

    def render(keys):
        return SEP.join(segs[k] for k in keys if segs.get(k))

    keys = list(order)
    line = render(keys)
    if visible_len(line) <= width:
        return [line]

    # Drop least important segments first.
    for drop in ("lines", "duration", "seven_day"):
        keys.remove(drop)
        line = render(keys)
        if visible_len(line) <= width:
            return [line]

    # Move project/git to a second line.
    keys.remove("project")
    first = render(keys)
    if visible_len(first) > width:
        segs["context"] = seg_context(data, bar=False)
        first = render(keys)
    lines = [first]
    if segs.get("project"):
        lines.append(segs["project"])
    return lines


def main():
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
    except ValueError:
        data = {}
    try:
        lines = build(data)
    except Exception:
        lines = [c(BOLD, "Claude")]
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
