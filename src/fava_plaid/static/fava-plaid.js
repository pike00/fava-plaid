/* Fava-Plaid Extension JavaScript */

// API base URL
const API_BASE = '/extension/FavaPlaid/api';

// Utility functions
function showStatus(elementId, message, type) {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.textContent = message;
  el.className = 'status-message show ' + type;
}

function hideStatus(elementId) {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.className = 'status-message';
}

async function apiCall(endpoint, options = {}) {
  const url = API_BASE + endpoint;
  const response = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...options.headers,
    },
    ...options,
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.detail || data.error || 'API error');
  }

  return data;
}

// Close modal
function closeModal() {
  document.querySelectorAll('.modal').forEach(m => m.style.display = 'none');
}

// Close modal on background click
document.addEventListener('click', (e) => {
  if (e.target.classList.contains('modal')) {
    closeModal();
  }
});

// Dashboard initialization
function initDashboard() {
  // Sync buttons
  document.querySelectorAll('.sync-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const institution = btn.dataset.institution;
      btn.disabled = true;
      btn.textContent = 'Syncing...';

      try {
        const result = await apiCall('/sync', {
          method: 'POST',
          body: JSON.stringify({ institution }),
        });

        showStatus('sync-status',
          `Synced ${result.added} new, ${result.duplicates} duplicates`,
          'success'
        );
      } catch (err) {
        showStatus('sync-status', 'Error: ' + err.message, 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = `Sync ${institution}`;
      }
    });
  });

  // Sync all button
  const syncAllBtn = document.querySelector('.sync-all-btn');
  if (syncAllBtn) {
    syncAllBtn.addEventListener('click', async () => {
      syncAllBtn.disabled = true;
      syncAllBtn.textContent = 'Syncing all...';

      try {
        const result = await apiCall('/sync', {
          method: 'POST',
          body: JSON.stringify({}),
        });

        let total = 0;
        let dupes = 0;
        for (const inst in result) {
          total += result[inst].added || 0;
          dupes += result[inst].duplicates || 0;
        }

        showStatus('sync-status',
          `Synced all: ${total} new, ${dupes} duplicates`,
          'success'
        );
      } catch (err) {
        showStatus('sync-status', 'Error: ' + err.message, 'error');
      } finally {
        syncAllBtn.disabled = false;
        syncAllBtn.textContent = 'Sync All';
      }
    });
  }
}

