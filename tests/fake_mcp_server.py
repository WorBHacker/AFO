"""An outside MCP server for the tests of the hub's MCP client (stage 9.5): stdio, three tools with their hints
(list_notes says its notes stay within the server: it brings in no one else's text, D19); the NOTES_OWNER from its
environment (as a server's API key would come) is in what add_note answers. With NOTES_SLOW in its environment - a
fourth tool, slow_note: the whole server busy with one call (the hub's watching of a session, ВО51); with
NOTES_SILENCE - it falls silent when that file comes; with NOTES_MUTE - it never answers at all, from its start (it
sleeps, and does not see its input close)."""

import os
import time

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("fake-notes")
NOTES: list[str] = []
if os.environ.get("NOTES_ARGV_FILE"):  # (78.1) what it was started with: the test reads it
    import json
    import sys

    with open(os.environ["NOTES_ARGV_FILE"], "w", encoding="utf-8") as out:
        json.dump(sys.argv[1:], out)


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


if os.environ.get("NOTES_SILENCE"):  # a file whose coming makes the server silent: it reads on, its answers go nowhere

    def fall_silent(flag: str) -> None:
        """A silent server without stopping it - a stopped child stops the hub's whole loop on a Mac (asyncio's
        waitid, the macOS plan M1.7); the file goes with it: the server started again answers."""
        while not os.path.exists(flag):
            time.sleep(0.05)
        os.remove(flag)
        null = os.open(os.devnull, os.O_WRONLY)
        for fd in range(1, 256):  # the copy of its stdout the SDK writes to (it points fd 1 at stderr meanwhile)
            try:
                same = (os.fstat(fd).st_dev, os.fstat(fd).st_ino) == WIRE
            except OSError:
                continue
            if same:
                os.dup2(null, fd)

    import threading

    WIRE = (os.fstat(1).st_dev, os.fstat(1).st_ino)  # the hub's pipe, before the SDK moves it
    threading.Thread(target=fall_silent, args=(os.environ["NOTES_SILENCE"],), daemon=True).start()


if __name__ == "__main__":
    import sys

    if os.environ.get("NOTES_MUTE"):  # a server hung from its start: not even the handshake is answered
        time.sleep(600)
    elif sys.argv[1:2] == ["--http"]:  # a server reached by its address: Streamable HTTP on 127.0.0.1:<port>/mcp
        server.run("streamable-http", port=int(sys.argv[2]))
    else:
        server.run()
