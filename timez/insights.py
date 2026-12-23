"""Local forecast accuracy, comparable tasks and opt-in GitHub Actions observations."""
import argparse
import http.client
import json
import math
import os
import re
import time
from collections import defaultdict
from datetime import datetime
from html import escape
from statistics import mean, median

from timez import store
from timez.timing import recommend


def tokens(name):
    return set(re.findall(r"[^\W_]+", name.casefold())) - {"a", "an", "the", "to", "for", "in"}


def similar(project, task, agent, hours):
    if not math.isfinite(hours) or not 0 < hours <= 1_000_000:
        raise ValueError("Expected positive PERT hours at most 1,000,000")
    target = tokens(task)
    matches = []
    exact = 0
    for finished, pert, actual, label in store.active_history(project, agent):
        if not hours / 2 <= pert <= hours * 2:
            continue
        other = tokens(label)
        common = target & other
        if task.casefold() == label.casefold():
            exact += 1
        elif len(common) < 2 or len(common) / len(target | other) < 0.6:
            continue
        matches.append((finished, pert, actual))
    result = recommend(matches, hours)
    result.update(exact_count=exact, similar_count=len(matches) - exact,
                  method="Same project and agent, comparable PERT and task wording")
    return result


def metrics(rows):
    if not rows:
        return dict(count=0, mae_seconds=None, bias_seconds=None, median_error_pct=None)
    errors = [(actual - pert) * 3600 for _, pert, actual, _ in rows]
    return dict(count=len(rows), mae_seconds=round(mean(map(abs, errors)), 3),
                bias_seconds=round(mean(errors), 3),
                median_error_pct=round(median(abs(a - p) / a * 100 for _, p, a, _ in rows), 2))


def summarize_runs(runs):
    seen = set()
    seconds = []
    successes = 0
    for row in runs:
        if not isinstance(row, dict) or row.get("status") != "completed":
            continue
        key = row.get("id")
        if type(key) is not int or key in seen:
            continue
        try:
            start, end = (datetime.fromisoformat(row[k].replace("Z", "+00:00"))
                          for k in ("run_started_at", "updated_at"))
            duration = (end - start).total_seconds()
        except (ValueError, TypeError, AttributeError, KeyError):
            continue
        if duration < 0 or not start.tzinfo or not end.tzinfo:
            continue
        seen.add(key)
        seconds.append(duration)
        successes += row.get("conclusion") == "success"
    return dict(completed=len(seconds), successful=successes,
                median_elapsed_seconds=median(seconds) if seconds else None)


def github(project):
    repo = os.getenv("TIMEZ_GITHUB_REPOSITORY", "")
    if not repo or os.getenv("TIMEZ_GITHUB_PROJECT") != project:
        return {"status": "disabled"}
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_][a-zA-Z0-9_.-]*", repo):
        return {"status": "invalid_repository"}
    headers = {"User-Agent": "TimeZ", "Accept": "application/vnd.github+json"}
    token = os.getenv("TIMEZ_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    conn = http.client.HTTPSConnection("api.github.com", timeout=5)
    try:
        path = f"/repos/{repo}/actions/runs?status=completed&per_page=30"
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            return dict(status="unavailable", http_status=response.status)
        runs = json.loads(response.read(2_000_001))["workflow_runs"]
        if isinstance(runs, list):
            return dict(status="ok", repository=repo, **summarize_runs(runs))
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
        return {"status": "unavailable"}
    finally:
        conn.close()
    return {"status": "invalid_response"}


def dashboard(project):
    rows = store.active_history(project)
    months = defaultdict(list)
    for row in rows:
        months[row[0][:7]].append(row)
    return dict(project=project, overall=metrics(rows),
                monthly={k: metrics(months[k]) for k in sorted(months)},
                github=github(project), scope="Latest 250 local single-attempt completions")


def render(data):
    overall = data["overall"]
    gh = data["github"]
    summary = escape(gh["status"])
    if gh["status"] == "ok":
        summary = (f'{escape(gh["repository"])} · {gh["successful"]}/{gh["completed"]} succeeded'
                   f' · Median elapsed {gh["median_elapsed_seconds"]} s')
    body = ""
    for month, m in data["monthly"].items():
        body += (f'<tr><th>{escape(month)}</th><td>{m["count"]}</td>'
                 f'<td>{m["mae_seconds"]} s</td><td>{m["bias_seconds"]:+} s</td>'
                 f'<td>{m["median_error_pct"]}%</td></tr>')
    if not body:
        body = '<tr><td colspan="5">No eligible runs yet. Finish a timed task to begin.</td></tr>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TimeZ · Forecast accuracy</title><style>
body{{font:16px/1.6 system-ui;background:#eef3f5;color:#153747;margin:5% auto;
max-width:920px;padding:16px}}section{{background:white;padding:24px;border-radius:16px;
overflow:auto;margin:18px 0}}table{{width:100%;border-collapse:collapse}}
td,th{{padding:12px;text-align:right;border-bottom:1px solid #dae5eb}}
th:first-child{{text-align:left}}b{{color:#066756}}h1{{line-height:1.2}}
</style><b>TIMEZ / FORECAST ACCURACY</b><h1>{escape(data["project"])}</h1>
<section><b>{overall["count"]} eligible runs</b> · {data["scope"]}
<table><thead><tr><th>Month</th><th>Runs</th><th>Mean absolute error</th>
<th>Bias</th><th>Median absolute % error</th></tr></thead><tbody>{body}</tbody></table>
<p>Positive bias means active work took longer than PERT predicted.</p></section>
<section><b>GitHub Actions</b><p>{summary}</p>Workflow elapsed time is excluded from
engineering effort.</section></html>"""


def main():
    parser = argparse.ArgumentParser(description="TimeZ local accuracy dashboard")
    parser.add_argument("project")
    parser.add_argument("--watch", action="store_true", help="Poll every 60 seconds as JSON")
    args = parser.parse_args()
    while True:
        data = dashboard(args.project)
        if not args.watch:
            print(render(data))
            return
        print(json.dumps(data), flush=True)
        time.sleep(60)


if __name__ == "__main__":
    main()
