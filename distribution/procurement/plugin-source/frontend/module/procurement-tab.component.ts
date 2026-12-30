import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpParams } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, Input, inject } from '@angular/core';
import { CurrentUserService } from 'core-app/core/current-user/current-user.service';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { WorkPackageResource } from 'core-app/features/hal/resources/work-package-resource';
import { TabComponent } from 'core-app/features/work-packages/components/wp-tabs/components/wp-tab-wrapper/tab';
import { ReplaySubject, Subject, catchError, combineLatest, distinctUntilChanged, map, of, startWith, switchMap, take, tap } from 'rxjs';
import { ProcurementSubmission } from './procurement-draft-form.component';

interface ProcurementRequestSummary {
  id:number;
  title:string|null;
  status:string;
  requester_user_id:number;
}

interface ProcurementPage {
  requests:ProcurementRequestSummary[];
  next_before_id:number|null;
}

type ProcurementView =
  | { state:'loading' }
  | { state:'error'; beforeId:number|null }
  | { state:'ready'; beforeId:number|null; page:ProcurementPage };

@Component({
  selector: 'mahabir-procurement-tab',
  standalone: false,
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-tab.component.html',
  styleUrls: ['./procurement-tab.component.css'],
})
export class ProcurementTabComponent implements TabComponent {
  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly workPackageId$ = new ReplaySubject<string>(1);
  private readonly pageCursor$ = new Subject<number|null>();
  private currentWorkPackage!:WorkPackageResource;
  private inboxRequestId:number|null = null;
  readonly nextStep:Record<string, string> = {
    draft: 'With requester',
    changes_requested: 'Awaiting revision from requester',
    in_review: 'Waiting for reviewers',
    reviewed: 'Waiting for final approvers',
    approved: 'View procurement handoff status',
  };
  readonly currentUser$ = inject(CurrentUserService).user$;
  activeDraft:{ requestId:number|null }|null = null;
  activeReview:number|null = null;
  submittedRevision:number|null = null;

  @Input() set workPackage(workPackage:WorkPackageResource) {
    if (this.currentWorkPackage?.id !== workPackage.id) {
      this.activeDraft = null;
      this.activeReview = null;
      this.submittedRevision = null;
      this.inboxRequestId = this.linkedRequestId(workPackage.id);
    }
    this.currentWorkPackage = workPackage;
    this.workPackageId$.next(String(workPackage.id));
  }

  get workPackage():WorkPackageResource {
    return this.currentWorkPackage;
  }

  readonly view$ = this.workPackageId$.pipe(
    distinctUntilChanged(),
    // Switching tasks discards the previous page and cancels any pending load.
    switchMap((workPackageId) => this.pageCursor$.pipe(
      startWith(this.inboxRequestId === null ? null : this.inboxRequestId + 1),
      switchMap((beforeId) => {
        const path = `${this.paths.appBasePath}/mahabir-procurement/work-packages/${encodeURIComponent(workPackageId)}/requests`;
        const params = beforeId === null ? new HttpParams() : new HttpParams().set('before_id', beforeId);

        return combineLatest([this.http.get<ProcurementPage>(path, { params }), this.currentUser$]).pipe(
          take(1),
          tap(([page, user]) => this.openInboxRequest(page, beforeId, user.id)),
          map(([page]):ProcurementView => ({ state: 'ready', page, beforeId })),
          catchError(() => of<ProcurementView>({ state: 'error', beforeId })),
          startWith<ProcurementView>({ state: 'loading' }),
        );
      }),
    )),
  );

  loadPage(beforeId:number|null):void {
    this.pageCursor$.next(beforeId);
  }

  canEdit(request:ProcurementRequestSummary, userId:string|null):boolean {
    return String(request.requester_user_id) === userId
      && (request.status === 'draft' || request.status === 'changes_requested');
  }

  openDraft(requestId:number|null):void {
    this.activeReview = null;
    this.submittedRevision = null;
    this.activeDraft = { requestId };
  }

  openReview(requestId:number):void {
    this.submittedRevision = null;
    this.activeReview = requestId;
  }

  onDraftSubmitted(submission:ProcurementSubmission):void {
    this.activeDraft = null;
    this.submittedRevision = submission.revision_number;
  }

  private linkedRequestId(workPackageId:string|null):number|null {
    const location = this.document.location;
    if (workPackageId === null || !location.pathname.endsWith(`/work_packages/${encodeURIComponent(workPackageId)}/procurement`)) {
      return null;
    }

    const id = new URLSearchParams(location.search).get('procurement_request_id');
    if (id === null || !/^[1-9]\d*$/.test(id)) return null;

    const requestId = Number(id);
    return Number.isSafeInteger(requestId + 1) ? requestId : null;
  }

  private openInboxRequest(page:ProcurementPage, beforeId:number|null, userId:string|null):void {
    if (this.inboxRequestId === null || beforeId !== this.inboxRequestId + 1) return;

    // Open only a matching row from this work package's authorized request page.
    const request = page.requests.find(({ id }) => id === this.inboxRequestId);
    this.inboxRequestId = null;
    if (!request) return;

    if (this.canEdit(request, userId)) this.openDraft(request.id);
    else if (request.status !== 'draft') this.openReview(request.id);
  }
}
