const {
  esc, money, amount, icon, statusBadge, waitingOn, stepper, timeTag, fullDate, fetchJSON,
  callout, emptyState, loading, withBusy,
} = window.MSP;

const q = new URLSearchParams(location.search);
const wp = Number(q.get('work_package_id'));
const subject = q.get('subject') || 'Work package';
const project = Number(q.get('project_id')) || null;
let users = [];
let actor = { id: Number(q.get('user_id')) || 0, name: q.get('user_name') || 'OpenProject user' };
let requests = [];
let loaded = false;

// UI state that survives re-renders.
let editingRequestId = null;
let composer = null; // { id, action }
let flash = null; // { id, kind, html }
const openActivity = new Set();
let highlightId = highlightFromUrl();

try { users = JSON.parse(q.get('users') || '[]'); } catch (error) { users = []; }
if (!users.length) users = [actor];

const $ = (id) => document.getElementById(id);
$('context').textContent = `#${wp} · ${subject}`;

function highlightFromUrl() {
  let value = q.get('procurement_request_id');
  if (!value) {
    try { value = new URLSearchParams(window.top.location.search).get('procurement_request_id'); } catch (error) { value = null; }
  }
  return Number(value) || null;
}

function showNotice(html) { $('notice').innerHTML = html; }
function showError(error) {
  showNotice(callout('error', esc(error?.message || error)));
  $('notice').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}
function clearNotice() { $('notice').innerHTML = ''; }

// ---------- People ----------

function personOptions() {
  return users.map((user) => `<option value="${user.id}">${esc(user.name)}${Number(user.id) === Number(actor.id) ? ' (you)' : ''}</option>`).join('');
}

function setPeople() {
  const reviewer = $('reviewer').value;
  const approver = $('approver').value;
  $('reviewer').innerHTML = personOptions();
  $('approver').innerHTML = personOptions();
  const others = users.filter((user) => Number(user.id) !== Number(actor.id));
  const has = (id) => users.some((user) => String(user.id) === String(id));
  $('reviewer').value = has(reviewer) ? reviewer : (others[0]?.id ?? users[0]?.id);
  $('approver').value = has(approver) ? approver : (others[1]?.id ?? others[0]?.id ?? users[0]?.id);
  checkRoute();
}

function checkRoute() {
  const reviewer = Number($('reviewer').value);
  const approver = Number($('approver').value);
  const warnings = [];
  if (reviewer && reviewer === approver) warnings.push('Reviewer and final approver are the same person.');
  if (reviewer === Number(actor.id) || approver === Number(actor.id)) warnings.push('You are on the approval route for your own request.');
  $('route-warning').hidden = !warnings.length;
  $('route-warning').textContent = warnings.join(' ');
}

const findUser = (id) => users.find((user) => Number(user.id) === Number(id));

async function loadOpenProjectContext() {
  const context = await fetchJSON(`/mahavir_procurement/context?work_package_id=${wp}`);
  actor = context.actor;
  users = context.users.length ? context.users : [actor];
  setPeople();
}

function call(path, options = {}) {
  return fetchJSON(`/mahavir_procurement/api${path}`, options);
}

// ---------- Line-item editor (shared by "new" and "edit") ----------

function itemRow(item = {}) {
  const quantity = item.quantity ?? 1;
  const rate = item.estimated_rate ?? '';
  return `<div class="item-row">
    <label><span class="row-label">Description</span><input class="desc" required maxlength="500" placeholder="Item description" value="${esc(item.description || '')}" aria-label="Item description"></label>
    <label><span class="row-label">Quantity</span><input class="qty num" type="number" required min="0.001" step="any" inputmode="decimal" value="${esc(quantity)}" aria-label="Quantity"></label>
    <label><span class="row-label">Unit</span><input class="unit" required maxlength="50" list="unit-options" value="${esc(item.unit || 'pcs')}" aria-label="Unit"></label>
    <label><span class="row-label">Rate (NPR)</span><input class="rate num" type="number" required min="0" step="0.01" inputmode="decimal" placeholder="0.00" value="${esc(rate)}" aria-label="Estimated rate"></label>
    <div class="line-total num" aria-label="Amount">${amount(Number(quantity) * Number(rate || 0))}</div>
    <button type="button" class="ghost icon-only" data-item-action="remove" aria-label="Remove item" title="Remove item">${icon('x')}</button>
  </div>`;
}

