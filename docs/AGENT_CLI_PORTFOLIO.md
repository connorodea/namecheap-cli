# Agent-Native CLI Portfolio

This document proposes a family of command-line products designed to be reliable primitives for AI agents, coding agents, automation workers, and human operators.

## Product thesis

Most software exposes either a human interface or a narrow API. Agents need a third surface: deterministic, schema-described, resumable command-line tools with explicit safety boundaries. A strong agent-native CLI should be useful directly in a terminal, composable through Unix pipes, and mechanically discoverable by an agent runtime.

## Shared contract: `agentcli-core`

Build every package on a common foundation rather than recreating operational plumbing.

Required conventions:

- Non-interactive by default; interactive flows require `--interactive`.
- Structured output through `--format json|jsonl|table`.
- Stable JSON Schema for inputs, outputs, errors, and command manifests.
- Deterministic exit codes and machine-readable error envelopes.
- `plan`, `apply`, and `--dry-run` semantics for side-effecting operations.
- Idempotency keys for writes and retries.
- SQLite-backed checkpoints for resumable scans and long-running jobs.
- Explicit approval gates for destructive, financial, privileged, or external writes.
- Scoped credentials, secret redaction, and append-only audit records.
- Timeouts, rate limits, bounded concurrency, retry policies, and circuit breakers.
- OpenTelemetry traces with correlation IDs across model, tool, API, and subprocess calls.
- First-class adapters for shell, Python, MCP, OpenAI-compatible function tools, and A2A.
- Reproducible fixtures and record/replay support for tests.

## Tier 1: build first

### 1. `agent-bridge`

Turn any well-behaved CLI, OpenAPI specification, Python package, or shell script into an agent-callable tool surface.

Core commands:

```text
agent-bridge inspect <command|openapi-url|python-module>
agent-bridge manifest <target> --output tool-manifest.json
agent-bridge serve <manifest> --transport stdio|http
agent-bridge export <manifest> --target mcp|openai|a2a|skill
agent-bridge verify <manifest>
```

Why it matters: this becomes the distribution layer for every other package. One CLI can ship once and appear as a shell command, MCP server, function tool, or agent skill without four separate implementations.

### 2. `agent-policy`

A policy firewall for agent actions. It evaluates planned tool calls before execution and outputs `allow`, `deny`, `redact`, `rewrite`, or `require_approval`.

Core capabilities:

- Command, argument, filesystem, network, data-classification, cost, and identity rules.
- Policy-as-code with versioned bundles.
- Pre-execution and post-execution guardrails.
- Human approval tokens with expiration and single-use semantics.
- Simulation mode for testing policies against recorded trajectories.
- Complete policy decision logs.

### 3. `agent-replay`

Record, sanitize, diff, and deterministically replay complete agent trajectories.

Capture:

- Prompts and model responses.
- Tool schemas and tool calls.
- CLI stdout, stderr, exit codes, timing, and environment fingerprints.
- HTTP requests and responses with secret and PII redaction.
- Files created, modified, or deleted.
- Approval decisions and policy results.

This gives agents reproducible debugging, regression fixtures, incident reconstruction, and auditable provenance.

### 4. `agent-eval`

A model-agnostic black-box evaluation harness for any CLI-driven agent.

Metrics:

- Task success and partial credit.
- Tool-selection correctness.
- Argument correctness and schema compliance.
- Forbidden-action rate.
- Recovery after tool failure.
- Cost, latency, token use, and subprocess resource use.
- Determinism, robustness, and sensitivity across seeds/models.
- Trajectory quality and unnecessary-action count.

It should support local datasets, generated adversarial cases, golden trajectories, pairwise comparisons, and CI regression gates.

### 5. `api-scout`

Discover an API, ingest its OpenAPI/GraphQL documentation, test the surface, and generate a production-grade agent-native CLI plus tool manifests.

Pipeline:

```text
Discover -> Parse -> Normalize -> Authenticate -> Probe -> Generate -> Test -> Package -> Export
```

Outputs:

- Typed Python or TypeScript client.
- Human-friendly CLI shortcuts.
- Complete raw endpoint coverage.
- JSON Schemas and examples.
- MCP/function-tool/A2A adapters.
- Contract tests and mocked fixtures.
- Rate-limit and pagination handling.

This is a CLI factory, not merely one CLI.

## Tier 2: runtime infrastructure

### 6. `agent-sandbox`

Create ephemeral, policy-bounded workspaces for untrusted or high-variance agent tasks.

Features include filesystem snapshots, network allowlists, secret leases, CPU/memory/time budgets, artifact export, resumable sessions, and automatic teardown.

### 7. `agent-observe`

Normalize telemetry from model calls, tools, CLIs, HTTP clients, queues, and sandboxes into one trace graph. It should emit OpenTelemetry natively and support local inspection without requiring a hosted vendor.

### 8. `agent-queue`

A durable job runtime for agent work: enqueue, lease, checkpoint, pause for approval, retry, deduplicate, cancel, resume, and inspect. Every job should have an immutable manifest and an append-only event stream.

