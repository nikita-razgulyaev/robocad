# ADR-0002: Headless core + web-tech UI in WebView2

Status: accepted (subject to spike S3)

## Context
Fusion-like UI is large (tree, timeline, sketch tools, inspector). Owner is strong in React/TypeScript/Tailwind. AI agents need the core without a GUI.

## Decision
Core runs headless and serves JSON-RPC on localhost. UI = React + three.js in a WebView2 window (pywebview). Tauri is the fallback shell.

## Consequences
+ UI built with the owner's strongest skills; core testable without GUI.
+ Same server serves GUI, CLI and MCP.
- Two languages; mesh transport needs care (binary frames, caching).
- WebView2 memory is higher than native toolkits; mitigated by render-on-demand and LOD.

## Alternatives
Qt/PySide6 (all Python, but weaker for building Fusion-like UI quickly); Electron (heavier); Dear ImGui (fast but unfamiliar, harder styling).