function itemEditor(items) {
  const rows = (items.length ? items : [{}]).map(itemRow).join('');
  return `<div class="item-editor">
    <div class="item-row head" aria-hidden="true"><span>Description</span><span class="num">Quantity</span><span>Unit</span><span class="num">Rate (NPR)</span><span class="num">Amount (NPR)</span><span></span></div>
    <div class="item-rows">${rows}</div>
    <div class="editor-footer">
      <button type="button" class="secondary small" data-item-action="add">Add item</button>
      <div class="grand-total">Estimated total <strong class="editor-total">${money(sumItems(items))}</strong></div>
    </div>
  </div>`;
}

function sumItems(items) {
  return items.reduce((sum, item) => sum + Number(item.quantity || 0) * Number(item.estimated_rate || 0), 0);
}

function updateEditorTotals(editor) {
  let total = 0;
  editor.querySelectorAll('.item-rows .item-row').forEach((row) => {
    const line = Number(row.querySelector('.qty').value || 0) * Number(row.querySelector('.rate').value || 0);
    total += line;
    row.querySelector('.line-total').textContent = amount(line);
  });
  editor.querySelector('.editor-total').textContent = money(total);
}

function readItems(editor) {
  const inputs = [...editor.querySelectorAll('.item-rows input')];
  for (const input of inputs) {
    if (!input.value.trim() && input.classList.contains('rate')) input.value = '0';
    if (!input.reportValidity()) return null;
  }
  return [...editor.querySelectorAll('.item-rows .item-row')].map((row) => ({
    description: row.querySelector('.desc').value.trim(),
    quantity: row.querySelector('.qty').value,
    unit: row.querySelector('.unit').value.trim(),
    estimated_rate: row.querySelector('.rate').value || '0',
  }));
}

document.addEventListener('input', (event) => {
  const editor = event.target.closest('.item-editor');
  if (editor) updateEditorTotals(editor);
});

document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-item-action]');
  if (!button) return;
  const editor = button.closest('.item-editor');
  const rows = editor.querySelector('.item-rows');
  if (button.dataset.itemAction === 'add') {
    rows.insertAdjacentHTML('beforeend', itemRow());
    rows.lastElementChild.querySelector('.desc').focus();
  } else if (rows.children.length === 1) {
    showError('A request needs at least one item.');
  } else {
    button.closest('.item-row').remove();
  }
  updateEditorTotals(editor);
});

// ---------- Workflow ----------

function actionsFor(request) {
  if (actor.id === request.requester_id && ['draft', 'changes_requested'].includes(request.status)) return ['submit', 'edit'];
  if (actor.id === request.reviewer_id && request.status === 'in_review') return ['review', 'request_changes', 'reject'];
  if (actor.id === request.approver_id && request.status === 'reviewed') return ['approve', 'request_changes', 'reject'];
  if (actor.id === request.approver_id && request.status === 'approved') return ['send'];
  return [];
}

function actionLabel(action, request) {
  const labels = {
    edit: 'Edit items',
    review: 'Forward for approval',
    request_changes: 'Request revision',
    reject: 'Reject',
    approve: 'Approve',
    send: 'Send to procurement',
  };
  if (action === 'submit') return request.status === 'changes_requested' ? 'Resubmit for review' : 'Submit for review';
  return labels[action] || action.replaceAll('_', ' ');
}

