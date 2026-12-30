import { AsyncPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnDestroy, OnInit, inject } from '@angular/core';
import { InboxAction, InboxBucket, ProcurementInboxService } from './procurement-inbox.service';
import { npr } from './procurement-money';
import { ProcurementRequestRowComponent } from './procurement-request-row.component';

@Component({
  selector: 'mahabir-procurement-inbox',
  standalone: true,
  imports: [AsyncPipe, ProcurementRequestRowComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-inbox.component.html',
  styleUrls: ['./procurement-inbox.component.css'],
})
export class ProcurementInboxComponent implements OnInit, OnDestroy {
  private readonly inbox = inject(ProcurementInboxService);
  private readonly pageOwner = {};
  readonly state$ = this.inbox.state$;
  readonly npr = npr;
  query = '';
  projectId = '';
  bucket:InboxBucket = 'action';
  beforeId:number|null = null;
  readonly actionLabels:Record<InboxAction, string> = {
    submit: 'Open draft',
    revise: 'Revise request',
    review: 'Review request',
    approve: 'Review for final approval',
    handoff: 'View pending handoff',
  };

  ngOnInit():void {
    this.loadPage(null);
  }

  ngOnDestroy():void {
    this.inbox.closePage(this.pageOwner);
  }

  filter(query:string, projectId:string):void {
    this.query = query.trim();
    this.projectId = projectId;
    this.loadPage(null);
  }

  selectBucket(bucket:InboxBucket):void {
    this.bucket = bucket;
    this.loadPage(null);
  }

  loadPage(beforeId:number|null):void {
    this.beforeId = beforeId;
    this.inbox.showPage(this.pageOwner, { bucket: this.bucket, beforeId, query: this.query, projectId: this.projectId });
  }
}
