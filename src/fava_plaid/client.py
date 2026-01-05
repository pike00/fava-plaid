"""Plaid API client with hybrid sync support."""

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import plaid
from plaid.api import plaid_api
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.transactions_get_request import TransactionsGetRequest
from plaid.model.transactions_get_request_options import TransactionsGetRequestOptions
from plaid.model.transactions_sync_request import TransactionsSyncRequest

from .config import InstitutionConfig, PlaidConfig


@dataclass
class PlaidAccount:
    """Represents a Plaid account."""

    account_id: str
    name: str
    official_name: Optional[str]
    type: str
    subtype: Optional[str]
    mask: Optional[str]
    current_balance: Optional[float]
    available_balance: Optional[float]


@dataclass
class SyncResult:
    """Result of a transaction sync operation."""

    added: list[dict]
    modified: list[dict]
    removed: list[str]
    cursor: str
    has_more: bool
    accounts: dict[str, PlaidAccount] = field(default_factory=dict)


class PlaidClient:
    """Client for Plaid API with hybrid sync strategy."""

    def __init__(
        self,
        config: PlaidConfig,
        institution: Optional[str] = None,
    ):
        """Initialize client with configuration.

        Args:
            config: PlaidConfig with credentials.
            institution: Institution name to get access token for.
        """
        self.config = config
        self.institution = institution
        self._inst_config: Optional[InstitutionConfig] = None

        if institution:
            self._inst_config = config.institutions.get(institution)

        self._client = self._create_client()

    @property
    def access_token(self) -> str:
        """Get access token for the configured institution."""
        if self._inst_config:
            token = self._inst_config.get_access_token()
            if token:
                return token
        raise ValueError(
            f"No access token configured for institution: {self.institution}"
        )

    def _create_client(self) -> plaid_api.PlaidApi:
        """Create configured Plaid API client."""
        env_map = {
            "sandbox": plaid.Environment.Sandbox,
            "development": plaid.Environment.Production,
            "production": plaid.Environment.Production,
        }

        configuration = plaid.Configuration(
            host=env_map.get(self.config.environment, plaid.Environment.Production),
            api_key={
                "clientId": self.config.client_id,
                "secret": self.config.secret,
            },
        )

        api_client = plaid.ApiClient(configuration)
        return plaid_api.PlaidApi(api_client)

    def get_accounts(self) -> list[PlaidAccount]:
        """Fetch all accounts linked to the access token."""
        request = AccountsGetRequest(access_token=self.access_token)
        response = self._client.accounts_get(request)

        accounts = []
        for acc in response.accounts:
            accounts.append(
                PlaidAccount(
                    account_id=acc.account_id,
                    name=acc.name,
                    official_name=getattr(acc, "official_name", None),
                    type=str(acc.type),
                    subtype=str(acc.subtype) if acc.subtype else None,
                    mask=acc.mask,
                    current_balance=acc.balances.current,
                    available_balance=acc.balances.available,
                )
            )

        return accounts

    def sync_transactions(self, cursor: Optional[str] = None) -> SyncResult:
        """Sync transactions using cursor-based approach."""
        added = []
        modified = []
        removed = []
        has_more = True
        current_cursor = cursor or ""

        accounts = {acc.account_id: acc for acc in self.get_accounts()}

        while has_more:
            request = TransactionsSyncRequest(
                access_token=self.access_token,
                cursor=current_cursor,
            )

            response = self._client.transactions_sync(request)

            added.extend([self._transaction_to_dict(t) for t in response.added])
            modified.extend([self._transaction_to_dict(t) for t in response.modified])
            removed.extend([t.transaction_id for t in response.removed])

            has_more = response.has_more
            current_cursor = response.next_cursor

        return SyncResult(
            added=added,
            modified=modified,
            removed=removed,
            cursor=current_cursor,
            has_more=False,
            accounts=accounts,
        )

    def get_transactions_by_date(
        self,
        start_date: date,
        end_date: Optional[date] = None,
        account_ids: Optional[list[str]] = None,
    ) -> list[dict]:
        """Fetch transactions by date range (fallback method)."""
        if end_date is None:
            end_date = date.today()

        transactions = []
        total_transactions = None
        offset = 0
        count = 500

        while total_transactions is None or offset < total_transactions:
            options = TransactionsGetRequestOptions(
                count=count,
                offset=offset,
            )
            if account_ids:
                options.account_ids = account_ids

            request = TransactionsGetRequest(
                access_token=self.access_token,
                start_date=start_date,
                end_date=end_date,
                options=options,
            )

            response = self._client.transactions_get(request)

            transactions.extend(
                [self._transaction_to_dict(t) for t in response.transactions]
            )

            total_transactions = response.total_transactions
            offset += len(response.transactions)

        return transactions

    def hybrid_sync(
        self,
        cursor: Optional[str] = None,
        fallback_days: int = 30,
    ) -> SyncResult:
        """Hybrid sync: cursor-based with date-range fallback."""
        try:
            result = self.sync_transactions(cursor)

            if cursor and not result.added and not result.modified:
                start = date.today() - timedelta(days=fallback_days)
                fallback_txns = self.get_transactions_by_date(start)

                if fallback_txns:
                    return SyncResult(
                        added=fallback_txns,
                        modified=[],
                        removed=[],
                        cursor=result.cursor,
                        has_more=False,
                        accounts=result.accounts,
                    )

            return result

        except plaid.ApiException as e:
            if "INVALID_CURSOR" in str(e) or cursor:
                start = date.today() - timedelta(days=fallback_days)
                accounts = {acc.account_id: acc for acc in self.get_accounts()}
                transactions = self.get_transactions_by_date(start)

                return SyncResult(
                    added=transactions,
                    modified=[],
                    removed=[],
                    cursor="",
                    has_more=False,
                    accounts=accounts,
                )
            raise

    def _transaction_to_dict(self, txn: Any) -> dict:
        """Convert Plaid transaction object to dict."""
        return {
            "transaction_id": txn.transaction_id,
            "account_id": txn.account_id,
            "date": str(txn.date),
            "authorized_date": str(txn.authorized_date) if txn.authorized_date else None,
            "amount": float(txn.amount),
            "name": txn.name,
            "merchant_name": getattr(txn, "merchant_name", None),
            "pending": txn.pending,
            "pending_transaction_id": getattr(txn, "pending_transaction_id", None),
            "category": txn.category if txn.category else [],
            "category_id": txn.category_id,
            "payment_channel": str(txn.payment_channel),
            "transaction_type": getattr(txn, "transaction_type", None),
            "iso_currency_code": txn.iso_currency_code,
            "location": {
                "city": txn.location.city if txn.location else None,
                "region": txn.location.region if txn.location else None,
            },
        }


def save_raw_response(
    result: SyncResult,
    output_dir: Path,
    account_filter: Optional[str] = None,
) -> Path:
    """Save raw sync result to JSON file."""
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    suffix = f"_{account_filter}" if account_filter else ""
    filename = f"{timestamp}{suffix}.json"
    filepath = output_dir / filename

    data = {
        "synced_at": datetime.now().isoformat(),
        "cursor": result.cursor,
        "has_more": result.has_more,
        "accounts": {
            acc_id: {
                "name": acc.name,
                "mask": acc.mask,
                "type": acc.type,
                "current_balance": acc.current_balance,
            }
            for acc_id, acc in result.accounts.items()
        },
        "transactions": {
            "added": result.added,
            "modified": result.modified,
            "removed": result.removed,
        },
    }

    with open(filepath, "w") as f:
        json.dump(data, f, indent=2, default=str)

    return filepath
