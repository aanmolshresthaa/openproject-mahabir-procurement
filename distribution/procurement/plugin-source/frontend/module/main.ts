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

@NgModule({
  imports: [CommonModule, ProcurementDraftFormComponent, ProcurementRequestRowComponent, ProcurementReviewComponent],
  declarations: [ProcurementTabComponent],
})
export class PluginModule {
  constructor(injector:Injector) {
    registerCustomElement('mahabir-procurement-register', ProcurementRegisterComponent, { injector });
    registerCustomElement('mahabir-procurement-inbox', ProcurementInboxComponent, { injector });
    registerCustomElement('mahabir-procurement-inbox-badge', ProcurementInboxBadgeComponent, { injector });

    injector.get(WorkPackageTabsService).registerBefore('watchers', {
      id: 'procurement',
      name: 'Procurement',
      component: ProcurementTabComponent,
    });
  }
}
