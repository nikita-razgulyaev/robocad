# ADR-0004: JSON-RPC 2.0 + compact text views + MCP adapter

Status: accepted

## Context
AI cost depends on tokens and on how predictable the interface is. Cheap models need a narrow, self-describing API.

## Decision
JSON-RPC 2.0 over WebSocket/stdio. Every result has compact `text` (default), optional structured `data`, and a small `_hdr`. `api.describe` provides signatures. MCP server is a thin adapter over the same methods. Pydantic models are the source of schemas.

## Consequences
+ Token-cheap, discoverable, easy to test; works with any agent framework.
- Text formats are part of the contract; changes need versioning (`api.version`).
