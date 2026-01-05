"""Parse Plaid transactions into Beancount format."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class PlaidTransaction:
    """Parsed transaction ready for Beancount output."""

    date: str
    payee: str
    narration: str
    account: str
    amount: float
    currency: str
    transaction_id: str
    pending: bool
    category: str
    metadata: dict


def clean_payee(name: str, merchant_name: Optional[str] = None) -> str:
    """Clean up transaction name for use as payee."""
    payee = merchant_name or name

    prefixes = [
        r"^(PURCHASE\s+)?AUTHORIZED\s+ON\s+\d{2}/\d{2}\s+",
        r"^(ACH\s+)?(DEBIT|CREDIT)\s+",
        r"^POS\s+(DEBIT\s+)?",
        r"^RECURRING\s+",
        r"^CHECKCARD\s+\d+\s+",
    ]
    for prefix in prefixes:
        payee = re.sub(prefix, "", payee, flags=re.IGNORECASE)

    payee = re.sub(r"\s+[A-Z0-9]{10,}$", "", payee)
    payee = re.sub(r"\s+#\d+$", "", payee)
    payee = re.sub(r"\s+", " ", payee).strip()

    if payee.isupper():
        payee = payee.title()

    return payee or name


def transaction_hash(txn: dict) -> str:
    """Generate stable hash for transaction deduplication."""
    key = f"{txn['date']}:{txn['amount']}:{txn['name']}:{txn['account_id']}"
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def parse_transaction(
    txn: dict,
    account_mappings: dict[str, str],
) -> PlaidTransaction:
    """Parse a single Plaid transaction into Beancount format."""
    account_id = txn["account_id"]
    beancount_account = account_mappings.get(
        account_id, f"Assets:Unknown:{account_id[:8]}"
    )

    payee = clean_payee(txn["name"], txn.get("merchant_name"))

    plaid_categories = txn.get("category", [])
    narration = " > ".join(plaid_categories) if plaid_categories else ""

    # Plaid amounts: positive = money out, negative = money in
    # Beancount: positive = debit, negative = credit
    amount = -txn["amount"]

    currency = txn.get("iso_currency_code", "USD") or "USD"

    category = "Expenses:Uncategorized"
    if amount > 0:
        category = "Income:Uncategorized"

    return PlaidTransaction(
        date=txn["date"],
        payee=payee,
        narration=narration,
        account=beancount_account,
        amount=amount,
        currency=currency,
        transaction_id=txn["transaction_id"],
        pending=txn.get("pending", False),
        category=category,
        metadata={
            "plaid-id": txn["transaction_id"],
            "plaid-category": "/".join(plaid_categories) if plaid_categories else None,
            "payment-channel": txn.get("payment_channel"),
            "txn-hash": transaction_hash(txn),
        },
    )


def parse_transactions(
    transactions: list[dict],
    account_mappings: Optional[dict[str, str]] = None,
    skip_pending: bool = True,
) -> list[PlaidTransaction]:
    """Parse multiple transactions."""
    if account_mappings is None:
        account_mappings = {}

    parsed = []
    for txn in transactions:
        if skip_pending and txn.get("pending", False):
            continue
        parsed.append(parse_transaction(txn, account_mappings))

    parsed.sort(key=lambda t: t.date)

    return parsed


def format_beancount(transactions: list[PlaidTransaction]) -> str:
    """Format parsed transactions as Beancount text."""
    lines = [
        "; =============================================================================",
        "; Plaid Import - Staged for Review",
        f"; Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "; Status: PENDING REVIEW - Edit categories before promoting",
        "; =============================================================================",
        "",
    ]

    for txn in transactions:
        flag = "!" if txn.pending else "*"
        if txn.narration:
            lines.append(f'{txn.date} {flag} "{txn.payee}" "{txn.narration}"')
        else:
            lines.append(f'{txn.date} {flag} "{txn.payee}"')

        for key, value in txn.metadata.items():
            if value:
                lines.append(f'  {key}: "{value}"')

        lines.append(f"  {txn.account}  {txn.amount:.2f} {txn.currency}")
        lines.append(f"  {txn.category}")

        lines.append("")

    return "\n".join(lines)


def parse_raw_file(
    raw_path: Path,
    account_mappings: Optional[dict[str, str]] = None,
) -> tuple[list[PlaidTransaction], dict]:
    """Parse a raw JSON file from Plaid sync."""
    with open(raw_path) as f:
        data = json.load(f)

    transactions = data.get("transactions", {}).get("added", [])
    transactions.extend(data.get("transactions", {}).get("modified", []))

    parsed = parse_transactions(transactions, account_mappings)

    metadata = {
        "source_file": str(raw_path),
        "synced_at": data.get("synced_at"),
        "cursor": data.get("cursor"),
        "total_added": len(data.get("transactions", {}).get("added", [])),
        "total_modified": len(data.get("transactions", {}).get("modified", [])),
        "total_removed": len(data.get("transactions", {}).get("removed", [])),
        "parsed_count": len(parsed),
    }

    return parsed, metadata


def save_staged(
    transactions: list[PlaidTransaction],
    output_dir: Path,
    source_name: str,
) -> Path:
    """Save parsed transactions to staged directory."""
    output_dir.mkdir(parents=True, exist_ok=True)

    if source_name.endswith(".json"):
        source_name = source_name[:-5]
    filename = f"{source_name}.bean"
    filepath = output_dir / filename

    content = format_beancount(transactions)

    with open(filepath, "w") as f:
        f.write(content)

    return filepath
