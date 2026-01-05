"""Tests for parser module."""

import pytest

from fava_plaid.parser import (
    clean_payee,
    transaction_hash,
    parse_transaction,
    parse_transactions,
    format_beancount,
)


class TestCleanPayee:
    """Tests for clean_payee function."""

    def test_returns_merchant_name_when_available(self):
        result = clean_payee("AMAZON.COM*ABC123", "Amazon")
        assert result == "Amazon"

    def test_removes_authorized_prefix(self):
        result = clean_payee("AUTHORIZED ON 01/15 WALMART")
        assert result == "Walmart"

    def test_removes_purchase_authorized_prefix(self):
        result = clean_payee("PURCHASE AUTHORIZED ON 01/15 TARGET")
        assert result == "Target"

    def test_removes_ach_debit_prefix(self):
        result = clean_payee("ACH DEBIT ELECTRIC COMPANY")
        assert result == "Electric Company"

    def test_removes_pos_debit_prefix(self):
        result = clean_payee("POS DEBIT COFFEE SHOP")
        assert result == "Coffee Shop"

    def test_removes_trailing_transaction_ids(self):
        result = clean_payee("STARBUCKS ABC123DEF456")
        assert result == "Starbucks"

    def test_removes_trailing_store_numbers(self):
        result = clean_payee("WALMART #1234")
        assert result == "Walmart"

    def test_title_cases_all_caps(self):
        result = clean_payee("WHOLE FOODS MARKET")
        assert result == "Whole Foods Market"

    def test_preserves_mixed_case(self):
        result = clean_payee("McDonald's")
        assert result == "McDonald's"

    def test_falls_back_to_name_if_empty(self):
        result = clean_payee("Original Name", "")
        assert result == "Original Name"


class TestTransactionHash:
    """Tests for transaction_hash function."""

    def test_generates_consistent_hash(self):
        txn = {
            "date": "2025-01-15",
            "amount": 42.50,
            "name": "Test Store",
            "account_id": "acc_123",
        }
        hash1 = transaction_hash(txn)
        hash2 = transaction_hash(txn)
        assert hash1 == hash2

    def test_different_transactions_different_hashes(self):
        txn1 = {"date": "2025-01-15", "amount": 42.50, "name": "Test", "account_id": "acc"}
        txn2 = {"date": "2025-01-16", "amount": 42.50, "name": "Test", "account_id": "acc"}
        assert transaction_hash(txn1) != transaction_hash(txn2)

    def test_hash_is_12_chars(self):
        txn = {"date": "2025-01-15", "amount": 10.00, "name": "Test", "account_id": "acc"}
        assert len(transaction_hash(txn)) == 12


class TestParseTransaction:
    """Tests for parse_transaction function."""

    def test_parses_basic_transaction(self, sample_plaid_transactions):
        txn = sample_plaid_transactions[0]
        account_mappings = {"test_account_123": "Assets:Bank:Checking"}

        result = parse_transaction(txn, account_mappings)

        assert result.date == "2025-01-15"
        assert result.payee == "Amazon"
        assert result.account == "Assets:Bank:Checking"
        assert result.amount == -42.50  # Plaid amounts are inverted
        assert result.currency == "USD"
        assert result.pending is False

    def test_uses_fallback_account_when_not_mapped(self, sample_plaid_transactions):
        txn = sample_plaid_transactions[0]
        account_mappings = {}  # No mapping

        result = parse_transaction(txn, account_mappings)

        assert result.account.startswith("Assets:Unknown:")

    def test_sets_category_based_on_amount_sign(self, sample_plaid_transactions):
        # Expense (positive Plaid amount = money out)
        expense_txn = sample_plaid_transactions[0]
        result = parse_transaction(expense_txn, {})
        assert result.category == "Expenses:Uncategorized"

        # Income (negative Plaid amount = money in)
        income_txn = sample_plaid_transactions[1]
        result = parse_transaction(income_txn, {})
        assert result.category == "Income:Uncategorized"

    def test_includes_metadata(self, sample_plaid_transactions):
        txn = sample_plaid_transactions[0]
        result = parse_transaction(txn, {})

        assert "plaid-id" in result.metadata
        assert result.metadata["plaid-id"] == "txn_001"
        assert "txn-hash" in result.metadata


class TestParseTransactions:
    """Tests for parse_transactions function."""

    def test_skips_pending_by_default(self):
        transactions = [
            {"date": "2025-01-15", "amount": 10, "name": "Test1", "account_id": "acc", "pending": False},
            {"date": "2025-01-16", "amount": 20, "name": "Test2", "account_id": "acc", "pending": True},
        ]

        result = parse_transactions(transactions)
        assert len(result) == 1
        assert result[0].payee == "Test1"

    def test_includes_pending_when_requested(self):
        transactions = [
            {"date": "2025-01-15", "amount": 10, "name": "Test1", "account_id": "acc", "pending": False},
            {"date": "2025-01-16", "amount": 20, "name": "Test2", "account_id": "acc", "pending": True},
        ]

        result = parse_transactions(transactions, skip_pending=False)
        assert len(result) == 2

    def test_sorts_by_date(self):
        transactions = [
            {"date": "2025-01-17", "amount": 10, "name": "Third", "account_id": "acc", "pending": False},
            {"date": "2025-01-15", "amount": 20, "name": "First", "account_id": "acc", "pending": False},
            {"date": "2025-01-16", "amount": 30, "name": "Second", "account_id": "acc", "pending": False},
        ]

        result = parse_transactions(transactions)
        dates = [t.date for t in result]
        assert dates == ["2025-01-15", "2025-01-16", "2025-01-17"]


class TestFormatBeancount:
    """Tests for format_beancount function."""

    def test_formats_transaction_correctly(self, sample_plaid_transactions):
        parsed = parse_transactions(sample_plaid_transactions[:1], {"test_account_123": "Assets:Bank:Checking"})
        result = format_beancount(parsed)

        assert '2025-01-15 * "Amazon"' in result
        assert "Assets:Bank:Checking" in result
        assert "-42.50 USD" in result
        assert "plaid-id:" in result

    def test_includes_header(self, sample_plaid_transactions):
        parsed = parse_transactions(sample_plaid_transactions[:1])
        result = format_beancount(parsed)

        assert "Plaid Import" in result
        assert "PENDING REVIEW" in result

    def test_uses_pending_flag_for_pending_transactions(self):
        transactions = [
            {"date": "2025-01-15", "amount": 10, "name": "Test", "account_id": "acc", "pending": True},
        ]
        parsed = parse_transactions(transactions, skip_pending=False)
        result = format_beancount(parsed)

        assert '2025-01-15 ! "Test"' in result  # ! for pending