function actionClass(action) {
  if (action === 'edit') return 'secondary';
  if (action === 'request_changes') return 'secondary';
  if (action === 'reject') return 'danger-outline';
  return '';
}

const COMPOSERS = {
  request_changes: {
    title: 'Request revision',
    help: 'The requester is emailed your note and can edit and resubmit.',
    placeholder: 'What needs to change',
    confirm: 'Request revision', className: '', required: true,
  },
  reject: {
    title: 'Reject request',
    help: 'This closes the request. The requester is emailed your reason.',
    placeholder: 'Reason',
    confirm: 'Reject request', className: 'danger', required: true,
  },
  comment: {
    title: 'Comment',
    help: '',
    placeholder: 'Visible to everyone on this request',
    confirm: 'Add comment', className: '', required: true,
  },
  send: {
    title: 'Send to procurement',
    help: 'Emails the approved request to the procurement team. This cannot be undone.',
    confirm: 'Send to procurement', className: '', required: false,
  },
};

function latestEvent(request, types) {
  return (request.events || []).find((event) => types.includes(event.event_type));
}

function reasonFrom(event) {
  if (!event) return '';
  const index = event.message.indexOf(': ');
  return index > 0 ? event.message.slice(index + 2) : '';
}

// One line under the items saying where the request stands and what, if
// anything, the current user has to do.
function guidance(request, actions) {
  const reviewer = esc(request.reviewer_name);
  const approver = esc(request.approver_name);
  const quote = (event) => (reasonFrom(event) ? ` <q>${esc(reasonFrom(event))}</q>` : '');
  const line = (html, tone = '') => `<div class="next-step ${tone}">${html}</div>`;
  if (actions.length) {
    const revision = latestEvent(request, ['request_changes']);
    const messages = {
      draft: `<strong>Draft.</strong> Submit to ${reviewer} for review.`,
      changes_requested: `<strong>Revision requested${revision ? ` by ${esc(revision.actor_name)}` : ''}.</strong>${quote(revision)}`,
      in_review: `<strong>Your review is needed.</strong> Next: ${approver} for final approval.`,
      reviewed: `<strong>Your approval is needed.</strong> Reviewed by ${reviewer}.`,
      approved: '<strong>Approved.</strong> Not yet sent to procurement.',
    };
    return line(messages[request.status] || '<strong>Your action is needed.</strong>');
  }
  if (request.status === 'rejected') {
    const event = latestEvent(request, ['reject']);
    return line(`<strong>Rejected${event ? ` by ${esc(event.actor_name)}` : ''}.</strong>${quote(event)}`, 'rejected');
  }
  if (request.status === 'sent_to_procurement') {
    const event = latestEvent(request, ['send']);
    return line(`Sent to procurement${event ? ` on ${esc(fullDate(event.created_at))}` : ''}.`);
  }
  const waiting = waitingOn(request);
  return line(waiting ? `Waiting on ${esc(waiting.name)} (${waiting.role}).` : '');
}

// ---------- Rendering ----------

function itemsTable(request) {
  const rows = request.items.map((item, index) => `<tr><td class="idx">${index + 1}</td><td>${esc(item.description)}</td><td class="num">${esc(Number(item.quantity))}</td><td>${esc(item.unit)}</td><td class="num">${amount(item.estimated_rate)}</td><td class="num">${amount(item.total)}</td></tr>`).join('');
  return `<div class="items-wrap"><table class="items"><thead><tr><th class="idx"><span class="visually-hidden">Line</span></th><th>Description</th><th class="num">Qty</th><th>Unit</th><th class="num">Rate (NPR)</th><th class="num">Amount (NPR)</th></tr></thead><tbody>${rows}</tbody><tfoot><tr><td></td><td colspan="4">Estimated total</td><td class="num">${amount(request.total)}</td></tr></tfoot></table></div>`;
}

