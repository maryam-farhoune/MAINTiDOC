"""Client MCP minimal (transport stdio) : lance le serveur de maintenance comme
sous-processus et appelle ses outils. Utilisé par les tests et, en étape 3 complète,
par le workflow LangGraph."""
from __future__ import annotations

import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..config import ROOT_DIR


def server_params(env: dict[str, str] | None = None) -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable,
                                 args=["-m", "maintidoc.maintenance.mcp_server"],
                                 cwd=str(ROOT_DIR), env={**os.environ, **(env or {})})


async def call_tools(calls: list[tuple[str, dict]], env: dict[str, str] | None = None
                     ) -> tuple[list[str], list[dict]]:
    """Exécute une liste d'appels (nom, arguments) dans une même session MCP.
    Retourne (noms des outils disponibles, résultats JSON décodés)."""
    async with stdio_client(server_params(env)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = [t.name for t in (await session.list_tools()).tools]
            results = []
            for name, args in calls:
                res = await session.call_tool(name, args)
                results.append(json.loads(res.content[0].text))
            return tools, results
