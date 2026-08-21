# AI Domain Scout

A production-oriented Python CLI for finding potentially valuable AI-related domains across `.com`, `.dev`, and `.org`.

It generates both naming patterns:

- `word + ai`: `legalai.com`
- `ai + word`: `ailegal.com`

It then ranks candidates locally, checks availability through a registrar API, caches every result in SQLite, and exports the strongest available names to CSV or JSONL.

## What “every possible combination” means

No program can enumerate every word or brand name that could ever be invented. AI Domain Scout exhaustively evaluates both AI patterns over the **finite corpus you select**.

Available corpora:

- Bundled commercial lexicon: 1,000+ high-intent words
- `wordfreq`: up to tens of thousands of common English words
- Your operating system dictionary
- Any custom plain-text, CSV, or TSV word list

For a genuinely exhaustive run over a selected corpus, use `--min-score 0 --max-checks 0`. Large runs consume provider capacity and must respect the provider's terms and rate limits.

## Core capabilities

- Both `wordai` and `aiword` patterns
- `.com`, `.dev`, and `.org` by default; any valid TLD can be supplied
- Deterministic 0–100 acquisition heuristic
- Commercial-intent and TLD-fit scoring
- Length, pronounceability, scarcity, and pattern scoring
- Conservative obvious-brand collision flags
- Registrar pricing and premium-name penalties
- Four availability backends
- SQLite cache, resume, refresh, and error retry
- Concurrent checking with per-provider pacing and retries
- CSV and JSONL export
- No automatic purchasing or registration
- Fully mocked test suite; tests never call live registrar APIs

## Installation

Python 3.11 or newer is required.

```bash
cd ai-domain-scout
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Install the larger English corpus:

```bash
pip install -e '.[full]'
```

Development installation:

```bash
pip install -e '.[dev,full]'
```

Confirm the CLI:

```bash
aidomains --help
aidomains providers
```

## Fast start

### 1. Rank names locally without network calls

```bash
aidomains scan \
  --source curated \
  --dry-run \
  --min-score 70 \
  --show 50
```

### 2. Configure an availability provider

Copy the example file:

```bash
cp .env.example .env
```

Fill in one registrar provider. `auto` selects the first configured provider in this order:

1. Cloudflare
2. Namecheap
3. GoDaddy

RDAP is never selected implicitly. Use `--provider rdap` explicitly when you accept its preliminary-only confidence and low-volume constraints.

### 3. Run a ranked availability scan

```bash
aidomains scan \
  --source curated \
  --provider auto \
  --min-score 65 \
  --max-checks 5000 \
  --export available.csv
```

### 4. Run the full English corpus

```bash
aidomains scan \
  --source curated \
  --source wordfreq \
  --word-limit 50000 \
  --provider cloudflare \
  --min-score 60 \
  --max-checks 0 \
  --concurrency 5 \
  --export available.csv
```

`--max-checks 0` checks every queued candidate that meets `--min-score`. The SQLite database makes the operation resumable; rerunning the same command skips fresh completed checks.

## Availability providers

| Provider | Confidence | Batch size | Environment variables | Notes |
|---|---:|---:|---|---|
| Cloudflare | Registrar/registry check | 20 | `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Recommended for bulk checks; Registrar API is currently beta. |
| Namecheap | Registrar check | 50 | `NAMECHEAP_API_KEY`, `NAMECHEAP_API_USER` or `NAMECHEAP_USERNAME`, `NAMECHEAP_CLIENT_IP` | API access requires a whitelisted public IPv4 address. |
| GoDaddy | Live check with `ACCURACY` | 1 | `GODADDY_PAT` | PAT needs `domains.domain:read`; prices are indicative until quote time. |
| RDAP | Preliminary only | 1 | None | `404` means no registration object was found, not that the name is definitely purchasable. |

Official references:

- Cloudflare Registrar API: https://developers.cloudflare.com/registrar/registrar-api/
- Cloudflare domain check: https://developers.cloudflare.com/api/resources/registrar/methods/check/
- Namecheap domain check: https://www.namecheap.com/support/api/methods/domains/check/
- Namecheap API access: https://www.namecheap.com/support/api/intro/
- GoDaddy domain search: https://developer.godaddy.com/en/docs/api-users/domains/search
- IANA RDAP bootstrap: https://data.iana.org/rdap/dns.json

### Provider setup

#### Cloudflare

Create an API token with the appropriate Registrar permission and add:

```dotenv
CLOUDFLARE_API_TOKEN=replace_me
CLOUDFLARE_ACCOUNT_ID=replace_me
```

#### Namecheap

