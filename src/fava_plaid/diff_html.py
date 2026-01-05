"""Generate HTML diff for duplicate Plaid transactions."""

import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from .dedup import DuplicateMatch
from .parser import clean_payee, transaction_hash


def normalize_payee_for_compare(payee: str) -> str:
    """Normalize payee name for comparison."""
    if not payee:
        return ""
    # Lowercase
    payee = payee.lower()
    # Remove common prefixes
    payee = re.sub(r"^(the|a|an)\s+", "", payee)
    # Remove punctuation
    payee = re.sub(r"[^\w\s]", "", payee)
    # Collapse whitespace
    payee = re.sub(r"\s+", " ", payee).strip()
    return payee


def format_amounts_html(postings: list[dict]) -> str:
    """Format posting amounts as HTML."""
    amounts = []
    for p in postings:
        amount = p.get("amount")
        currency = p.get("currency", "USD")
        if amount is not None:
            amounts.append(f"{amount:,.2f} {currency}")
    return ", ".join(amounts) if amounts else "<em>auto-balanced</em>"


def generate_diff_html(
    matches: list[DuplicateMatch],
    account_mappings: dict[str, str],
    institution: str = "unknown",
    ledger_dir: Optional[Path] = None,
) -> str:
    """Generate HTML diff comparing Plaid duplicates to existing transactions.

    Args:
        matches: List of DuplicateMatch objects.
        account_mappings: Plaid account_id -> Beancount account mappings.
        institution: Institution name for display.
        ledger_dir: Ledger directory for relative path display.

    Returns:
        HTML string.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    html_parts = [
        "<!DOCTYPE html>",
        "<html lang='en'>",
        "<head>",
        "  <meta charset='UTF-8'>",
        "  <meta name='viewport' content='width=device-width, initial-scale=1.0'>",
        f"  <title>Duplicate Transactions - {institution.title()} - {timestamp}</title>",
        "  <style>",
        CSS_STYLES,
        "  </style>",
        "</head>",
        "<body>",
        f"  <h1>Duplicate Transactions Review</h1>",
        f"  <p class='subtitle'>Institution: {institution.title()} | Generated: {timestamp} | {len(matches)} duplicates found</p>",
        "",
    ]

    for i, match in enumerate(matches, 1):
        html_parts.append(format_match_html(match, account_mappings, i, ledger_dir))

    html_parts.extend([
        "  <script>",
        JS_SCRIPT,
        "  </script>",
        "</body>",
        "</html>",
    ])

    return "\n".join(html_parts)


def format_match_html(
    match: DuplicateMatch,
    account_mappings: dict[str, str],
    index: int,
    ledger_dir: Optional[Path] = None,
) -> str:
    """Format a single duplicate match as HTML.

    Args:
        match: DuplicateMatch object.
        account_mappings: Plaid account_id -> Beancount account mappings.
        index: Match index for display.
        ledger_dir: Ledger directory for relative path display.

    Returns:
        HTML string for this match.
    """
    plaid = match.plaid_txn
    existing = match.existing_txn

    # Resolve account name from Plaid account_id
    account_id = plaid.get("account_id", "")
    beancount_account = account_mappings.get(
        account_id, f"Assets:Unknown:{account_id[:8]}"
    )

    # Format Plaid transaction details
    plaid_date = plaid.get("date", "")
    plaid_amount = -plaid.get("amount", 0)  # Plaid amounts are inverted
    plaid_name = clean_payee(plaid.get("name", ""), plaid.get("merchant_name"))
    plaid_categories = plaid.get("category", [])
    plaid_category_str = " > ".join(plaid_categories) if plaid_categories else ""
    plaid_id = plaid.get("transaction_id", "")
    plaid_channel = plaid.get("payment_channel", "")
    txn_hash = transaction_hash(plaid)

    # Get relative file path for display
    if ledger_dir:
        try:
            rel_path = existing.file_path.relative_to(ledger_dir)
        except ValueError:
            rel_path = existing.file_path
    else:
        rel_path = existing.file_path

    # Generate metadata for API call
    metadata_dict = {}
    if plaid_id:
        metadata_dict["plaid-id"] = plaid_id
    if plaid_categories:
        metadata_dict["plaid-category"] = "/".join(plaid_categories)
    if plaid_channel:
        metadata_dict["payment-channel"] = plaid_channel
    metadata_dict["txn-hash"] = txn_hash

    # Format for display
    metadata_lines = [f'  {k}: "{v}"' for k, v in metadata_dict.items()]
    metadata_text = "\n".join(metadata_lines)

    # JSON for API call (escape for HTML attribute)
    metadata_json = html.escape(json.dumps(metadata_dict))
    file_path_str = html.escape(str(existing.file_path))

    # Match type badge
    match_badge = "exact" if match.match_type == "exact" else "amount-only"
    badge_class = "badge-exact" if match.match_type == "exact" else "badge-amount"

    # Check what matches between Plaid and existing
    date_match = plaid_date == existing.date
    payee_match = normalize_payee_for_compare(plaid_name) == normalize_payee_for_compare(existing.payee)

    # Check existing amounts
    existing_amounts = [p["amount"] for p in existing.postings if p["amount"] is not None]
    amount_match = plaid_amount in existing_amounts or -plaid_amount in existing_amounts

    # Match indicators
    def match_class(matches: bool) -> str:
        return "match" if matches else ""

    def match_icon(matches: bool) -> str:
        return "checkmark" if matches else ""

    return f"""
  <div class="match-card">
    <div class="match-header">
      <span class="match-index">#{index}</span>
      <span class="badge {badge_class}">{match_badge}</span>
      <span class="match-date">{plaid_date}</span>
      <span class="match-amount {'positive' if plaid_amount > 0 else 'negative'}">{plaid_amount:,.2f} USD</span>
    </div>

    <div class="comparison">
      <div class="txn-panel plaid-panel">
        <h3>New (Plaid)</h3>
        <div class="txn-details">
          <div class="detail-row {match_class(date_match)}">
            <span class="label">Date:</span>
            <span class="value">{plaid_date} {match_icon(date_match)}</span>
          </div>
          <div class="detail-row {match_class(payee_match)}">
            <span class="label">Payee:</span>
            <span class="value">{html.escape(plaid_name)} {match_icon(payee_match)}</span>
          </div>
          <div class="detail-row {match_class(amount_match)}">
            <span class="label">Amount:</span>
            <span class="value">{plaid_amount:,.2f} USD {match_icon(amount_match)}</span>
          </div>
          <div class="detail-row">
            <span class="label">Category:</span>
            <span class="value">{html.escape(plaid_category_str) or '<em>none</em>'}</span>
          </div>
          <div class="detail-row">
            <span class="label">Account:</span>
            <span class="value">{html.escape(beancount_account)}</span>
          </div>
          <div class="detail-row">
            <span class="label">Channel:</span>
            <span class="value">{html.escape(plaid_channel) or '<em>none</em>'}</span>
          </div>
          <div class="detail-row">
            <span class="label">Plaid ID:</span>
            <span class="value mono">{html.escape(plaid_id[:20] if len(plaid_id) > 20 else plaid_id)}...</span>
          </div>
          <div class="detail-row">
            <span class="label">Txn Hash:</span>
            <span class="value mono">{txn_hash}</span>
          </div>
        </div>
      </div>

      <div class="txn-panel existing-panel">
        <h3>Existing (Beancount)</h3>
        <div class="txn-details">
          <div class="detail-row {match_class(date_match)}">
            <span class="label">Date:</span>
            <span class="value">{existing.date} {match_icon(date_match)}</span>
          </div>
          <div class="detail-row {match_class(payee_match)}">
            <span class="label">Payee:</span>
            <span class="value">{html.escape(existing.payee)} {match_icon(payee_match)}</span>
          </div>
          <div class="detail-row {match_class(amount_match)}">
            <span class="label">Amounts:</span>
            <span class="value">{format_amounts_html(existing.postings)} {match_icon(amount_match)}</span>
          </div>
          <div class="detail-row">
            <span class="label">Narration:</span>
            <span class="value">{html.escape(existing.narration) or '<em>none</em>'}</span>
          </div>
          <div class="detail-row">
            <span class="label">Accounts:</span>
            <span class="value">{format_postings_html(existing.postings)}</span>
          </div>
          <div class="detail-row">
            <span class="label">File:</span>
            <span class="value mono">{html.escape(str(rel_path))}:{existing.line_number}</span>
          </div>
          {format_existing_metadata_html(existing.metadata, metadata_dict)}
        </div>
        <div class="raw-txn">
          <pre>{html.escape(existing.raw_text)}</pre>
        </div>
      </div>
    </div>

    <div class="copy-section" id="card-{index}"
         data-file-path="{file_path_str}"
         data-line-number="{existing.line_number}"
         data-metadata="{metadata_json}">
      <h4>Add metadata to existing transaction:</h4>
      <div class="copy-container">
        <pre id="metadata-{index}">{html.escape(metadata_text)}</pre>
        <div class="button-group">
          <button class="apply-btn" onclick="applyMetadata({index})">
            Apply to file
          </button>
          <button class="copy-btn" onclick="copyMetadata({index})">
            <span class="copy-icon">clipboard</span> Copy
          </button>
        </div>
      </div>
      <p class="copy-hint">Target: <code>{html.escape(str(rel_path))}:{existing.line_number}</code></p>
      <p class="status-msg" id="status-{index}"></p>
    </div>
  </div>
