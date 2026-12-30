import { estimate, npr } from './procurement-money';
import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, EventEmitter, HostListener, Input, OnChanges, Output, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { AbstractControl, NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { Subject, finalize, takeUntil } from 'rxjs';
import { AssignmentStage, DraftAssignment, ProcurementAssignmentPickerComponent } from './procurement-assignment-picker.component';
import { ProcurementTimelineComponent } from './procurement-timeline.component';
import { ProcurementAttachmentsComponent } from './procurement-attachments.component';

interface DraftItem {
  description:string;
  quantity:string;
  unit:string;
  estimated_unit_rate:string|null;
  note:string|null;
}

export interface ProcurementDraft {
  id:number;
  requester_user_id:number;
  title:string|null;
  status:string;
  lock_version:number;
  estimated_total:string|null;
  items:DraftItem[];
  assignments?:DraftAssignment[];
  change_request?:{ actor_name:string; reason:string };
}

export interface ProcurementSubmission {
  id:number;
  status:'in_review';
  lock_version:number;
  revision_number:number;
}

@Component({
  selector: 'mahabir-procurement-draft-form',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, ProcurementAssignmentPickerComponent, ProcurementTimelineComponent, ProcurementAttachmentsComponent],
  templateUrl: './procurement-draft-form.component.html',
  styleUrls: ['./procurement-draft-form.component.css'],
})
export class ProcurementDraftFormComponent implements OnChanges {
  @Input({ required: true }) workPackageId!:string|number;
  @Input() requestId:number|null = null;
  @Output() readonly submitted = new EventEmitter<ProcurementSubmission>();
  @Output() readonly cancelled = new EventEmitter<void>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly destroyRef = inject(DestroyRef);
  private readonly contextChanged$ = new Subject<void>();
  private lockVersion:number|null = null;
  private savedBody:string|null = null;
  private initialBody = '';
  private retry:{ body:string; key:string }|null = null;
  private submitRetry:{ id:number; version:number; key:string }|null = null;

  readonly editingId = signal<number|null>(null);
  readonly timelineRefreshVersion = signal(0);
  readonly loading = signal(false);
  readonly loaded = signal(false);
  readonly saving = signal(false);
  readonly submitting = signal(false);
  readonly attachmentBusy = signal(false);
  readonly pendingAttachment = signal(false);
  readonly savedNotice = signal(false);
  readonly changeRequest = signal<ProcurementDraft['change_request']>(undefined);
  readonly returnedForChanges = signal(false);
  readonly busy = computed(() => this.saving() || this.submitting() || this.attachmentBusy());
  readonly conflict = signal(false);
  readonly error = signal<string|null>(null);

  readonly npr = npr;

  estimateLine(item:{ quantity:string; estimated_unit_rate:string }):string|null {
    return estimate([item]);
  }

  readonly maxItems = 100;
  readonly maxAssignments = 50;
  readonly reviewers = signal<DraftAssignment[]>([]);
  readonly finalApprovers = signal<DraftAssignment[]>([]);
  readonly assignments = computed(() => [...this.reviewers(), ...this.finalApprovers()]);
  readonly assignmentErrors = signal<Partial<Record<AssignmentStage, string>>>({});
  readonly form = this.fb.group({
    title: this.fb.control('', Validators.maxLength(200)),
    items: this.fb.array([this.item()]),
  });

  ngOnChanges():void {
    this.contextChanged$.next();
    this.editingId.set(this.requestId);
    this.timelineRefreshVersion.update((version) => version + 1);
    this.retry = null;
    this.submitRetry = null;
    this.lockVersion = null;
    this.savedBody = null;
    this.savedNotice.set(false);
    this.changeRequest.set(undefined);
    this.returnedForChanges.set(false);

    this.replaceFields(null);
    this.initialBody = JSON.stringify(this.draftPayload());
    this.load();
  }

