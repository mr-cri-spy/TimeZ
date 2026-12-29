"""Local capacity planning, recorded usage and deadline monitoring."""
import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from html import escape

from timez import insights, planning, store
from timez.scheduler import schedule


def usage(project, fid):
    with store._connect() as con:
        rows = con.execute(
            """SELECT e.payload_json FROM agent_events e JOIN agent_runs r ON r.run_id=e.run_id
               WHERE r.project_id=? AND r.forecast_id=? AND e.event_type='token_usage'""",
            (project, fid),
        )
        totals = defaultdict(Decimal)
        counts = {"input_tokens": 0, "output_tokens": 0}
        requests = 0
        for row in rows:
            payload = json.loads(row[0])
            store.validate_usage(payload)
            requests += 1
            for key in ("input", "output"):
                n = payload[key + "_tokens"]
                counts[key + "_tokens"] += n
                rate = Decimal(str(payload[key + "_per_million"]))
                totals[payload["currency"]] += n * rate / 1_000_000
    return dict(**counts, requests=requests,
                costs={code: format(cost, "f") for code, cost in totals.items()})


def allocate(tasks, hours, agents, pinned):
    """List scheduling by earliest available slot, breaking ties by longest path."""
    if (not 1 <= len(agents) <= 64 or any(not isinstance(a, str) or not a.strip()
            or a != a.strip() or len(a) > 120 for a in agents) or len(set(agents)) != len(agents)):
        raise ValueError("Provide 1–64 unique agent names")
    if set(pinned.values()) - set(agents):
        raise ValueError("Include all agents currently working on this forecast")
    deps = {t.name: t.dependencies for t in tasks}
    order = [t["task_name"] for t in schedule(tasks)["tasks"]]
    priority = dict(hours)
    for name in reversed(order):
        for parent in deps[name]:
            priority[parent] = max(priority[parent], hours[parent] + priority[name])
    available = dict.fromkeys(agents, 0.0)
    loads = dict(available)
    finish = {}
    assignments = []
    while len(finish) < len(tasks):
        choices = []
        for name in order:
            if name in finish or not all(d in finish for d in deps[name]):
                continue
            ready = max((finish[d] for d in deps[name]), default=0.0)
            if not hours[name]:
                finish[name] = ready
                continue
            choices.append((name not in pinned, ready, -priority[name], name))
        if not choices:
            break
        # Prefer the earliest runnable critical chain when all agents are occupied.
        earliest = min(available.values())
        _, ready, _, name = min(choices, key=lambda c: (c[0], max(earliest, c[1]), c[2], c[3]))
        agent = pinned.get(name) or min(agents, key=lambda a: (available[a], loads[a], a))
        start = max(ready, available[agent])
        finish[name] = start + hours[name]
        available[agent] = finish[name]
        loads[agent] += hours[name]
        assignments.append(dict(task=name, agent=agent, start=start, end=finish[name]))
    return dict(assignments=assignments, workload=loads, duration=max(available.values()))


def overview(project, fid, agents, hourly_rate, currency, deadline):
    due = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
    if due.tzinfo is None:
        raise ValueError("Include an explicit UTC offset in the deadline")
    plan = planning.project_plan(project, fid, hourly_rate, currency)
    tasks = planning.validate(store.get_forecast(project, fid)["tasks"], saved=True)
    hours = {r["task"]: r["remaining_hours"] for r in plan["tasks"]}
    now = datetime.now(timezone.utc)
    with store._connect() as con:
        pinned = {name: agent for name, agent, expiry in con.execute(
            """SELECT task_name,agent_name,lease_until FROM task_claims
               WHERE project_id=? AND forecast_id=? AND status='active'""", (project, fid)
        ) if datetime.fromisoformat(expiry) > now}
    allocation = allocate(tasks, hours, agents, pinned)
    duration = allocation["duration"]
    slack = (due - now).total_seconds() / 3600 - duration
    uncertain = any(r["status"] == "waiting" or r["status"].endswith("_fallback")
                    for r in plan["tasks"])
    if not duration:
        risk = "no_remaining_effort"
    elif slack < 0:
        risk = "late"
    elif uncertain or slack < 0.15 * duration:
        risk = "at_risk"
    else:
        risk = "on_track"
    return dict(plan=plan, allocation=allocation, deadline=deadline, slack_hours=slack,
                risk=risk, as_of=now.isoformat(), usage=usage(project, fid),
                accuracy=insights.metrics(store.active_history(project)),
                assumption="Equal-speed agents, continuous availability, no future wait time")


