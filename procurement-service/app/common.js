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

  const moneyFormat = new Intl.NumberFormat(undefined, {
    style: 'currency', currency: 'NPR', maximumFractionDigits: 2,
  });
  function money(value) {
    const number = Number(value);
    return moneyFormat.format(Number.isFinite(number) ? number : 0);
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
      { label: 'Procurement', who: 'Purchasing team' },
    ];
    const items = steps.map((item, index) => {
      let state = '';
      if (rejected) state = index < lastActive ? 'done' : index === lastActive ? 'halted' : '';
      else if (index < step) state = 'done';
      else if (index === step) state = 'current';
      const current = state === 'current' || state === 'halted' ? ' aria-current="step"' : '';
      return `<li class="${state}"${current}>${esc(item.label)}<small>${esc(item.who || '')}</small></li>`;
    }).join('');
    return `<ol class="stepper" aria-label="Approval progress">${items}</ol>`;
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
    if (status === 502) return 'The procurement service is temporarily unavailable. Please try again shortly.';
    if (status === 403) return 'You do not have permission to do that.';
    return `Something went wrong (HTTP ${status}). Please try again.`;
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

  function callout(kind, html, icon) {
    const icons = { error: '⚠', success: '✓', warning: '!', attention: '●', info: 'ℹ' };
    return `<div class="callout ${kind}" role="${kind === 'error' ? 'alert' : 'status'}"><span class="icon" aria-hidden="true">${icon || icons[kind] || 'ℹ'}</span><div>${html}</div></div>`;
  }

  function emptyState(icon, title, body, actionHtml = '') {
    return `<div class="empty"><div class="icon" aria-hidden="true">${icon}</div><h2>${esc(title)}</h2><p>${esc(body)}</p>${actionHtml}</div>`;
  }

  function skeletons(count = 2) {
    return Array.from({ length: count }, () => '<div class="skeleton" aria-hidden="true"></div>').join('');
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

  function brandHeader() {
    return `<div class="brand"><span class="brand-mark" aria-hidden="true">MS</span>${esc(ORG_NAME)} · Procurement</div>`;
  }

  window.MSP = {
    ORG_NAME, STATUS, STATUS_ORDER, TERMINAL,
    esc, money, statusLabel, statusBadge, waitingOn, rolesOf, stepper,
    timeAgo, fullDate, timeTag, fetchJSON, readableError, callout, emptyState,
    skeletons, withBusy, autoResizeFrame, brandHeader,
  };

  document.querySelectorAll('[data-brand]').forEach((element) => { element.outerHTML = brandHeader(); });
  autoResizeFrame();
}());
