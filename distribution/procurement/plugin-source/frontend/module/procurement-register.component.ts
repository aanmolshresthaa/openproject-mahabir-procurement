import { DatePipe, DOCUMENT } from '@angular/common';
import { HttpClient, HttpParams } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { EMPTY, expand, reduce, timeout } from 'rxjs';
import { compareEstimates, npr, sumEstimates } from './procurement-money';
import { ProcurementSummary, statusLabels } from './procurement-summary';

interface RegisterPage {
  requests:ProcurementSummary[];
  next_before_id:number|null;
}

const columns = {
  id: 'Request', work_package_subject: 'Work package', status: 'Status', requester: 'Requester',
  waiting_on: 'Waiting on', estimated_total: 'Estimated total (NPR)', updated_at: 'Updated',
};
type SortKey = keyof typeof columns;

// Keep spreadsheet applications from interpreting names and descriptions as formulas.
function csvCell(value:string|number|null):string {
  const raw = String(value ?? '');
  const safe = /^[\s\uFEFF]*[=+@-]|^[\t\r\n]/.test(raw) ? "'" + raw : raw;
  return '"' + safe.replaceAll('"', '""') + '"';
}

@Component({
  selector: 'mahabir-procurement-register',
  standalone: true,
  imports: [DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-register.component.html',
  styleUrls: ['./procurement-register.component.css'],
})
export class ProcurementRegisterComponent implements OnInit {
  private readonly document = inject(DOCUMENT);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly projectId = this.host.dataset['projectId'] || '';
  private readonly collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  readonly projectName = this.host.dataset['projectName'] || '';
  readonly npr = npr;
  readonly labels = statusLabels;
  readonly columns = columns;
  readonly keys = Object.keys(columns) as SortKey[];
  readonly rows = signal<ProcurementSummary[]>([]);
  readonly state = signal<'loading'|'ready'|'error'>('loading');
  readonly search = signal('');
  readonly status = signal('');
  readonly sort = signal<{ key:SortKey; descending:boolean }>({ key: 'updated_at', descending: true });
  readonly statuses = computed(() => Array.from(new Set(this.rows().map((row) => row.status))));
  readonly visible = computed(() => {
    const query = this.search().trim().toLowerCase();
    const { key, descending } = this.sort();
    return this.rows().filter((row) => {
      if (this.status() && row.status !== this.status()) return false;
      return !query || ['PR-' + row.id, '#' + row.work_package_id, row.description, row.work_package_subject,
        row.requester, row.waiting_on, this.labels[row.status]].join(' ').toLowerCase().includes(query);
    }).sort((a, b) => {
      if (a[key] === null || b[key] === null) return Number(a[key] === null) - Number(b[key] === null);
      const delta = key === 'updated_at'
        ? Date.parse(a.updated_at) - Date.parse(b.updated_at)
        : key === 'estimated_total'
          ? compareEstimates(String(a[key]), String(b[key]))
          : this.collator.compare(String(a[key]), String(b[key]));
      return (descending ? -delta : delta) || b.id - a.id;
    });
  });

  readonly summary = computed(() => {
    const rows = this.visible();
    const open = rows.filter((row) => !['rejected', 'sent'].includes(row.status));
    const approved = rows.filter((row) => ['approved', 'sent'].includes(row.status));
    const priced = rows.filter((row) => row.estimated_total !== null);
    return { active: open.length, estimated: sumEstimates(priced), missing: rows.length - priced.length,
      approved: sumEstimates(approved), approvedMissing: approved.filter((row) => row.estimated_total === null).length };
  });

  ngOnInit():void {
    this.load();
  }

  load():void {
    this.state.set('loading');
    this.rows.set([]);
    const path = this.paths.appBasePath + '/mahabir-procurement/projects/' + encodeURIComponent(this.projectId) + '/requests';
    const page = (cursor:number|null) => {
      const params = cursor === null ? new HttpParams() : new HttpParams().set('before_id', cursor);
      return this.http.get<RegisterPage>(path, { params }).pipe(timeout(15000));
    };

    page(null).pipe(
      expand((result) => result.next_before_id === null ? EMPTY : page(result.next_before_id)),
      reduce((rows:ProcurementSummary[], result) => {
        rows.push(...result.requests);
        return rows;
      }, [] as ProcurementSummary[]),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe({
      next: (rows) => { this.rows.set(rows); this.state.set('ready'); },
      error: () => this.state.set('error'),
    });
  }

  sortBy(key:SortKey):void {
    this.sort.update((sort) => ({ key, descending: sort.key === key ? !sort.descending : key === 'updated_at' }));
  }

  exportCsv():void {
    const header = ['Project', 'Request', 'Description', 'Work package ID', 'Work package', 'Status',
      'Revision', 'Requester', 'Waiting on', 'Items', 'Estimated total (NPR)', 'Updated'];
    const lines = this.visible().map((row) => [
      row.project_name, 'PR-' + row.id, row.description, row.work_package_id, row.work_package_subject,
      this.labels[row.status] || row.status, row.revision, row.requester, row.waiting_on, row.item_count,
      row.estimated_total, row.updated_at,
    ].map(csvCell).join(','));
    const blob = new Blob(['\uFEFF', [header.map(csvCell).join(','), ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const link = this.document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'procurement-' + this.projectId + '-' + new Date().toISOString().slice(0, 10) + '.csv';
    this.document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
}
