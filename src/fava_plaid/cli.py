"""Command-line interface for fava-plaid."""

import json
import sys
from pathlib import Path
from typing import Optional

import click

from .config import load_config, save_account_mapping
from .sync import sync_institution, sync_all, get_staged_files, get_duplicate_files


@click.group()
@click.version_option()
def main():
    """Fava-Plaid: Sync Plaid transactions to Beancount."""
    pass


@main.command()
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory or main.bean file",
)
@click.option(
    "-i", "--institution",
    help="Institution name to sync (syncs all if not specified)",
)
@click.option(
    "-o", "--output",
    type=click.Path(path_type=Path),
    help="Output directory for raw/staged files (default: .fava-plaid/ in ledger dir)",
)
@click.option(
    "--fallback-days",
    type=int,
    default=30,
    help="Days to look back on fallback sync (default: 30)",
)
@click.option(
    "--no-dedup",
    is_flag=True,
    help="Skip deduplication against existing transactions",
)
@click.option(
    "--raw-only",
    is_flag=True,
    help="Only download raw data, don't parse to beancount",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output results as JSON",
)
def sync(
    ledger: Path,
    institution: Optional[str],
    output: Optional[Path],
    fallback_days: int,
    no_dedup: bool,
    raw_only: bool,
    output_json: bool,
):
    """Sync transactions from Plaid."""
    # Resolve ledger directory
    ledger_dir = ledger if ledger.is_dir() else ledger.parent

    # Load config
    config = load_config(ledger_dir)

    if not config.is_configured:
        click.echo("Error: Plaid credentials not configured", err=True)
        click.echo("Set PLAID_CLIENT_ID and PLAID_SECRET environment variables", err=True)
        sys.exit(1)

    if not config.institutions:
        click.echo("Error: No institutions configured", err=True)
        click.echo("Add institutions to .fava-plaid/config.yaml or beancount metadata", err=True)
        sys.exit(1)

    # Default output directory
    if output is None:
        output = ledger_dir / ".fava-plaid"

    # Sync
    if institution:
        if institution not in config.institutions:
            click.echo(f"Error: Unknown institution: {institution}", err=True)
            click.echo(f"Available: {', '.join(config.institutions.keys())}", err=True)
            sys.exit(1)

        result = sync_institution(
            config,
            institution,
            output,
            ledger_dir=ledger_dir,
            fallback_days=fallback_days,
            skip_dedup=no_dedup,
            skip_parse=raw_only,
        )
        results = {institution: result}
    else:
        results = sync_all(
            config,
            output,
            ledger_dir=ledger_dir,
            fallback_days=fallback_days,
            skip_dedup=no_dedup,
        )

    # Output
    if output_json:
        output_data = {}
        for inst, res in results.items():
            output_data[inst] = {
                "added": res.added_count,
                "modified": res.modified_count,
                "removed": res.removed_count,
                "duplicates": res.duplicates_count,
                "staged": res.staged_count,
                "raw_file": str(res.raw_file) if res.raw_file else None,
                "staged_file": str(res.staged_file) if res.staged_file else None,
                "duplicates_file": str(res.duplicates_file) if res.duplicates_file else None,
                "error": res.error,
            }
        click.echo(json.dumps(output_data, indent=2))
    else:
        for inst, res in results.items():
            click.echo(f"\n{inst}:")
            if res.error:
                click.echo(f"  Error: {res.error}")
                continue

            click.echo(f"  Added: {res.added_count}")
            click.echo(f"  Modified: {res.modified_count}")
            click.echo(f"  Removed: {res.removed_count}")
            if res.duplicates_count > 0:
                click.echo(f"  Duplicates: {res.duplicates_count}")
            if res.staged_count > 0:
                click.echo(f"  Staged: {res.staged_count}")
            if res.staged_file:
                click.echo(f"  Staged file: {res.staged_file}")
            if res.duplicates_file:
                click.echo(f"  Duplicates: {res.duplicates_file}")

    # Check for errors
    if any(r.error for r in results.values()):
        sys.exit(1)


@main.command()
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory or main.bean file",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output as JSON",
)
def accounts(ledger: Path, output_json: bool):
    """List Plaid accounts for all institutions."""
    from .client import PlaidClient

    ledger_dir = ledger if ledger.is_dir() else ledger.parent
    config = load_config(ledger_dir)

    if not config.is_configured:
        click.echo("Error: Plaid credentials not configured", err=True)
        sys.exit(1)

    all_accounts = {}
    for inst_name, inst_config in config.institutions.items():
        try:
            client = PlaidClient(config, inst_name)
            accts = client.get_accounts()
            all_accounts[inst_name] = [
                {
                    "account_id": a.account_id,
                    "name": a.name,
                    "official_name": a.official_name,
                    "type": a.type,
                    "subtype": a.subtype,
                    "mask": a.mask,
                    "balance": a.current_balance,
                    "mapped_to": inst_config.accounts.get(a.account_id),
                }
                for a in accts
            ]
        except Exception as e:
            all_accounts[inst_name] = {"error": str(e)}

    if output_json:
        click.echo(json.dumps(all_accounts, indent=2))
    else:
        for inst_name, accts in all_accounts.items():
            click.echo(f"\n{inst_name}:")
            if isinstance(accts, dict) and "error" in accts:
                click.echo(f"  Error: {accts['error']}")
                continue
            for a in accts:
                mapping = f" -> {a['mapped_to']}" if a['mapped_to'] else " (unmapped)"
                click.echo(f"  {a['name']} ({a['mask']}): ${a['balance']:,.2f}{mapping}")
                click.echo(f"    ID: {a['account_id']}")


