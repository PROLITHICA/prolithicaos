import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { ApiService } from '../../../core/api.service';
import { ThemeToggleComponent } from '../../../shared/ui/theme-toggle/theme-toggle.component';
import { deployment } from '../../../core/deployment';

interface Department { id: string; label: string; }

/** Public page: ask to join the workspace. A CEO reviews every request. */
@Component({
  selector: 'app-request-access',
  standalone: true,
  imports: [FormsModule, RouterLink, ThemeToggleComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrls: ['../login/login.component.css', '../onboarding.css'],
  template: `
<div class="login-page">
  <header>
    <a href="https://www.prolithica.com" aria-label="Prolithica company website"><img src="assets/brand/prolithica-lockup.svg" alt="PROLITHICA"></a>
    <span class="header-tools"><span>Company workspace</span><app-theme-toggle /></span>
  </header>
  <main>
    <section class="login-story">
      <p class="eyebrow">JOINING PROLITHICA</p>
      <h1>Welcome aboard.<br>Let’s get you set up.</h1>
      <p>Tell us who you are and where you’ll be working. An administrator reviews every request before an account is created.</p>
      <ol class="steps">
        <li><b>1</b><span>Send this request. It goes straight to the Prolithica administrator.</span></li>
        <li><b>2</b><span>A director approves it and sets your role and department.</span></li>
        <li><b>3</b><span>You get a private link to choose your own password, then sign in.</span></li>
      </ol>
    </section>
    <section class="login-form">
      <span class="code-icon" aria-hidden="true">＋</span>
      <p class="eyebrow">REQUEST ACCESS</p>
      @if (sent()) {
        <h2>Request sent.</h2>
        <p class="done" role="status">{{ sent() }}</p>
        <a routerLink="/login" class="back">Back to sign in <span class="arrow-circle" aria-hidden="true">←</span></a>
      } @else {
        <h2>Join the workspace.</h2>
        <p>For Prolithica employees and management.</p>
        <form (ngSubmit)="submit()" novalidate>
          <label for="full_name">Full name</label>
          <input id="full_name" name="full_name" autocomplete="name" maxlength="80" required [(ngModel)]="form.full_name">
          <label for="email">Work email</label>
          <input id="email" name="email" type="email" autocomplete="email" required placeholder="you@prolithica.com" [(ngModel)]="form.email">
          <label for="department">Department <span class="optional">(if you know it)</span></label>
          <select id="department" name="department" [(ngModel)]="form.department">
            <option value="">Not sure yet</option>
            @for (d of departments(); track d.id) { <option [value]="d.id">{{ d.label }}</option> }
          </select>
          <label for="job_title">Job title <span class="optional">(optional)</span></label>
          <input id="job_title" name="job_title" maxlength="80" autocomplete="organization-title" [(ngModel)]="form.job_title">
          <label for="phone">Phone <span class="optional">(optional)</span></label>
          <input id="phone" name="phone" type="tel" maxlength="30" autocomplete="tel" [(ngModel)]="form.phone">
          <label for="note">Anything the administrator should know? <span class="optional">(optional)</span></label>
          <textarea id="note" name="note" maxlength="1000" placeholder="e.g. Starting Monday on the DCS project" [(ngModel)]="form.note"></textarea>
          <div class="trap" aria-hidden="true"><label for="website">Website</label><input id="website" name="website" tabindex="-1" autocomplete="off" [(ngModel)]="form.website"></div>
          @if (error()) { <p role="alert" class="workspace-error">{{ error() }}</p> }
          @if (backendUnavailable) { <p role="alert">Requests are not available on this deployment.</p> }
          <button class="btn btn-primary" [disabled]="busy() || backendUnavailable">{{ busy() ? 'Sending…' : 'Send request' }} @if (!busy()) {<span class="arrow-circle" aria-hidden="true">→</span>}</button>
        </form>
        <p class="help">Already have an account? <a routerLink="/login">Sign in</a></p>
      }
    </section>
  </main>
  <footer>Prolithica Technologies · A shared place for meaningful work.</footer>
</div>`,
})
export class RequestAccessComponent {
  private readonly api = inject(ApiService);

  readonly backendUnavailable = deployment.pages && !deployment.apiOrigin;
  readonly departments = signal<Department[]>([]);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly sent = signal('');
  form = { full_name: '', email: '', department: '', job_title: '', phone: '', note: '', website: '' };

  constructor() {
    if (!this.backendUnavailable) {
      this.api.get<{ departments: Department[] }>('/auth/access-requests/')
        .subscribe({ next: (r) => this.departments.set(r.departments), error: () => {} });
    }
  }

  submit(): void {
    if (this.busy() || this.backendUnavailable) return;
    const name = this.form.full_name.trim();
    const email = this.form.email.trim();
    if (!name || !email) { this.error.set('Enter your full name and work email.'); return; }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { this.error.set('Enter a valid email address.'); return; }
    this.busy.set(true);
    this.error.set('');
    const body = { ...this.form, full_name: name, email, department: this.form.department || null };
    this.api.post<{ detail: string }>('/auth/access-requests/', body).subscribe({
      next: (r) => { this.busy.set(false); this.sent.set(r.detail); },
      error: (e: unknown) => { this.busy.set(false); this.error.set(this.messageFor(e)); },
    });
  }

  private messageFor(error: unknown): string {
    if (error instanceof HttpErrorResponse) {
      if (error.status === 429) return 'Too many requests from this network. Please try again in an hour.';
      if (error.status === 0) return 'Prolithica OS is not reachable. Check your connection and try again.';
      const body = error.error as Record<string, string[] | string> | null;
      if (body) {
        const first = Object.values(body)[0];
        if (first) return Array.isArray(first) ? first[0] : first;
      }
    }
    return 'Your request could not be sent. Please try again.';
  }
}
