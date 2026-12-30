import { Component, Injector, Input, NgModule, OnDestroy, OnInit } from '@angular/core';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { OpSharedModule } from 'core-app/shared/shared.module';
import { WorkPackageResource } from 'core-app/features/hal/resources/work-package-resource';
import { TabComponent } from 'core-app/features/work-packages/components/wp-tabs/components/wp-tab-wrapper/tab';
import { WorkPackageTabsService } from 'core-app/features/work-packages/components/wp-tabs/services/wp-tabs/wp-tabs.service';
import { CurrentUserService } from 'core-app/core/current-user/current-user.service';
import { HttpClient } from '@angular/common/http';
import { Observable, of, Subscription, timer } from 'rxjs';
import { catchError, map, switchMap } from 'rxjs/operators';

export function workPackageProcurementActionCount(
  workPackage:WorkPackageResource,
  injector:Injector,
):Observable<number> {
  const http = injector.get(HttpClient);
  return timer(0, 15000).pipe(
    switchMap(() => http.get<{ count:number }>(
      `/mahavir_procurement/notification_count?work_package_id=${workPackage.id}`,
    )),
    map((response) => Number(response.count) || 0),
    catchError(() => of(0)),
  );
}

@Component({
  selector: 'mahavir-procurement-tab',
  standalone: false,
  template: `
    <div *ngIf="loading" style="padding:24px">Loading procurement…</div>
    <iframe *ngIf="url" [src]="url" title="Procurement"
      style="width:100%;height:900px;border:0;background:#f6f8fa"></iframe>
  `,
})
export class MahavirProcurementTabComponent implements TabComponent, OnInit, OnDestroy {
  @Input() workPackage:WorkPackageResource;
  url:SafeResourceUrl|null = null;
  loading = true;
  private subscription = new Subscription();

  constructor(
    private sanitizer:DomSanitizer,
    private http:HttpClient,
    private currentUser:CurrentUserService,
  ) {}

  ngOnInit():void {
    this.subscription.add(this.currentUser.user$.subscribe((user) => {
      this.http.get<any>('/api/v3/users?pageSize=100').subscribe({
        next: (response) => this.setUrl(user, response?._embedded?.elements || []),
        error: () => this.setUrl(user, []),
      });
    }));
  }

  ngOnDestroy():void { this.subscription.unsubscribe(); }

  private setUrl(current:any, apiUsers:any[]):void {
    const users = apiUsers.filter((u) => u.status === 'active').map((u) => ({ id: u.id, name: u.name }));
    const projectId = (this.workPackage.project as any)?.id || '';
    const params = new URLSearchParams({
      work_package_id: String(this.workPackage.id),
      subject: this.workPackage.subject || '',
      project_id: String(projectId),
      user_id: String(current.id || 0),
      user_name: current.name || 'OpenProject user',
      users: JSON.stringify(users),
    });
    this.url = this.sanitizer.bypassSecurityTrustResourceUrl(`/mahavir_procurement?${params}`);
    this.loading = false;
  }
}

@NgModule({
  imports: [OpSharedModule],
  declarations: [MahavirProcurementTabComponent],
})
export class PluginModule {
  constructor(injector:Injector) {
    injector.get(WorkPackageTabsService).registerBefore('watchers', {
      id: 'procurement',
      name: 'Procurement',
      component: MahavirProcurementTabComponent,
      count: workPackageProcurementActionCount,
      showCountAsBubble: true,
    });

    const http = injector.get(HttpClient);
    let inboxCount = 0;
    const renderInboxBadge = () => {
      document.querySelectorAll<HTMLAnchorElement>('a[href$="/mahavir_procurement/inbox"]').forEach((link) => {
        const title = link.querySelector<HTMLElement>('.op-menu--item-title') || link;
        let badge = link.querySelector<HTMLElement>('[data-mahavir-procurement-count]');
        if (inboxCount < 1) {
          badge?.remove();
          return;
        }
        if (!badge) {
          badge = document.createElement('span');
          badge.dataset.mahavirProcurementCount = 'true';
          badge.style.cssText = 'display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:20px;padding:0 6px;margin-left:8px;border-radius:999px;background:#d1242f;color:#fff;font-size:12px;font-weight:700;line-height:20px';
          title.appendChild(badge);
        }
        const countText = String(inboxCount);
        const accessibleLabel = `${inboxCount} procurement actions require attention`;

        // This function is called by the observer below. Updating the badge on
        // every call would itself trigger that observer and trap the UI in a
        // render loop for users who have pending procurement actions.
        if (badge.textContent !== countText) {
          badge.textContent = countText;
        }
        if (badge.getAttribute('aria-label') !== accessibleLabel) {
          badge.setAttribute('aria-label', accessibleLabel);
        }
      });
    };

    timer(0, 15000).pipe(
      switchMap(() => http.get<{ count:number }>('/mahavir_procurement/inbox_count')),
      map((response) => Number(response.count) || 0),
      catchError(() => of(0)),
    ).subscribe((count) => {
      inboxCount = count;
      renderInboxBadge();
    });
  }
}