"""


def format_postings_html(postings: list[dict]) -> str:
    """Format posting accounts as HTML."""
    parts = []
    for p in postings:
        account = p.get("account", "")
        amount = p.get("amount")
        if amount is not None:
            parts.append(f"{html.escape(account)} ({amount:,.2f})")
        else:
            parts.append(html.escape(account))
    return "<br>".join(parts)


def format_existing_metadata_html(metadata: dict, new_metadata: dict = None) -> str:
    """Format existing metadata as HTML rows with match indicators.

    Args:
        metadata: Existing metadata from beancount transaction.
        new_metadata: New metadata from Plaid (for comparison).

    Returns:
        HTML string with metadata rows.
    """
    if not metadata and not new_metadata:
        return ""

    new_metadata = new_metadata or {}
    rows = []

    # Show existing metadata with match indicators
    for key, value in metadata.items():
        # Check if this matches the new Plaid metadata
        new_value = new_metadata.get(key, "")
        is_match = new_value and str(value) == str(new_value)
        match_class = "match" if is_match else ""
        match_icon = " checkmark" if is_match else ""

        rows.append(
            f'<div class="detail-row {match_class}">'
            f'<span class="label">{html.escape(key)}:</span>'
            f'<span class="value mono">{html.escape(str(value))}{match_icon}</span>'
            f'</div>'
        )

    # Show which new metadata keys are missing from existing
    missing_keys = [k for k in new_metadata.keys() if k not in metadata]
    if missing_keys:
        rows.append(
            f'<div class="detail-row missing-meta">'
            f'<span class="label">Missing:</span>'
            f'<span class="value">{", ".join(missing_keys)}</span>'
            f'</div>'
        )

    return "\n          ".join(rows)


def save_diff_html(
    matches: list[DuplicateMatch],
    account_mappings: dict[str, str],
    output_dir: Path,
    source_name: str,
    institution: str = "unknown",
    ledger_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Save HTML diff to file.

    Args:
        matches: List of DuplicateMatch objects.
        account_mappings: Plaid account_id -> Beancount account mappings.
        output_dir: Directory to save HTML file.
        source_name: Base name for output file.
        institution: Institution name.
        ledger_dir: Ledger directory for relative path display.

    Returns:
        Path to saved file, or None if no matches.
    """
    if not matches:
        return None

    output_dir.mkdir(parents=True, exist_ok=True)

    if source_name.endswith(".json"):
        source_name = source_name[:-5]
    filename = f"{source_name}_duplicates.html"
    filepath = output_dir / filename

    content = generate_diff_html(matches, account_mappings, institution, ledger_dir)
    filepath.write_text(content)

    return filepath


