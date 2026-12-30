import { estimate, npr } from './procurement-money';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, EventEmitter, Input, OnChanges, Output, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { Subject, finalize, takeUntil } from 'rxjs';
import type { ProcurementDraft } from './procurement-draft-form.component';
import { ProcurementAttachmentsComponent } from './procurement-attachments.component';

interface SubmittedRevision {
  id:number;
  revision_number:number;
  title:string|null;
  items:ProcurementDraft['items'];
  estimated_total:string|null;
}

@Component({
  selector: 'mahabir-procurement-revision',
  standalone: true,
  imports: [ProcurementAttachmentsComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-revision.component.html',
  styleUrls: ['./procurement-review.component.css'],
})
export class ProcurementRevisionComponent implements OnChanges {
  readonly npr = npr;

  lineAmount(item:ProcurementDraft['items'][number]):string|null {
    return estimate([item]);
  }

  @Input({ required: true }) requestId!:number;
  @Input({ required: true }) revisionNumber!:number;
  @Output() readonly closed = new EventEmitter<void>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly contextChanged$ = new Subject<void>();

  readonly revision = signal<SubmittedRevision|null>(null);
  readonly loading = signal(false);
  readonly error = signal<string|null>(null);

  ngOnChanges():void {
    this.contextChanged$.next();
    this.revision.set(null);
    this.load();
  }

  load():void {
    if (this.loading()) return;

    this.loading.set(true);
    this.error.set(null);
    const requestPath = `${this.paths.appBasePath}/mahabir-procurement/requests/${encodeURIComponent(this.requestId)}`;
    this.http.get<SubmittedRevision>(`${requestPath}/revisions/${encodeURIComponent(this.revisionNumber)}`).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.loading.set(false)),
    ).subscribe({
      next: (revision) => this.revision.set(revision),
      error: (failure:HttpErrorResponse) => {
        this.error.set(failure.status === 404
          ? 'This submitted revision is unavailable. Check your access to the work package.'
          : 'The submitted revision could not be loaded. Try again.');
      },
    });
  }
}
