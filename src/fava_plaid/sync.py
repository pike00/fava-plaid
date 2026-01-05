"""Transaction sync orchestration for Plaid."""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .client import PlaidClient, SyncResult, save_raw_response
from .config import PlaidConfig, InstitutionConfig
from .dedup import find_duplicate_matches, load_existing_transactions, DuplicateMatch
from .diff_html import save_diff_html
from .parser import parse_transactions, save_staged, PlaidTransaction


@dataclass
class SyncState:
    """Persistent state for sync operations."""

    cursor: str = ""
    has_more: bool = False
    last_sync: Optional[str] = None
    accounts: dict = field(default_factory=dict)


def load_sync_state(state_path: Path) -> SyncState:
    """Load sync state from file.

    Args:
        state_path: Path to state JSON file.

    Returns:
        SyncState object.
    """
    if not state_path.exists():
        return SyncState()

    try:
        with open(state_path) as f:
            data = json.load(f)
        return SyncState(
            cursor=data.get("cursor", ""),
            has_more=data.get("has_more", False),
            last_sync=data.get("last_sync"),
            accounts=data.get("accounts", {}),
        )
    except Exception:
        return SyncState()


def save_sync_state(state: SyncState, state_path: Path) -> None:
    """Save sync state to file.

    Args:
        state: SyncState to save.
        state_path: Path to state JSON file.
    """
    state_path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "cursor": state.cursor,
        "has_more": state.has_more,
        "last_sync": state.last_sync,
        "accounts": state.accounts,
    }
    with open(state_path, "w") as f:
        json.dump(data, f, indent=2)


@dataclass
class SyncOutput:
    """Output from a sync operation."""

    added_count: int = 0
    modified_count: int = 0
    removed_count: int = 0
    duplicates_count: int = 0
    staged_count: int = 0
    raw_file: Optional[Path] = None
    staged_file: Optional[Path] = None
    duplicates_file: Optional[Path] = None
    error: Optional[str] = None
    transactions: list[PlaidTransaction] = field(default_factory=list)
    duplicate_matches: list[DuplicateMatch] = field(default_factory=list)


def sync_institution(
    config: PlaidConfig,
    institution: str,
    output_dir: Path,
    ledger_dir: Optional[Path] = None,
    fallback_days: int = 30,
    skip_dedup: bool = False,
    skip_parse: bool = False,
) -> SyncOutput:
    """Sync transactions for a single institution.

    Args:
        config: PlaidConfig with credentials.
        institution: Institution name to sync.
        output_dir: Directory for raw/staged output.
        ledger_dir: Ledger directory for deduplication.
        fallback_days: Days to look back on fallback sync.
        skip_dedup: Skip deduplication against existing ledger.
        skip_parse: Only download raw data, don't parse.

    Returns:
        SyncOutput with results.
    """
    output = SyncOutput()

    # Get institution config
    inst_config = config.institutions.get(institution)
    if not inst_config:
        output.error = f"Institution not configured: {institution}"
        return output

    # Load state
    state_path = output_dir / ".state" / f"{institution}.json"
    state = load_sync_state(state_path)

    try:
        # Initialize client
        client = PlaidClient(config, institution)

        # Sync transactions
        result = client.hybrid_sync(
            cursor=state.cursor,
            fallback_days=fallback_days,
        )

        output.added_count = len(result.added)
        output.modified_count = len(result.modified)
        output.removed_count = len(result.removed)

        if not result.added and not result.modified:
            # Update state even if no new transactions
            state.cursor = result.cursor
            state.has_more = result.has_more
            state.last_sync = datetime.now().isoformat()
            save_sync_state(state, state_path)
            return output

        # Save raw response
        raw_dir = output_dir / "raw" / institution
        raw_file = save_raw_response(result, raw_dir)
        output.raw_file = raw_file

        if skip_parse:
            # Update state and return
            state.cursor = result.cursor
            state.has_more = result.has_more
            state.last_sync = datetime.now().isoformat()
            save_sync_state(state, state_path)
            return output

        # Combine all transactions
        all_transactions = result.added + result.modified

        # Deduplication
        if not skip_dedup and ledger_dir:
            accounts_filter = _get_account_filter(inst_config)
            existing_txns = load_existing_transactions(
                ledger_dir,
                accounts_filter=accounts_filter,
            )
            all_transactions, duplicate_matches = find_duplicate_matches(
                all_transactions,
                existing_txns,
            )
            output.duplicates_count = len(duplicate_matches)
            output.duplicate_matches = duplicate_matches
        else:
            duplicate_matches = []

        # Parse transactions
        account_mappings = inst_config.accounts if inst_config else {}
        parsed = parse_transactions(all_transactions, account_mappings)
        output.transactions = parsed
        output.staged_count = len(parsed)

        # Save staged file
        if parsed:
            staged_dir = output_dir / "staged" / institution
            staged_file = save_staged(parsed, staged_dir, raw_file.stem)
            output.staged_file = staged_file

        # Save duplicates HTML
        if duplicate_matches:
            dupes_dir = output_dir / "staged" / institution
            dupes_file = save_diff_html(
                duplicate_matches,
                account_mappings,
                dupes_dir,
                raw_file.stem,
                institution,
                ledger_dir,
            )
            output.duplicates_file = dupes_file

        # Update state
        state.cursor = result.cursor
        state.has_more = result.has_more
        state.last_sync = datetime.now().isoformat()
        for acc_id, acc in result.accounts.items():
            state.accounts[acc_id] = {
                "name": acc.name,
                "mask": acc.mask,
                "type": acc.type,
                "last_seen": datetime.now().isoformat(),
            }
        save_sync_state(state, state_path)

        return output

    except Exception as e:
        output.error = str(e)
        return output