CSS_STYLES = """
    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }

    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
      line-height: 1.6;
      color: #333;
      background: #f5f5f5;
      padding: 20px;
      max-width: 1400px;
      margin: 0 auto;
    }

    h1 {
      color: #1a1a1a;
      margin-bottom: 5px;
    }

    .subtitle {
      color: #666;
      margin-bottom: 30px;
      font-size: 14px;
    }

    .match-card {
      background: white;
      border-radius: 8px;
      box-shadow: 0 2px 4px rgba(0,0,0,0.1);
      margin-bottom: 24px;
      overflow: hidden;
    }

    .match-header {
      background: #f8f9fa;
      padding: 12px 20px;
      border-bottom: 1px solid #e9ecef;
      display: flex;
      align-items: center;
      gap: 15px;
    }

    .match-index {
      font-weight: 600;
      color: #495057;
    }

    .badge {
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 12px;
      font-weight: 500;
    }

    .badge-exact {
      background: #d4edda;
      color: #155724;
    }

    .badge-amount {
      background: #fff3cd;
      color: #856404;
    }

    .match-date {
      color: #495057;
      font-family: monospace;
    }

    .match-amount {
      margin-left: auto;
      font-weight: 600;
      font-family: monospace;
    }

    .match-amount.positive {
      color: #28a745;
    }

    .match-amount.negative {
      color: #dc3545;
    }

    .comparison {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 1px;
      background: #e9ecef;
    }

    .txn-panel {
      background: white;
      padding: 20px;
    }

    .txn-panel h3 {
      font-size: 14px;
      color: #6c757d;
      margin-bottom: 15px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }

    .plaid-panel {
      background: #f8fff8;
    }

    .existing-panel {
      background: #fff8f8;
    }

    .txn-details {
      font-size: 14px;
    }

    .detail-row {
      display: flex;
      margin-bottom: 8px;
    }

    .detail-row .label {
      width: 100px;
      flex-shrink: 0;
      color: #6c757d;
      font-weight: 500;
    }

    .detail-row .value {
      color: #212529;
    }

    .detail-row .value.mono {
      font-family: 'SF Mono', Monaco, 'Courier New', monospace;
      font-size: 12px;
    }

    .detail-row.match {
      background: #d4edda;
      border-radius: 4px;
      padding: 2px 6px;
      margin-left: -6px;
      margin-right: -6px;
    }

    .detail-row.match .value {
      color: #155724;
      font-weight: 500;
    }

    .detail-row.missing-meta {
      background: #fff3cd;
      border-radius: 4px;
      padding: 2px 6px;
      margin-left: -6px;
      margin-right: -6px;
    }

    .detail-row.missing-meta .value {
      color: #856404;
      font-style: italic;
    }

    .raw-txn {
      margin-top: 15px;
      padding-top: 15px;
      border-top: 1px solid #e9ecef;
    }

    .raw-txn pre {
      font-family: 'SF Mono', Monaco, 'Courier New', monospace;
      font-size: 12px;
      background: #f8f9fa;
      padding: 12px;
      border-radius: 4px;
      overflow-x: auto;
      white-space: pre-wrap;
    }

    .copy-section {
      padding: 20px;
      background: #e7f5ff;
      border-top: 1px solid #74c0fc;
    }

    .copy-section h4 {
      font-size: 14px;
      color: #1971c2;
      margin-bottom: 12px;
    }

    .copy-container {
      display: flex;
      gap: 15px;
      align-items: flex-start;
    }

    .copy-container pre {
      flex: 1;
      font-family: 'SF Mono', Monaco, 'Courier New', monospace;
      font-size: 12px;
      background: white;
      padding: 12px;
      border-radius: 4px;
      border: 1px solid #a5d8ff;
    }

    .button-group {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }

    .apply-btn {
      background: #2f9e44;
      color: white;
      border: none;
      padding: 10px 16px;
      border-radius: 4px;
      cursor: pointer;
      font-size: 14px;
      font-weight: 500;
      transition: background 0.2s;
    }

    .apply-btn:hover {
      background: #237a34;
    }

    .apply-btn:disabled {
      background: #adb5bd;
      cursor: not-allowed;
    }

    .apply-btn.applied {
      background: #1971c2;
    }

    .copy-btn {
      background: #228be6;
      color: white;
      border: none;
      padding: 10px 16px;
      border-radius: 4px;
      cursor: pointer;
      font-size: 14px;
      display: flex;
      align-items: center;
      gap: 6px;
      transition: background 0.2s;
    }

    .copy-btn:hover {
      background: #1971c2;
    }

    .copy-btn.copied {
      background: #2f9e44;
    }

    .copy-hint {
      margin-top: 10px;
      font-size: 12px;
      color: #495057;
    }

    .copy-hint code {
      background: rgba(0,0,0,0.05);
      padding: 2px 6px;
      border-radius: 3px;
      font-family: 'SF Mono', Monaco, 'Courier New', monospace;
    }

    .status-msg {
      margin-top: 8px;
      font-size: 13px;
      font-weight: 500;
    }

    .status-msg.success {
      color: #2f9e44;
    }

    .status-msg.error {
      color: #e03131;
    }

    .status-msg.info {
      color: #1971c2;
    }

    @media (max-width: 900px) {
      .comparison {
        grid-template-columns: 1fr;
      }
    }
"""

