import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { CurrentUserService } from 'core-app/core/current-user/current-user.service';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { BehaviorSubject, Observable, catchError, combineLatest, distinctUntilChanged, expand, fromEvent, map, of, shareReplay, startWith, switchMap, timeout, timer } from 'rxjs';

import type { ProcurementSummary } from './procurement-summary';

export type InboxBucket = 'action'|'waiting';
export type InboxAction = 'submit'|'revise'|'review'|'approve'|'handoff';

interface InboxRequest extends ProcurementSummary {
  action:InboxAction|null;
}

interface InboxPage {
  projects:{ id:number; name:string }[];
  total:string;
  unpriced:number;
  global_action_count?:number;
  action_count:number;
  waiting_count:number;
  requests:InboxRequest[];
  next_before_id:number|null;
}

interface InboxSelection {
  query:string;
  projectId:string;
  bucket:InboxBucket;
  beforeId:number|null;
}

type InboxResult = { state:'ready'; page:InboxPage }|{ state:'error'; failures:number };
type InboxState = InboxResult|{ state:'loading' }|{ state:'inactive' };

const POLL_INTERVAL = 30_000;
const MAX_RETRY_INTERVAL = 120_000;

@Injectable({ providedIn: 'root' })
export class ProcurementInboxService {
  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly selection$ = new BehaviorSubject<{ owner:object; selection:InboxSelection }|null>(null);
  private readonly userId$ = inject(CurrentUserService).user$.pipe(
    map((user) => user.loggedIn ? user.id : null),
    distinctUntilChanged(),
  );
  private readonly visible$ = fromEvent(this.document, 'visibilitychange').pipe(
    startWith(null),
    map(() => !this.document.hidden),
    distinctUntilChanged(),
  );

  readonly state$:Observable<InboxState> = combineLatest([this.userId$, this.visible$, this.selection$]).pipe(
    switchMap(([userId, visible, view]) => {
      if (!userId || !visible) return of<InboxState>({ state: 'inactive' });

      let params = new HttpParams();
      if (view) {
        params = params.set('bucket', view.selection.bucket);
        if (view.selection.query) params = params.set('q', view.selection.query);
        if (view.selection.projectId) params = params.set('project_id', view.selection.projectId);
        if (view.selection.beforeId !== null) params = params.set('before_id', view.selection.beforeId);
      } else {
        params = params.set('counts_only', 1);
      }

      return this.load(params, 0).pipe(
        expand((result) => {
          const failures = result.state === 'error' ? result.failures : 0;
          const delay = Math.min(POLL_INTERVAL * 2 ** (Math.max(failures, 1) - 1), MAX_RETRY_INTERVAL);
          return timer(delay).pipe(switchMap(() => this.load(params, failures)));
        }),
        startWith<InboxState>({ state: 'loading' }),
      );
    }),
    shareReplay({ bufferSize: 1, refCount: true }),
  );

  showPage(owner:object, selection:InboxSelection):void {
    this.selection$.next({ owner, selection });
  }

  closePage(owner:object):void {
    if (this.selection$.value?.owner === owner) this.selection$.next(null);
  }

  private load(params:HttpParams, failures:number):Observable<InboxResult> {
    const path = `${this.paths.appBasePath}/mahabir-procurement/inbox`;
    return this.http.get<InboxPage>(path, { params }).pipe(
      timeout(15_000),
      map((page):InboxResult => ({ state: 'ready', page })),
      catchError(() => of<InboxResult>({ state: 'error', failures: Math.min(failures + 1, 3) })),
    );
  }
}
