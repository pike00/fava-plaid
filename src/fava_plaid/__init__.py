"""Fava extension for Plaid transaction sync and review."""

__version__ = "0.1.0"

from pathlib import Path
from typing import Optional

from flask import jsonify, request
from fava.ext import FavaExtensionBase

# Note: extension_endpoint decorator is available in fava>=1.27


class FavaPlaid(FavaExtensionBase):
    """Fava extension for Plaid transaction sync and review."""

    report_title = "Plaid"
    has_js_module = False  # We use static JS files loaded in templates instead

    def __init__(self, ledger, config: Optional[str] = None):
        super().__init__(ledger, config)
        self._plaid_config = None

    @property
    def plaid_config(self):
        """Lazy-load Plaid configuration from ledger."""
        if self._plaid_config is None:
            from .config import load_config

            self._plaid_config = load_config(self.ledger_dir)
        return self._plaid_config

    @property
    def ledger_dir(self) -> Path:
        """Get ledger directory path."""
        return Path(self.ledger.beancount_file_path).parent

    # === Template Data Methods (called from Jinja2 templates) ===

    def get_dashboard_data(self) -> dict:
        """Data for dashboard page."""
        from .sync import get_sync_status

        return {
            "institutions": self.get_institutions(),
            "sync_status": get_sync_status(self.ledger_dir),
            "pending_reviews": self.get_pending_review_count(),
            "credentials_configured": self.plaid_config.is_configured,
        }

    def get_institutions(self) -> list[dict]:
        """List all configured institutions with status."""
        from .sync import get_institution_status

        institutions = []
        for name, inst in self.plaid_config.institutions.items():
            status = get_institution_status(self.ledger_dir, name)
            institutions.append(
                {
                    "name": name,
                    "display_name": inst.display_name or name.title(),
                    "accounts": list(inst.accounts.values()),
                    "last_sync": status.get("last_sync"),
                    "pending_count": status.get("pending_count", 0),
                    "has_token": bool(inst.get_access_token()),
                }
            )
        return institutions

    def get_pending_review_count(self) -> int:
        """Count total pending duplicate reviews."""
        staged_dir = self.ledger_dir / ".fava-plaid" / "staged"
        if not staged_dir.exists():
            return 0
        return sum(1 for _ in staged_dir.glob("*/*.bean"))

    def get_accounts(self, institution: Optional[str] = None) -> list[dict]:
        """Get connected Plaid accounts."""
        from .client import PlaidClient

        accounts = []
        institutions = [institution] if institution else self.plaid_config.institutions.keys()
        for inst_name in institutions:
            inst = self.plaid_config.institutions.get(inst_name)
            if not inst or not inst.get_access_token():
                continue
            try:
                client = PlaidClient(self.plaid_config, inst_name)
                for acc in client.get_accounts():
                    accounts.append(
                        {
                            "institution": inst_name,
                            "account_id": acc.account_id,
                            "name": acc.name,
                            "mask": acc.mask,
                            "type": acc.type,
                            "subtype": acc.subtype,
                            "balance": acc.current_balance,
                            "beancount_account": inst.accounts.get(acc.account_id, ""),
                        }
                    )
            except Exception as e:
                accounts.append(
                    {
                        "institution": inst_name,
                        "error": str(e),
                    }
                )
        return accounts

    def get_duplicates(self, institution: Optional[str] = None) -> dict:
        """Get duplicate matches for review."""
        from .dedup import load_duplicate_matches

        staged_dir = self.ledger_dir / ".fava-plaid" / "staged"
        if institution:
            return {institution: load_duplicate_matches(staged_dir / institution)}
        all_matches = {}
        for inst in self.plaid_config.institutions.keys():
            matches = load_duplicate_matches(staged_dir / inst)
            if matches:
                all_matches[inst] = matches
        return all_matches

    def get_settings(self) -> dict:
        """Get current settings for UI."""
        return {
            "credentials": {
                "client_id_env": self.plaid_config.client_id_env,
                "secret_env": self.plaid_config.secret_env,
                "environment": self.plaid_config.environment,
                "is_configured": self.plaid_config.is_configured,
            },
            "institutions": {
                name: {
                    "display_name": inst.display_name,
                    "access_token_env": inst.access_token_env,
                    "account_filter": inst.account_filter,
                    "accounts": inst.accounts,
                    "has_token": bool(inst.get_access_token()),
                }
                for name, inst in self.plaid_config.institutions.items()
            },
            "config_sources": self.plaid_config.get_config_sources(),
        }

    # === API Endpoints (called via JavaScript) ===
    # These use Flask's request/response directly since fava runs on Flask

    def api_sync(self):
        """Trigger sync for an institution."""
        from .sync import sync_institution

        data = request.get_json()
        institution = data.get("institution")
        dry_run = data.get("dry_run", False)
        fallback_days = data.get("fallback_days", 30)

        if not institution:
            return jsonify({"error": "institution required"}), 400

        try:
            result = sync_institution(
                self.plaid_config,
                institution,
                ledger_dir=self.ledger_dir,
                fallback_days=fallback_days,
                dry_run=dry_run,
            )
            return jsonify({"status": "success", "result": result})
        except Exception as e:
            return jsonify({"status": "error", "error": str(e)}), 500

    def api_link_token(self):
        """Create Plaid Link token for connecting new accounts."""
        from .link import create_link_token

        data = request.get_json()
        institution = data.get("institution")
        try:
            link_token = create_link_token(self.plaid_config, institution)
            return jsonify({"link_token": link_token})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    def api_link_exchange(self):
        """Exchange public token for access token after Plaid Link."""
        from .link import exchange_public_token

        data = request.get_json()
        public_token = data.get("public_token")
        institution = data.get("institution")
        if not public_token or not institution:
            return jsonify({"error": "public_token and institution required"}), 400
        try:
            result = exchange_public_token(
                self.plaid_config, public_token, institution, self.ledger_dir
            )
            return jsonify({"status": "success", "result": result})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    def api_accounts(self):
        """Get connected accounts."""
        institution = request.args.get("institution")
        return jsonify({"accounts": self.get_accounts(institution)})

    def api_apply_metadata(self):
        """Apply metadata to existing transaction."""
        from .sync import apply_transaction_metadata

        data = request.get_json()
        file_path = data.get("file_path")
        line_number = data.get("line_number")
        metadata = data.get("metadata", {})

        # Security: verify file is within ledger directory
        target = Path(file_path).resolve()
        if not str(target).startswith(str(self.ledger_dir.resolve())):
            return jsonify({"error": "File must be within ledger directory"}), 400

        try:
            result = apply_transaction_metadata(target, line_number, metadata)
            return jsonify({"status": "success", "result": result})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    def api_settings_get(self):
        """Get settings."""
        return jsonify(self.get_settings())

    def api_settings_post(self):
        """Update settings."""
        from .config import save_config

        data = request.get_json()
        try:
            save_config(self.ledger_dir, data)
            self._plaid_config = None  # Clear cached config
            return jsonify({"status": "success"})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    def api_verify(self):
        """Verify Plaid credentials for an institution."""
        from .client import PlaidClient

        data = request.get_json()
        institution = data.get("institution")
        try:
            client = PlaidClient(self.plaid_config, institution)
            accounts = client.get_accounts()
            return jsonify(
                {
                    "status": "success",
                    "accounts": len(accounts),
                    "message": f"Connected! Found {len(accounts)} accounts.",
                }
            )
        except Exception as e:
            return jsonify({"status": "error", "error": str(e)}), 500

    def api_dismiss_duplicate(self):
        """Dismiss a duplicate (mark as reviewed, don't apply metadata)."""
        from .dedup import dismiss_duplicate

        data = request.get_json()
        institution = data.get("institution")
        plaid_id = data.get("plaid_id")
        try:
            dismiss_duplicate(self.ledger_dir, institution, plaid_id)
            return jsonify({"status": "dismissed"})
        except Exception as e:
            return jsonify({"error": str(e)}), 500