Enable API access, whitelist the machine's public IPv4 address, and add:

```dotenv
NAMECHEAP_API_KEY=replace_me
NAMECHEAP_API_USER=replace_me
NAMECHEAP_USERNAME=replace_me
NAMECHEAP_CLIENT_IP=203.0.113.10
NAMECHEAP_SANDBOX=false
```

`NAMECHEAP_API_USER` and `NAMECHEAP_USERNAME` may be the same value.

#### GoDaddy

Create a v3 Personal Access Token with `domains.domain:read` and add:

```dotenv
GODADDY_PAT=replace_me
```

#### RDAP

No credentials are needed:

```bash
aidomains scan --provider rdap --max-checks 100
```

Use RDAP only as a low-volume preliminary filter. Verify every candidate through a registrar immediately before attempting to buy it.

## Command reference

### `scan`

Generate, rank, persist, check, and optionally export candidates.

```bash
aidomains scan [OPTIONS]
```

Important options:

```text
--source auto|curated|system|wordfreq|file   Repeatable word source
--word-file PATH                            Repeatable custom corpus
--pattern suffix|prefix                     Repeatable naming pattern
--tld com|dev|org                           Repeatable TLD
--min-score 0..100                          Local score threshold
--max-checks N                              0 means all queued candidates
--provider auto|cloudflare|namecheap|godaddy|rdap
--concurrency N                             Concurrent provider batches
--requests-per-second N                     Override conservative pacing
--refresh-hours N                           Recheck stale completed results
--retry-errors / --no-retry-errors          Control prior error retries
--dry-run                                   No network calls
--export PATH                               CSV or JSONL result export
--db PATH                                   Alternate SQLite database
```

### `check`

Check explicit domains immediately:

```bash
aidomains check legalai.com ailegal.dev --provider cloudflare
```

Recognizable `aiword` and `wordai` names are saved by default.

### `results`

Review stored results:

```bash
aidomains results --status available --min-score 70 --limit 200
aidomains results --status all --tld com
```

Statuses:

```text
unchecked
available
possibly_available
taken
premium
reserved
unsupported
unknown
error
```

### `export`

```bash
aidomains export available.csv --status available --min-score 65
aidomains export candidates.jsonl --status available --status premium
```

### `explain`

```bash
aidomains explain legalai.com
aidomains explain legalai.com --json
```

### `stats`

```bash
aidomains stats
```

### `reset`

Reset checks so a later scan re-verifies them:

```bash
aidomains reset --status error --status unknown --yes
aidomains reset --yes
```

## Custom corpora

One word per line:

```text
legal
matter
agent
inference
```

CSV or TSV files are accepted; the first field on each line is used.

```bash
aidomains scan \
  --source file \
  --word-file ./my-words.txt \
  --pattern suffix \
  --pattern prefix \
  --min-score 0 \
  --dry-run
```

Multiple files and sources can be merged. Duplicate words are consolidated while preserving the strongest metadata.

## Scoring model

The local score is deterministic and explainable. It combines:

- TLD value
- Lexical quality/frequency
- Commercial intent
- Final label length
- `wordai` versus `aiword` pattern
- Basic brandability
- Category-to-TLD fit
- Scarcity
- Conservative collision-risk penalties

After an availability check, expensive registration, renewal, and premium pricing reduce the final score.

Score bands:

| Score | Band | Interpretation |
|---:|---|---|
| 85–100 | exceptional | Highest-priority manual review |
| 75–84.99 | strong | Plausible acquisition target |
| 65–74.99 | speculative | Review selectively |
| 55–64.99 | weak | Usually low priority |
| Below 55 | skip | Normally exclude |

This score is a screening heuristic, not a domain appraisal, investment guarantee, legal opinion, or trademark clearance. Availability and price can change between checking and registration.

## Persistence and resume behavior

The default database location is platform-specific and printed by the CLI. Override it with `--db` for portable runs:

```bash
aidomains scan --db ./data/domains.sqlite3 ...
```

Every completed provider batch is committed immediately. An interrupted run can be resumed by rerunning the command. Use `--refresh-hours` to recheck old results.

## Security

- Keep `.env` out of source control.
- Use read-only/scoped provider tokens.
- The CLI never registers or purchases a domain.
- Provider responses are cached, but API credentials are not written to SQLite.
- Do not raise request rates beyond your provider's documented limits.

## Development

```bash
pytest
ruff check .
python -m compileall -q src
```

Tests use `httpx.MockTransport`; no live provider credentials or network requests are required.

## License

Copyright © 2026 Connor O'Dea. All rights reserved. See `LICENSE`.
