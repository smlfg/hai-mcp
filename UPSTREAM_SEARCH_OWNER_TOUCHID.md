# UPSTREAM_SEARCH — Touch ID owner gate (biometric OR-path)

**Decision:** USE [singe/tidcli](https://github.com/singe/tidcli) as the primary biometric verifier subprocess; file/ntfy code delivery unchanged; OR semantics (`owner_code` **or** successful Touch ID for the same challenge).

Full research (candidates, rejects, host notes):  
`/Users/samuelfleig/Projects/03_HAI/workbench/variants/owner-touchid-v1/UPSTREAM_SEARCH.md`

Implementation glue: `src/hai_mcp/owner_gate.py` (`HAI_OWNER_BIOMETRIC`, `HAI_OWNER_BIOMETRIC_BIN`).  
Contract: `docs/OWNER_GATE.md`.
