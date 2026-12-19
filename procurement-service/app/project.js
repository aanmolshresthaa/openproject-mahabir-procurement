const {
  esc, money, statusBadge, statusLabel, waitingOn, timeTag, fullDate, fetchJSON,
  callout, emptyState, skeletons, STATUS_ORDER, TERMINAL,
} = window.MSP;

const pathMatch = location.pathname.match(/^\/projects\/([^/]+)\/procurements\/frame$/);
const projectIdentifier = pathMatch ? decodeURIComponent(pathMatch[1]) : '';
const $ = (id) => document.getElementById(id);

let requests = [];
let projectName = '';
let statusFilter = '';
let sort = { key: 'updated', dir: 'desc' };

const COLUMNS = [
  { key: 'id', label: 'Request', value: (r) => r.id },
  { key: 'wp', label: 'Work package', value: (r) => r.work_package_subject.toLowerCase() },
  { key: 'status', label: 'Status', value: (r) => STATUS_ORDER.indexOf(r.status) },
  { key: 'requester', label: 'Requester', value: (r) => r.requester_name.toLowerCase() },
  { key: 'waiting', label: 'Waiting on', value: (r) => (waitingOn(r)?.name || '~').toLowerCase() },
  { key: 'total', label: 'Est. total', value: (r) => Number(r.total), num: true },
  { key: 'updated', label: 'Updated', value: (r) => new Date(r.updated_at).getTime(), num: true },
];

function wpHref(request) {
  return `/projects/${encodeURIComponent(projectIdentifier)}/work_packages/${request.openproject_work_package_id}/procurement?procurement_request_id=${request.id}`;
}

function matchesSearch(request, search) {
  if (!search) return true;
  const text = [`pr-${request.id}`, `#${request.openproject_work_package_id}`, request.work_package_subject,
    request.requester_name, request.reviewer_name, request.approver_name, statusLabel(request.status)].join(' ').toLowerCase();
  return text.includes(search);
}

function visibleRequests() {
  const search = $('search').value.trim().toLowerCase();
  const column = COLUMNS.find((item) => item.key === sort.key) || COLUMNS[0];
  const direction = sort.dir === 'asc' ? 1 : -1;
  return requests
    .filter((request) => (!statusFilter || request.status === statusFilter) && matchesSearch(request, search))
    .sort((a, b) => {
      const left = column.value(a);
      const right = column.value(b);
      return (left > right ? 1 : left < right ? -1 : 0) * direction || (b.id - a.id);
    });
}

function renderChips() {
  const search = $('search').value.trim().toLowerCase();
  const searched = requests.filter((request) => matchesSearch(request, search));
  const counts = searched.reduce((acc, request) => ({ ...acc, [request.status]: (acc[request.status] || 0) + 1 }), {});
  const chip = (value, label, count) => `<button type="button" class="filter-chip" data-status="${value}" aria-pressed="${statusFilter === value}">${esc(label)}<span class="n">${count}</span></button>`;
  const present = STATUS_ORDER.filter((status) => counts[status] || status === statusFilter);
  $('status-chips').innerHTML = chip('', 'All', searched.length) + present.map((status) => chip(status, statusLabel(status), counts[status] || 0)).join('');
}

function headerCell(column) {
  const active = sort.key === column.key;
  const ariaSort = active ? ` aria-sort="${sort.dir === 'asc' ? 'ascending' : 'descending'}"` : '';
  const arrow = active ? (sort.dir === 'asc' ? '▲' : '▼') : '↕';
  return `<th class="${column.num ? 'num' : ''}"${ariaSort}><button type="button" data-sort="${column.key}">${esc(column.label)} <span class="arrow" aria-hidden="true">${arrow}</span></button></th>`;
}

