import { DOCUMENT, DatePipe } from '@angular/common';
import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, EventEmitter, Input, OnChanges, Output, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { Subject, finalize, takeUntil } from 'rxjs';

interface TimelineChangeSummary {
  title_changed:boolean;
  items_changed:boolean;
  assignments_changed:boolean;
  item_count_before:number;
  item_count_after:number;
}

interface TimelineEvent {
  id:number;
  event_type:string;
  label:string;
  actor_user_id:number|null;
  actor_name:string;
  created_at:string;
  revision_number:number|null;
  message:string|null;
  change_summary?:TimelineChangeSummary;
  stage?:string;
  outcome?:string;
}

interface TimelinePage {
  events:TimelineEvent[];
  next_before_id:number|null;
  can_comment:boolean;
}

@Component({
  selector: 'mahabir-procurement-timeline',
  standalone: true,
  imports: [DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-timeline.component.html',
  styleUrls: ['./procurement-timeline.component.css'],
})
export class ProcurementTimelineComponent implements OnChanges {
  @Input({ required: true }) requestId!:number;
  @Input() refreshVersion = 0;
  @Input() showRevisionLinks = true;
  @Output() readonly revisionSelected = new EventEmitter<number>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly destroyRef = inject(DestroyRef);
  private readonly contextChanged$ = new Subject<void>();
  private readonly refresh$ = new Subject<void>();
  private commentRetry:{ body:string; key:string }|null = null;
  private previousRequestId:number|null = null;
  private requestPath():string {
    return `${this.paths.appBasePath}/mahabir-procurement/requests/${encodeURIComponent(this.requestId)}`;
  }

  readonly events = signal<TimelineEvent[]>([]);
  readonly nextBeforeId = signal<number|null>(null);
  readonly canComment = signal(false);
  readonly loading = signal(false);
  readonly loadingOlder = signal(false);
  readonly posting = signal(false);
  readonly error = signal<string|null>(null);
  readonly commentError = signal<string|null>(null);
  readonly commentAccessLost = signal(false);
  readonly message = signal('');

  ngOnChanges():void {
    this.refresh$.next();
    const requestChanged = this.previousRequestId !== this.requestId;
    if (requestChanged) {
      this.contextChanged$.next();
      this.previousRequestId = this.requestId;
      this.events.set([]);
      this.nextBeforeId.set(null);
      this.canComment.set(false);
      this.loading.set(false);
      this.loadingOlder.set(false);
      this.posting.set(false);
      this.error.set(null);
      this.commentError.set(null);
      this.commentAccessLost.set(false);
      this.message.set('');
      this.commentRetry = null;
    }
    this.load();
  }

  load(beforeId:number|null = null):void {
    if (this.loading() || this.loadingOlder()) return;
    if (beforeId === null) {
      this.events.set([]);
      this.nextBeforeId.set(null);
      this.loading.set(true);
    } else {
      this.loadingOlder.set(true);
    }
    this.error.set(null);
    const params = beforeId === null ? new HttpParams() : new HttpParams().set('before_id', beforeId);
    this.http.get<TimelinePage>(`${this.requestPath()}/timeline`, { params }).pipe(
      takeUntil(this.refresh$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => {
        this.loading.set(false);
        this.loadingOlder.set(false);
      }),
    ).subscribe({
      next: (page) => {
        this.events.update((events) => this.mergeEvents(events, page.events));
        this.nextBeforeId.set(page.next_before_id);
        this.canComment.set(page.can_comment);
      },
      error: (failure:HttpErrorResponse) => {
        if ([401, 403, 404].includes(failure.status)) {
          this.events.set([]);
          this.nextBeforeId.set(null);
          this.canComment.set(false);
        }
        this.error.set('The activity timeline could not be loaded. Try again.');
      },
    });
  }

  postComment():void {
    const text = this.message().trim();
    if (!this.canComment() || !text || text.length > 2000 || this.posting()) return;
    const csrf = this.document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    if (!csrf) {
      this.commentError.set('Your session could not be verified. Reload the request and retry.');
      return;
    }
    const payload = { message: text };
    const body = JSON.stringify(payload);
    if (this.commentRetry?.body !== body) {
      const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
      this.commentRetry = { body, key: Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('') };
    }

    this.posting.set(true);
    this.commentError.set(null);
    this.http.post<TimelineEvent>(`${this.requestPath()}/comments`, payload, {
      headers: { 'X-CSRF-Token': csrf, 'Idempotency-Key': this.commentRetry.key },
    }).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.posting.set(false)),
    ).subscribe({
      next: (event) => {
        this.events.update((events) => this.mergeEvents(events, [event]));
        this.message.set('');
        this.commentRetry = null;
      },
      error: (failure:HttpErrorResponse) => {
        if (failure.status === 403 || failure.status === 404 || failure.status === 401) {
          this.canComment.set(false);
          this.commentAccessLost.set(true);
          this.commentError.set('You can no longer comment on this request. Reload the timeline to check your access.');
        } else if (failure.status === 422) {
          this.commentError.set(typeof failure.error?.detail === 'string' ? failure.error.detail : 'Enter a comment of up to 2,000 characters.');
        } else {
          this.commentError.set('The comment could not be confirmed. Try the same comment again.');
        }
      },
    });
  }

  private mergeEvents(existing:TimelineEvent[], received:TimelineEvent[]):TimelineEvent[] {
    const byId = new Map([...existing, ...received].map((event) => [event.id, event]));
    return [...byId.values()].sort((left, right) => right.id - left.id);
  }

  changeSummary(summary:TimelineChangeSummary):string {
    const changes = [
      summary.title_changed ? 'title changed' : null,
      summary.items_changed ? `line items changed (${summary.item_count_before} to ${summary.item_count_after})` : null,
      summary.assignments_changed ? 'assignments changed' : null,
    ].filter((value):value is string => value !== null);
    return changes.length ? changes.join('; ') : 'No visible changes';
  }
}
