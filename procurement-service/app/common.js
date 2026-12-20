// Shared helpers for the Mahavir Shree International procurement pages.
// Loaded before each page script; everything is attached to window.MSP.
(function () {
  const ORG_NAME = 'Mahavir Shree International';

  const STATUS = {
    draft: { label: 'Draft', step: 0 },
    changes_requested: { label: 'Revision requested', step: 0 },
    in_review: { label: 'In review', step: 1 },
    reviewed: { label: 'Awaiting final approval', step: 2 },
    approved: { label: 'Approved', step: 3 },
    sent_to_procurement: { label: 'Sent to procurement', step: 4 },
    rejected: { label: 'Rejected', step: -1 },
  };
  const STATUS_ORDER = ['draft', 'changes_requested', 'in_review', 'reviewed', 'approved', 'sent_to_procurement', 'rejected'];
  const TERMINAL = new Set(['sent_to_procurement', 'rejected']);

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[char]));
  }

  // Indian/Nepali digit grouping (lakh/crore): 1,84,200.00
  const NUMBER_LOCALE = 'en-IN';
  const moneyFormat = new Intl.NumberFormat(NUMBER_LOCALE, {
    style: 'currency', currency: 'NPR', maximumFractionDigits: 2,
  });
  function money(value) {
    const number = Number(value);
    return moneyFormat.format(Number.isFinite(number) ? number : 0);
  }

  // Bare figure for table columns whose header already says NPR.
  const amountFormat = new Intl.NumberFormat(NUMBER_LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function amount(value) {
    const number = Number(value);
    return amountFormat.format(Number.isFinite(number) ? number : 0);
  }

  const ICONS = {
    x: 'M4 4l8 8M12 4l-8 8',
    search: 'M7 11.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM10.4 10.4L14 14',
    'sort-asc': 'M4.5 9.5L8 6l3.5 3.5',
    'sort-desc': 'M4.5 6.5L8 10l3.5-3.5',
    sort: 'M5 6.5l3-3 3 3M5 9.5l3 3 3-3',
  };
  function icon(name, size = 16) {
    return `<svg class="icon" viewBox="0 0 16 16" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="${ICONS[name] || ''}"/></svg>`;
  }

  function statusLabel(status) {
    return STATUS[status]?.label || String(status || '').replaceAll('_', ' ');
  }

  function statusBadge(status) {
    return `<span class="badge s-${esc(status)}">${esc(statusLabel(status))}</span>`;
  }

  // Who the request is waiting on, or null when the workflow has finished.
  function waitingOn(request) {
    switch (request.status) {
      case 'draft':
      case 'changes_requested':
        return { role: 'requester', id: request.requester_id, name: request.requester_name };
      case 'in_review':
        return { role: 'reviewer', id: request.reviewer_id, name: request.reviewer_name };
      case 'reviewed':
      case 'approved':
        return { role: 'approver', id: request.approver_id, name: request.approver_name };
      default:
        return null;
    }
  }

  function rolesOf(request, actorId) {
    const roles = [];
    if (Number(request.requester_id) === Number(actorId)) roles.push('requester');
    if (Number(request.reviewer_id) === Number(actorId)) roles.push('reviewer');
    if (Number(request.approver_id) === Number(actorId)) roles.push('approver');
    return roles;
  }

  function stepper(request) {
    const step = STATUS[request.status]?.step ?? 0;
    const rejected = request.status === 'rejected';
    // A rejected request stopped at the stage of whoever rejected it.
    const lastActive = rejected ? haltedStep(request) : step;
    const steps = [
      { label: 'Draft', who: request.requester_name },
      { label: 'Review', who: request.reviewer_name },
      { label: 'Final approval', who: request.approver_name },
      { label: 'Procurement', who: '' },
    ];
    const items = steps.map((item, index) => {
      let state = '';
      if (rejected) state = index < lastActive ? 'done' : index === lastActive ? 'halted' : '';
      else if (index < step) state = 'done';
      else if (index === step) state = 'current';
      const current = state === 'current' || state === 'halted' ? ' aria-current="step"' : '';
      const spoken = { done: 'done', current: 'current', halted: 'rejected here' }[state];
      return `<li class="${state}"${current}><b>${esc(item.label)}${spoken ? `<span class="visually-hidden"> (${spoken})</span>` : ''}</b><small>${esc(item.who || '')}</small></li>`;
    }).join('');
    const complete = request.status === 'sent_to_procurement' ? ' complete' : '';
    return `<ol class="stepper${complete}" aria-label="Approval route">${items}</ol>`;
  }

  function haltedStep(request) {
    const rejection = (request.events || []).find((event) => event.event_type === 'reject');
    if (rejection && Number(rejection.actor_id) === Number(request.approver_id)
      && rejection.snapshot?.from === 'reviewed') return 2;
    return 1;
  }

  const relative = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
  function timeAgo(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const units = [['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60]];
    for (const [unit, size] of units) {
      if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
    }
    return 'just now';
  }

  function fullDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  }

  function timeTag(value) {
    return `<time datetime="${esc(value)}" title="${esc(fullDate(value))}">${esc(timeAgo(value))}</time>`;
  }

  // Turn FastAPI/pydantic error bodies into something a person can act on.
  function readableError(status, body) {
    let detail = body;
    try { detail = JSON.parse(body).detail ?? body; } catch (error) { /* plain text */ }
    if (Array.isArray(detail)) {
      return detail.map((problem) => {
        const loc = (problem.loc || []).filter((part) => part !== 'body');
        const itemIndex = loc.indexOf('items');
        const field = String(loc[loc.length - 1] || '').replaceAll('_', ' ');
        const where = itemIndex >= 0 && Number.isInteger(loc[itemIndex + 1])
          ? `Item ${loc[itemIndex + 1] + 1} ${field}` : field;
        return `${where ? `${where.charAt(0).toUpperCase()}${where.slice(1)}: ` : ''}${problem.msg}`;
      }).join(' · ');
    }
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (status === 502) return 'The procurement service is unavailable. Try again shortly.';
    if (status === 403) return 'You do not have permission to do that.';
    return `The request failed (HTTP ${status}). Try again.`;
  }

  async function fetchJSON(url, options = {}) {
    let response;
    try {
      response = await fetch(url, {
        credentials: 'same-origin',
        ...options,
        headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) },
      });
    } catch (error) {
      throw new Error('Could not reach the server. Check your connection and try again.');
    }
    const text = await response.text();
    if (!response.ok) throw new Error(readableError(response.status, text));
    return text ? JSON.parse(text) : null;
  }

  function callout(kind, html) {
    return `<div class="callout ${kind}" role="${kind === 'error' ? 'alert' : 'status'}">${html}</div>`;
  }

  function emptyState(title, body, actionHtml = '') {
    return `<div class="empty"><h2>${esc(title)}</h2><p>${esc(body)}</p>${actionHtml}</div>`;
  }

  function loading() {
    return '<p class="loading" role="status">Loading…</p>';
  }

  // Mark a button as busy for the duration of an async task.
  async function withBusy(button, task) {
    if (!button) return task();
    if (button.getAttribute('aria-busy') === 'true') return undefined;
    button.setAttribute('aria-busy', 'true');
    button.disabled = true;
    try { return await task(); } finally {
      if (button.isConnected) { button.removeAttribute('aria-busy'); button.disabled = false; }
    }
  }

  // The pages render inside same-origin iframes with a fixed height. Grow or
  // shrink the frame to fit the content so there is a single scrollbar.
  function autoResizeFrame(minHeight = 420) {
    let frame = null;
    try { frame = window.frameElement; } catch (error) { frame = null; }
    if (!frame) return;
    const main = document.querySelector('main') || document.body;
    let last = 0;
    const update = () => {
      const height = Math.max(minHeight, Math.ceil(main.getBoundingClientRect().bottom + window.scrollY + 28));
      if (Math.abs(height - last) < 2) return;
      last = height;
      frame.style.height = `${height}px`;
    };
    if ('ResizeObserver' in window) new ResizeObserver(update).observe(main);
    window.addEventListener('load', update);
    update();
  }

  window.MSP = {
    ORG_NAME, STATUS, STATUS_ORDER, TERMINAL,
    esc, money, amount, icon, statusLabel, statusBadge, waitingOn, rolesOf, stepper,
    timeAgo, fullDate, timeTag, fetchJSON, readableError, callout, emptyState,
    loading, withBusy, autoResizeFrame,
  };

  document.querySelectorAll('[data-icon]').forEach((element) => { element.outerHTML = icon(element.dataset.icon); });
  autoResizeFrame();
}());
