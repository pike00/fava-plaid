"""Plaid Link flow handling for connecting new bank accounts."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import plaid
from plaid.api import plaid_api
from plaid.model.country_code import CountryCode
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.products import Products

from .config import PlaidConfig


@dataclass
class LinkToken:
    """Result of creating a Plaid Link token."""

    link_token: str
    expiration: str
    request_id: str


@dataclass
class ExchangeResult:
    """Result of exchanging a public token."""

    access_token: str
    item_id: str
    request_id: str


def create_link_token(
    config: PlaidConfig,
    client_user_id: str = "fava-plaid-user",
    products: Optional[list[str]] = None,
    redirect_uri: Optional[str] = None,
) -> LinkToken:
    """Create a Plaid Link token for connecting a new institution.

    Args:
        config: PlaidConfig with credentials.
        client_user_id: Unique identifier for the user.
        products: List of Plaid products to request (default: transactions).
        redirect_uri: OAuth redirect URI for web-based Link.

    Returns:
        LinkToken with token and metadata.

    Raises:
        ValueError: If credentials are not configured.
        plaid.ApiException: If Plaid API call fails.
    """
    if not config.is_configured:
        raise ValueError("Plaid credentials not configured")

    # Create API client
    env_map = {
        "sandbox": plaid.Environment.Sandbox,
        "development": plaid.Environment.Production,
        "production": plaid.Environment.Production,
    }

    configuration = plaid.Configuration(
        host=env_map.get(config.environment, plaid.Environment.Production),
        api_key={
            "clientId": config.client_id,
            "secret": config.secret,
        },
    )

    api_client = plaid.ApiClient(configuration)
    client = plaid_api.PlaidApi(api_client)

    # Default products
    if products is None:
        products = ["transactions"]

    plaid_products = [Products(p) for p in products]

    # Build request
    request = LinkTokenCreateRequest(
        client_name="Fava Plaid",
        country_codes=[CountryCode("US")],
        language="en",
        user=LinkTokenCreateRequestUser(client_user_id=client_user_id),
        products=plaid_products,
    )

    if redirect_uri:
        request.redirect_uri = redirect_uri

    # Create token
    response = client.link_token_create(request)

    return LinkToken(
        link_token=response.link_token,
        expiration=str(response.expiration),
        request_id=response.request_id,
    )


def exchange_public_token(
    config: PlaidConfig,
    public_token: str,
) -> ExchangeResult:
    """Exchange a public token from Plaid Link for an access token.

    Args:
        config: PlaidConfig with credentials.
        public_token: Public token from Plaid Link onSuccess callback.

    Returns:
        ExchangeResult with access token and item ID.

    Raises:
        ValueError: If credentials are not configured.
        plaid.ApiException: If Plaid API call fails.
    """
    if not config.is_configured:
        raise ValueError("Plaid credentials not configured")

    # Create API client
    env_map = {
        "sandbox": plaid.Environment.Sandbox,
        "development": plaid.Environment.Production,
        "production": plaid.Environment.Production,
    }

    configuration = plaid.Configuration(
        host=env_map.get(config.environment, plaid.Environment.Production),
        api_key={
            "clientId": config.client_id,
            "secret": config.secret,
        },
    )

    api_client = plaid.ApiClient(configuration)
    client = plaid_api.PlaidApi(api_client)

    # Exchange token
    request = ItemPublicTokenExchangeRequest(public_token=public_token)
    response = client.item_public_token_exchange(request)

    return ExchangeResult(
        access_token=response.access_token,
        item_id=response.item_id,
        request_id=response.request_id,
    )


def save_access_token(
    output_dir: Path,
    institution_name: str,
    access_token: str,
    item_id: str,
) -> Path:
    """Save access token to a secure file.

    Note: In production, access tokens should be stored in a secure
    secrets manager, not in files. This is provided for development
    convenience only.

    Args:
        output_dir: Directory to save token file.
        institution_name: Name for the institution.
        access_token: Plaid access token.
        item_id: Plaid item ID.

    Returns:
        Path to saved token file.
    """
    tokens_dir = output_dir / ".tokens"
    tokens_dir.mkdir(parents=True, exist_ok=True)

    token_file = tokens_dir / f"{institution_name}.json"

    data = {
        "institution": institution_name,
        "access_token": access_token,
        "item_id": item_id,
    }

    with open(token_file, "w") as f:
        json.dump(data, f, indent=2)

    # Set restrictive permissions
    token_file.chmod(0o600)

    return token_file


def load_access_token(output_dir: Path, institution_name: str) -> Optional[str]:
    """Load access token from file.

    Args:
        output_dir: Directory containing token files.
        institution_name: Name of the institution.

    Returns:
        Access token string, or None if not found.
    """
    token_file = output_dir / ".tokens" / f"{institution_name}.json"
    if not token_file.exists():
        return None

    try:
        with open(token_file) as f:
            data = json.load(f)
        return data.get("access_token")
    except Exception:
        return None


LINK_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Connect Bank Account - Fava Plaid</title>
    <script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            max-width: 600px;
            margin: 50px auto;
            padding: 20px;
            background: #f5f5f5;
        }}
        .card {{
            background: white;
            border-radius: 8px;
            padding: 30px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        h1 {{
            color: #1a1a1a;
            margin-bottom: 10px;
        }}
        p {{
            color: #666;
            margin-bottom: 20px;
        }}
        .btn {{
            background: #228be6;
            color: white;
            border: none;
            padding: 12px 24px;
            border-radius: 4px;
            font-size: 16px;
            cursor: pointer;
        }}
        .btn:hover {{
            background: #1971c2;
        }}
        .btn:disabled {{
            background: #adb5bd;
            cursor: not-allowed;
        }}
        .status {{
            margin-top: 20px;
            padding: 15px;
            border-radius: 4px;
            display: none;
        }}
        .status.success {{
            background: #d3f9d8;
            color: #2f9e44;
        }}
        .status.error {{
            background: #ffe3e3;
            color: #e03131;
        }}
        .status.info {{
            background: #e7f5ff;
            color: #1971c2;
        }}
        .institution-input {{
            margin-bottom: 20px;
        }}
        .institution-input label {{
            display: block;
            margin-bottom: 5px;
            font-weight: 500;
        }}
        .institution-input input {{
            width: 100%;
            padding: 10px;
            border: 1px solid #dee2e6;
            border-radius: 4px;
            font-size: 14px;
        }}
    </style>
</head>
<body>
    <div class="card">
        <h1>Connect Bank Account</h1>
        <p>Click the button below to securely connect your bank account through Plaid.</p>

        <div class="institution-input">
            <label for="institution">Institution Name:</label>
            <input type="text" id="institution" placeholder="e.g., ally, chase, bofa"
                   value="{institution_name}">
        </div>

        <button id="link-btn" class="btn" onclick="openPlaidLink()">
            Connect Account
        </button>

        <div id="status" class="status"></div>
    </div>

    <script>
        const linkToken = '{link_token}';
        const apiBase = '{api_base}';

        function showStatus(message, type) {{
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
        }}

        function openPlaidLink() {{
            const btn = document.getElementById('link-btn');
            btn.disabled = true;

            const handler = Plaid.create({{
                token: linkToken,
                onSuccess: async (publicToken, metadata) => {{
                    showStatus('Processing...', 'info');

                    const institution = document.getElementById('institution').value || 'new_institution';

                    try {{
                        const response = await fetch(apiBase + '/exchange-token', {{
                            method: 'POST',
                            headers: {{'Content-Type': 'application/json'}},
                            body: JSON.stringify({{
                                public_token: publicToken,
                                institution_name: institution,
                                accounts: metadata.accounts,
                            }}),
                        }});

                        const result = await response.json();

                        if (response.ok) {{
                            showStatus('Success! Connected ' + metadata.institution.name +
                                       ' with ' + metadata.accounts.length + ' account(s). ' +
                                       'Access token saved.', 'success');
                        }} else {{
                            showStatus('Error: ' + (result.detail || 'Unknown error'), 'error');
                        }}
                    }} catch (err) {{
                        showStatus('Error: ' + err.message, 'error');
                    }}

                    btn.disabled = false;
                }},
                onExit: (err, metadata) => {{
                    btn.disabled = false;
                    if (err) {{
                        showStatus('Link exited with error: ' + err.error_message, 'error');
                    }}
                }},
                onEvent: (eventName, metadata) => {{
                    console.log('Plaid event:', eventName, metadata);
                }},
            }});

            handler.open();
        }}
    </script>
</body>
</html>
"""


def generate_link_page(
    link_token: str,
    api_base: str = "/extension/FavaPlaid/api",
    institution_name: str = "",
) -> str:
    """Generate HTML page for Plaid Link flow.

    Args:
        link_token: Plaid Link token.
        api_base: Base URL for API endpoints.
        institution_name: Default institution name.

    Returns:
        HTML string.
    """
    return LINK_HTML_TEMPLATE.format(
        link_token=link_token,
        api_base=api_base,
        institution_name=institution_name,
    )