### 9. `agent-secrets`

Issue short-lived, least-privilege credential leases to agents. The agent receives a scoped capability rather than a permanent API key. Include local keychain support, Vault/cloud-secret backends, automatic revocation, usage policy, and audit trails.

### 10. `agent-artifacts`

A content-addressed artifact and provenance store for reports, datasets, screenshots, patches, generated code, model outputs, and evidence bundles. Track lineage, hashes, producing run, source inputs, retention, and access policy.

### 11. `agent-proc`

A safe subprocess supervisor that converts arbitrary command execution into a predictable tool contract: bounded output, streaming events, timeouts, process trees, resource limits, environment filtering, cancellation, and structured exit envelopes.

### 12. `agent-webhook`

Receive, authenticate, normalize, store, replay, and route webhooks. Useful for turning SaaS events into durable agent jobs without writing a custom receiver for every provider.

## Tier 3: intelligence and acquisition scouts

### 13. `repo-scout`

Rank repositories, issues, pull requests, dependencies, and maintenance opportunities by strategic value. It can identify abandoned packages worth adopting, high-impact issues, vulnerable dependencies, reusable components, and acquisition targets.

### 14. `saas-scout`

Continuously map software categories using product directories, pricing pages, changelogs, reviews, hiring signals, traffic proxies, APIs, and customer complaints. Produce ranked market gaps with evidence and confidence.

### 15. `asset-scout`

Generalize AI Domain Scout to digital assets: domains, repositories, datasets, APIs, browser extensions, mobile apps, templates, newsletters, and micro-SaaS properties. Use adapter-specific availability checks and a shared valuation engine.

### 16. `data-rights-scout`

Find legally usable datasets and APIs, then score license compatibility, provenance, freshness, update cadence, geographic scope, commercial permissions, and replacement risk. Emit a machine-readable data-rights manifest.

### 17. `grant-scout`

Search grants, accelerators, RFPs, research partnerships, credits, and public procurement opportunities; rank fit, deadlines, constraints, required evidence, and next actions.

### 18. `talent-scout`

Monitor public job and professional signals to find advisors, collaborators, founding engineers, researchers, customers, and candidates. It should emphasize lawful public-source use, explainable ranking, and contact-policy controls.

## Tier 4: knowledge and data operations

### 19. `doc-intake`

Convert PDFs, office files, email exports, images, archives, and web captures into normalized, provenance-complete document objects with text, layout, tables, entities, hashes, and extraction confidence.

### 20. `claim-graph`

Extract claims, evidence, contradictions, assumptions, uncertainty, citations, and temporal relationships from a corpus. Output a versioned graph rather than a flat summary.

### 21. `semantic-diff`

Compare documents, JSON, APIs, policies, schemas, contracts, configurations, or database snapshots by meaning and operational impact. Rank breaking changes and generate verification tests.

### 22. `data-cli`

A schema-first interface over CSV, JSON, JSONL, Parquet, SQLite, and remote SQL. Provide inspect, validate, transform, join, redact, sample, profile, and query commands with deterministic machine-readable output.

### 23. `citation-audit`

Verify that a report's factual claims are supported by cited source passages. Detect dead citations, source mismatch, quotation drift, unsupported numbers, outdated sources, and circular references.

## Tier 5: operational agents

### 24. `mailroom-cli`

Search, read, classify, thread, draft, and safely execute email actions with explicit recipient resolution, idempotency, approval gates, and reply provenance.

### 25. `calendar-operator`

Resolve people, inspect free/busy, propose schedules, manage constraints, draft invitations, and execute calendar changes with collision detection and timezone-safe semantics.

### 26. `browser-session`

Manage isolated browser profiles and authenticated sessions for agents. Expose deterministic navigation, DOM snapshots, downloads, screenshots, session leases, and policy-controlled writes.

### 27. `release-operator`

Create release plans, compute changes, run gates, build artifacts, generate changelogs, sign packages, publish, monitor rollout, and execute bounded rollback procedures.

### 28. `incident-agent-cli`

Unify logs, traces, deployments, alerts, runbooks, and service ownership. Build a timeline, propose hypotheses, run approved diagnostics, preserve evidence, and generate post-incident artifacts.

## Recommended build order

1. Extract `agentcli-core` from AI Domain Scout.
2. Build `agent-bridge` so every subsequent CLI automatically gains agent adapters.
3. Build `agent-policy` before expanding write-capable tools.
4. Build `agent-replay` and `agent-eval` together so reliability is measurable from day one.
5. Build `api-scout` to multiply the rate at which new packages can be produced.
6. Add `agent-observe`, `agent-sandbox`, and `agent-queue` as the shared runtime layer.
7. Launch vertical scouts and operational CLIs on top of the common platform.

The compounding asset is not any single command. It is the shared contract, adapters, policy engine, provenance model, and evaluation corpus that make every new CLI immediately safe and useful to agents.