JS_SCRIPT = """
    function setStatus(index, message, type) {
      const statusEl = document.getElementById('status-' + index);
      statusEl.textContent = message;
      statusEl.className = 'status-msg ' + type;
    }

    async function applyMetadata(index) {
      const card = document.getElementById('card-' + index);
      const btn = card.querySelector('.apply-btn');

      const filePath = card.dataset.filePath;
      const lineNumber = parseInt(card.dataset.lineNumber);
      const metadata = JSON.parse(card.dataset.metadata);

      btn.disabled = true;
      btn.textContent = 'Applying...';
      setStatus(index, 'Sending request...', 'info');

      try {
        const response = await fetch('/extension/FavaPlaid/api/apply-metadata', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            file_path: filePath,
            line_number: lineNumber,
            metadata: metadata,
          }),
        });

        const result = await response.json();

        if (!response.ok) {
          throw new Error(result.detail || 'API error');
        }

        if (result.status === 'applied') {
          btn.textContent = 'Applied';
          btn.classList.add('applied');
          setStatus(index, 'Added: ' + result.metadata_added.join(', '), 'success');
        } else if (result.status === 'skipped') {
          btn.textContent = 'Already exists';
          btn.classList.add('applied');
          setStatus(index, result.message, 'info');
        }
      } catch (err) {
        btn.disabled = false;
        btn.textContent = 'Apply to file';
        setStatus(index, 'Error: ' + err.message, 'error');
      }
    }

    function copyMetadata(index) {
      const pre = document.getElementById('metadata-' + index);
      const text = pre.textContent;

      navigator.clipboard.writeText(text).then(() => {
        const btn = pre.parentElement.querySelector('.copy-btn');
        const originalText = btn.innerHTML;
        btn.innerHTML = '<span class="copy-icon">check</span> Copied!';
        btn.classList.add('copied');

        setTimeout(() => {
          btn.innerHTML = originalText;
          btn.classList.remove('copied');
        }, 2000);
      }).catch(err => {
        console.error('Failed to copy:', err);
        alert('Failed to copy to clipboard');
      });
    }
"""