function renderTable() {
  renderChips();
  const rows = visibleRequests();
  $('result-count').textContent = requests.length ? `Showing ${rows.length} of ${requests.length}` : '';

  if (!requests.length) {
    $('table').innerHTML = emptyState('📦', 'No procurement requests yet',
      'Requests are raised from the Procurement tab of any work package in this project.');
    return;
  }
  if (!rows.length) {
    $('table').innerHTML = emptyState('⌕', 'No requests match these filters', 'Try a different search or status.',
      '<button type="button" class="secondary" data-action="clear">Clear filters</button>');
    return;
  }

  const body = rows.map((request) => {
    const waiting = waitingOn(request);
    return `<tr>
      <td><a class="wp-link" target="_top" href="${wpHref(request)}">PR-${request.id}</a>${request.revision > 1 ? `<div class="subtle" style="font-size:12px">Rev. ${request.revision}</div>` : ''}</td>
      <td><a class="wp-link" target="_top" href="${wpHref(request)}">${esc(request.work_package_subject)}</a><div class="subtle" style="font-size:12px">#${request.openproject_work_package_id} · ${request.items.length} ${request.items.length === 1 ? 'item' : 'items'}</div></td>
      <td>${statusBadge(request.status)}</td>
      <td>${esc(request.requester_name)}</td>
      <td>${waiting ? `${esc(waiting.name)}<div class="subtle" style="font-size:12px">${esc(waiting.role)}</div>` : '<span class="subtle">—</span>'}</td>
      <td class="num"><strong>${money(request.total)}</strong></td>
      <td class="num">${timeTag(request.updated_at)}</td>
    </tr>`;
  }).join('');
  const shownTotal = rows.reduce((sum, request) => sum + Number(request.total), 0);
  $('table').innerHTML = `<div class="table-wrap"><table class="data">
    <thead><tr>${COLUMNS.map(headerCell).join('')}</tr></thead>
    <tbody>${body}</tbody>
    <tfoot><tr><td colspan="5" style="padding:11px 12px;font-weight:650;border-top:1px solid var(--border)">Total of shown requests</td><td class="num" style="padding:11px 12px;font-weight:700;border-top:1px solid var(--border)">${money(shownTotal)}</td><td style="border-top:1px solid var(--border)"></td></tr></tfoot>
  </table></div>`;
}

function renderSummary() {
  const sum = (list) => list.reduce((total, request) => total + Number(request.total), 0);
  const active = requests.filter((request) => !TERMINAL.has(request.status));
  const awaitingApproval = requests.filter((request) => ['in_review', 'reviewed'].includes(request.status)).length;
  const sent = requests.filter((request) => request.status === 'sent_to_procurement').length;
  $('project-name').textContent = projectName;
  $('request-count').textContent = requests.length;
  $('request-sub').textContent = sent ? `${sent} sent to procurement` : '\u00a0';
  $('active-count').textContent = active.length;
  $('active-sub').textContent = awaitingApproval ? `${awaitingApproval} awaiting review or approval` : '\u00a0';
  $('requested-total').textContent = money(sum(requests.filter((request) => request.status !== 'rejected')));
  $('approved-total').textContent = money(sum(requests.filter((request) => ['approved', 'sent_to_procurement'].includes(request.status))));
  $('export').disabled = !requests.length;
}

function exportCsv() {
  const cell = (value) => `"${String(value ?? '').replaceAll('"', '""')}"`;
  const header = ['Request', 'Work package ID', 'Work package', 'Status', 'Revision', 'Requester', 'Reviewer', 'Final approver', 'Waiting on', 'Items', 'Estimated total (NPR)', 'Created', 'Updated'];
  const lines = visibleRequests().map((request) => [
    `PR-${request.id}`, request.openproject_work_package_id, request.work_package_subject, statusLabel(request.status),
    request.revision, request.requester_name, request.reviewer_name, request.approver_name, waitingOn(request)?.name || '',
    request.items.length, Number(request.total).toFixed(2), fullDate(request.created_at), fullDate(request.updated_at),
  ].map(cell).join(','));
  const blob = new Blob([`\ufeff${[header.map(cell).join(','), ...lines].join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `procurements-${projectIdentifier || 'project'}-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function load() {
  $('table').innerHTML = skeletons(3);
  try {
    if (!projectIdentifier) throw new Error('Could not identify this OpenProject project.');
    const base = `/projects/${encodeURIComponent(projectIdentifier)}/procurements`;
    const [context, list] = await Promise.all([fetchJSON(`${base}/context`), fetchJSON(`${base}/requests`)]);
    projectName = context.name;
    requests = list;
    renderSummary();
    renderTable();
  } catch (error) {
    $('table').innerHTML = '';
    $('error').innerHTML = `<div class="notice">${callout('error', `Could not load project procurements. ${esc(error.message)}`)}</div>`;
  }
}

$('search').addEventListener('input', renderTable);
$('export').addEventListener('click', exportCsv);
$('status-chips').addEventListener('click', (event) => {
  const chip = event.target.closest('[data-status]');
  if (!chip) return;
  statusFilter = chip.dataset.status;
  renderTable();
});
$('table').addEventListener('click', (event) => {
  const header = event.target.closest('[data-sort]');
  if (header) {
    const key = header.dataset.sort;
    const numeric = COLUMNS.find((column) => column.key === key)?.num;
    sort = sort.key === key ? { key, dir: sort.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: numeric ? 'desc' : 'asc' };
    renderTable();
    document.querySelector(`[data-sort="${key}"]`)?.focus();
  } else if (event.target.closest('[data-action="clear"]')) {
    $('search').value = '';
    statusFilter = '';
    renderTable();
  }
});

load();
