import { ChangeDetectionStrategy, Component, inject } from '@angular/core';

import { ThemeService } from '../../../core/theme.service';

/** Switches between light and dark. The icon shows the theme you will switch to. */
@Component({
  selector: 'app-theme-toggle',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <button type="button" class="theme-toggle" (click)="theme.toggle()"
            [attr.aria-label]="theme.dark() ? 'Switch to light mode' : 'Switch to dark mode'"
            [title]="theme.dark() ? 'Switch to light mode' : 'Switch to dark mode'">
      @if (theme.dark()) {
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6"/></svg>
      } @else {
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 14.2A8.5 8.5 0 1 1 9.8 3.5a6.8 6.8 0 0 0 10.7 10.7Z"/></svg>
      }
    </button>`,
  styles: [`
    :host { display: inline-flex; }
    .theme-toggle { display: inline-grid; place-items: center; width: 36px; height: 36px; padding: 0;
      border: 1px solid var(--ws-line); border-radius: 50%; background: transparent; color: var(--ws-ink);
      cursor: pointer; transition: background-color .16s ease, border-color .16s ease; }
    .theme-toggle:hover { background: var(--ws-sage); border-color: var(--ws-line-strong); }
    .theme-toggle svg { width: 18px; height: 18px; }
    @media (prefers-reduced-motion: reduce) { .theme-toggle { transition: none; } }
  `],
})
export class ThemeToggleComponent {
  readonly theme = inject(ThemeService);
}
