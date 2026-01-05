"""Deduplication logic for Plaid transactions against existing beancount data."""

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class ExistingTransaction:
    """An existing transaction from beancount files with location details."""

    date: str
    payee: str
    narration: str
    postings: list[dict]
    metadata: dict
    raw_text: str
    file_path: Path
    line_number: int
    hashes: list[str] = field(default_factory=list)


@dataclass
class DuplicateMatch:
    """A Plaid transaction matched to an existing beancount transaction."""

    plaid_txn: dict
    existing_txn: ExistingTransaction
    match_type: str  # "exact" or "amount_only"


def normalize_amount(amount: float) -> str:
    """Normalize amount for comparison (2 decimal places)."""
    return f"{abs(amount):.2f}"


def normalize_payee(payee: str) -> str:
    """Normalize payee name for fuzzy matching."""
    # Lowercase
    payee = payee.lower()
    # Remove common prefixes/suffixes
    payee = re.sub(r"^(the|a|an)\s+", "", payee)
    # Remove punctuation
    payee = re.sub(r"[^\w\s]", "", payee)
    # Collapse whitespace
    payee = re.sub(r"\s+", " ", payee).strip()
    # Take first few words (merchant names often get truncated differently)
    words = payee.split()[:3]
    return " ".join(words)


def make_dedup_key(date: str, amount: float, payee: str = "", account: str = "") -> str:
    """Create a deduplication key from transaction fields.

    Uses date + normalized amount as primary key.
    Payee is normalized for fuzzy matching.
    """
    # Primary key: date + amount (most reliable)
    key = f"{date}:{normalize_amount(amount)}"

    # Add normalized payee if available (helps distinguish same-day same-amount txns)
    if payee:
        key += f":{normalize_payee(payee)}"

    return hashlib.sha256(key.encode()).hexdigest()[:16]


def extract_transactions_from_beancount(content: str) -> list[dict]:
    """Extract transaction data from beancount file content.

    Args:
        content: Raw beancount file content.

    Returns:
        List of dicts with date, payee, amount, account.
    """
    transactions = []
    current_txn = None

    for line in content.split("\n"):
        line = line.rstrip()

        # Transaction header: 2025-01-01 * "Payee" "Narration"
        txn_match = re.match(r'^(\d{4}-\d{2}-\d{2})\s+[*!]\s+"([^"]*)"', line)
        if txn_match:
            if current_txn and current_txn.get("postings"):
                transactions.append(current_txn)
            current_txn = {
                "date": txn_match.group(1),
                "payee": txn_match.group(2),
                "postings": [],
            }
            continue

        # Posting line: Account  amount USD (can start with tabs or spaces)
        if current_txn and (line.startswith("\t") or line.startswith("  ")) and not line.strip().startswith(";"):
            posting_match = re.match(
                r'^[\t\s]+([\w:.-]+)[\t\s]+(-?[\d,.]+)\s+(\w+)',
                line
            )
            if posting_match:
                account = posting_match.group(1)
                amount_str = posting_match.group(2).replace(",", "")
                try:
                    amount = float(amount_str)
                    current_txn["postings"].append({
                        "account": account,
                        "amount": amount,
                    })
                except ValueError:
                    pass

    # Don't forget last transaction
    if current_txn and current_txn.get("postings"):
        transactions.append(current_txn)

    return transactions