// Sync page initialization
function initSyncPage() {
  const form = document.getElementById('sync-form');
  if (!form) return;

  form.addEventListener('submit', async (e) => {
    e.preventDefault();

    const btn = document.getElementById('sync-btn');
    const progressCard = document.getElementById('sync-progress-card');
    const resultsCard = document.getElementById('sync-results-card');

    btn.disabled = true;
    btn.textContent = 'Syncing...';
    progressCard.style.display = 'block';
    resultsCard.style.display = 'none';

    // Reset progress steps
    document.querySelectorAll('.progress-step').forEach(step => {
      step.className = 'progress-step';
      step.querySelector('.step-icon').textContent = '...';
    });

    const formData = new FormData(form);
    const data = {
      institution: formData.get('institution') || null,
      fallback_days: parseInt(formData.get('fallback_days')) || 30,
      skip_dedup: formData.has('skip_dedup'),
    };

    try {
      // Update progress
      updateStep('step-connect', 'active');

      const result = await apiCall('/sync', {
        method: 'POST',
        body: JSON.stringify(data),
      });

      // Complete all steps
      ['step-connect', 'step-fetch', 'step-dedup', 'step-parse', 'step-save']
        .forEach(step => updateStep(step, 'complete'));

      // Show results
      resultsCard.style.display = 'block';
      const resultsDiv = document.getElementById('sync-results');

      let html = '<div class="sync-results-content">';
      if (typeof result === 'object' && !Array.isArray(result)) {
        for (const inst in result) {
          const r = result[inst];
          if (r.error) {
            html += `<div class="result-item error"><strong>${inst}:</strong> Error - ${r.error}</div>`;
          } else {
            html += `<div class="result-item success">
              <strong>${inst}:</strong>
              ${r.added || 0} added,
              ${r.modified || 0} modified,
              ${r.duplicates || 0} duplicates,
              ${r.staged || 0} staged
            </div>`;
            if (r.staged_file) {
              html += `<p><a href="?file=${r.staged_file}">Review staged file</a></p>`;
            }
          }
        }
      }
      html += '</div>';
      resultsDiv.innerHTML = html;

    } catch (err) {
      updateStep('step-connect', 'error');
      resultsCard.style.display = 'block';
      document.getElementById('sync-results').innerHTML =
        `<div class="error-message">Error: ${err.message}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = 'Start Sync';
    }
  });
}

function updateStep(stepId, status) {
  const step = document.getElementById(stepId);
  if (!step) return;

  step.className = 'progress-step ' + status;
  const icon = step.querySelector('.step-icon');

  switch (status) {
    case 'active':
      icon.textContent = '...';
      break;
    case 'complete':
      icon.textContent = 'OK';
      break;
    case 'error':
      icon.textContent = 'X';
      break;
  }
}

// Link page initialization
function initLinkPage(linkToken) {
  const btn = document.getElementById('link-btn');
  if (!btn || !linkToken) return;

  btn.addEventListener('click', () => {
    btn.disabled = true;

    const handler = Plaid.create({
      token: linkToken,
      onSuccess: async (publicToken, metadata) => {
        showStatus('link-status', 'Processing...', 'info');

        const institutionName = document.getElementById('institution-name').value
          || metadata.institution.name.toLowerCase().replace(/\s+/g, '_');

        try {
          const result = await apiCall('/exchange-token', {
            method: 'POST',
            body: JSON.stringify({
              public_token: publicToken,
              institution_name: institutionName,
              accounts: metadata.accounts,
            }),
          });

          showStatus('link-status',
            `Successfully connected ${metadata.institution.name}!`,
            'success'
          );

          // Show result card
          const resultCard = document.getElementById('link-result-card');
          const resultDiv = document.getElementById('link-result');
          if (resultCard && resultDiv) {
            resultCard.style.display = 'block';
            resultDiv.innerHTML = `
              <p>Connected <strong>${metadata.institution.name}</strong></p>
              <p>Accounts: ${metadata.accounts.length}</p>
              <ul>
                ${metadata.accounts.map(a =>
                  `<li>${a.name} (...${a.mask})</li>`
                ).join('')}
              </ul>
            `;
          }
        } catch (err) {
          showStatus('link-status', 'Error: ' + err.message, 'error');
        }

        btn.disabled = false;
      },
      onExit: (err) => {
        btn.disabled = false;
        if (err) {
          showStatus('link-status', 'Link exited: ' + err.error_message, 'error');
        }
      },
      onEvent: (eventName, metadata) => {
        console.log('Plaid event:', eventName, metadata);
      },
    });

    handler.open();
  });
}

// Accounts page initialization
function initAccountsPage() {
  const modal = document.getElementById('mapping-modal');
  const form = document.getElementById('mapping-form');

  // Edit mapping buttons
  document.querySelectorAll('.edit-mapping-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const row = btn.closest('tr');
      const accountId = row.dataset.accountId;
      const institution = row.dataset.institution;
      const accountName = row.querySelector('td:first-child strong').textContent;
      const currentMapping = row.querySelector('.current-mapping');

      document.getElementById('map-institution').value = institution;
      document.getElementById('map-account-id').value = accountId;
      document.getElementById('map-account-name').textContent = accountName;
      document.getElementById('map-beancount').value = currentMapping ? currentMapping.textContent : '';

      modal.style.display = 'flex';
    });
  });

  // Form submission
  if (form) {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();

      const formData = new FormData(form);
      const data = {
        institution: formData.get('institution'),
        account_id: formData.get('account_id'),
        beancount_account: formData.get('beancount_account'),
      };

      try {
        await apiCall('/map-account', {
          method: 'POST',
          body: JSON.stringify(data),
        });

        // Update UI
        const row = document.querySelector(`tr[data-account-id="${data.account_id}"]`);
        if (row) {
          const cell = row.querySelector('.mapping-cell');
          cell.innerHTML = `<span class="current-mapping">${data.beancount_account}</span>`;
          row.querySelector('.edit-mapping-btn').textContent = 'Edit';
        }

        closeModal();
      } catch (err) {
        alert('Error: ' + err.message);
      }
    });
  }
}

// Review page initialization
function initReviewPage() {
  // Tab switching
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;

      // Update buttons
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');

      // Update content
      document.querySelectorAll('.tab-content').forEach(c => c.style.display = 'none');
      document.getElementById('tab-' + tab).style.display = 'block';
    });
  });

  // Category editing
  document.querySelectorAll('.category-input').forEach(input => {
    input.addEventListener('change', () => {
      input.style.background = input.value !== input.dataset.original ? '#fff3cd' : '';
    });
  });
}

// Copy file content
function copyFileContent() {
  const content = document.getElementById('raw-content');
  if (content) {
    navigator.clipboard.writeText(content.textContent);
    alert('Copied to clipboard!');
  }
}

// Promote file
async function promoteFile(filename) {
  if (!confirm(`Promote ${filename} to ledger?`)) return;

  try {
    await apiCall('/promote', {
      method: 'POST',
      body: JSON.stringify({ filename }),
    });
    alert('File promoted successfully!');
    location.reload();
  } catch (err) {
    alert('Error: ' + err.message);
  }
}

// Delete file
async function deleteFile(filename) {
  if (!confirm(`Delete ${filename}?`)) return;

  try {
    await apiCall('/delete-staged', {
      method: 'POST',
      body: JSON.stringify({ filename }),
    });
    alert('File deleted!');
    location.reload();
  } catch (err) {
    alert('Error: ' + err.message);
  }
}

// Settings page initialization
function initSettingsPage() {
  const modal = document.getElementById('institution-modal');
  const form = document.getElementById('institution-form');
  const addBtn = document.getElementById('add-institution-btn');

  // Add institution button
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      document.getElementById('modal-title').textContent = 'Add Institution';
      form.reset();
      document.getElementById('inst-original-name').value = '';
      modal.style.display = 'flex';
    });
  }

  // Edit institution buttons
  document.querySelectorAll('.edit-inst-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const row = btn.closest('tr');
      const name = row.dataset.institution;

      document.getElementById('modal-title').textContent = 'Edit Institution';
      document.getElementById('inst-original-name').value = name;
      document.getElementById('inst-name').value = name;
      document.getElementById('inst-display-name').value =
        row.querySelector('td:nth-child(2)').textContent.trim();
      document.getElementById('inst-token-env').value =
        row.querySelector('td:nth-child(3) code').textContent;

      modal.style.display = 'flex';
    });
  });

  // Delete institution buttons
  document.querySelectorAll('.delete-inst-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const row = btn.closest('tr');
      const name = row.dataset.institution;

      if (!confirm(`Delete institution "${name}"?`)) return;

      try {
        await apiCall('/delete-institution', {
          method: 'POST',
          body: JSON.stringify({ institution: name }),
        });
        location.reload();
      } catch (err) {
        alert('Error: ' + err.message);
      }
    });
  });

  // Form submission
  if (form) {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();

      const formData = new FormData(form);
      const data = {
        original_name: formData.get('original_name') || null,
        name: formData.get('name'),
        display_name: formData.get('display_name') || null,
        access_token_env: formData.get('access_token_env') || null,
        account_filter: formData.get('account_filter') || null,
      };

      try {
        await apiCall('/save-institution', {
          method: 'POST',
          body: JSON.stringify(data),
        });
        location.reload();
      } catch (err) {
        alert('Error: ' + err.message);
      }
    });
  }
}
