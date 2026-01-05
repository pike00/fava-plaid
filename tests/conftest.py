"""Pytest fixtures for fava-plaid tests."""

import json
import os
from pathlib import Path
from typing import Generator

import pytest


@pytest.fixture
def tmp_ledger_dir(tmp_path: Path) -> Path:
    """Create a temporary ledger directory with basic structure."""
    # Create main.bean
    main_bean = tmp_path / "main.bean"
    main_bean.write_text("""
option "title" "Test Ledger"
option "operating_currency" "USD"

2020-01-01 open Assets:Bank:Checking USD
  plaid-item: "test_bank"
  plaid-account-id: "test_account_123"

2020-01-01 open Assets:Bank:Savings USD

2020-01-01 open Expenses:Food USD
2020-01-01 open Expenses:Shopping USD
2020-01-01 open Income:Salary USD
""")

    # Create config directory
    config_dir = tmp_path / ".fava-plaid"
    config_dir.mkdir()

    # Create config.yaml
    config_yaml = config_dir / "config.yaml"
    config_yaml.write_text("""
credentials:
  client_id_env: PLAID_CLIENT_ID
  secret_env: PLAID_SECRET
  environment: sandbox

institutions:
  test_bank:
    access_token_env: PLAID_TEST_BANK_TOKEN
    display_name: Test Bank
    accounts:
      test_account_123: Assets:Bank:Checking
""")

    return tmp_path


@pytest.fixture
def sample_plaid_transactions() -> list[dict]:
    """Sample Plaid transaction data."""
    return [
        {
            "transaction_id": "txn_001",
            "account_id": "test_account_123",
            "date": "2025-01-15",
            "authorized_date": "2025-01-14",
            "amount": 42.50,
            "name": "AMAZON.COM*123ABC",
            "merchant_name": "Amazon",
            "pending": False,
            "category": ["Shopping", "Online"],
            "category_id": "19013000",
            "payment_channel": "online",
            "iso_currency_code": "USD",
            "location": {"city": None, "region": None},
        },
        {
            "transaction_id": "txn_002",
            "account_id": "test_account_123",
            "date": "2025-01-14",
            "authorized_date": "2025-01-14",
            "amount": -1500.00,
            "name": "PAYROLL DEPOSIT",
            "merchant_name": None,
            "pending": False,
            "category": ["Transfer", "Payroll"],
            "category_id": "21009000",
            "payment_channel": "other",
            "iso_currency_code": "USD",
            "location": {"city": None, "region": None},
        },
        {
            "transaction_id": "txn_003",
            "account_id": "test_account_123",
            "date": "2025-01-13",
            "authorized_date": "2025-01-13",
            "amount": 15.99,
            "name": "CHIPOTLE ONLINE",
            "merchant_name": "Chipotle",
            "pending": False,
            "category": ["Food and Drink", "Restaurants"],
            "category_id": "13005000",
            "payment_channel": "in store",
            "iso_currency_code": "USD",
            "location": {"city": "San Francisco", "region": "CA"},
        },
    ]


@pytest.fixture
def existing_beancount_content() -> str:
    """Sample existing beancount transactions."""
    return """
2025-01-10 * "Grocery Store" "Weekly groceries"
  Assets:Bank:Checking  -85.42 USD
  Expenses:Food

2025-01-11 * "Gas Station"
  Assets:Bank:Checking  -45.00 USD
  Expenses:Transportation

2025-01-12 * "Amazon" "Shopping > Online"
  plaid-id: "old_txn_001"
  Assets:Bank:Checking  -29.99 USD
  Expenses:Shopping
"""


@pytest.fixture
def mock_plaid_env(monkeypatch):
    """Set mock Plaid environment variables."""
    monkeypatch.setenv("PLAID_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("PLAID_SECRET", "test_secret")
    monkeypatch.setenv("PLAID_TEST_BANK_TOKEN", "access-sandbox-test-token")


@pytest.fixture
def sample_sync_result() -> dict:
    """Sample sync result data."""
    return {
        "added": [
            {
                "transaction_id": "txn_new_001",
                "account_id": "test_account_123",
                "date": "2025-01-20",
                "amount": 50.00,
                "name": "Test Transaction",
                "pending": False,
                "category": ["Shopping"],
                "payment_channel": "online",
                "iso_currency_code": "USD",
            }
        ],
        "modified": [],
        "removed": [],
        "cursor": "cursor_abc123",
        "has_more": False,
    }
