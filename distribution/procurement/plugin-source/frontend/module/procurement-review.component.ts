import { estimate, npr } from './procurement-money';
import { AsyncPipe, DOCUMENT } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, EventEmitter, Injector, Input, OnChanges, Output, afterNextRender, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { CurrentUserService } from 'core-app/core/current-user/current-user.service';
import { Subject, finalize, switchMap, takeUntil } from 'rxjs';
import type { AssignmentStage } from './procurement-assignment-picker.component';
import type { ProcurementDraft } from './procurement-draft-form.component';
import { ProcurementRevisionComponent } from './procurement-revision.component';
import { ProcurementTimelineComponent } from './procurement-timeline.component';
import { ProcurementAttachmentsComponent } from './procurement-attachments.component';

type DecisionOutcome = 'approved'|'changes_requested'|'rejected';
type ReasonedDecision = Exclude<DecisionOutcome, 'approved'>;
type HandoffState = 'queued'|'retry_scheduled'|'sent'|'needs_attention';

interface ReviewAssignment {
  user_id:number;
  stage:AssignmentStage;
  outcome:DecisionOutcome|null;
  reason:string|null;
}

interface ProcurementReview {
  id:number;
  title:string|null;
  status:string;
  lock_version:number;
  revision_number:number;
  requester_user_id:number;
  items:ProcurementDraft['items'];
  estimated_total:string|null;
  stage:AssignmentStage|null;
  allowed_actions:DecisionOutcome[];
  can_handoff:boolean;
  handoff_state:HandoffState|null;
  assignments:ReviewAssignment[];
}

