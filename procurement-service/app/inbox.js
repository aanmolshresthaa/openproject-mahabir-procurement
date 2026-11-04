const $ = (id) => document.getElementById(id);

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

function requiredAction(request, actor) {
  if (actor.id === request.requester_id && request.status === 'draft') return 'Submit draft';
  if (actor.id === request.requester_id && request.status === 'changes_requested') return 'Revise and resubmit';
  if (actor.id === request.reviewer_id && request.status === 'in_review') return 'Review request';
  if (actor.id === request.approver_id && request.status === 'reviewed') return 'Approve request';
  if (actor.id === request.approver_id && request.status === 'approved') return 'Send to procurement';
  return null;
}

function waitingLabel(request) {
  if (request.status === 'draft') return 'Draft with requester';
  if (request.status === 'changes_requested') return 'Waiting for requester revision';
  if (request.status === 'in_review') return 'Waiting for reviewer';
  if (request.status === 'reviewed') return 'Waiting for final approver';
  if (request.status === 'approved') return 'Waiting to be sent';
  return request.status.replaceAll('_', ' ');
}

function render(request, context, action) {
  const project = context.projects.find((item) => Number(item.id) === Number(request.openproject_project_id));
  const identifier = project?.identifier || request.openproject_project_id;
  const href = `/projects/${encodeURIComponent(identifier)}/work_packages/${request.openproject_work_package_id}/procurement`;
  const label = action || waitingLabel(request);
  const cardClass = action ? 'card' : 'card waiting';
  const titlePrefix = action ? '❗ ' : '';
  const buttonLabel = action ? `Open and ${action.toLowerCase()}` : 'Open request';
  return `<section class="${cardClass}"><div class="request-head"><div><h2>${titlePrefix}PR-${request.id}: ${esc(request.work_package_subject)}</h2><span class="pill">${esc(label)}</span></div><strong>${money(request.total)}</strong></div><div class="people">Requester: ${esc(request.requester_name)} · Reviewer: ${esc(request.reviewer_name)} · Approver: ${esc(request.approver_name)}</div><a class="button" target="_top" href="${href}">${esc(buttonLabel)}</a></section>`;
}

async function load() {
  try {
    const [contextResponse, itemsResponse] = await Promise.all([
      fetch('/mahabir_procurement/inbox_context'),
      fetch('/mahabir_procurement/action_items'),
    ]);
    if (!contextResponse.ok || !itemsResponse.ok) throw new Error('Could not load your procurement inbox');
    const context = await contextResponse.json();
    const items = await itemsResponse.json();
    const withActions = items.map((request) => ({
      request, action: requiredAction(request, context.actor),
    }));
    const actionable = withActions.filter((item) => item.action);
    const waiting = withActions.filter((item) => !item.action);

    $('identity').textContent = `Signed in as ${context.actor.name}`;
    $('count').hidden = actionable.length === 0;
    $('count').textContent = actionable.length;

    const sections = [];
    if (actionable.length) {
      sections.push(`<h2 class="section-title">Needs your action</h2>${actionable.map(({ request, action }) => render(request, context, action)).join('')}`);
    }
    if (waiting.length) {
      sections.push(`<h2 class="section-title">Waiting on someone else</h2>${waiting.map(({ request }) => render(request, context, null)).join('')}`);
    }
    $('items').innerHTML = sections.length
      ? sections.join('')
      : '<section class="card empty">You have no active procurement requests.</section>';
  } catch (error) {
    $('error').innerHTML = `<div class="error">${esc(error.message || error)}</div>`;
  }
}

load();
