/**
 * Data-source status modal (T-143: this Insight reads market data from Kite through MIA, not from Fyers).
 * No credentials are entered here; the Kite session is managed in MIA Settings.
 * The original Fyers modal is kept in mia/insight-reference for comparison.
 */
import { store } from '../state.js';

export function renderAuthModal(container, onClose) {
  const status = store.getState().fyersStatus || {};
  const ok = status.has_token && status.token_valid !== false;
  const mia = `${window.location.protocol}//${window.location.hostname}:3000/settings`;

  container.innerHTML = `
    <div class="modal-overlay active" id="fyers-modal-overlay">
      <div class="modal-card">
        <div class="modal-header">
          <div class="modal-title">⚡ Market data: Kite (Zerodha) via MIA</div>
          <button class="modal-close" id="modal-close-btn">&times;</button>
        </div>
        <div style="font-family: var(--font-mono); font-size: 11px; padding: 10px; border-radius: 6px; background: ${ok ? 'rgba(16, 185, 129, 0.15)' : 'rgba(245, 158, 11, 0.15)'}; border: 1px solid ${ok ? '#10b981' : '#f59e0b'};">
          STATUS: <strong>${ok ? '● KITE SESSION ACTIVE' : '● KITE NOT LOGGED IN / EXPIRED'}</strong><br/>
          ${status.last_error ? `LAST ERROR: <span style="opacity: 0.8;">${String(status.last_error).replace(/[<>&]/g, '')}</span><br/>` : ''}
          SOURCE: <span style="opacity: 0.8;">MIA Insight data service (:8004) — read-only market data</span>
        </div>
        <div style="display: flex; flex-direction: column; gap: 8px;">
          <a href="${mia}" class="btn-primary" style="text-align: center; text-decoration: none; display: block;" target="_blank" rel="noopener"
             title="Opens MIA Settings. The daily Kite login happens there; Insight never asks for credentials.">
            🔑 LOG IN TO KITE IN MIA SETTINGS
          </a>
          <span style="font-size: 10.5px; color: var(--text-muted); font-family: var(--font-mono);">
            Kite sessions expire every morning. After logging in, this page picks up the session automatically.
          </span>
        </div>
      </div>
    </div>
  `;

  const overlay = container.querySelector('#fyers-modal-overlay');
  const doClose = () => {
    container.innerHTML = '';
    if (onClose) onClose();
  };
  container.querySelector('#modal-close-btn').addEventListener('click', doClose);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) doClose();
  });
}
