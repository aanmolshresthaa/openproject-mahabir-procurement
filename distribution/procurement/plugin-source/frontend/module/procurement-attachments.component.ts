import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpErrorResponse, HttpEventType, HttpResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, EventEmitter, Input, OnChanges, Output, SimpleChanges, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PathHelperService } from 'core-app/core/path-helper/path-helper.service';
import { Observable, Subject, filter, finalize, map, takeUntil, tap } from 'rxjs';

interface Attachment {
  id:number;
  filename:string;
  size_bytes:number;
}

interface AttachmentChange {
  lock_version:number;
}

@Component({
  selector: 'mahabir-procurement-attachments',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './procurement-attachments.component.html',
})
export class ProcurementAttachmentsComponent implements OnChanges {
  @Input({ required: true }) requestId!:number;
  @Input({ required: true }) revision!:number|'draft';
  @Input() version:number|null = null;
  @Input() disabled = false;
  @Output() readonly versionChanged = new EventEmitter<number>();
  @Output() readonly busyChanged = new EventEmitter<boolean>();
  @Output() readonly selectionChanged = new EventEmitter<boolean>();
  @Output() readonly conflict = new EventEmitter<void>();

  private readonly http = inject(HttpClient);
  private readonly paths = inject(PathHelperService);
  private readonly document = inject(DOCUMENT);
  private readonly destroyRef = inject(DestroyRef);
  private readonly contextChanged$ = new Subject<void>();
  private retryKey:string|null = null;

  readonly files = signal<Attachment[]>([]);
  readonly loading = signal(false);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly uploadProgress = signal<number|null>(null);
  readonly loadError = signal(false);
  readonly error = signal<string|null>(null);
  readonly selected = signal<File|null>(null);

  ngOnChanges(changes:SimpleChanges):void {
    if (!changes['requestId'] && !changes['revision']) return;

    this.contextChanged$.next();
    this.files.set([]);
    this.selected.set(null);
    this.retryKey = null;
    this.error.set(null);
    this.load();
  }

  load():void {
    if (this.loading()) return;

    this.loading.set(true);
    this.loadError.set(false);
    this.http.get<{ attachments:Attachment[] }>(this.attachmentsPath(), {
      params: { revision: this.revision },
    }).pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.loading.set(false)),
    ).subscribe({
      next: (page) => this.files.set(page.attachments),
      error: () => this.loadError.set(true),
    });
  }

  select(file:File|null):void {
    this.retryKey = null;
    this.error.set(null);
    this.selected.set(null);
    this.selectionChanged.emit(false);
    if (!file) return;

    if (file.size < 1 || file.size > 100 * 1024 * 1024) {
      this.error.set('Choose a non-empty file up to 100 MB.');
      return;
    }

    this.selected.set(file);
    this.selectionChanged.emit(true);
  }

  upload():void {
    const file = this.selected();
    const headers = this.commandHeaders();
    if (!file || !headers) return;

    if (this.retryKey === null) {
      const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
      this.retryKey = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
    }

    this.uploading.set(true);
    this.uploadProgress.set(null);
    const command = this.http.post<Attachment & AttachmentChange>(this.attachmentsPath(), file, {
      observe: 'events',
      reportProgress: true,
      headers: {
        ...headers,
        'Content-Type': 'application/octet-stream',
        'X-Procurement-Filename': encodeURIComponent(file.name),
        'Idempotency-Key': this.retryKey,
      },
    }).pipe(
      tap((event) => {
        if (event.type === HttpEventType.UploadProgress && event.total) {
          this.uploadProgress.set(Math.min(100, Math.round(event.loaded / event.total * 100)));
        }
      }),
      filter((event):event is HttpResponse<Attachment & AttachmentChange> => event.type === HttpEventType.Response),
      map((response) => response.body!),
    );
    this.change(command, (attachment) => {
      this.files.update((files) => files.some((item) => item.id === attachment.id) ? files : [...files, attachment]);
      this.selected.set(null);
      this.selectionChanged.emit(false);
      this.retryKey = null;
    });
  }

  remove(attachment:Attachment):void {
    const headers = this.commandHeaders();
    if (!headers) return;

    this.change(this.http.delete<AttachmentChange>(`${this.attachmentsPath()}/${attachment.id}`, { headers }),
      () => this.files.update((files) => files.filter((item) => item.id !== attachment.id)));
  }

  downloadUrl(attachment:Attachment):string {
    return `${this.attachmentsPath()}/${attachment.id}?revision=${this.revision}`;
  }

  private attachmentsPath():string {
    return `${this.paths.appBasePath}/mahabir-procurement/requests/${this.requestId}/attachments`;
  }

  private commandHeaders():Record<string, string>|null {
    if (this.revision !== 'draft' || this.version === null || this.disabled || this.busy() || this.loading()) return null;

    const csrf = this.document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    if (!csrf) {
      this.error.set('Your session could not be verified. Reopen the draft and try again.');
      return null;
    }

    return { 'X-CSRF-Token': csrf, 'X-Procurement-Version': String(this.version) };
  }

  private change<T extends AttachmentChange>(command:Observable<T>, apply:(result:T) => void):void {
    this.error.set(null);
    this.busy.set(true);
    this.busyChanged.emit(true);
    command.pipe(
      takeUntil(this.contextChanged$),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => {
        this.busy.set(false);
        this.uploading.set(false);
        this.busyChanged.emit(false);
      }),
    ).subscribe({
      next: (result) => {
        apply(result);
        this.versionChanged.emit(result.lock_version);
      },
      error: (failure:HttpErrorResponse) => {
        if (failure.status === 409) {
          this.conflict.emit();
          this.error.set('The draft changed. Reload it before editing attachments.');
        } else {
          this.error.set('The attachment change could not be saved. Check the file and try again.');
        }
      },
    });
  }
}
