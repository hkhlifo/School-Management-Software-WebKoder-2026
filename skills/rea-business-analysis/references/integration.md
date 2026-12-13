# Integration with upstream REA

## Routing
| Input | Route | Boundary |
|---|---|---|
| Complete source repository | Normal source tools, trace entry points to storage | No need to run REA solely for source mapping |
| Authorized browser session | Installed REA browser inspection or passive observation | No actions with uncertain side effects; restrict origins |
| Supplied HAR or SAZ | REA recorded capture analysis if available | Do not replay URLs or requests |
| Local JS or Electron package | Upstream packaged JavaScript workflow | Static first; no execution |
| Other local binaries | Upstream target-specific workflow | Authorized local artifacts only; do not launch by default |
| Screenshots, manuals, exports | Read offline | Document-only facts cannot establish runtime internals |

The upstream skill observed on 2026-12-08 identifies `list_browser_targets`, `inspect_web_network_capture`, and `analyze_javascript_application` as relevant routes. These names are examples from upstream, not a guarantee about the installed release. Consult the actual tool list and upstream references. Use recorded evidence rather than interactive browser scenarios under the default read-only policy. If the browser observer requires a connection that is not available, report it rather than claiming a capture.

Record tool name, version if known, input locator, output locator, evidence reference, scope and limits. Retain REA references or sanitized inline records when references are not available. Store references durably because a session can end. Keep raw sensitive material out of reports. An unavailable provider is a coverage limitation, not evidence of absent functionality.

## Sources
- https://github.com/morluto/rea
- https://raw.githubusercontent.com/morluto/rea/main/.agents/skills/reverse-engineer-anything/SKILL.md (upstream metadata version 63 when reviewed)
- https://github.com/morluto/rea/blob/main/docs/reference/mcp-contracts.md
- https://antigravity.google/docs/skills/
