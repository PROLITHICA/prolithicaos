import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';

type Theme = 'light' | 'dark';

/** Shared with the company website (same origin), so one choice applies to both. */
const KEY = 'prolithica.theme';
const LEGACY_KEYS = ['pl.theme', 'prolithica-theme'];

/**
 * Light or dark, consistent with www.prolithica.com.
 *
 * - With no saved choice the app follows the device setting, and keeps following it live.
 * - The toggle saves a choice; choosing the theme the device already uses clears the
 *   override, so the app goes back to following the device.
 * - A change made in another tab (the website or another app tab) applies here at once.
 *
 * `index.html` applies the same rule before Angular boots, so there is no flash.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly document = inject(DOCUMENT);
  private readonly window = this.document.defaultView;
  private readonly query = this.window?.matchMedia?.('(prefers-color-scheme: dark)');
  readonly dark = signal(false);

  constructor() {
    this.apply();
    this.query?.addEventListener('change', () => this.apply());
    this.window?.addEventListener('storage', (event) => {
      if (event.key === null || event.key === KEY) this.apply();
    });
  }

  toggle(): void {
    const next: Theme = this.dark() ? 'light' : 'dark';
    this.save(next);
    this.apply(next);
  }

  private device(): Theme {
    return this.query?.matches ? 'dark' : 'light';
  }

  private saved(): Theme | null {
    try {
      for (const key of [KEY, ...LEGACY_KEYS]) {
        const value = localStorage.getItem(key);
        if (value === 'light' || value === 'dark') return value;
      }
    } catch { /* Storage can be disabled; follow the device. */ }
    return null;
  }

  private save(theme: Theme): void {
    try {
      LEGACY_KEYS.forEach((key) => localStorage.removeItem(key));
      if (theme === this.device()) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, theme);
    } catch { /* Keep the choice for this session only. */ }
  }

  private apply(theme: Theme = this.saved() ?? this.device()): void {
    this.dark.set(theme === 'dark');
    this.document.documentElement.dataset['theme'] = theme;
  }
}
