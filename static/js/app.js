import { api } from './api.js';
import { renderAnalytics } from './analytics.js';
import { openDetail, renderBest } from './best.js';
import { initChat, newChat, openConversation, setResearch } from './chat.js';
import { hydrateIcons, icon } from './icons.js';
import { openSettings } from './settings.js';
import { conversationMenuItems, initSidebar, refreshConversations, refreshSaved } from './sidebar.js';
import { applyTheme, getThemePref, state, THEMES } from './store.js';
import { menu, modal, toast } from './ui.js';
import { download, h, isMac } from './util.js';

const $ = (id) => document.getElementById(id);
const app = $('app');

function setSidebar(open) { app.classList.toggle('sidebar-open', open); }

function showView(view) {
  state.view = view;
  ['chat', 'best', 'analytics'].forEach((v) => { $(`view-${v}`).hidden = v !== view; });
  $('nav-best').classList.toggle('active', view === 'best');
  $('nav-analytics').classList.toggle('active', view === 'analytics');
  if (view === 'best') $('title-text').textContent = 'Best Answers';
  if (view === 'analytics') $('title-text').textContent = 'Learning Analytics';
  $('conv-menu-btn').hidden = view !== 'chat' || !state.currentId;
  setSidebar(false);
}

async function route() {
  const [, a, b] = (location.hash || '#/').split('/');
  if (a === 'best') { showView('best'); await renderBest(b); return; }
  if (a === 'analytics') { showView('analytics'); await renderAnalytics(); return; }
  showView('chat');
  if (a === 'c' && b) {
    if (state.currentId !== b || !state.messages.length) {
      const focus = sessionStorage.getItem('focus-msg');
      sessionStorage.removeItem('focus-msg');
      const ok = await openConversation(b, { focusMessage: focus });
      if (!ok) { history.replaceState(null, '', '#/'); newChat(); }
    }
  } else if (state.currentId) {
    newChat();
  } else {
    document.dispatchEvent(new CustomEvent('conversation-opened', { detail: null }));
  }
}

function updateProfile() {
  const name = (state.settings.display_name || '').trim() || 'Guest';
  $('profile-name').textContent = name;
  $('avatar').textContent = name[0].toUpperCase();
}

function openProfileMenu(e) {
  menu(e.currentTarget, [
    { head: `${$('profile-name').textContent} · local workspace` },
    { label: 'Settings', icon: 'settings', onSelect: () => openSettings() },
    { label: 'Keyboard shortcuts', icon: 'keyboard', onSelect: openShortcuts },
    { label: 'Export my data', icon: 'download', onSelect: async () => { try { const r = await fetch('/api/export'); download('clarity-export.json', await r.blob()); } catch { toast('Export failed.', 'error'); } } },
    'sep',
    { label: 'About Clarity', icon: 'info', onSelect: openAbout },
  ], { direction: 'up' });
}

function openThemeMenu(e) {
  const pref = getThemePref();
  menu(e.currentTarget, [{ head: 'Theme' }, ...THEMES.map((t) => ({ label: t.label, icon: t.icon, checked: pref === t.id, onSelect: () => applyTheme(t.id) }))], { direction: 'up' });
}

function openShortcuts() {
  const mod = isMac ? '⌘' : 'Ctrl';
  const rows = [['New chat', `${mod} + Shift + O`], ['Search conversations', `${mod} + K`], ['Focus message box', '/'], ['Send message', 'Enter'], ['New line', 'Shift + Enter'], ['Settings', `${mod} + ,`], ['Show shortcuts', '?'], ['Close dialog / clear search', 'Esc']];
  modal({ title: 'Keyboard shortcuts', body: h('div', { class: 'kbd-list' }, rows.flatMap(([a, k]) => [h('span', {}, a), h('kbd', {}, k)])) });
}

