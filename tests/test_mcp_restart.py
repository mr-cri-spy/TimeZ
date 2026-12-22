"""Exercise real MCP processes with an isolated project database."""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from importlib.util import find_spec
from unittest import skipUnless


@asynccontextmanager
async def server(directory):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "timez.mcp_server"],
        env={"TIMEZ_DATA_DIR": str(directory)},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        yield session


async def scenario(directory):
    project = "TIMEZ-SMOKE-TEST"
    names = ["Research", "Development", "Testing"]
    tasks = [
        dict(name=names[i], optimistic_hours=o, likely_hours=m, pessimistic_hours=p,
             dependencies=names[max(0, i-1):i])
        for i, (o, m, p) in enumerate([(2, 3, 5), (4, 6, 8), (1, 2, 3)])
    ]

    async def call(tool, project_id=project, **kwargs):
        result = await session.call_tool(tool, {"project_id": project_id, **kwargs})
        assert not result.isError, result.content
        return json.loads(result.content[0].text)

    async with server(directory) as session:
        estimate = await call("estimate_project", tasks_json=json.dumps(tasks))
        assert estimate["estimate"]["expected_hours"] == 11.17
        original = estimate["forecast_id"]
        schedule = await call("schedule_project", tasks_json=json.dumps(tasks))
        assert schedule["schedule"]["critical_path"] == names
        assert schedule["forecast_id"] != original
        for hours in [1.5, 2.5]:
            await call("record_execution_actual", forecast_id=original, task_name="Research",
                       actual_hours=hours, evidence_ref="fixture", notes="private note")

    async with server(directory) as session:
        projects = await session.call_tool("list_projects", {})
        assert not projects.isError
        summary = json.loads(projects.content[0].text)
        assert summary["project_id"] == project
        assert summary["actual_count"] == 2 and summary["forecast_count"] == 2
        assert "private note" not in str(projects.content)
        latest = await call("compare_forecast_actual")
        assert latest["forecast_id"] == schedule["forecast_id"]
        assert latest["actual_task_count"] == 0
        first = await call("compare_forecast_actual", forecast_id=original)
        assert first["tasks"][0]["actual_hours"] == 4
        assert first["tasks"][0]["variance_hours"] == 0.83
        assert first["tasks"][0]["evidence_records"] == 2
        other = await call("compare_forecast_actual", "other", forecast_id=original)
        assert not other["found"]
        history = await call("export_project_history")
        assert len(history["forecasts"]) == len(history["actuals"]) == 2
        assert all(row["forecast_id"] == original for row in history["actuals"])


@skipUnless(find_spec("mcp"), "MCP extra required")
def test_mcp_restart(tmp_path):
    asyncio.run(asyncio.wait_for(scenario(tmp_path), timeout=60))