function editPanel(request) {
  if (editingRequestId !== request.id) return '';
  return `<div class="panel" data-edit-panel>
    <h3>Edit items</h3>
    ${itemEditor(request.items)}
    <label style="margin-top:12px">Note on changes <span class="muted" style="font-weight:400">(optional)</span><textarea class="edit-comment"></textarea></label>
    <div class="actions"><button type="button" data-action="save_edit">Save changes</button><button type="button" class="secondary" data-action="cancel_panel">Cancel</button></div>
  </div>`;
}

function composerPanel(request) {
  if (!composer || composer.id !== request.id) return '';
  const config = COMPOSERS[composer.action];
  const field = config.placeholder
    ? `<textarea class="composer-text" ${config.required ? 'required' : ''} placeholder="${esc(config.placeholder)}" aria-label="${esc(config.title)}"></textarea>` : '';
  return `<div class="panel" data-composer>
    <h3>${esc(config.title)}</h3>
    ${config.help ? `<p>${esc(config.help)}</p>` : ''}
    ${field}
    <div class="actions"><button type="button" class="${config.className}" data-action="confirm_composer">${esc(config.confirm)}</button><button type="button" class="secondary" data-action="cancel_panel">Cancel</button></div>
  </div>`;
}

function eventItem(event) {
  const isComment = event.event_type === 'comment';
  const index = event.message.indexOf(': ');
  const splittable = !isComment && event.event_type !== 'send' && index > 0;
  const title = isComment ? 'Comment' : esc(splittable ? event.message.slice(0, index) : event.message);
  const body = isComment ? event.message : splittable ? event.message.slice(index + 2) : '';
  return `<li class="e-${esc(event.event_type)}"><time class="when" datetime="${esc(event.created_at)}">${esc(fullDate(event.created_at))}</time><div class="what"><strong>${title}</strong> <span class="muted">· ${esc(event.actor_name)}</span>${body ? `<div class="comment-body">${esc(body)}</div>` : ''}</div></li>`;
}

function activity(request) {
  const events = request.events || [];
  if (!events.length) return '';
  const open = openActivity.has(request.id) ? ' open' : '';
  const last = events[0].event_type === 'comment' ? `${events[0].actor_name} commented` : events[0].message.split(': ')[0];
  return `<details class="activity" data-activity="${request.id}"${open}>
    <summary><strong>Activity</strong><span>${events.length}</span><span class="last">· ${esc(last)}, ${timeTag(events[0].created_at)}</span></summary>
    <ol class="timeline">${events.map(eventItem).join('')}</ol>
  </details>`;
}

function render(request) {
  const actions = actionsFor(request);
  const busyPanel = editingRequestId === request.id || composer?.id === request.id;
  const buttons = busyPanel ? '' : [...actions].reverse().map((action) => `<button type="button" class="${actionClass(action)}" data-action="${action}">${esc(actionLabel(action, request))}</button>`).join('');
  const commentButton = busyPanel ? '' : '<button type="button" class="ghost" data-action="comment">Comment</button>';
  const cardFlash = flash && flash.id === request.id ? callout(flash.kind, flash.html) : '';
  const classes = ['card', actions.length ? 'needs-attention' : '', highlightId === request.id ? 'highlight' : ''].filter(Boolean).join(' ');
  return `<article class="${classes}" data-request-card="${request.id}" id="request-${request.id}" aria-labelledby="request-title-${request.id}">
    <div class="card-body">
      <div class="request-head">
        <div>
          <div class="request-title"><h2 id="request-title-${request.id}">PR-${request.id}</h2>${statusBadge(request.status)}${request.revision > 1 ? `<span class="muted small">Revision ${request.revision}</span>` : ''}</div>
          <div class="request-meta">${esc(request.requester_name)} · updated ${timeTag(request.updated_at)}</div>
        </div>
        <div class="request-total"><span>Estimated total</span><strong>${money(request.total)}</strong></div>
      </div>
      ${stepper(request)}
      ${cardFlash}
      ${editingRequestId === request.id ? '' : itemsTable(request)}
    </div>
    ${editPanel(request)}
    ${composerPanel(request)}
    <div class="card-foot">${guidance(request, actions)}<div class="actions">${commentButton}${buttons}</div></div>
    ${activity(request)}
  </article>`;
}

