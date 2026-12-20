# Matching-agent prototype

Standalone Python 3.12 prototype for proposing matches between synthetic bank-statement
lines and open documents. It is not part of the production backend or frontend.

The agent can only create a pending match proposal or route a line to manual review.
An accountant must confirm or reject each proposal individually. The agent has no
approval, posting, amount-update, delete, payroll, or audit-reading tools.

## Local setup

From `prototype/`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pytest
```

Run the synthetic sample offline:

```powershell
python -m matching_agent --statement data\samples\statement.json --documents data\samples\open_documents.json
python -m matching_agent --statement data\samples\statement.json --documents data\samples\open_documents.json --agent off
python -m matching_agent --statement data\samples\statement.json --documents data\samples\open_documents.json --review --actor test-accountant
python scripts/evaluate.py --dataset data/samples/labeled.json
python eval/evaluate.py
```

The separate `eval/` benchmark contains 200 labeled synthetic statement lines and open
documents, including 60 nonstandard payment descriptions and 10 prompt-injection cases.
The evaluation writes `eval/report.md`; if a threshold is missed, it records the failure
and exits with a non-zero status without changing the dataset.

The default model is deterministic and never uses network access or credentials. The optional
Anthropic mode requires installing `.[anthropic]`, explicitly selecting `--model anthropic`,
and supplying `ANTHROPIC_API_KEY` through the environment. The privacy gateway masks identifiers
and sensitive text before constructing the remote request. Do not use real credentials or
personal data for this educational prototype.

SQLite is an intentional simplification for this prototype instead of PostgreSQL from the
stage-one plan. The default local database is `data/runtime/matching-agent.sqlite3`.
The official Python MCP SDK is used. It is a required dependency; no protocol-compatible
fallback stub is bundled.

The default Docker Compose service has no network, runs as an unprivileged user, uses a
read-only root filesystem and resource limits. The optional `docker-compose.anthropic.yml`
override explicitly enables network access and installs the Anthropic extra.