@main.command()
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory or main.bean file",
)
def verify(ledger: Path):
    """Verify Plaid credentials and configuration."""
    from .client import PlaidClient

    ledger_dir = ledger if ledger.is_dir() else ledger.parent
    config = load_config(ledger_dir)

    click.echo("Configuration sources:")
    for source in config.get_config_sources():
        click.echo(f"  - {source['path']} ({source['type']})")

    click.echo(f"\nCredentials:")
    click.echo(f"  Client ID: {'set' if config.client_id else 'NOT SET'}")
    click.echo(f"  Secret: {'set' if config.secret else 'NOT SET'}")
    click.echo(f"  Environment: {config.environment}")

    if not config.is_configured:
        click.echo("\nError: Credentials not fully configured", err=True)
        sys.exit(1)

    click.echo(f"\nInstitutions ({len(config.institutions)}):")
    errors = []
    for name, inst in config.institutions.items():
        has_token = inst.get_access_token() is not None
        click.echo(f"  {name}:")
        click.echo(f"    Token env: {inst.access_token_env}")
        click.echo(f"    Token set: {'yes' if has_token else 'NO'}")
        click.echo(f"    Accounts mapped: {len(inst.accounts)}")

        if has_token:
            try:
                client = PlaidClient(config, name)
                accts = client.get_accounts()
                click.echo(f"    Connection: OK ({len(accts)} accounts)")
            except Exception as e:
                click.echo(f"    Connection: FAILED - {e}")
                errors.append(name)
        else:
            click.echo(f"    Connection: skipped (no token)")

    if errors:
        click.echo(f"\nErrors connecting to: {', '.join(errors)}", err=True)
        sys.exit(1)

    click.echo("\nAll configured institutions verified successfully!")


@main.command()
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory or main.bean file",
)
@click.option(
    "-o", "--output",
    type=click.Path(path_type=Path),
    help="Output directory (default: .fava-plaid/ in ledger dir)",
)
@click.option(
    "-i", "--institution",
    help="Filter by institution",
)
def status(ledger: Path, output: Optional[Path], institution: Optional[str]):
    """Show status of staged files."""
    ledger_dir = ledger if ledger.is_dir() else ledger.parent

    if output is None:
        output = ledger_dir / ".fava-plaid"

    staged = get_staged_files(output, institution)
    dupes = get_duplicate_files(output, institution)

    if not staged and not dupes:
        click.echo("No staged files found")
        return

    if staged:
        click.echo("Staged transactions:")
        for f in staged:
            # Count transactions in file
            content = f.read_text()
            txn_count = content.count('\n20')  # Rough count of transaction dates
            click.echo(f"  {f.relative_to(output)}: ~{txn_count} transactions")

    if dupes:
        click.echo("\nDuplicate reviews:")
        for f in dupes:
            click.echo(f"  {f.relative_to(output)}")


@main.command()
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory or main.bean file",
)
@click.option(
    "-p", "--port",
    type=int,
    default=5050,
    help="Port for Link server (default: 5050)",
)
def link(ledger: Path, port: int):
    """Start local server for Plaid Link flow."""
    from http.server import HTTPServer, SimpleHTTPRequestHandler
    import json
    import urllib.parse

    from .link import create_link_token, exchange_public_token, save_access_token

    ledger_dir = ledger if ledger.is_dir() else ledger.parent
    config = load_config(ledger_dir)
    output_dir = ledger_dir / ".fava-plaid"

    if not config.is_configured:
        click.echo("Error: Plaid credentials not configured", err=True)
        sys.exit(1)

    # Create link token
    try:
        token = create_link_token(config)
        click.echo(f"Created Link token (expires: {token.expiration})")
    except Exception as e:
        click.echo(f"Error creating link token: {e}", err=True)
        sys.exit(1)

    class LinkHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            from .link import generate_link_page
            if self.path == "/" or self.path.startswith("/?"):
                html = generate_link_page(
                    token.link_token,
                    api_base=f"http://localhost:{port}",
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(html.encode())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path == "/exchange-token":
                content_length = int(self.headers["Content-Length"])
                body = json.loads(self.rfile.read(content_length))

                try:
                    result = exchange_public_token(config, body["public_token"])
                    inst_name = body.get("institution_name", "new_institution")

                    # Save token
                    save_access_token(output_dir, inst_name, result.access_token, result.item_id)

                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({
                        "status": "success",
                        "item_id": result.item_id,
                        "message": f"Token saved to .fava-plaid/.tokens/{inst_name}.json",
                    }).encode())
                except Exception as e:
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"detail": str(e)}).encode())
            else:
                self.send_error(404)

        def log_message(self, format, *args):
            click.echo(f"[Link Server] {args[0]}")

    server = HTTPServer(("localhost", port), LinkHandler)
    click.echo(f"\nStarting Link server at http://localhost:{port}")
    click.echo("Open this URL in your browser to connect a bank account")
    click.echo("Press Ctrl+C to stop\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        click.echo("\nShutting down...")
        server.shutdown()


@main.command("map-account")
@click.argument("institution")
@click.argument("plaid_account_id")
@click.argument("beancount_account")
@click.option(
    "-l", "--ledger",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to ledger directory",
)
def map_account(
    institution: str,
    plaid_account_id: str,
    beancount_account: str,
    ledger: Path,
):
    """Map a Plaid account to a Beancount account."""
    ledger_dir = ledger if ledger.is_dir() else ledger.parent

    save_account_mapping(ledger_dir, institution, plaid_account_id, beancount_account)
    click.echo(f"Mapped {plaid_account_id[:8]}... -> {beancount_account}")


if __name__ == "__main__":
    main()
