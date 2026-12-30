import { AsyncPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { map } from 'rxjs';
import { ProcurementInboxService } from './procurement-inbox.service';

@Component({
  selector: 'mahabir-procurement-inbox-badge',
  standalone: true,
  imports: [AsyncPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (count$ | async; as count) {
      <span class="procurement-inbox-badge">
        <span aria-hidden="true">{{ count }}</span>
        <span class="sr-only">{{ count }} procurement {{ count === 1 ? 'request requires' : 'requests require' }} action</span>
      </span>
    }
  `,
  styleUrls: ['./procurement-inbox-badge.component.css'],
})
export class ProcurementInboxBadgeComponent {
  readonly count$ = inject(ProcurementInboxService).state$.pipe(
    map((state) => state.state === 'ready' ? state.page.global_action_count ?? state.page.action_count : 0),
  );
}
