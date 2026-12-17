"""End-to-end: start the server over stdio like Codex does, list tools, call ask_peers."""
import json
import os
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def _payload(result):
    if getattr(result, "structured_content", None) or getattr(result, "structuredContent", None):
        sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(result.content[0].text)


async def test_stdio_end_to_end(fake_bins, repo):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "peers_mcp.server"],
        env={**os.environ},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert {"ask_peers", "peer_metrics", "log_experiment", "peer_doctor"} <= set(tools)
            assert tools["ask_peers"].annotations.read_only_hint is True \
                if hasattr(tools["ask_peers"].annotations, "read_only_hint") \
                else tools["ask_peers"].annotations.readOnlyHint is True
            res = await session.call_tool("ask_peers", {
                "repo_path": str(repo), "brief": "Plan the grid.", "files": ["app/src/Main.kt"], "label": "e2e"})
            data = _payload(res)
            assert data["ok"] is True, data
            assert data["agents"]["claude"]["id"] == "sess-123"
            assert data["agents"]["gemini"]["id"] == "conv-456"
            doc = _payload(await session.call_tool("peer_doctor", {}))
            assert "9.9.9" in doc["claude"]["version"]
            m = _payload(await session.call_tool("peer_metrics", {"repo_path": str(repo), "label": "e2e"}))
            assert m["peer_runs"] == 1
