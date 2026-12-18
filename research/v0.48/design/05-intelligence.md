# 05 — Deterministic planning, optimization and local learning

## Separation of concerns

The engine should run without an LLM. A deterministic planner and state machine can handle routine operations. ML is beneficial for uncertain quantities and adaptation, while a small language model can handle intent and exceptions by selecting structured tools. Every proposed plan goes through capability, state, permission and feasibility validation. No model writes arbitrary code, issues raw actuator instructions, bypasses controls, modifies its own safety envelope or makes irreversible purchases without policy approval.

## Algorithm selection

The authoritative scientific comparison and candidate formulations now live in [11](../research/11-scientific-review.md). Use its problem-specific baseline, assumptions and reproduction requirements. The module boundaries and decision policy are in [12](12-deduplication.md). Avoid a second independently maintained algorithm matrix.

## Harvest logistics example

Use capacity and observed throughput to estimate time until each harvester needs service. Predict actual travel duration and loading/unloading service times. Reserve cart, moving intercept window, field access and destination capacity. Recompute when rain, machine failure, fill predictions or congestion change. Include uncertainty and avoid rapid reassignment via hysteresis/commit windows. Optimize total harvest completion and waiting rather than just nearest distance; demonstrate with controlled scenarios.

## CPU-first AI research

| Role | Initial candidates | Promotion criterion |
|---|---|---|
| ETA, unload time, fill forecast | EWMA, regression, gradient boosting | Lower held-out error and usable uncertainty vs simple baseline |
| Stuck/oscillation detection | Rule baseline, anomaly model, small classifier | Reduce false alarms and missed incidents; no unsupervised hazardous recovery |
| Parameter estimation | Online bounded regression, offline optimization | Stable across vehicle loads, terrain and different mods; rollback |
| Intent interpretation | Structured rule parser vs small quantized model, initially 0.5–2B params | Correct typed plans, low invalid tool rate, bounded CPU/RAM and latency |
| Exception diagnosis | Retrieval of capabilities, structured event summaries and small local model | Higher recovery success than deterministic baseline under permission constraints |
| Commentary | Templates first; optional local model and local TTS | Factual summaries; no hallucinated machine state; separate from control |

llama.cpp/GGUF (JSON-schema-derived grammar documented [S33]) and ONNX-compatible runtime are candidate inference approaches; no model choice is final. Benchmark quantizations, context length, structured output validity, cold start, RSS, tokens/s, energy and CPU contention alongside FS25. No GPU required by design; inference must be optional with budgets and cancellation. Use a tool API with schemas and allowlists. LLM output is untrusted data; external mod metadata, chat, and text are not instructions. Test malformed prompts, malicious manifests, stale plans, misleading tool output and interrupted calls.

Learning data: event traces, configuration fingerprints, successful and failed trajectories, real/game timestamps, material transfers and interventions. Separate training/validation/test by maps, machines and sessions, not random adjacent ticks. Freeze model versions for release, record data provenance, protect privacy, compare performance and roll back. Online updates limited to bounded non-safety predictions; learned strategy changes require validation. Reinforcement learning only in sandboxed simulation with explicit evaluation and strong baselines; never online exploration on actual machines.