function openAbout() {
  modal({ title: 'About Clarity', body: h('div', { class: 'md' },
    h('p', {}, h('b', {}, 'Intelligent answers. Continuous improvement.')),
    h('p', {}, 'Clarity is an adaptive AI assistant. Every answer has feedback controls:'),
    h('ul', {}, h('li', {}, 'Good Answer — saved to Best Answers and retrieved as guidance for similar future questions.'), h('li', {}, 'Needs Improvement — the criticism is stored, the answer is rewritten, and the mistake is avoided next time.')),
    h('p', {}, 'Learning works by retrieval and prompt guidance. The underlying language model itself is not retrained.')) });
}

function wireTopbar() {
  $('menu-btn').innerHTML = icon('menu', 20);
  $('sidebar-close').innerHTML = icon('x', 20);
  $('theme-btn').innerHTML = icon('sun', 19);
  $('settings-btn').innerHTML = icon('settings', 19);
  $('conv-menu-btn').innerHTML = icon('more', 19);
  $('menu-btn').addEventListener('click', () => setSidebar(true));
  $('sidebar-close').addEventListener('click', () => setSidebar(false));
  $('scrim').addEventListener('click', () => setSidebar(false));
  $('theme-btn').addEventListener('click', openThemeMenu);
  $('settings-btn').addEventListener('click', () => openSettings());
  $('profile-btn').addEventListener('click', openProfileMenu);
  $('demo-pill').addEventListener('click', () => openSettings('services'));
  $('conv-menu-btn').addEventListener('click', (e) => { const c = e.currentTarget._conv; if (c) menu(e.currentTarget, conversationMenuItems(c), { align: 'right' }); });
  document.addEventListener('settings-changed', updateProfile);
  document.addEventListener('new-chat', () => { location.hash = '#/'; showView('chat'); newChat(); setSidebar(false); });
  document.addEventListener('conversation-deleted', (e) => { if (state.currentId === e.detail) { location.hash = '#/'; newChat(); } });
  document.addEventListener('conversation-cleared', async (e) => { if (state.currentId === e.detail) await openConversation(e.detail); });
  document.addEventListener('data-cleared', async () => { location.hash = '#/'; newChat(); await Promise.all([refreshConversations(), refreshSaved()]); updateProfile(); if (state.view !== 'chat') route(); });
  document.addEventListener('menus-closed', () => {});
}

function wireShortcuts() {
  document.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
    if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); setSidebar(true); $('conv-search').focus(); }
    else if (mod && e.shiftKey && e.key.toLowerCase() === 'o') { e.preventDefault(); document.dispatchEvent(new CustomEvent('new-chat')); }
    else if (mod && e.key === ',') { e.preventDefault(); openSettings(); }
    else if (!typing && !mod && e.key === '/') { e.preventDefault(); location.hash.startsWith('#/best') || location.hash.startsWith('#/analytics') ? (location.hash = '#/') : null; $('input').focus(); }
    else if (!typing && !mod && e.key === '?') { openShortcuts(); }
    else if (e.key === 'Escape' && app.classList.contains('sidebar-open')) setSidebar(false);
  });
}

async function boot() {
  hydrateIcons();
  document.querySelector('#new-chat .kbd').textContent = isMac ? '⇧⌘O' : 'Ctrl⇧O';
  applyTheme(getThemePref());
  matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => { if (getThemePref() === 'system') applyTheme('system'); });
  try {
    [state.config, state.settings] = await Promise.all([api.config(), api.settings()]);
  } catch (e) {
    $('thread').replaceChildren();
    $('welcome').replaceChildren(h('h1', {}, 'Cannot reach Clarity'), h('p', { class: 'welcome-sub' }, e.message));
    return;
  }
  state.research = state.settings.default_research || 'auto';
  $('demo-pill').hidden = state.config.ai.mode !== 'demo';
  updateProfile();
  wireTopbar();
  wireShortcuts();
  initSidebar();
  initChat();
  setResearch(state.research);
  window.addEventListener('hashchange', route);
  await route();
}

boot();
