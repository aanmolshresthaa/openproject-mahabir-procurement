const {
  esc, money, statusBadge, waitingOn, rolesOf, timeTag, fetchJSON, callout,
  emptyState, skeletons, withBusy,
} = window.MSP;

const $ = (id) => document.getElementById(id);
let context = null;
let entries = [];
let loaded = false;

function requiredAction(request, actor) {
  if (actor.id === request.requester_id && request.status === 'draft') return 'Submit draft';
  if (actor.id === request.requester_id && request.status === 'changes_requested') return 'Revise and resubmit';
  if (actor.id === request.reviewer_id && request.status === 'in_review') return 'Review';
  if (actor.id === request.approver_id && request.status === 'reviewed') return 'Approve';
  if (actor.id === request.approver_id && request.status === 'approved') return 'Send to procurement';
  return null;
}

function projectFor(request) {
  return context.projects.find((item) => Number(item.id) === Number(request.openproject_project_id));
}

function hrefFor(request) {
  const identifier = projectFor(request)?.identifier || request.openproject_project_id;
  return `/projects/${encodeURIComponent(identifier)}/work_packages/${request.openproject_work_package_id}/procurement?procurement_request_id=${request.id}`;
}

function render({ request, action }) {
  const href = hrefFor(request);
  const project = projectFor(request);
  const roles = rolesOf(request, context.actor.id);
  const waiting = waitingOn(request);
  const itemCount = request.items?.length || 0;
  const waitingText = !action && waiting ? `<span>Waiting on <strong>${esc(waiting.name)}</strong></span>` : '';
  return `<article class="card inbox-item ${action ? 'needs-attention' : 'waiting'}">
    <div>
      <h2><a target="_top" href="${href}">PR-${request.id} · ${esc(request.work_package_subject)}</a></h2>
      <div class="line">
        ${statusBadge(request.status)}
        ${project ? `<span>${esc(project.name)}</span>` : ''}
        ${roles.length ? `<span class="chip">You: ${esc(roles.join(' & '))}</span>` : ''}
        ${waitingText}
        <span>Updated ${timeTag(request.updated_at)}</span>
      </div>
      <div class="line"><span>${esc(request.requester_name)} → ${esc(request.reviewer_name)} → ${esc(request.approver_name)}</span></div>
    </div>
    <div class="side">
      <div class="amount"><strong>${money(request.total)}</strong><small>${itemCount} ${itemCount === 1 ? 'item' : 'items'}</small></div>
      <a class="button ${action ? '' : 'secondary'}" target="_top" href="${href}">${esc(action || 'View')}${action ? ' →' : ''}</a>
    </div>
  </article>`;
}

function filtered() {
  const search = $('search').value.trim().toLowerCase();
  const projectId = $('project-filter').value;
  return entries.filter(({ request }) => {
    if (projectId && String(request.openproject_project_id) !== projectId) return false;
    if (!search) return true;
    const text = [`pr-${request.id}`, request.work_package_subject, request.requester_name, request.reviewer_name,
      request.approver_name, projectFor(request)?.name, request.status.replaceAll('_', ' ')].join(' ').toLowerCase();
    return text.includes(search);
  });
}

function renderList() {
  const visible = filtered();
  const actionable = visible.filter((entry) => entry.action);
  const waiting = visible.filter((entry) => !entry.action);

  if (!entries.length) {
    $('items').innerHTML = `<section class="card">${emptyState('✓', 'You are all caught up',
      'Nothing is waiting for you. Requests you raise, review or approve will appear here while they are in progress.')}</section>`;
    return;
  }
  if (!visible.length) {
    $('items').innerHTML = `<section class="card">${emptyState('⌕', 'No matching requests', 'Try a different search or project.',
      '<button type="button" class="secondary" data-action="clear">Clear filters</button>')}</section>`;
    return;
  }

  const sections = [];
  if (actionable.length) {
    sections.push(`<h2 class="section-title">Needs your action <span class="count-badge">${actionable.length}</span></h2>${actionable.map(render).join('')}`);
  } else {
    sections.push(`<h2 class="section-title">Needs your action</h2>${callout('success', 'Nothing needs your action right now.')}`);
  }
  if (waiting.length) {
    sections.push(`<h2 class="section-title">Waiting on others <span class="chip">${waiting.length}</span></h2>${waiting.map(render).join('')}`);
  }
  $('items').innerHTML = sections.join('');
}

function renderSummary() {
  const actionable = entries.filter((entry) => entry.action);
  const waiting = entries.filter((entry) => !entry.action);
  const total = (list) => list.reduce((sum, { request }) => sum + Number(request.total), 0);
  $('identity').textContent = `Signed in as ${context.actor.name}`;
  $('action-count').textContent = actionable.length;
  $('action-value').textContent = actionable.length ? `${money(total(actionable))} estimated` : 'All clear';
  $('tile-action').classList.toggle('accent', actionable.length > 0);
  $('waiting-count').textContent = waiting.length;
  $('waiting-value').textContent = waiting.length ? `${money(total(waiting))} estimated` : '\u00a0';
  $('refreshed').textContent = new Date().toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

  const projectIds = new Set(entries.map(({ request }) => String(request.openproject_project_id)));
  const projects = context.projects.filter((item) => projectIds.has(String(item.id)));
  const current = $('project-filter').value;
  $('project-filter').innerHTML = `<option value="">All projects</option>${projects.map((item) => `<option value="${item.id}">${esc(item.name)}</option>`).join('')}`;
  $('project-filter').value = projects.some((item) => String(item.id) === current) ? current : '';
  $('project-filter').hidden = projects.length < 2;
  $('toolbar').hidden = entries.length < 4 && projects.length < 2;
}

async function load() {
  if (!loaded) $('items').innerHTML = skeletons(3);
  try {
    const [nextContext, items] = await Promise.all([
      fetchJSON('/mahavir_procurement/inbox_context'),
      fetchJSON('/mahavir_procurement/action_items'),
    ]);
    context = nextContext;
    entries = items
      .map((request) => ({ request, action: requiredAction(request, context.actor) }))
      .sort((a, b) => new Date(b.request.updated_at) - new Date(a.request.updated_at));
    loaded = true;
    $('error').innerHTML = '';
    renderSummary();
    renderList();
  } catch (error) {
    if (!loaded) $('items').innerHTML = '';
    $('error').innerHTML = `<div class="notice">${callout('error', `Could not load your procurement requests. ${esc(error.message)}`)}</div>`;
  }
}

$('search').addEventListener('input', renderList);
$('project-filter').addEventListener('change', renderList);
$('refresh').addEventListener('click', (event) => withBusy(event.currentTarget, load));
$('items').addEventListener('click', (event) => {
  if (!event.target.closest('[data-action="clear"]')) return;
  $('search').value = '';
  $('project-filter').value = '';
  renderList();
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && loaded) load();
});
setInterval(() => { if (document.visibilityState === 'visible') load(); }, 60000);

load();
