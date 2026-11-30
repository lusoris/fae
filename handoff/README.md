# FAE — coding-agent handoff

**2026-11-30 | Work handoff, not a new research phase or a finished software release.**

The project owner requested a large, usable handoff to coding agents instead of continuing speculative research. Start with [AGENTS.md](AGENTS.md), then [controller/START-HERE.md](controller/START-HERE.md). Preserve existing project conventions. Do not begin another open-ended literature sweep.

## What is in this pack

- `evidence/recovered-early/`: 34 individually recovered older files, including the original architecture, module ownership, 18 work packages, 36-track frontier, native API and source registers, and earlier domain/contracts/gates.
- `evidence/recent/`: all 65 files from the verified v0.43–v0.47 supplement chain, preserving bytes and local identifiers. Includes source/candidate/gate registers, research, contracts and executable synthetic examples.
- `evidence/interrupted-XLVIII/`: the unfinished local frontier audit, including 36-track dispositions and additional research candidates. Not a completed closure pass. Its generator expects a `recovered/` directory; the original input bytes are preserved in `evidence/recovered-early/`. No need to rerun it to use its generated records.
- `controller/`: task sequence, reuse-first rules, acceptance scenarios, and an immediately usable prompt. `registries/`: machine-readable provisional module/work-package inventory and searchable research index. `tools/`: standard-library Python verification, search, replay, and optional archive import.

## Important archive limitation

The original cumulative archive is listed in the user's Library at `/FAE/FAE-research-v0.48.zip` (1,642,293 bytes). `/FAE/FAE-research-v0.42.zip` is also listed (1,298,143 bytes). Attempts to materialize these exact files were denied because there is no authorized raw-byte materialization path in this session. They are **not** included here. This is a recoverable handoff, not a complete cumulative v0.48 archive. The two research branches may overlap; do not blindly append IDs or treat their phase labels as equivalent. If the owner/controller has the original ZIP, import it as the preferred earlier source, retain both branches, and reconcile by provenance and actual semantics. See [receipts/RECOVERY.md](receipts/RECOVERY.md). The earlier 34 records preserve original names/bytes, so some original relative links will be unresolved in the flat recovered directory. Use the index or import the cumulative archive. Missing evidence must remain explicit.

## Use immediately

```sh
python3 tools/verify.py
python3 tools/search.py query '"material custody" OR "handover"' --limit 12
python3 tools/search.py id M06
python3 tools/search.py id P07
python3 tools/run_references.py
# Optional: if the original cumulative file is available locally:
python3 tools/import_archive.py /path/to/FAE-research-v0.48.zip
```

The last command does not execute scripts or admit dependencies. It stores a separate immutable import and rebuilds the index. The base pack integrity manifest covers the delivered files; derived indexes and import additions can subsequently change. Rerun references in temporary directories. Keep originals as evidence and never edit their registers in place. Review the production repository and native game before choosing dependencies, APIs or crate boundaries.
