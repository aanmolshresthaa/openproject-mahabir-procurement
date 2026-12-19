import { HttpClient, HttpParams } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, OnChanges, SimpleChanges, computed, inject, input, output, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { EMPTY, Subject, catchError, of, switchMap, timer } from 'rxjs';

export type AssignmentStage = 'reviewer'|'final_approver';

export interface DraftAssignment {
  user_id:number;
  stage:AssignmentStage;
  name?:string;
  eligible?:boolean;
}

interface Candidate {
  id:number;
  name:string;
}

interface CandidatePage {
  candidates:Candidate[];
  next_after_id:number|null;
}

interface CandidateSearch {
  query:string;
  afterId:number|null;
}

@Component({
  selector: 'mahabir-procurement-assignment-picker',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-assignment-picker.component.html',
  styleUrls: ['./procurement-assignment-picker.component.css'],
})
export class ProcurementAssignmentPickerComponent implements OnChanges {
  readonly workPackageId = input.required<string|number>();
  readonly stage = input.required<AssignmentStage>();
  readonly label = input.required<string>();
  readonly selected = input.required<DraftAssignment[]>();
  readonly limitReached = input(false);
  readonly disabled = input(false);
  readonly error = input<string|null>(null);
  readonly selectionChanged = output<DraftAssignment[]>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly searches = new Subject<CandidateSearch|null>();
  private readonly results = signal<Candidate[]>([]);

  readonly query = signal('');
  readonly expanded = signal(false);
  readonly loading = signal(false);
  readonly failed = signal(false);
  readonly nextAfterId = signal<number|null>(null);
  readonly activeIndex = signal(-1);
  readonly inputId = computed(() => `mahabir-procurement-${this.stage()}`);
  readonly resultsId = computed(() => `${this.inputId()}-suggestions`);
  readonly options = computed(() => {
    const selectedIds = new Set(this.selected().map((assignment) => assignment.user_id));
    return this.results().filter((candidate) => !selectedIds.has(candidate.id));
  });
  readonly activeOptionId = computed(() => {
    const active = this.options()[this.activeIndex()];
    return active ? this.optionId(active) : null;
  });

  constructor() {
    this.searches.pipe(
      // Cancel the previous request as soon as the query changes, then debounce the new one.
      switchMap((search) => search === null ? EMPTY : timer(search.afterId === null ? 250 : 0).pipe(
        switchMap(() => {
          const path = `${this.paths.appBasePath}/mahabir-procurement/work-packages/${encodeURIComponent(this.workPackageId())}/assignment-candidates`;
          let params = new HttpParams().set('q', search.query);
          if (search.afterId !== null) params = params.set('after_id', search.afterId);

          return this.http.get<CandidatePage>(path, { params }).pipe(catchError(() => of(null)));
        }),
      )),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((page) => {
      this.loading.set(false);
      this.failed.set(page === null);
      if (!page) return;

      this.results.update((current) => [...current, ...page.candidates]);
      this.nextAfterId.set(page.next_after_id);
    });
  }

  ngOnChanges(changes:SimpleChanges):void {
    if (changes['workPackageId']) this.query.set('');
    if (changes['workPackageId'] || this.disabled() || this.limitReached()) this.close();
  }

  open():void {
    if (this.expanded() || this.disabled() || this.limitReached()) return;

    this.expanded.set(true);
    this.search(null);
  }

  changeQuery(query:string):void {
    this.query.set(query);
    this.expanded.set(true);
    this.search(null);
  }

  loadMore():void {
    const afterId = this.nextAfterId();
    if (afterId !== null && !this.loading()) this.search(afterId);
  }

  retry():void {
    this.search(this.nextAfterId());
  }

  focusOut(event:FocusEvent):void {
    if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node|null)) this.close();
  }

  handleKey(event:KeyboardEvent):void {
    if (event.isComposing) return;

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      this.open();
      const last = this.options().length - 1;
      if (last < 0) return;

      const current = this.activeIndex();
      this.activeIndex.set(event.key === 'ArrowDown' ? Math.min(current + 1, last) : current < 0 ? last : Math.max(0, current - 1));
    } else if (event.key === 'Enter') {
      // Enter in the search box belongs to selection, not to submitting the draft.
      event.preventDefault();
      const active = this.options()[this.activeIndex()];
      if (this.expanded() && active) this.select(active);
    } else if (event.key === 'Escape' && this.expanded()) {
      event.preventDefault();
      event.stopPropagation();
      this.close();
    }
  }

  select(candidate:Candidate):void {
    if (this.disabled() || this.limitReached() || this.selected().some((assignment) => assignment.user_id === candidate.id)) return;

    this.selectionChanged.emit([...this.selected(), { user_id: candidate.id, stage: this.stage(), name: candidate.name, eligible: true }]);
    this.query.set('');
    this.close();
  }

  remove(userId:number):void {
    this.selectionChanged.emit(this.selected().filter((assignment) => assignment.user_id !== userId));
  }

  optionId(candidate:Candidate):string {
    return `${this.resultsId()}-${candidate.id}`;
  }

  private search(afterId:number|null):void {
    if (afterId === null) {
      this.results.set([]);
      this.nextAfterId.set(null);
      this.activeIndex.set(-1);
    }
    this.loading.set(true);
    this.failed.set(false);
    this.searches.next({ query: this.query().trim(), afterId });
  }

  private close():void {
    this.searches.next(null);
    this.expanded.set(false);
    this.loading.set(false);
    this.results.set([]);
    this.nextAfterId.set(null);
    this.activeIndex.set(-1);
  }
}