def render(data):
    plan, usage_data = data["plan"], data["usage"]
    allocation = data["allocation"]
    duration = allocation["duration"]
    risk = data["risk"].replace("_", " ").upper()
    color = {"late": "#a52c1d", "at_risk": "#934200"}.get(data["risk"], "#006a58")
    costs = " · ".join(f"{code} {cost}" for code, cost in usage_data["costs"].items())
    cost = f'{escape(plan["currency"])} {plan["projected_cost"]}' if (
        plan["projected_cost"] is not None) else "Incomplete"
    bars = []
    for row in allocation["assignments"]:
        left = 100 * row["start"] / duration
        width = 100 * (row["end"] - row["start"]) / duration
        bars.append(f"""<div class="row"><div><strong>{escape(row['task'])}</strong>
        <small>{escape(row['agent'])} · {row['start']:.2f}–{row['end']:.2f} h</small></div>
        <div class="track"><i style="left:{left}%;width:{width}%"></i></div></div>""")
    accuracy = data["accuracy"]
    error = accuracy["mae_seconds"]
    error_text = f"{error:.2f} s" if error is not None else "No history"
    loads = " · ".join(f"{escape(name)} {hours:.2f} h"
                       for name, hours in allocation["workload"].items())
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TimeZ · {escape(plan['project_id'])}</title><style>
*{{box-sizing:border-box}}body{{background:#edf2f4;color:#102f40;font:16px/1.5 system-ui;
max-width:1080px;padding:4%;margin:auto;overflow-wrap:anywhere}}header{{background:#103449;
color:white;padding:28px;border-radius:18px}}h1{{margin:8px 0}}b{{color:#75dfc6;letter-spacing:2px}}
.grid,.row{{display:grid;gap:14px;grid-template-columns:repeat(3,1fr);margin:14px 0}}
section{{background:white;border-radius:14px;padding:20px}}em{{display:block;color:{color};
font-style:normal;font-weight:750}}small{{display:block;color:#476276}}h2{{margin:3px 0}}
.row{{grid-template-columns:2fr 3fr;align-items:center;
border-top:1px solid #edf2f4;padding-top:12px}}
.track{{height:18px;background:#eef4f5;position:relative;border-radius:5px}}
i{{height:100%;position:absolute;background:#008475;border-radius:5px}}
.row:nth-child(even) i{{background:#3564b7}}@media(max-width:680px){{
.grid,.row{{grid-template-columns:1fr}}.grid{{gap:7px}}section{{padding:15px}}}}
</style><header><b>TIMEZ / EXECUTION</b><h1>{escape(plan['project_id'])}</h1>
Forecast #{plan['forecast_id']} · Due {escape(data['deadline'])}</header>
<div class="grid"><section><small>Deadline</small><h2><em>{risk}</em></h2>
{data['slack_hours']:+.2f} h slack</section><section><small>Scheduled duration</small>
<h2>{duration:.2f} h</h2>{plan['remaining_hours']:.2f} agent hours left</section>
<section><small>Projected labor</small><h2>{cost}</h2>Excludes token charges</section></div>
<section><h2>Suggested schedule</h2><small>{loads}</small>
{''.join(bars) or 'No remaining effort'}<small>{data['assumption']}</small></section>
<div class="grid"><section><small>Recorded token cost</small><h2>{costs or 'No usage'}</h2>
{usage_data['requests']} requests</section><section><small>Tokens</small>
<h2>{usage_data['input_tokens']:,} in</h2>{usage_data['output_tokens']:,} out</section>
<section><small>Project mean absolute error</small><h2>{error_text}</h2>
{accuracy['count']} eligible runs</section></div><small>Snapshot · {data['as_of']}</small>
</html>"""


def main():
    parser = argparse.ArgumentParser(description="TimeZ execution dashboard")
    parser.add_argument("project")
    parser.add_argument("forecast_id", type=int)
    parser.add_argument("deadline")
    parser.add_argument("hourly_rate", type=float)
    parser.add_argument("currency")
    parser.add_argument("agents", nargs="+")
    parser.add_argument("--watch", action="store_true", help="Print risk changes every 5 seconds")
    args = parser.parse_args()
    previous = None
    while True:
        data = overview(args.project, args.forecast_id, args.agents, args.hourly_rate,
                        args.currency, args.deadline)
        if not args.watch:
            print(render(data))
            return
        if previous != data["risk"]:
            print(json.dumps({k: data[k] for k in ("as_of", "risk", "slack_hours")}), flush=True)
            previous = data["risk"]
        time.sleep(5)


if __name__ == "__main__":
    main()