function sortRequests(list) {
  return [...list].sort((a, b) => (actionsFor(b).length > 0) - (actionsFor(a).length > 0) || b.id - a.id);
}

function renderRequests() {
  if (!requests.length) {
    $('requests').innerHTML = `<section class="card">${emptyState('No procurement requests',
      'Requests raised on this work package go to a reviewer and a final approver, then to the procurement team.',
      '<button type="button" class="secondary" data-action="open_form">New request</button>')}</section>`;
    return;
  }
  $('requests').innerHTML = sortRequests(requests).map(render).join('');
}

// ---------- New request form ----------

function openForm() {
  $('form').hidden = false;
  $('new-button').setAttribute('aria-expanded', 'true');
  $('form').querySelector('.desc')?.focus();
  $('form').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function closeForm() {
  $('form').hidden = true;
  $('new-button').setAttribute('aria-expanded', 'false');
  $('new-items').innerHTML = itemEditor([]);
}

async function createRequest() {
  const items = readItems($('new-items'));
  if (!items) return;
  const reviewer = findUser($('reviewer').value);
  const approver = findUser($('approver').value);
  if (!reviewer || !approver) {
    showError('Choose a reviewer and a final approver.');
    return;
  }
  clearNotice();
  const created = await call('/requests', {
    method: 'POST',
    body: JSON.stringify({
      openproject_work_package_id: wp,
      work_package_subject: subject,
      openproject_project_id: project,
      requester: actor,
      reviewer,
      approver,
      items,
    }),
  });
  closeForm();
  flash = { id: created.id, kind: 'success', html: `<strong>Draft PR-${created.id} saved.</strong> Not yet submitted.` };
  highlightId = created.id;
  await load();
  document.getElementById(`request-${created.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

// ---------- Actions ----------

function successMessage(action, request) {
  const messages = {
    submit: `<strong>Submitted.</strong> ${esc(request.reviewer_name)} has been emailed.`,
    review: `<strong>Forwarded.</strong> ${esc(request.approver_name)} has been emailed.`,
    approve: '<strong>Approved.</strong>',
    send: '<strong>Sent.</strong> The procurement team has been emailed.',
    request_changes: `<strong>Revision requested.</strong> ${esc(request.requester_name)} has been emailed.`,
    reject: `<strong>Rejected.</strong> ${esc(request.requester_name)} has been emailed.`,
    comment: 'Comment added.',
    save_edit: '<strong>Changes saved.</strong> Not yet submitted.',
  };
  return messages[action] || 'Done.';
}

async function runAction(id, action, comment = '') {
  clearNotice();
  const updated = await call(`/requests/${id}/actions/${action}`, {
    method: 'POST', body: JSON.stringify({ actor, comment }),
  });
  finish(id, action, updated);
}

async function confirmComposer(id, panel) {
  const textarea = panel.querySelector('.composer-text');
  const text = textarea ? textarea.value.trim() : '';
  if (textarea && COMPOSERS[composer.action].required && !text) {
    textarea.setCustomValidity('This cannot be empty.');
    textarea.reportValidity();
    textarea.addEventListener('input', () => textarea.setCustomValidity(''), { once: true });
    return;
  }
  const action = composer.action;
  if (action === 'comment') {
    clearNotice();
    const updated = await call(`/requests/${id}/comments`, {
      method: 'POST', body: JSON.stringify({ actor, comment: text }),
    });
    openActivity.add(id);
    finish(id, action, updated);
  } else {
    await runAction(id, action, text);
  }
}

async function saveEdit(id, panel) {
  const items = readItems(panel.querySelector('.item-editor'));
  if (!items) return;
  clearNotice();
  const updated = await call(`/requests/${id}/items`, {
    method: 'PUT',
    body: JSON.stringify({ actor, items, comment: panel.querySelector('.edit-comment').value.trim() }),
  });
  finish(id, 'save_edit', updated);
}

function finish(id, action, updated) {
  editingRequestId = null;
  composer = null;
  if (updated) requests = requests.map((request) => (request.id === id ? updated : request));
  flash = { id, kind: 'success', html: successMessage(action, updated || {}) };
  highlightId = null;
  renderRequests();
  document.getElementById(`request-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function load({ quiet = false } = {}) {
  if (!loaded && !quiet) $('requests').innerHTML = loading();
  try {
    requests = await call(`/requests?work_package_id=${wp}`);
    loaded = true;
    if (editingRequestId && !requests.some((request) => request.id === editingRequestId)) editingRequestId = null;
    renderRequests();
    if (highlightId) {
      const card = document.getElementById(`request-${highlightId}`);
      if (card) setTimeout(() => card.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
    }
  } catch (error) {
    if (!loaded) $('requests').innerHTML = '';
    showNotice(callout('error', `${esc(error.message)} <button type="button" class="secondary small" data-action="retry" style="margin-left:8px">Retry</button>`));
  }
}

// ---------- Wiring ----------

$('new-items').innerHTML = itemEditor([]);
setPeople();
$('reviewer').addEventListener('change', checkRoute);
$('approver').addEventListener('change', checkRoute);
$('new-button').addEventListener('click', () => ($('form').hidden ? openForm() : closeForm()));
$('close-form').addEventListener('click', closeForm);
$('cancel-form').addEventListener('click', closeForm);
$('form').addEventListener('submit', (event) => {
  event.preventDefault();
  withBusy($('save'), createRequest).catch(showError);
});
$('form').addEventListener('keydown', (event) => {
  if (event.key === 'Escape') closeForm();
});

document.addEventListener('toggle', (event) => {
  const details = event.target;
  if (!details.matches?.('details[data-activity]')) return;
  const id = Number(details.dataset.activity);
  if (details.open) openActivity.add(id); else openActivity.delete(id);
}, true);

$('notice').addEventListener('click', (event) => {
  if (event.target.closest('[data-action="retry"]')) { clearNotice(); loadOpenProjectContext().catch(() => {}).finally(load); }
});

$('requests').addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const action = button.dataset.action;
  if (action === 'open_form') { openForm(); return; }
  const card = button.closest('[data-request-card]');
  const id = Number(card?.dataset.requestCard);
  if (!id) return;
  const request = requests.find((item) => item.id === id);
  if (flash?.id === id) flash = null;

  const focusPanel = (selector) => {
    const panel = document.querySelector(`#request-${id} ${selector}`);
    panel?.querySelector('textarea, input')?.focus();
    panel?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  try {
    if (action === 'edit') {
      editingRequestId = id; composer = null; renderRequests(); focusPanel('[data-edit-panel]');
    } else if (action in COMPOSERS) {
      composer = { id, action }; editingRequestId = null; renderRequests(); focusPanel('[data-composer]');
    } else if (action === 'cancel_panel') {
      editingRequestId = null; composer = null; renderRequests();
    } else if (action === 'save_edit') {
      await withBusy(button, () => saveEdit(id, button.closest('[data-edit-panel]')));
    } else if (action === 'confirm_composer') {
      await withBusy(button, () => confirmComposer(id, button.closest('[data-composer]')));
    } else if (request) {
      await withBusy(button, () => runAction(id, action));
    }
  } catch (error) {
    showError(error);
  }
});

$('requests').addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && (composer || editingRequestId)) {
    editingRequestId = null; composer = null; renderRequests();
  }
});

// Pick up changes made by other people when the user comes back to the tab.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && loaded && !composer && !editingRequestId && $('form').hidden) load({ quiet: true });
});

loadOpenProjectContext().catch(showError).finally(load);
