import { ChangeDetectionStrategy, Component, Input } from '@angular/core';

@Component({
  selector: 'li[mahabirProcurementRequestRow]',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div>
      <strong>{{ request.title || 'Untitled request' }}</strong>
      <div class="procurement-request--reference">Request #{{ request.id }}</div>
      <ng-content select="[procurementRequestContext]" />
    </div>
    <div class="procurement-request--actions">
      <span class="procurement-request--status">{{ request.status.replaceAll('_', ' ') }}</span>
      <ng-content />
    </div>
  `,
  styleUrls: ['./procurement-request-row.component.css'],
})
export class ProcurementRequestRowComponent {
  @Input({ required: true }) request!:{ id:number; title:string|null; status:string };
}