def extract_transactions_with_details(
    content: str,
    file_path: Path,
) -> list[ExistingTransaction]:
    """Extract transactions with full details including file location.

    Args:
        content: Raw beancount file content.
        file_path: Path to the source file.

    Returns:
        List of ExistingTransaction objects with location and metadata.
    """
    transactions = []
    lines = content.split("\n")
    current_txn: Optional[dict] = None
    txn_start_line = 0
    txn_lines: list[str] = []

    for line_num, line in enumerate(lines, start=1):
        original_line = line
        line = line.rstrip()

        # Transaction header: 2025-01-01 * "Payee" "Narration" or 2025-01-01 * "Payee"
        txn_match = re.match(
            r'^(\d{4}-\d{2}-\d{2})\s+([*!])\s+"([^"]*)"(?:\s+"([^"]*)")?',
            line,
        )
        if txn_match:
            # Save previous transaction
            if current_txn and current_txn.get("postings"):
                # Generate hashes for this transaction
                hashes = []
                for posting in current_txn["postings"]:
                    h = make_dedup_key(
                        current_txn["date"],
                        posting["amount"],
                        current_txn["payee"],
                        posting["account"],
                    )
                    hashes.append(h)
                    # Also amount-only hash
                    h_amount = make_dedup_key(
                        current_txn["date"],
                        posting["amount"],
                    )
                    hashes.append(h_amount)

                transactions.append(
                    ExistingTransaction(
                        date=current_txn["date"],
                        payee=current_txn["payee"],
                        narration=current_txn.get("narration", ""),
                        postings=current_txn["postings"],
                        metadata=current_txn.get("metadata", {}),
                        raw_text="\n".join(txn_lines),
                        file_path=file_path,
                        line_number=txn_start_line,
                        hashes=hashes,
                    )
                )

            # Start new transaction
            current_txn = {
                "date": txn_match.group(1),
                "flag": txn_match.group(2),
                "payee": txn_match.group(3),
                "narration": txn_match.group(4) or "",
                "postings": [],
                "metadata": {},
            }
            txn_start_line = line_num
            txn_lines = [original_line]
            continue

        if current_txn:
            txn_lines.append(original_line)

            # Metadata line: key: "value" or key: value
            if line.startswith("  ") or line.startswith("\t"):
                stripped = line.strip()

                # Skip comments
                if stripped.startswith(";"):
                    continue

                # Metadata: key: "value" or key: value
                meta_match = re.match(r'^([\w-]+):\s*"?([^"]*)"?$', stripped)
                if meta_match and ":" not in meta_match.group(2):
                    key = meta_match.group(1)
                    value = meta_match.group(2)
                    # Don't capture posting lines as metadata
                    if not re.match(r'^[\w:.-]+$', key):
                        continue
                    # Check it's not an account (accounts have colons)
                    if ":" in key:
                        continue
                    current_txn["metadata"][key] = value
                    continue

                # Posting line: Account  amount USD
                posting_match = re.match(
                    r'^([\w:.-]+)[\t\s]+(-?[\d,.]+)\s+(\w+)',
                    stripped,
                )
                if posting_match:
                    account = posting_match.group(1)
                    amount_str = posting_match.group(2).replace(",", "")
                    currency = posting_match.group(3)
                    try:
                        amount = float(amount_str)
                        current_txn["postings"].append({
                            "account": account,
                            "amount": amount,
                            "currency": currency,
                        })
                    except ValueError:
                        pass
                    continue

                # Posting without amount (auto-balanced)
                posting_no_amount = re.match(r'^([\w:.-]+)\s*$', stripped)
                if posting_no_amount:
                    current_txn["postings"].append({
                        "account": posting_no_amount.group(1),
                        "amount": None,
                        "currency": None,
                    })

    # Don't forget last transaction
    if current_txn and current_txn.get("postings"):
        hashes = []
        for posting in current_txn["postings"]:
            if posting["amount"] is not None:
                h = make_dedup_key(
                    current_txn["date"],
                    posting["amount"],
                    current_txn["payee"],
                    posting["account"],
                )
                hashes.append(h)
                h_amount = make_dedup_key(
                    current_txn["date"],
                    posting["amount"],
                )
                hashes.append(h_amount)

        transactions.append(
            ExistingTransaction(
                date=current_txn["date"],
                payee=current_txn["payee"],
                narration=current_txn.get("narration", ""),
                postings=current_txn["postings"],
                metadata=current_txn.get("metadata", {}),
                raw_text="\n".join(txn_lines),
                file_path=file_path,
                line_number=txn_start_line,
                hashes=hashes,
            )
        )

    return transactions


def load_existing_hashes(
    ledger_dir: Path,
    scan_paths: Optional[list[Path]] = None,
    accounts_filter: Optional[list[str]] = None,
) -> set[str]:
    """Load deduplication hashes from existing beancount files.

    Args:
        ledger_dir: Root ledger directory.
        scan_paths: Specific paths to scan (relative to ledger_dir).
        accounts_filter: Only include transactions with these accounts.

    Returns:
        Set of dedup hashes for existing transactions.
    """
    hashes = set()

    # Default paths to scan
    if scan_paths is None:
        scan_paths = [
            ledger_dir,  # Scan all .bean files by default
        ]
    else:
        scan_paths = [ledger_dir / p if not p.is_absolute() else p for p in scan_paths]

    for path in scan_paths:
        if not path.exists():
            continue

        if path.is_file():
            files = [path]
        else:
            files = list(path.rglob("*.bean"))

        for filepath in files:
            try:
                content = filepath.read_text()
                transactions = extract_transactions_from_beancount(content)

                for txn in transactions:
                    # Check if any posting matches our account filter
                    if accounts_filter:
                        matching = any(
                            any(acc in p["account"] for acc in accounts_filter)
                            for p in txn["postings"]
                        )
                        if not matching:
                            continue

                    # Create hash for each posting (to catch both sides of transfers)
                    for posting in txn["postings"]:
                        h = make_dedup_key(
                            txn["date"],
                            posting["amount"],
                            txn["payee"],
                            posting["account"],
                        )
                        hashes.add(h)

                        # Also add without payee (amount-only match)
                        h_amount_only = make_dedup_key(
                            txn["date"],
                            posting["amount"],
                        )
                        hashes.add(h_amount_only)

            except Exception:
                # Skip files we can't parse
                continue

    return hashes


