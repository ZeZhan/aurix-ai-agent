# AURIX MCP Server

<p align="right"><b>English</b> | <a href="./README.zh-CN.md">简体中文</a></p>

Provides project creation, builds, flashing, example imports, and documentation
search for the AURIX AI extension, directly in Copilot Chat.

## Features

| Tool | Purpose |
|------|---------|
| `ads_create_project` | Create an AURIX project. Long extraction and deployment stages report progress every 15 seconds; the final tool result indicates completion. |
| `build_run` | Build a project |
| `flash_program` | Flash firmware |
| `flash_list_devices` | List connected kits with board hardware version (read-only) |
| `illd_provision` | Add the required iLLD sources |
| `project_scan` | Inspect project structure, iLLD version, and available board pin labels |
| `examples_search` | Find AURIX examples |
| `examples_import` | Import an example into the workspace |
| `examples_read_source` | View example source code |
| `documentation_search` | Search AURIX documentation with source references |
| `documentation_read` | Continue reading a cited chip-documentation chunk |

### Per-operation flash approval

Listing boards is read-only. Every `flash_program` write requires a fresh local Windows desktop dialog showing the board/ID/serial, project, images and verification setting. No is the default. Declining, no reply within 120 seconds, an unavailable dialog, a failed detection or a changed plan prevents programming. Chat approval, tool auto-approval and command overrides cannot replace the dialog.

A TriCore project needs a unique ELF or an explicit project image. For generated TC4D7 TriCore + PPU projects omit `image`: both required HEX files go in one invocation. No partial updates, CDSP/SCR, batch flashing or automatic retries. Explicit read-back verification is not requested; programming success is not runtime verification. Downloads performed by a separate debugger extension are outside this tool.

## Usage

1. Install the [AURIX AI extension](../aurix-ai-agent-extension/README.md).
2. Open your project, then select a board and set the AURIX IDE path in the Configurator.
3. Enable the AURIX MCP tools in Copilot Chat's Agent mode and describe your task.

For example:

- "Find an LED blink example for the TC375 Lite."
- "Build the current project."
- "Which iLLD version does this project use?"

The extension starts the server automatically; no manual Python installation or
runtime setup is needed. For board pin queries, provide the exact board model
and hardware revision, and check the sources and applicability of the results.
