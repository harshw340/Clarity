// Minimal shared state. Modules read/write these fields and call each other through explicit functions.
export const state = {
  config: { ai: { mode: 'live' }, research: { configured: false } },
  settings: { display_name: '', default_research: 'auto', learning_enabled: true, custom_instructions: '' },
  conversations: [],
  currentId: null,
  messages: [],
  view: 'chat',
  research: 'auto',
};

export const THEMES = [
  { id: 'dark', label: 'Dark', icon: 'moon' },
  { id: 'charcoal', label: 'Charcoal', icon: 'moon' },
  { id: 'light', label: 'Light', icon: 'sun' },
  { id: 'system', label: 'System', icon: 'monitor' },
];

export function getThemePref() {
  try { return localStorage.getItem('clarity-theme') || 'dark'; } catch { return 'dark'; }
}

export function applyTheme(pref) {
  try { localStorage.setItem('clarity-theme', pref); } catch { /* ignore */ }
  const theme = pref === 'system' ? (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : pref;
  document.documentElement.setAttribute('data-theme', theme);
  const link = document.getElementById('hljs-theme');
  if (link) link.href = theme === 'light' ? '/static/vendor/hljs-light.css' : '/static/vendor/hljs-dark.css';
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#f5f6fc' : theme === 'charcoal' ? '#0f1012' : '#0a0e1f');
  document.dispatchEvent(new CustomEvent('theme-changed'));
}
