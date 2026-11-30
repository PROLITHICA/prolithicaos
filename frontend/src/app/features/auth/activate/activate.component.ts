import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ApiService } from '../../../core/api.service';
import { ThemeToggleComponent } from '../../../shared/ui/theme-toggle/theme-toggle.component';
import { ToastService } from '../../../core/toast.service';

/** Public page reached from the one-time link: choose your own password. */
@Component({
  selector: 'app-activate',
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
      <p class="eyebrow">ACCOUNT SETUP</p>
      <h1>One last step.<br>Choose your password.</h1>
      <p>Only you will know it. Use at least eight characters, and avoid anything easy to guess.</p>
    </section>
    <section class="login-form">
      <span class="code-icon" aria-hidden="true">✓</span>
      <p class="eyebrow">SET YOUR PASSWORD</p>
      @if (state() === 'checking') {
        <h2>Checking your link…</h2>
      } @else if (state() === 'invalid') {
        <h2>This link can’t be used.</h2>
        <p class="done" role="alert">{{ error() }}</p>
        <a routerLink="/login" class="back">Back to sign in <span class="arrow-circle" aria-hidden="true">←</span></a>
      } @else {
        <h2>Hello, {{ name() }}.</h2>
        <p>Setting the password for <strong>{{ email() }}</strong>.</p>
        <form (ngSubmit)="submit()" novalidate>
          <input type="email" name="username" autocomplete="username" [value]="email()" hidden>
          <label for="password">New password</label>
          <input id="password" name="password" type="password" autocomplete="new-password" minlength="8" required [(ngModel)]="password">
          <label for="confirm">Confirm password</label>
          <input id="confirm" name="confirm" type="password" autocomplete="new-password" minlength="8" required [(ngModel)]="confirm">
          @if (error()) { <p role="alert" class="workspace-error">{{ error() }}</p> }
          <button class="btn btn-primary" [disabled]="busy()">{{ busy() ? 'Saving…' : 'Set password' }} @if (!busy()) {<span class="arrow-circle" aria-hidden="true">→</span>}</button>
        </form>
      }
    </section>
  </main>
  <footer>Prolithica Technologies · A shared place for meaningful work.</footer>
</div>`,
})
export class ActivateComponent {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly toasts = inject(ToastService);
  private readonly query = inject(ActivatedRoute).snapshot.queryParamMap;

  private readonly uid = this.query.get('uid') ?? '';
  private readonly token = this.query.get('token') ?? '';
  readonly state = signal<'checking' | 'ready' | 'invalid'>('checking');
  readonly name = signal('');
  readonly email = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  password = '';
  confirm = '';

  constructor() {
    this.api.get<{ display_name: string; email: string }>('/auth/setup/', { uid: this.uid, token: this.token })
      .subscribe({
        next: (r) => { this.name.set(r.display_name.split(' ')[0]); this.email.set(r.email); this.state.set('ready'); },
        error: (e: unknown) => { this.error.set(this.messageFor(e)); this.state.set('invalid'); },
      });
  }

  submit(): void {
    if (this.busy()) return;
    if (this.password.length < 8) { this.error.set('Use at least eight characters.'); return; }
    if (this.password !== this.confirm) { this.error.set('The two passwords do not match.'); return; }
    this.busy.set(true);
    this.error.set('');
    this.api.post<{ email: string; toast: string }>('/auth/setup/',
      { uid: this.uid, token: this.token, password: this.password, confirm: this.confirm })
      .subscribe({
        next: (r) => {
          this.toasts.show(r.toast);
          void this.router.navigate(['/login'], { queryParams: { email: r.email } });
        },
        error: (e: unknown) => { this.busy.set(false); this.error.set(this.messageFor(e)); },
      });
  }

  private messageFor(error: unknown): string {
    if (error instanceof HttpErrorResponse) {
      if (error.status === 429) return 'Too many attempts. Please wait a while and try again.';
      if (error.status === 0) return 'Prolithica OS is not reachable. Check your connection and try again.';
      const body = error.error as Record<string, string[] | string> | null;
      if (body) {
        const first = body['detail'] ?? body['password'] ?? body['confirm'] ?? Object.values(body)[0];
        if (first) return Array.isArray(first) ? first[0] : first;
      }
    }
    return 'Your password could not be set. Please try again.';
  }
}
