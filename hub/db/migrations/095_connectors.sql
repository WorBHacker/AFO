-- (76.4) An MCP server added from the catalog of connections: its entry's id - its tools' classes are the catalog's.
ALTER TABLE mcp_servers ADD COLUMN catalog TEXT;

-- (76.7) A connection a chat has turned off (or on, against the default): a catalog's id, or an MCP server's name.
CREATE TABLE conversation_connectors (
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    connector       TEXT NOT NULL,
    enabled         INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    PRIMARY KEY (conversation_id, connector)
);

-- (76.6) A tool turned off: not offered to a model, never run - a catalog server's writing one till the person turns
-- writing on. SQLite keeps a CHECK as it was made: the table is made again with «off» among the classes.
CREATE TABLE mcp_tool_classes_new (
    server TEXT NOT NULL REFERENCES mcp_servers (name) ON DELETE CASCADE,
    tool   TEXT NOT NULL,
    class  TEXT NOT NULL CHECK (class IN ('read', 'write', 'command', 'network', 'send', 'destructive', 'off')),
    set_at TEXT NOT NULL,
    PRIMARY KEY (server, tool)
);
INSERT INTO mcp_tool_classes_new (server, tool, class, set_at) SELECT server, tool, class, set_at FROM mcp_tool_classes;
DROP TABLE mcp_tool_classes;
ALTER TABLE mcp_tool_classes_new RENAME TO mcp_tool_classes;
