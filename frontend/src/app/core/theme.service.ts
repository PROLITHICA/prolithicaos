import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';

const KEY = 'pl.theme';

/**
 * Light or dark. With no saved choice the app follows the device setting, and
 * keeps following it live; choosing a theme with the toggle is remembered.
 * `index.html` applies the same rule before Angular boots, so there is no flash.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly document = inject(DOCUMENT);
  private readonly query = this.document.defaultView?.matchMedia?.('(prefers-color-scheme: dark)');
  readonly dark = signal(false);

  constructor() {
    this.apply(this.saved() ?? (this.query?.matches ? 'dark' : 'light'));
    this.query?.addEventListener('change', (event) => {
      if (!this.saved()) this.apply(event.matches ? 'dark' : 'light');
    });
  }

  toggle(): void {
    const next = this.dark() ? 'light' : 'dark';
    this.apply(next);
    try { localStorage.setItem(KEY, next); } catch { /* Storage can be disabled; keep the session theme. */ }
  }

  private saved(): 'light' | 'dark' | null {
    try {
      const value = localStorage.getItem(KEY);
      return value === 'light' || value === 'dark' ? value : null;
    } catch {
      return null;
    }
  }

  private apply(theme: 'light' | 'dark'): void {
    this.dark.set(theme === 'dark');
    this.document.documentElement.dataset['theme'] = theme;
  }
}
