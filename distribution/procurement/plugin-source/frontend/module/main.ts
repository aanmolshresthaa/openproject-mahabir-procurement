import { CommonModule } from '@angular/common';
import { Injector, NgModule } from '@angular/core';
import { WorkPackageTabsService } from 'core-app/features/work-packages/components/wp-tabs/services/wp-tabs/wp-tabs.service';
import { registerCustomElement } from 'core-app/shared/helpers/angular/custom-elements.helper';
import { ProcurementDraftFormComponent } from './procurement-draft-form.component';
import { ProcurementRegisterComponent } from './procurement-register.component';
import { ProcurementInboxBadgeComponent } from './procurement-inbox-badge.component';
import { ProcurementInboxComponent } from './procurement-inbox.component';
import { ProcurementRequestRowComponent } from './procurement-request-row.component';
import { ProcurementReviewComponent } from './procurement-review.component';
import { ProcurementTabComponent } from './procurement-tab.component';

// The menu caption sits inside OpenProject's ellipsis span. Keep the counter
// beside it so the caption can shrink without clipping the notification.
function mountInboxBadge():void {
  const title = document.querySelector('#main-menu a[data-procurement-inbox] .op-menu--item-title');
  if (!title || title.querySelector('mahabir-procurement-inbox-badge')) return;

  const badge = document.createElement('mahabir-procurement-inbox-badge');
  badge.setAttribute('data-turbo-temporary', '');
  title.classList.add('op-menu--item-title_has-badge');
  title.appendChild(badge);
}

@NgModule({
  imports: [CommonModule, ProcurementDraftFormComponent, ProcurementRequestRowComponent, ProcurementReviewComponent],
  declarations: [ProcurementTabComponent],
})
export class PluginModule {
  constructor(injector:Injector) {
    registerCustomElement('mahabir-procurement-register', ProcurementRegisterComponent, { injector });
    registerCustomElement('mahabir-procurement-inbox', ProcurementInboxComponent, { injector });
    registerCustomElement('mahabir-procurement-inbox-badge', ProcurementInboxBadgeComponent, { injector });

    mountInboxBadge();
    document.addEventListener('turbo:load', mountInboxBadge);
    document.addEventListener('turbo:render', mountInboxBadge);
    document.addEventListener('DOMContentLoaded', mountInboxBadge, { once: true });

    injector.get(WorkPackageTabsService).registerBefore('watchers', {
      id: 'procurement',
      name: 'Procurement',
      component: ProcurementTabComponent,
    });
  }
}
