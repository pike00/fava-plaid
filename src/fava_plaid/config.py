"""Configuration loading from multiple sources."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml


@dataclass
class InstitutionConfig:
    """Configuration for a single Plaid institution."""

    name: str
    access_token_env: str
    display_name: Optional[str] = None
    account_filter: Optional[str] = None
    accounts: dict[str, str] = field(default_factory=dict)  # plaid_id -> beancount account

    def get_access_token(self) -> Optional[str]:
        """Get access token from environment."""
        return os.environ.get(self.access_token_env)


@dataclass
class PlaidConfig:
    """Full Plaid configuration."""

    client_id_env: str = "PLAID_CLIENT_ID"
    secret_env: str = "PLAID_SECRET"
    environment: str = "production"
    institutions: dict[str, InstitutionConfig] = field(default_factory=dict)
    ledger_path: Optional[Path] = None
    _config_sources: list[dict] = field(default_factory=list)

    @property
    def client_id(self) -> str:
        """Get client ID from environment."""
        return os.environ.get(self.client_id_env, "")

    @property
    def secret(self) -> str:
        """Get secret from environment."""
        return os.environ.get(self.secret_env, "")

    @property
    def is_configured(self) -> bool:
        """Check if credentials are configured."""
        return bool(self.client_id and self.secret)

    def get_config_sources(self) -> list[dict]:
        """Get list of config sources that were loaded."""
        return self._config_sources


def load_config(ledger_dir: Path) -> PlaidConfig:
    """Load configuration from multiple sources.

    Sources are loaded in order (later sources override earlier):
    1. Default environment variable names
    2. YAML config file (.fava-plaid/config.yaml)
    3. Beancount account metadata (plaid-* directives)

    Args:
        ledger_dir: Path to ledger directory.

    Returns:
        PlaidConfig object with merged configuration.
    """
    config = PlaidConfig(ledger_path=ledger_dir)

    # Try YAML config file
    yaml_path = ledger_dir / ".fava-plaid" / "config.yaml"
    if yaml_path.exists():
        _load_yaml_config(config, yaml_path)
        config._config_sources.append({"path": str(yaml_path), "type": "yaml"})

    # Auto-discover accounts from beancount metadata
    # Try to find main.bean or any .bean file
    bean_files = list(ledger_dir.glob("*.bean"))
    for bean_file in bean_files:
        if _discover_accounts(config, bean_file):
            config._config_sources.append(
                {"path": str(bean_file), "type": "beancount metadata"}
            )

    return config


def _load_yaml_config(config: PlaidConfig, yaml_path: Path) -> None:
    """Load configuration from YAML file."""
    with open(yaml_path) as f:
        data = yaml.safe_load(f) or {}

    # Credentials
    creds = data.get("credentials", {})
    if creds.get("client_id_env"):
        config.client_id_env = creds["client_id_env"]
    if creds.get("secret_env"):
        config.secret_env = creds["secret_env"]
    if creds.get("environment"):
        config.environment = creds["environment"]

    # Institutions
    for name, inst_data in data.get("institutions", {}).items():
        if name not in config.institutions:
            config.institutions[name] = InstitutionConfig(
                name=name,
                access_token_env=inst_data.get(
                    "access_token_env", f"PLAID_{name.upper()}_TOKEN"
                ),
            )
        inst = config.institutions[name]
        if inst_data.get("display_name"):
            inst.display_name = inst_data["display_name"]
        if inst_data.get("account_filter"):
            inst.account_filter = inst_data["account_filter"]
        if inst_data.get("accounts"):
            inst.accounts.update(inst_data["accounts"])


def _discover_accounts(config: PlaidConfig, ledger_path: Path) -> bool:
    """Discover Plaid accounts from beancount account metadata.

    Looks for open directives with plaid-* metadata:
        2020-01-01 open Assets:Bank:Checking USD
          plaid-item: "ally"
          plaid-account-id: "abc123"

    Args:
        config: Config to update.
        ledger_path: Path to beancount file.

    Returns:
        True if any accounts were discovered.
    """
    try:
        content = ledger_path.read_text()
    except Exception:
        return False

    found_any = False

    # Pattern for open directive with metadata
    # This is a simplified parser - for full accuracy, use beancount's parser
    pattern = r"^(\d{4}-\d{2}-\d{2})\s+open\s+([\w:]+).*?(?=^\d{4}|\Z)"

    for match in re.finditer(pattern, content, re.MULTILINE | re.DOTALL):
        account_block = match.group(0)
        account_name = match.group(2)

        # Extract plaid metadata
        item_match = re.search(r'plaid-item:\s*"([^"]+)"', account_block)
        id_match = re.search(r'plaid-account-id:\s*"([^"]+)"', account_block)

        if item_match and id_match:
            inst_name = item_match.group(1)
            plaid_id = id_match.group(1)

            if inst_name not in config.institutions:
                config.institutions[inst_name] = InstitutionConfig(
                    name=inst_name,
                    access_token_env=f"PLAID_{inst_name.upper()}_TOKEN",
                )

            config.institutions[inst_name].accounts[plaid_id] = account_name
            found_any = True

    return found_any


def save_config(ledger_dir: Path, data: dict) -> None:
    """Save configuration to YAML file.

    Args:
        ledger_dir: Path to ledger directory.
        data: Configuration data to save.
    """
    config_dir = ledger_dir / ".fava-plaid"
    config_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = config_dir / "config.yaml"

    # Load existing config if present
    existing = {}
    if yaml_path.exists():
        with open(yaml_path) as f:
            existing = yaml.safe_load(f) or {}

    # Merge credentials
    if "credentials" in data:
        existing.setdefault("credentials", {})
        existing["credentials"].update(data["credentials"])

    # Merge institutions
    if "institutions" in data:
        existing.setdefault("institutions", {})
        for name, inst_data in data["institutions"].items():
            existing["institutions"].setdefault(name, {})
            existing["institutions"][name].update(inst_data)

    # Write back
    with open(yaml_path, "w") as f:
        yaml.dump(existing, f, default_flow_style=False, sort_keys=False)


def save_institution(ledger_dir: Path, institution: str, data: dict) -> None:
    """Save or update a single institution configuration.

    Args:
        ledger_dir: Path to ledger directory.
        institution: Institution name.
        data: Institution configuration data.
    """
    save_config(ledger_dir, {"institutions": {institution: data}})


def delete_institution(ledger_dir: Path, institution: str) -> None:
    """Delete an institution from configuration.

    Args:
        ledger_dir: Path to ledger directory.
        institution: Institution name to delete.
    """
    yaml_path = ledger_dir / ".fava-plaid" / "config.yaml"
    if not yaml_path.exists():
        return

    with open(yaml_path) as f:
        config = yaml.safe_load(f) or {}

    if "institutions" in config and institution in config["institutions"]:
        del config["institutions"][institution]

        with open(yaml_path, "w") as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)


def save_account_mapping(
    ledger_dir: Path, institution: str, plaid_account_id: str, beancount_account: str
) -> None:
    """Save a single account mapping.

    Args:
        ledger_dir: Path to ledger directory.
        institution: Institution name.
        plaid_account_id: Plaid account ID.
        beancount_account: Beancount account name.
    """
    yaml_path = ledger_dir / ".fava-plaid" / "config.yaml"

    existing = {}
    if yaml_path.exists():
        with open(yaml_path) as f:
            existing = yaml.safe_load(f) or {}

    existing.setdefault("institutions", {})
    existing["institutions"].setdefault(institution, {})
    existing["institutions"][institution].setdefault("accounts", {})
    existing["institutions"][institution]["accounts"][plaid_account_id] = beancount_account

    with open(yaml_path, "w") as f:
        yaml.dump(existing, f, default_flow_style=False, sort_keys=False)


def delete_account_mapping(
    ledger_dir: Path, institution: str, plaid_account_id: str
) -> None:
    """Delete an account mapping.

    Args:
        ledger_dir: Path to ledger directory.
        institution: Institution name.
        plaid_account_id: Plaid account ID to remove.
    """
    yaml_path = ledger_dir / ".fava-plaid" / "config.yaml"
    if not yaml_path.exists():
        return

    with open(yaml_path) as f:
        config = yaml.safe_load(f) or {}

    try:
        del config["institutions"][institution]["accounts"][plaid_account_id]
        with open(yaml_path, "w") as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)
    except KeyError:
        pass