def is_duplicate(
    txn: dict,
    existing_hashes: set[str],
) -> bool:
    """Check if a Plaid transaction is a duplicate of an existing one.

    Args:
        txn: Plaid transaction dict.
        existing_hashes: Set of existing transaction hashes.

    Returns:
        True if this appears to be a duplicate.
    """
    date = txn.get("date", "")
    amount = txn.get("amount", 0)
    name = txn.get("name", "") or txn.get("merchant_name", "")

    # Check with payee
    h_with_payee = make_dedup_key(date, amount, name)
    if h_with_payee in existing_hashes:
        return True

    # Check amount-only (catches renamed transactions)
    h_amount_only = make_dedup_key(date, amount)
    if h_amount_only in existing_hashes:
        return True

    return False


def filter_duplicates(
    transactions: list[dict],
    existing_hashes: Optional[set[str]] = None,
    ledger_dir: Optional[Path] = None,
    accounts_filter: Optional[list[str]] = None,
) -> tuple[list[dict], list[dict]]:
    """Filter out duplicate transactions.

    Args:
        transactions: List of Plaid transaction dicts.
        existing_hashes: Pre-loaded hashes. Loads from ledger if None.
        ledger_dir: Ledger directory (required if existing_hashes is None).
        accounts_filter: Account patterns to filter existing transactions.

    Returns:
        Tuple of (new_transactions, duplicate_transactions).
    """
    if existing_hashes is None:
        if ledger_dir is None:
            raise ValueError("ledger_dir required when existing_hashes not provided")
        existing_hashes = load_existing_hashes(ledger_dir, accounts_filter=accounts_filter)

    new_txns = []
    dupes = []

    for txn in transactions:
        if is_duplicate(txn, existing_hashes):
            dupes.append(txn)
        else:
            new_txns.append(txn)

    return new_txns, dupes


def load_existing_transactions(
    ledger_dir: Path,
    scan_paths: Optional[list[Path]] = None,
    accounts_filter: Optional[list[str]] = None,
) -> dict[str, ExistingTransaction]:
    """Load existing transactions with full details, indexed by hash.

    Args:
        ledger_dir: Root ledger directory.
        scan_paths: Specific paths to scan (relative to ledger_dir).
        accounts_filter: Only include transactions with these accounts.

    Returns:
        Dict mapping dedup hash -> ExistingTransaction.
    """
    hash_to_txn: dict[str, ExistingTransaction] = {}

    # Default paths to scan
    if scan_paths is None:
        scan_paths = [ledger_dir]
    else:
        scan_paths = [ledger_dir / p if not p.is_absolute() else p for p in scan_paths]

    for path in scan_paths:
        if not path.exists():
            continue

        if path.is_file():
            files = [path]
        else:
            files = list(path.rglob("*.bean"))

        for filepath in files:
            try:
                content = filepath.read_text()
                transactions = extract_transactions_with_details(content, filepath)

                for txn in transactions:
                    # Check if any posting matches our account filter
                    if accounts_filter:
                        matching = any(
                            any(acc in p["account"] for acc in accounts_filter)
                            for p in txn.postings
                        )
                        if not matching:
                            continue

                    # Index by all hashes
                    for h in txn.hashes:
                        hash_to_txn[h] = txn

            except Exception:
                continue

    return hash_to_txn


def find_duplicate_matches(
    transactions: list[dict],
    existing_transactions: Optional[dict[str, ExistingTransaction]] = None,
    ledger_dir: Optional[Path] = None,
    accounts_filter: Optional[list[str]] = None,
) -> tuple[list[dict], list[DuplicateMatch]]:
    """Find duplicates and return matches with existing transaction details.

    Args:
        transactions: List of Plaid transaction dicts.
        existing_transactions: Pre-loaded hash->transaction mapping.
        ledger_dir: Ledger directory (required if existing_transactions is None).
        accounts_filter: Account patterns to filter existing transactions.

    Returns:
        Tuple of (new_transactions, duplicate_matches).
    """
    if existing_transactions is None:
        if ledger_dir is None:
            raise ValueError("ledger_dir required when existing_transactions not provided")
        existing_transactions = load_existing_transactions(ledger_dir, accounts_filter=accounts_filter)

    new_txns = []
    matches = []

    for txn in transactions:
        date = txn.get("date", "")
        amount = txn.get("amount", 0)
        name = txn.get("name", "") or txn.get("merchant_name", "")

        # Check with payee first (more specific match)
        h_with_payee = make_dedup_key(date, amount, name)
        if h_with_payee in existing_transactions:
            matches.append(
                DuplicateMatch(
                    plaid_txn=txn,
                    existing_txn=existing_transactions[h_with_payee],
                    match_type="exact",
                )
            )
            continue

        # Check amount-only (catches renamed transactions)
        h_amount_only = make_dedup_key(date, amount)
        if h_amount_only in existing_transactions:
            matches.append(
                DuplicateMatch(
                    plaid_txn=txn,
                    existing_txn=existing_transactions[h_amount_only],
                    match_type="amount_only",
                )
            )
            continue

        new_txns.append(txn)

    return new_txns, matches
