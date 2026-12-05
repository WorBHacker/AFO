"""An outside MCP server for the tests of the hub's MCP client (stage 9.5): stdio, three tools with their hints
(list_notes says its notes stay within the server: it brings in no one else's text, D19); the NOTES_OWNER from its
environment (as a server's API key would come) is in what add_note answers. With NOTES_SLOW in its environment - a
fourth tool, slow_note: the whole server busy with one call (the hub's watching of a session, ВО51)."""

import os
import time

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("fake-notes")
NOTES: list[str] = []


@server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_notes() -> str:
    """The notes kept so far."""
    return "\n".join(NOTES) or "no notes"


@server.tool()
def add_note(text: str) -> str:
    """Keep a note."""
    NOTES.append(text)
    return f"kept for {os.environ.get('NOTES_OWNER', 'nobody')}: {text}"


@server.tool(annotations=ToolAnnotations(destructiveHint=True))
def wipe_notes() -> str:
    """Delete every note."""
    NOTES.clear()
    return "wiped"


if os.environ.get("NOTES_SLOW"):  # a fourth tool only for the test that asks for it: the others count three

    @server.tool()
    async def slow_note(seconds: float) -> str:
        """Keep the whole server busy for a while - it answers nobody meanwhile - then say so."""
        time.sleep(seconds)  # not asyncio's: the server's one loop stands still, as a one-thread server's does
        return "slow note kept"


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] == ["--http"]:  # a server reached by its address: Streamable HTTP on 127.0.0.1:<port>/mcp
        server.run("streamable-http", port=int(sys.argv[2]))
    else:
        server.run()
