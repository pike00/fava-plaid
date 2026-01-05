# fava-plaid

A [Fava](https://github.com/beancount/fava) extension for syncing transactions from [Plaid](https://plaid.com/) and reviewing duplicates.

## Features

- **Browser-based Sync** - Trigger Plaid syncs directly from Fava UI
- **Plaid Link Integration** - Connect new bank accounts entirely in browser
- **Duplicate Detection** - Match Plaid transactions against existing beancount entries
- **Review UI** - Side-by-side comparison with apply/dismiss actions
- **Settings UI** - Configure institutions, credentials, account mappings
- **Multi-institution** - Support multiple Plaid items (banks)
- **CLI** - Optional command-line interface for automation

## Installation

```bash
# With uv (recommended)
uv add fava-plaid

# Or pip
pip install fava-plaid
```

## Quick Start

### 1. Configure your ledger

Add the extension to your beancount file:

```beancount
2020-01-01 custom "fava-extension" "fava_plaid"
```

Add Plaid metadata to your accounts:

```beancount
2020-01-01 open Assets:Bank:Checking USD
  plaid-item: "my_bank"
  plaid-account-id: "abc123"
```

### 2. Set environment variables

```bash
export PLAID_CLIENT_ID=your_client_id
export PLAID_SECRET=your_secret
export PLAID_MY_BANK_TOKEN=access-production-xxx
```

### 3. Start Fava

```bash
fava main.bean
```

Navigate to the Plaid extension at `http://localhost:5000/extension/FavaPlaid/`

## Configuration

### Environment Variables

| Variable | Description |
|----------|-------------|
| `PLAID_CLIENT_ID` | Your Plaid client ID |
| `PLAID_SECRET` | Your Plaid secret |
| `PLAID_<INSTITUTION>_TOKEN` | Access token for each institution |
| `PLAID_ENVIRONMENT` | `sandbox`, `development`, or `production` |

### Account Metadata

Add these to your beancount `open` directives:

```beancount
2020-01-01 open Assets:Ally:Checking USD
  plaid-item: "ally"
  plaid-account-id: "abc123def456"
  plaid-mask: "1234"
```

### YAML Config (Optional)

Create `.fava-plaid/config.yaml` in your ledger directory:

```yaml
credentials:
  client_id_env: PLAID_CLIENT_ID
  secret_env: PLAID_SECRET
  environment: production

institutions:
  ally:
    access_token_env: PLAID_ALLY_TOKEN
    display_name: Ally Bank
```

## CLI Usage

```bash
# Sync transactions
fava-plaid sync -l main.bean -i ally

# Sync all institutions
fava-plaid sync -l main.bean --all

# Connect new bank (starts local server for Plaid Link)
fava-plaid link -l main.bean

# List connected accounts
fava-plaid accounts -l main.bean

# Verify credentials
fava-plaid verify -l main.bean
```

## Fava UI Pages

| Page | URL | Description |
|------|-----|-------------|
| Dashboard | `/extension/FavaPlaid/` | Overview, quick sync |
| Sync | `/extension/FavaPlaid/sync` | Run syncs with progress |
| Link | `/extension/FavaPlaid/link` | Connect new banks |
| Accounts | `/extension/FavaPlaid/accounts` | View/map accounts |
| Review | `/extension/FavaPlaid/review` | Review duplicates |
| Settings | `/extension/FavaPlaid/settings` | Configure everything |

## Development

```bash
git clone https://github.com/willcoleda/fava-plaid
cd fava-plaid
uv sync

# Run tests
uv run pytest

# Run linter
uv run ruff check src/

# Install locally for testing
uv pip install -e .
```

## License

MIT