@Component({
  selector: 'mahabir-procurement-review',
  standalone: true,
  imports: [AsyncPipe, ProcurementRevisionComponent, ProcurementTimelineComponent, ProcurementAttachmentsComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-review.component.html',
  styleUrls: ['./procurement-review.component.css'],
})
export class ProcurementReviewComponent implements OnChanges {
  readonly npr = npr;

  lineAmount(item:ProcurementDraft['items'][number]):string|null {
    return estimate([item]);
  }

  @Input({ required: true }) requestId!:number;
  @Output() readonly closed = new EventEmitter<void>();
  @Output() readonly editDraft = new EventEmitter<number>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly destroyRef = inject(DestroyRef);
  private readonly host:ElementRef<HTMLElement> = inject(ElementRef);
  private readonly injector = inject(Injector);
  private readonly contextChanged$ = new Subject<void>();
  private retry:{ body:string; key:string }|null = null;

  readonly review = signal<ProcurementReview|null>(null);
  readonly currentUser$ = inject(CurrentUserService).user$;
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly conflict = signal(false);
  readonly error = signal<string|null>(null);
  readonly saved = signal(false);
  readonly pending = signal<ReasonedDecision|null>(null);
  readonly handoffLabels:Record<HandoffState, string> = {
    queued: 'Handoff queued',
    retry_scheduled: 'Retry scheduled',
    sent: 'Sent to procurement',
    needs_attention: 'Handoff needs attention',
  };
  readonly reason = signal('');
  readonly selectedRevision = signal<number|null>(null);
  readonly timelineRefreshVersion = signal(0);
  readonly stages:ReadonlyArray<{ id:AssignmentStage; label:string }> = [
    { id: 'reviewer', label: 'Reviewers' },
    { id: 'final_approver', label: 'Final approvers' },
  ];
  readonly progress = computed(() => {
    const assignments = this.review()?.assignments ?? [];
    return this.stages.map((stage) => {
      const group = assignments.filter((assignment) => assignment.stage === stage.id);
      return { ...stage, approved: group.filter((assignment) => assignment.outcome === 'approved').length, total: group.length };
    });
  });
  readonly explanations = computed(() => (this.review()?.assignments ?? []).filter((assignment) => assignment.reason));

  ngOnChanges():void {
    this.contextChanged$.next();
    this.review.set(null);
    this.selectedRevision.set(null);
    this.timelineRefreshVersion.update((version) => version + 1);
    this.conflict.set(false);
    this.pending.set(null);
    this.reason.set('');
    this.retry = null;
    this.load();
  }

  load():void {
    if (this.loading() || this.saving()) return;

    this.error.set(null);
    this.saved.set(false);
    this.loading.set(true);
    this.http.get<ProcurementReview>(`${this.requestPath()}/review`).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.loading.set(false)),
    ).subscribe({
      next: (review) => {
        const previous = this.review();
        if (previous && (previous.stage !== review.stage || previous.revision_number !== review.revision_number)) {
          this.pending.set(null);
        }
        this.review.set(review);
        this.conflict.set(false);
        this.timelineRefreshVersion.update((version) => version + 1);
      },
      error: () => this.error.set('The submitted request could not be opened. Check your access and try again.'),
    });
  }

  prompt(outcome:ReasonedDecision):void {
    this.pending.set(outcome);
    this.error.set(null);
    this.saved.set(false);
  }

  decide(outcome:DecisionOutcome):void {
    const review = this.review();
    if (!review?.stage || this.selectedRevision() !== null || !review.allowed_actions.includes(outcome) ||
        this.saving() || this.loading() || this.conflict()) return;

    const reason = outcome === 'approved' ? null : this.reason().trim();
    if (reason !== null && (!reason || reason.length > 2000)) {
      this.error.set('Enter a reason of up to 2,000 characters.');
      return;
    }

    const csrf = this.document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    if (!csrf) {
      this.error.set('Your session could not be verified. Open this work package again and retry.');
      return;
    }

    const payload = {
      revision_number: review.revision_number,
      lock_version: review.lock_version,
      stage: review.stage,
      outcome,
      reason,
    };
    const body = JSON.stringify(payload);
    if (this.retry?.body !== body) {
      const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
      this.retry = { body, key: Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('') };
    }

    this.saving.set(true);
    this.saved.set(false);
    this.error.set(null);
    this.http.post<ProcurementReview>(`${this.requestPath()}/decision`, payload, {
      headers: { 'X-CSRF-Token': csrf, 'Idempotency-Key': this.retry.key },
    }).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.saving.set(false)),
    ).subscribe({
      next: (updated) => {
        this.review.set(updated);
        this.pending.set(null);
        this.reason.set('');
        this.retry = null;
        this.saved.set(true);
        this.timelineRefreshVersion.update((version) => version + 1);
      },
      error: (failure:HttpErrorResponse) => {
        const detail = failure.error?.detail;
        if (failure.status === 409) {
          this.conflict.set(true);
          this.error.set('This request changed since you opened it. Reload it before recording a decision.');
        } else if (failure.status === 403 || failure.status === 404 || failure.status === 401) {
          this.conflict.set(true);
          this.error.set('You can no longer record this decision. Reload the request to check your access.');
        } else if (failure.status === 422) {
          this.error.set(typeof detail === 'string' ? detail : 'Check the decision and reason before trying again.');
        } else {
          this.error.set('The decision could not be confirmed. Try the same action again.');
        }
      },
    });
  }

  statusLabel(status:string):string {
    return status === 'reviewed' ? 'Awaiting final approval' : status.replaceAll('_', ' ');
  }

  handoff():void {
    const review = this.review();
    if (!review?.can_handoff || this.selectedRevision() !== null || this.saving() || this.loading() || this.conflict()) return;

    const csrf = this.document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    if (!csrf) {
      this.error.set('Your session could not be verified. Open this work package again and retry.');
      return;
    }

    this.saving.set(true);
    this.error.set(null);
    this.saved.set(false);
    this.http.post(`${this.requestPath()}/handoff`, null, {
      headers: { 'X-CSRF-Token': csrf },
    }).pipe(
      switchMap(() => this.http.get<ProcurementReview>(`${this.requestPath()}/review`)),
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.saving.set(false)),
    ).subscribe({
      next: (updated) => {
        this.review.set(updated);
        this.timelineRefreshVersion.update((version) => version + 1);
        if (!updated.handoff_state) {
          this.error.set('The handoff has no confirmed delivery outcome. Reopen the request to check its status.');
        }
      },
      error: (failure:HttpErrorResponse) => {
        const detail = failure.error?.detail;
        this.error.set(typeof detail === 'string' ? detail : 'The handoff could not be confirmed. Refresh the request to check its status.');
      },
    });
  }

  selectRevision(revisionNumber:number):void {
    this.selectedRevision.set(revisionNumber);
    this.focusAfterRender('[data-procurement-revision-heading]');
  }

  closeRevision():void {
    const number = this.selectedRevision();
    this.selectedRevision.set(null);
    this.focusAfterRender(`[data-procurement-revision="${number}"]`);
  }

  private focusAfterRender(selector:string):void {
    afterNextRender(() => this.host.nativeElement.querySelector<HTMLElement>(selector)?.focus(), { injector: this.injector });
  }

  private requestPath():string {
    return `${this.paths.appBasePath}/mahabir-procurement/requests/${encodeURIComponent(this.requestId)}`;
  }
}
