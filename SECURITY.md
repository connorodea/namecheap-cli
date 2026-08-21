# Security

## Credentials

Use scoped, read-only API credentials whenever the provider supports them. Store them in environment variables or an untracked `.env` file. AI Domain Scout never writes credentials to SQLite, logs them intentionally, or performs registration/purchase operations.

Namecheap requires credentials in query parameters as defined by its API. Avoid verbose HTTP logging and use HTTPS only.

## Reporting

Do not open a public issue containing credentials, registrar responses with private account data, or an unredacted `.env` file. Revoke any credential that may have been exposed.
