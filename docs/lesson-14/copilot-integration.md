# Lesson 14: Copilot / VS Code integration status

## Host-format research

The local environment has VS Code `1.151.1` available (`code --version`).
The official VS Code documentation was checked on 2026-12-29:

- [MCP servers in VS Code](https://code.visualstudio.com/docs/copilot/chat/mcp-servers)
- [MCP configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)

The reference documents local stdio server entries (`type: "stdio"`,
`command`, and `args`). It describes workspace-root `.mcp.json` as a guided
setup destination when the `chat.mcp.workspaceRootConfig.enabled` setting is
enabled. The docs also distinguish Copilot configuration formats and global
configuration locations.

## Sanitized example only

This is a documentation example for the VS Code workspace-root format, not a
file installed in this repository. Replace the command with the Python
environment in which this project was installed. Start the guided setup or
enable the documented workspace setting only after the workspace owner
approves it.

```json
{
  "servers": {
    "local-calculator": {
      "type": "stdio",
      "command": "/absolute/path/to/venv/bin/calculator-mcp",
      "args": []
    }
  }
}
```

The example has no credentials, network endpoint, filesystem capability, or
arbitrary command arguments. Windows installations need the environment's
appropriate executable path.

## Status and evidence boundary

- Workspace configuration file: **NOT ADDED**. The target checkout had no
  `.vscode` directory or MCP config. Workspace-root `.mcp.json` setup is
  setting-gated; no private VS Code/Copilot settings were read or changed.
- MCP format research: **VERIFIED** against the official public references
  linked above and the installed VS Code version.
- Live Copilot extension presence, server registration, tool discovery, user
  approval, and invocation: **NOT TESTED / BLOCKED**. This implementation
  environment did not verify an active Copilot extension or perform a live
  Copilot tool call. The official SDK client protocol test is not Copilot
  integration evidence.

No claim of Copilot integration, host approval, or model invocation is made.
