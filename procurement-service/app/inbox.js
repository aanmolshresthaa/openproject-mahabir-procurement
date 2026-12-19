const {
  esc, money, statusBadge, waitingOn, rolesOf, timeTag, fetchJSON, callout,
  emptyState, loading, withBusy,
} = window.MSP;

const $ = (id) => document.getElementById(id);
let context = null;
let entries = [];
let loaded = false;

function requiredAction(request, actor) {
  if (actor.id === request.requester_id && request.status === 'draft') return 'Submit';
  if (actor.id === request.requester_id && request.status === 'changes_requested') return 'Revise';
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
  const mine = Number(request.requester_id) === Number(context.actor.id);
  const meta = [
    project ? esc(project.name) : '',
    mine ? 'Raised by you' : `Raised by ${esc(request.requester_name)}`,
    roles.filter((role) => role !== 'requester').length ? `You are ${esc(roles.filter((role) => role !== 'requester').join(' and '))}` : '',
    `Updated ${timeTag(request.updated_at)}`,
  ].filter(Boolean).join(' · ');
  return `<article class="inbox-item ${action ? 'needs-attention' : 'waiting'}">
    <div class="main">
      <h3><a target="_top" href="${href}"><span class="ref">PR-${request.id}</span>${esc(request.work_package_subject)}</a></h3>
      <div class="line">${meta}</div>
    </div>
    <div class="state">${statusBadge(request.status)}${!action && waiting ? `<div class="line">Waiting on ${esc(waiting.name)}</div>` : ''}</div>
    <div class="amount num"><strong>${money(request.total)}</strong><small>${itemCount} ${itemCount === 1 ? 'item' : 'items'}</small></div>
    <div class="go"><a class="button small ${action ? '' : 'secondary'}" target="_top" href="${href}">${esc(action || 'Open')}</a></div>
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
    $('items').innerHTML = `<section class="list">${emptyState('No open requests',
      'Requests you raise, review or approve are listed here while they are in progress.')}</section>`;
    return;
  }
  if (!visible.length) {
    $('items').innerHTML = `<section class="list">${emptyState('No matching requests', 'Change the search or project filter.',
      '<button type="button" class="secondary" data-action="clear">Clear filters</button>')}</section>`;
    return;
  }

  const total = (list) => money(list.reduce((sum, { request }) => sum + Number(request.total), 0));
  const section = (title, list, emptyText) => `<h2 class="section-title">${title} <span>${list.length}${list.length ? ` · ${total(list)}` : ''}</span></h2>
    <div class="list">${list.length ? list.map(render).join('') : `<div class="empty">${emptyText}</div>`}</div>`;
  const sections = [section('Needs your action', actionable, 'Nothing needs your action.')];
  if (waiting.length) sections.push(section('Waiting on others', waiting, ''));
  $('items').innerHTML = sections.join('');
}

function renderSummary() {
  $('identity').textContent = context.actor.name;
  $('refreshed').textContent = `Updated ${new Date().toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;

  const projectIds = new Set(entries.map(({ request }) => String(request.openproject_project_id)));
  const projects = context.projects.filter((item) => projectIds.has(String(item.id)));
  const current = $('project-filter').value;
  $('project-filter').innerHTML = `<option value="">All projects</option>${projects.map((item) => `<option value="${item.id}">${esc(item.name)}</option>`).join('')}`;
  $('project-filter').value = projects.some((item) => String(item.id) === current) ? current : '';
  $('project-filter').hidden = projects.length < 2;
  $('toolbar').hidden = entries.length < 4 && projects.length < 2;
}

async function load() {
  if (!loaded) $('items').innerHTML = loading();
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
    $('error').innerHTML = `<div class="notice">${callout('error', `Could not load requests. ${esc(error.message)}`)}</div>`;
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
