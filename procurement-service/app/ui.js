const q = new URLSearchParams(location.search);
const wp = Number(q.get('work_package_id'));
const subject = q.get('subject') || 'Work package';
const project = Number(q.get('project_id')) || null;
let users = [];
let actor = { id: Number(q.get('user_id')) || 0, name: q.get('user_name') || 'OpenProject user' };
let requests = [];
let editingRequestId = null;

try { users = JSON.parse(q.get('users') || '[]'); } catch (error) { users = []; }
if (!users.length) users = [actor];

const $ = (id) => document.getElementById(id);
$('context').textContent = `#${wp} · ${subject}`;

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
}

function money(value) {
  return new Intl.NumberFormat(undefined, {
    style: 'currency', currency: 'NPR', maximumFractionDigits: 2,
  }).format(Number(value));
}

function showError(error) {
  $('error').innerHTML = `<div class="error">${esc(error.message || error)}</div>`;
}

function clearError() { $('error').innerHTML = ''; }

function personOptions() {
  return users.map((user) => `<option value="${user.id}">${esc(user.name)}</option>`).join('');
}

function setPeople() {
  $('reviewer').innerHTML = personOptions();
  $('approver').innerHTML = personOptions();
  const others = users.filter((user) => Number(user.id) !== Number(actor.id));
  if (others[0]) $('reviewer').value = others[0].id;
  if (others[1]) $('approver').value = others[1].id;
}

async function loadOpenProjectContext() {
  const response = await fetch(`/mahabir_procurement/context?work_package_id=${wp}`);
  if (!response.ok) throw new Error('Could not load project members from OpenProject');
  const context = await response.json();
  actor = context.actor;
  users = context.users.length ? context.users : [actor];
  setPeople();
}

