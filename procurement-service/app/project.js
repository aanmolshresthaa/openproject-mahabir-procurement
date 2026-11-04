const pathMatch = location.pathname.match(/^\/projects\/([^/]+)\/procurements\/frame$/);
const projectIdentifier = pathMatch ? decodeURIComponent(pathMatch[1]) : '';
let requests = [];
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

function render() {
  const search = $('search').value.trim().toLowerCase();
  const status = $('status').value;
  const filtered = requests.filter((request) => {
    if (status && request.status !== status) return false;
    const text = [request.id, request.work_package_subject, request.requester_name,
      request.reviewer_name, request.approver_name, request.status].join(' ').toLowerCase();
    return !search || text.includes(search);
  });

  if (!filtered.length) {
    $('table').innerHTML = '<div class="empty">No procurements match these filters.</div>';
    return;
  }

  const rows = filtered.map((request) => {
    const href = `/projects/${encodeURIComponent(projectIdentifier)}/work_packages/${request.openproject_work_package_id}/procurement`;
    return `<tr><td><strong>PR-${request.id}</strong></td><td><a class="task-link" target="_top" href="${href}">#${request.openproject_work_package_id} · ${esc(request.work_package_subject)}</a></td><td><span class="pill">${esc(request.status.replaceAll('_', ' '))}</span></td><td>${request.revision}</td><td>${esc(request.requester_name)}</td><td>${esc(request.reviewer_name)} → ${esc(request.approver_name)}</td><td><strong>${money(request.total)}</strong></td><td>${new Date(request.updated_at).toLocaleString()}</td></tr>`;
  }).join('');
  $('table').innerHTML = `<table><thead><tr><th>Request</th><th>Connected work package</th><th>Status</th><th>Revision</th><th>Requester</th><th>Approval route</th><th>Estimated total</th><th>Updated</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function load() {
  try {
    if (!projectIdentifier) throw new Error('Could not identify this OpenProject project');
    const [contextResponse, requestsResponse] = await Promise.all([
      fetch(`/projects/${encodeURIComponent(projectIdentifier)}/procurements/context`),
      fetch(`/projects/${encodeURIComponent(projectIdentifier)}/procurements/requests`),
    ]);
    if (!contextResponse.ok || !requestsResponse.ok) throw new Error('Could not load project procurements');
    const context = await contextResponse.json();
    requests = await requestsResponse.json();
    const terminal = new Set(['sent_to_procurement', 'rejected']);
    $('project-name').textContent = context.name;
    $('request-count').textContent = requests.length;
    $('active-count').textContent = requests.filter((request) => !terminal.has(request.status)).length;
    $('project-total').textContent = money(requests.reduce((sum, request) => sum + Number(request.total), 0));
    render();
  } catch (error) {
    $('error').innerHTML = `<div class="error">${esc(error.message || error)}</div>`;
  }
}

$('search').addEventListener('input', render);
$('status').addEventListener('change', render);
load();