  load():void {
    const id = this.editingId();
    this.error.set(null);
    this.savedNotice.set(false);
    this.pendingAttachment.set(false);
    this.conflict.set(false);
    this.assignmentErrors.set({});
    this.loaded.set(id === null);
    if (id === null) return;

    this.loading.set(true);
    this.http.get<ProcurementDraft>(this.draftPath(id)).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.loading.set(false)),
    ).subscribe({
      next: (draft) => {
        this.applyDraft(draft);
        this.loaded.set(true);
      },
      error: () => this.error.set('The draft could not be opened. Check that you still have access, then try again.'),
    });
  }

  closeDraft():void {
    if (this.confirmDiscard()) this.cancelled.emit();
  }

  reloadDraft():void {
    if (this.confirmDiscard()) this.load();
  }

  @HostListener('window:beforeunload', ['$event'])
  warnBeforeUnload(event:BeforeUnloadEvent):void {
    if (this.hasUnsavedChanges() || this.busy()) event.preventDefault();
  }

  private confirmDiscard():boolean {
    return !this.hasUnsavedChanges() ||
      !!this.document.defaultView?.confirm('Discard your unsaved edits and any file waiting to upload?');
  }

  private hasUnsavedChanges():boolean {
    return this.pendingAttachment() || JSON.stringify(this.draftPayload()) !== (this.savedBody ?? this.initialBody);
  }

  liveEstimate():string|null {
    return estimate(this.form.controls.items.getRawValue());
  }

  addItem():void {
    if (this.form.controls.items.length < this.maxItems) {
      this.form.controls.items.push(this.item());
    }
  }

  removeItem(index:number):void {
    if (this.form.controls.items.length > 1) {
      this.form.controls.items.removeAt(index);
    }
  }

  setAssignments(stage:AssignmentStage, assignments:DraftAssignment[]):void {
    const selected = stage === 'reviewer' ? this.reviewers : this.finalApprovers;
    selected.set(assignments);
    this.assignmentErrors.update((errors) => ({ ...errors, [stage]: undefined }));
  }

  fieldError(control:AbstractControl, fallback:string):string|null {
    if (!control.touched || !control.errors) return null;

    const message = control.errors['server'];
    return typeof message === 'string' ? message : fallback;
  }

  save(submitAfterSave = false):void {
    if (!this.loaded() || this.busy() || this.conflict()) return;

    this.form.markAllAsTouched();
    this.savedNotice.set(false);
    this.error.set(null);
    this.assignmentErrors.set({});
    if (this.form.invalid) {
      this.error.set('Check the highlighted fields before saving.');
      return;
    }

    if (this.assignments().some((assignment) => assignment.eligible === false)) {
      this.error.set('Replace or remove assignments that are no longer eligible before saving.');
      return;
    }

    const id = this.editingId();
    const payload = { ...this.draftPayload(), ...(id === null ? {} : { lock_version: this.lockVersion }) };
    const body = JSON.stringify(payload);
    if (this.retry?.body !== body) {
      this.retry = { body, key: this.newRetryKey() };
    }
    const headers = this.commandHeaders(this.retry.key);
    if (!headers) return;

    const base = this.paths.appBasePath;
    const url = id === null
      ? `${base}/mahabir-procurement/work-packages/${encodeURIComponent(this.workPackageId)}/requests`
      : this.draftPath(id);

    this.saving.set(true);
    this.http.request<ProcurementDraft>(id === null ? 'POST' : 'PUT', url, { body: payload, headers }).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.saving.set(false)),
    ).subscribe({
      next: (draft) => {
        this.applyDraft(draft);
        this.timelineRefreshVersion.update((version) => version + 1);
        if (submitAfterSave) {
          this.submitSavedDraft(draft.id, draft.lock_version);
        } else {
          this.savedNotice.set(true);
        }
      },
      error: (failure:HttpErrorResponse) => this.showCommandError(failure, 'saved'),
    });
  }

  submitBlockReason():string|null {
    if (this.pendingAttachment()) return 'Upload or clear the selected file before submitting.';

    if (!this.reviewers().length || !this.finalApprovers().length) {
      return 'Choose at least one reviewer and one final approver.';
    }
    if (this.assignments().some((assignment) => assignment.eligible === false)) {
      return 'Replace or remove assignments that are no longer eligible, then save the draft.';
    }
    return null;
  }

  get attachmentLockVersion():number|null {
    return this.lockVersion;
  }

  attachmentChanged(version:number):void {
    this.lockVersion = version;
    this.timelineRefreshVersion.update((value) => value + 1);
  }

  submitForReview():void {
    if (!this.loaded() || this.busy() || this.conflict() || this.submitBlockReason()) return;

    const id = this.editingId();
    const version = this.lockVersion;
    if (id === null || version === null || this.savedBody !== JSON.stringify(this.draftPayload())) {
      this.save(true);
      return;
    }

    this.submitSavedDraft(id, version);
  }

  private submitSavedDraft(id:number, version:number):void {
    this.error.set(null);
    this.assignmentErrors.set({});
    if (this.submitRetry?.id !== id || this.submitRetry.version !== version) {
      this.submitRetry = { id, version, key: this.newRetryKey() };
    }
    const headers = this.commandHeaders(this.submitRetry.key);
    if (!headers) return;

    const path = `${this.paths.appBasePath}/mahabir-procurement/requests/${encodeURIComponent(id)}/submit`;
    this.submitting.set(true);
    this.http.post<ProcurementSubmission>(path, { lock_version: version }, { headers }).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.submitting.set(false)),
    ).subscribe({
      next: (submission) => this.submitted.emit(submission),
      error: (failure:HttpErrorResponse) => this.showCommandError(failure, 'submitted'),
    });
  }

  private draftPayload() {
    const values = this.form.getRawValue();
    return {
      title: values.title.trim() || null,
      items: values.items.map((item) => ({
        description: item.description.trim(),
        quantity: item.quantity.trim(),
        unit: item.unit.trim(),
        estimated_unit_rate: item.estimated_unit_rate.trim() || null,
        note: item.note.trim() || null,
      })),
      assignments: this.assignments().map(({ user_id, stage }) => ({ user_id, stage })),
    };
  }

  private newRetryKey():string {
    const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  private commandHeaders(retryKey:string):Record<string, string>|null {
    const csrf = this.document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    if (csrf) return { 'X-CSRF-Token': csrf, 'Idempotency-Key': retryKey };

    this.error.set('Your session could not be verified. Open this work package again to sign in and retry.');
    return null;
  }

  private item(value?:DraftItem) {
    return this.fb.group({
      description: this.fb.control(value?.description ?? '', [Validators.pattern(/\S/), Validators.required, Validators.maxLength(500)]),
      quantity: this.fb.control(value?.quantity ?? '', [Validators.required, Validators.pattern(/^(?=[\d.]*[1-9])\d{1,11}(?:\.\d{1,3})?$/)]),
      unit: this.fb.control(value?.unit ?? '', [Validators.pattern(/\S/), Validators.required, Validators.maxLength(32)]),
      estimated_unit_rate: this.fb.control(value?.estimated_unit_rate ?? '', Validators.pattern(/^\d{1,12}(?:\.\d{1,2})?$/)),
      note: this.fb.control(value?.note ?? '', Validators.maxLength(2000)),
    });
  }

  private draftPath(id:number):string {
    return `${this.paths.appBasePath}/mahabir-procurement/requests/${encodeURIComponent(id)}/draft`;
  }

  private replaceFields(draft:ProcurementDraft|null):void {
    this.form.controls.title.reset(draft?.title ?? '');
    this.form.setControl('items', this.fb.array(draft?.items.length ? draft.items.map((item) => this.item(item)) : [this.item()]));
    const selected = new Map(this.assignments().map((assignment) => [`${assignment.stage}:${assignment.user_id}`, assignment]));
    const assignments = (draft?.assignments ?? []).map((assignment) => ({
      ...selected.get(`${assignment.stage}:${assignment.user_id}`),
      ...assignment,
    }));
    this.reviewers.set(assignments.filter((assignment) => assignment.stage === 'reviewer'));
    this.finalApprovers.set(assignments.filter((assignment) => assignment.stage === 'final_approver'));
    this.form.markAsPristine();
    this.form.markAsUntouched();
  }

  private applyDraft(draft:ProcurementDraft):void {
    this.editingId.set(draft.id);
    this.returnedForChanges.set(draft.status === 'changes_requested');
    if (draft.status !== 'changes_requested' || draft.change_request) this.changeRequest.set(draft.change_request);
    this.lockVersion = draft.lock_version;

    this.retry = null;
    this.replaceFields(draft);
    this.savedBody = JSON.stringify(this.draftPayload());
  }

  private showCommandError(failure:HttpErrorResponse, action:'saved'|'submitted'):void {
    const detail = failure.error?.detail;
    if (failure.status === 409 && typeof detail?.lock_version === 'number') {
      this.conflict.set(true);
      this.error.set('Someone saved a newer version of this draft. Your edits are still here. Reload the saved version before editing again.');
    } else if (failure.status === 422 && Array.isArray(detail)) {
      let generalAssignmentError:string|null = null;
      for (const issue of detail) {
        if (Array.isArray(issue?.loc) && issue.loc.length && typeof issue.msg === 'string') {
          if (issue.loc[0] === 'assignments') {
            const assignment = this.assignments()[issue.loc[1]];
            if (assignment) {
              const name = assignment.name || `User #${assignment.user_id}`;
              this.assignmentErrors.update((errors) => ({ ...errors, [assignment.stage]: `${name}: ${issue.msg}` }));
            } else {
              generalAssignmentError = issue.msg;
            }
            continue;
          }
          const control = this.form.get(issue.loc);
          control?.setErrors({ ...control.errors, server: issue.msg });
        }
      }
      this.error.set(generalAssignmentError ?? 'The draft needs a few corrections. Your edits are still here.');
    } else if (failure.status === 401 || failure.status === 404 || (failure.status === 422 && !detail)) {
      this.error.set(`The draft could not be ${action}. Check that you are signed in and still have access.`);
    } else if ((failure.status === 409 || failure.status === 422) && typeof detail === 'string') {
      this.error.set(detail);
    } else {
      this.error.set(`The draft could not be ${action}. Your edits are still here. Try again.`);
    }
  }
}
