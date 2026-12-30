import { statusLabels } from './procurement-summary';
import { ChangeDetectionStrategy, Component, Input } from '@angular/core';

@Component({
  selector: 'li[mahabirProcurementRequestRow]',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div>
      <strong>{{ heading || request.title || 'Untitled request' }}</strong>
      <div class="procurement-request--reference">Request #{{ request.id }}</div>
      <ng-content select="[procurementRequestContext]" />
    </div>
    <div class="procurement-request--actions">
      <span class="procurement-request--status" [attr.data-status]="request.status">{{ labels[request.status] || request.status.replaceAll('_', ' ') }}</span>
      <ng-content />
    </div>
  `,
  styleUrls: ['./procurement-request-row.component.css'],
})
export class ProcurementRequestRowComponent {
  readonly labels = statusLabels;
  @Input({ required: true }) request!:{ id:number; title:string|null; status:string };
  @Input() heading:string|null = null;
}