async function call(path, options = {}) {
  const response = await fetch(`/mahabir_procurement/api${path}`, {
    headers: { 'Content-Type': 'application/json' }, ...options,
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

function actionsFor(request) {
  if (actor.id === request.requester_id && ['draft', 'changes_requested'].includes(request.status)) return ['edit', 'submit'];
  if (actor.id === request.reviewer_id && request.status === 'in_review') return ['review', 'request_changes', 'reject'];
  if (actor.id === request.approver_id && request.status === 'reviewed') return ['approve', 'request_changes', 'reject'];
  if (actor.id === request.approver_id && request.status === 'approved') return ['send'];
  return [];
}

function actionLabel(action, request) {
  const labels = {
    edit: 'Edit items',
    review: 'Review and forward',
    request_changes: 'Request revision',
    reject: 'Reject',
    approve: 'Approve',
    send: 'Send to procurement',
  };
  if (action === 'submit') return request.status === 'changes_requested' ? 'Resubmit for review' : 'Submit for review';
  return labels[action] || action.replaceAll('_', ' ');
}

function itemEditorRow(item = {}) {
  return `<div class="grid edit-row" style="margin-bottom:8px"><label>Description<input class="desc" required maxlength="500" value="${esc(item.description || '')}"></label><label>Quantity<input class="qty" type="number" min="0.001" step="0.001" value="${esc(item.quantity || 1)}"></label><label>Unit<input class="unit" required maxlength="50" value="${esc(item.unit || 'pcs')}"></label><label>Est. rate<input class="rate" type="number" min="0" step="0.01" value="${esc(item.estimated_rate || 0)}"></label><button type="button" class="secondary" data-action="remove_edit_item">Remove</button></div>`;
}

function editPanel(request) {
  if (editingRequestId !== request.id) return '';
  return `<div class="edit-panel" data-edit-request-id="${request.id}"><h3>Edit procurement items</h3><p class="muted">Update the requested items, save the revision, then resubmit it for review.</p><div class="edit-rows">${request.items.map(itemEditorRow).join('')}</div><button type="button" class="secondary" data-action="add_edit_item">Add item</button><label class="revision-note">Revision note<textarea class="edit-comment" placeholder="Summarize what you changed"></textarea></label><div class="actions"><button type="button" data-action="save_edit">Save revision</button><button type="button" class="secondary" data-action="cancel_edit">Cancel</button></div></div>`;
}

function render(request) {
  const required = actionsFor(request);
  const buttons = required.map((action) => `<button class="${action === 'edit' ? 'secondary' : action === 'reject' ? 'danger' : ''}" data-request-id="${request.id}" data-action="${action}">${esc(actionLabel(action, request))}</button>`).join('');
  const rows = request.items.map((item) => `<tr><td>${esc(item.description)}</td><td>${item.quantity}</td><td>${esc(item.unit)}</td><td>${money(item.estimated_rate)}</td><td>${money(item.total)}</td></tr>`).join('');
  const events = request.events.map((event) => `<div class="event"><strong>${esc(event.message)}</strong><small>${esc(event.actor_name)} · ${new Date(event.created_at).toLocaleString()}</small></div>`).join('');
  return `<section class="card ${required.length ? 'needs-attention' : ''}" data-request-card="${request.id}"><div class="request-head"><div><h2>${required.length ? '❗ ' : ''}Request PR-${request.id} <span class="pill">${esc(request.status.replaceAll('_', ' '))}</span></h2><div class="muted">Revision ${request.revision} · ${esc(request.reviewer_name)} → ${esc(request.approver_name)}</div></div><strong>${money(request.total)}</strong></div><table class="items"><thead><tr><th>Description</th><th>Qty</th><th>Unit</th><th>Rate</th><th>Total</th></tr></thead><tbody>${rows}</tbody></table>${editPanel(request)}<div class="actions">${buttons}<button class="secondary" data-request-id="${request.id}" data-action="comment">Comment</button></div><h3 style="margin-top:20px">Activity</h3><div class="timeline">${events}</div></section>`;
}

function renderRequests() {
  const count = requests.filter((request) => actionsFor(request).length).length;
  $('attention').hidden = count === 0;
  $('attention').textContent = `❗ ${count} procurement ${count === 1 ? 'request needs' : 'requests need'} your attention`;
  $('requests').innerHTML = requests.length
    ? requests.map(render).join('')
    : '<section class="card empty">No procurement requests are linked to this work package yet.</section>';
}

function addNewItem() {
  const row = document.createElement('div');
  row.className = 'grid';
  row.style.marginBottom = '8px';
  row.innerHTML = '<label>Description<input class="desc" required placeholder="e.g. Adhesive sample"></label><label>Quantity<input class="qty" type="number" min="0.001" step="0.001" value="1"></label><label>Unit<input class="unit" value="pcs"></label><label>Est. rate<input class="rate" type="number" min="0" step="0.01" value="0"></label><button class="secondary remove">Remove</button>';
  row.querySelector('.remove').onclick = () => row.remove();
  $('item-rows').append(row);
}

async function act(id, action) {
  let comment = '';
  if (['request_changes', 'reject'].includes(action)) {
    const promptLabel = action === 'request_changes' ? 'Explain what must be revised:' : 'Reason for rejection:';
    const response = prompt(promptLabel);
    if (response === null) return;
    if (!response.trim()) {
      showError('Please add a reason so the requester knows what to change.');
      return;
    }
    comment = response.trim();
  }
  try {
    clearError();
    await call(`/requests/${id}/actions/${action}`, {
      method: 'POST', body: JSON.stringify({ actor, comment }),
    });
    editingRequestId = null;
    await load();
  } catch (error) { showError(error); }
}

async function saveEdit(id, panel) {
  const inputs = [...panel.querySelectorAll('input')];
  if (inputs.some((input) => !input.reportValidity())) return;
  const items = [...panel.querySelectorAll('.edit-row')].map((row) => ({
    description: row.querySelector('.desc').value.trim(),
    quantity: row.querySelector('.qty').value,
    unit: row.querySelector('.unit').value.trim(),
    estimated_rate: row.querySelector('.rate').value,
  }));
  if (!items.length) {
    showError('A procurement request must have at least one item.');
    return;
  }
  const comment = panel.querySelector('.edit-comment').value.trim();
  try {
    clearError();
    await call(`/requests/${id}/items`, {
      method: 'PUT', body: JSON.stringify({ actor, items, comment }),
    });
    editingRequestId = null;
    await load();
  } catch (error) { showError(error); }
}

async function addComment(id) {
  const comment = prompt('Comment:');
  if (!comment?.trim()) return;
  try {
    clearError();
    await call(`/requests/${id}/comments`, {
      method: 'POST', body: JSON.stringify({ actor, comment: comment.trim() }),
    });
    await load();
  } catch (error) { showError(error); }
}

async function load() {
  try {
    clearError();
    requests = await call(`/requests?work_package_id=${wp}`);
    if (editingRequestId && !requests.some((request) => request.id === editingRequestId)) editingRequestId = null;
    renderRequests();
  } catch (error) { showError(error); }
}

setPeople();
addNewItem();
$('add-item').onclick = addNewItem;
$('new-button').onclick = () => { $('form').hidden = !$('form').hidden; };
$('save').onclick = async () => {
  try {
    const items = [...document.querySelectorAll('#item-rows .grid')].map((row) => ({
      description: row.querySelector('.desc').value,
      quantity: row.querySelector('.qty').value,
      unit: row.querySelector('.unit').value,
      estimated_rate: row.querySelector('.rate').value,
    }));
    const find = (id) => users.find((user) => Number(user.id) === Number(id));
    const payload = {
      openproject_work_package_id: wp,
      work_package_subject: subject,
      openproject_project_id: project,
      requester: actor,
      reviewer: find($('reviewer').value),
      approver: find($('approver').value),
      items,
    };
    await call('/requests', { method: 'POST', body: JSON.stringify(payload) });
    $('form').hidden = true;
    await load();
  } catch (error) { showError(error); }
};

$('requests').addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const card = button.closest('[data-request-card]');
  const id = Number(button.dataset.requestId || card?.dataset.requestCard);
  const action = button.dataset.action;

  if (action === 'edit') {
    editingRequestId = id;
    renderRequests();
    document.querySelector(`[data-edit-request-id="${id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } else if (action === 'cancel_edit') {
    editingRequestId = null;
    renderRequests();
  } else if (action === 'add_edit_item') {
    button.closest('.edit-panel').querySelector('.edit-rows').insertAdjacentHTML('beforeend', itemEditorRow());
  } else if (action === 'remove_edit_item') {
    const panel = button.closest('.edit-panel');
    if (panel.querySelectorAll('.edit-row').length === 1) showError('A procurement request must have at least one item.');
    else button.closest('.edit-row').remove();
  } else if (action === 'save_edit') {
    await saveEdit(id, button.closest('.edit-panel'));
  } else if (action === 'comment') {
    await addComment(id);
  } else {
    await act(id, action);
  }
});

loadOpenProjectContext().then(load).catch(showError);