def sync_all(
    config: PlaidConfig,
    output_dir: Path,
    ledger_dir: Optional[Path] = None,
    fallback_days: int = 30,
    skip_dedup: bool = False,
) -> dict[str, SyncOutput]:
    """Sync transactions for all configured institutions.

    Args:
        config: PlaidConfig with credentials.
        output_dir: Directory for raw/staged output.
        ledger_dir: Ledger directory for deduplication.
        fallback_days: Days to look back on fallback sync.
        skip_dedup: Skip deduplication against existing ledger.

    Returns:
        Dict mapping institution name to SyncOutput.
    """
    results = {}

    for institution in config.institutions:
        results[institution] = sync_institution(
            config,
            institution,
            output_dir,
            ledger_dir,
            fallback_days,
            skip_dedup,
        )

    return results


def _get_account_filter(inst_config: Optional[InstitutionConfig]) -> Optional[list[str]]:
    """Extract account filter patterns from institution config.

    Args:
        inst_config: Institution configuration.

    Returns:
        List of account patterns to filter on, or None.
    """
    if not inst_config:
        return None

    # Use account_filter if set
    if inst_config.account_filter:
        return [inst_config.account_filter]

    # Otherwise derive from mapped accounts
    if inst_config.accounts:
        # Extract common prefixes from beancount accounts
        prefixes = set()
        for beancount_account in inst_config.accounts.values():
            # Get first two parts: Assets:Ally -> ["Assets", "Ally"]
            parts = beancount_account.split(":")
            if len(parts) >= 2:
                prefixes.add(parts[1])  # e.g., "Ally"
        if prefixes:
            return list(prefixes)

    return None


def get_staged_files(output_dir: Path, institution: Optional[str] = None) -> list[Path]:
    """Get list of staged beancount files pending review.

    Args:
        output_dir: Directory containing staged files.
        institution: Optional institution filter.

    Returns:
        List of staged .bean file paths.
    """
    staged_dir = output_dir / "staged"
    if not staged_dir.exists():
        return []

    if institution:
        pattern_dir = staged_dir / institution
        if not pattern_dir.exists():
            return []
        return sorted(pattern_dir.glob("*.bean"))
    else:
        return sorted(staged_dir.rglob("*.bean"))


def get_duplicate_files(output_dir: Path, institution: Optional[str] = None) -> list[Path]:
    """Get list of duplicate HTML files for review.

    Args:
        output_dir: Directory containing staged files.
        institution: Optional institution filter.

    Returns:
        List of duplicate .html file paths.
    """
    staged_dir = output_dir / "staged"
    if not staged_dir.exists():
        return []

    if institution:
        pattern_dir = staged_dir / institution
        if not pattern_dir.exists():
            return []
        return sorted(pattern_dir.glob("*_duplicates.html"))
    else:
        return sorted(staged_dir.rglob("*_duplicates.html"))
