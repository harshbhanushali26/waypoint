// Shared across every page. Page-specific logic lives in its own <page>.js file.

const API_BASE = window.__WAYPOINT_API_BASE__
  || (window.location.port === '8000' ? '' : 'http://localhost:8000');

function getByokHeaders() {
  try {
    const raw = sessionStorage.getItem('waypoint_byok_keys');
    if (!raw) return {};
    const k = JSON.parse(raw);
    const out = {};
    if (k.groq) out['X-Groq-Key'] = k.groq;
    if (k.serpapi_flights) out['X-SerpApi-Flights-Key'] = k.serpapi_flights;
    if (k.serpapi_hotels) out['X-SerpApi-Hotels-Key'] = k.serpapi_hotels;
    if (k.tavily) out['X-Tavily-Key'] = k.tavily;
    return out;
  } catch (_) {
    return {};
  }
}

function _readByok() {
  try { return JSON.parse(sessionStorage.getItem('waypoint_byok_keys') || '{}'); }
  catch (_) { return {}; }
}

function initByokUi() {
  const nav = document.querySelector('.simple-nav, .landing-nav');
  if (!nav || document.getElementById('byokBtn')) return;

  const keys = _readByok();
  const hasAll = Boolean(keys.groq && keys.serpapi_flights && keys.serpapi_hotels && keys.tavily);

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.id = 'byokBtn';
  btn.className = 'byok-nav-btn';
  btn.innerHTML = `<span class="byok-dot ${hasAll ? 'ok' : ''}"></span> API Keys`;
  const cta = nav.querySelector('.btn-nav-cta');
  if (cta) nav.insertBefore(btn, cta);
  else nav.appendChild(btn);

  const backdrop = document.createElement('div');
  backdrop.className = 'byok-backdrop';
  backdrop.innerHTML = `
    <div class="byok-modal" role="dialog" aria-modal="true" aria-labelledby="byokTitle">
      <h3 id="byokTitle">Your API Keys (BYOK)</h3>
      <p>Stored only in this browser tab's sessionStorage and sent per-request. Never saved on the server.</p>
      <div class="field"><label>Groq API Key</label><input type="password" id="k-groq" placeholder="gsk_..."></div>
      <div class="field"><label>SerpApi Flights Key</label><input type="password" id="k-flights" placeholder="SerpApi key"></div>
      <div class="field"><label>SerpApi Hotels Key</label><input type="password" id="k-hotels" placeholder="SerpApi key"></div>
      <div class="field"><label>Tavily API Key</label><input type="password" id="k-tavily" placeholder="tvly-..."></div>
      <div class="byok-actions">
        <button type="button" class="btn-pill btn-secondary-pill" id="byokClear">Clear</button>
        <button type="button" class="btn-pill btn-secondary-pill" id="byokCancel">Cancel</button>
        <button type="button" class="btn-pill" id="byokSave">Save</button>
      </div>
    </div>`;
  document.body.appendChild(backdrop);

  const open = () => {
    const cur = _readByok();
    backdrop.querySelector('#k-groq').value = cur.groq || '';
    backdrop.querySelector('#k-flights').value = cur.serpapi_flights || '';
    backdrop.querySelector('#k-hotels').value = cur.serpapi_hotels || '';
    backdrop.querySelector('#k-tavily').value = cur.tavily || '';
    backdrop.classList.add('open');
  };
  const close = () => backdrop.classList.remove('open');

  btn.addEventListener('click', open);
  backdrop.querySelector('#byokCancel').addEventListener('click', close);
  backdrop.querySelector('#byokClear').addEventListener('click', () => {
    sessionStorage.removeItem('waypoint_byok_keys');
    btn.querySelector('.byok-dot').classList.remove('ok');
    close();
  });
  backdrop.querySelector('#byokSave').addEventListener('click', () => {
    const next = {
      groq: backdrop.querySelector('#k-groq').value.trim(),
      serpapi_flights: backdrop.querySelector('#k-flights').value.trim(),
      serpapi_hotels: backdrop.querySelector('#k-hotels').value.trim(),
      tavily: backdrop.querySelector('#k-tavily').value.trim(),
    };
    sessionStorage.setItem('waypoint_byok_keys', JSON.stringify(next));
    const ok = Boolean(next.groq && next.serpapi_flights && next.serpapi_hotels && next.tavily);
    btn.querySelector('.byok-dot').classList.toggle('ok', ok);
    close();
  });
}

document.addEventListener('DOMContentLoaded', initByokUi);

function fmtDate(d) {
  if (!d) return '';
  return new Date(d).toLocaleDateString('en-US', { day: 'numeric', month: 'short', year: 'numeric' });
}

// Wraps fetch with JSON headers + consistent error handling.
// Throws an Error with the response body text on non-2xx so callers can
// show it directly in a .submit-error box.
async function apiRequest(path, options = {}) {
    const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...getByokHeaders(),
      ...(options.headers || {}),
    },
  });

    if (!res.ok) {
    const text = await res.text();
    let msg = text;
    try {
      const body = JSON.parse(text);
      const d = body && body.detail;
      if (typeof d === 'string') {
        msg = d;
      } else if (Array.isArray(d)) {
        msg = d.map(e => String((e && e.msg) || '').replace(/^Value error, /, '')).filter(Boolean).join(' ');
      }
    } catch (_) { /* not JSON, keep the raw text */ }
    throw new Error(msg || `Request failed (${res.status})`);
  }

  // Some endpoints (e.g. status polling) may return 204 with no body.
  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    return res.json();
  }
  return null;
}