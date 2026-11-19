# ADR-0009: AI-facing docs in English, small files, schemas and examples

Status: accepted

## Decision
Project docs are written in English (fewer tokens per idea, matches code identifiers), split into small files with a summary at the top, one entry point (`AGENTS.md`), living `STATE.md`, ADRs for decisions, schemas and example scenarios for contracts. One term, one name (see glossary).

## Consequences
+ Different models load only what they need; weak models get explicit contracts.
- Owner reads English docs; chat with the owner can stay in their language.
