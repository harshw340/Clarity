import { api } from './api.js';
import { icon } from './icons.js';
import { state } from './store.js';
import { confirmDialog, menu, promptDialog, toast } from './ui.js';
import { dateBucket, debounce, download, h, ico, truncate } from './util.js';

const $ = (id) => document.getElementById(id);
let searchTerm = '';
let renamingId = null;

export function initSidebar() {
  $('new-chat').addEventListener('click', () => document.dispatchEvent(new CustomEvent('new-chat')));
  const input = $('conv-search');
  input.addEventListener('input', debounce(() => { searchTerm = input.value.trim(); refreshConversations(); }, 220));
  input.addEventListener('keydown', (e) => { if (e.key === 'Escape') { input.value = ''; searchTerm = ''; refreshConversations(); input.blur(); } });
  document.addEventListener('conversations-changed', refreshConversations);
  document.addEventListener('saved-changed', refreshSaved);
  document.addEventListener('conversation-opened', (e) => { highlightActive(); updateTopbar(e.detail); });
  refreshConversations();
  refreshSaved();
}

export async function refreshConversations() {
  try {
    const { conversations } = await api.conversations(searchTerm || undefined);
    state.conversations = conversations;
  } catch { return; }
  render();
}

function render() {
  const searching = !!searchTerm;
  const pinned = state.conversations.filter((c) => c.pinned);
  const recent = state.conversations.filter((c) => !c.pinned && c.message_count > 0 || (!c.pinned && c.id === state.currentId));
  $('sec-results').hidden = !searching;
  $('sec-pinned').hidden = searching || !pinned.length;
  $('sec-recent').hidden = searching;
  $('sec-saved').hidden = searching || $('list-saved').children.length === 0;
  $('side-empty').hidden = !(searching ? false : !state.conversations.length);

  if (searching) {
    const list = $('list-results');
    list.replaceChildren(...(state.conversations.length ? state.conversations.map((c) => item(c)) : [h('li', { class: 'side-empty', style: 'padding:14px' }, 'No matches.')]));
    return;
  }
  $('list-pinned').replaceChildren(...pinned.map((c) => item(c)));
  const groups = {};
  recent.forEach((c) => { (groups[dateBucket(c.updated_at)] ||= []).push(c); });
  const order = ['Today', 'Yesterday', 'Previous 7 days', 'Previous 30 days', 'Older'];
  const root = $('list-recent');
  root.replaceChildren();
  order.filter((g) => groups[g]).forEach((g) => {
    root.append(h('h3', { class: 'group-label' }, g), h('ul', { class: 'conv-list' }, groups[g].map((c) => item(c))));
  });
  highlightActive();
}

function item(c) {
  const li = h('li', { class: `conv-item${c.id === state.currentId ? ' active' : ''}`, 'data-id': c.id });
  if (renamingId === c.id) {
    const inp = h('input', { class: 'conv-rename', value: c.title, maxlength: '120', 'aria-label': 'Conversation title' });
    const finish = async (save) => {
      const v = inp.value.trim();
      renamingId = null;
      if (save && v && v !== c.title) { try { await api.patchConversation(c.id, { title: v }); } catch (e) { toast(e.message, 'error'); } }
      refreshConversations();
      if (c.id === state.currentId) $('title-text').textContent = v || c.title;
    };
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') finish(true); if (e.key === 'Escape') finish(false); });
    inp.addEventListener('blur', () => finish(true));
    li.append(inp);
    setTimeout(() => { inp.focus(); inp.select(); }, 0);
    return li;
  }
  li.append(h('a', { class: 'conv-link', href: `#/c/${c.id}`, title: c.title },
    h('span', { class: 'conv-title' }, c.pinned ? '📌 ' + c.title : c.title), c.snippet ? h('span', { class: 'conv-snippet' }, c.snippet) : null));
  const more = h('button', { class: 'icon-btn sm conv-more', type: 'button', 'aria-label': `Options for ${c.title}`, html: icon('more', 16) });
  more.addEventListener('click', (e) => {
    e.preventDefault(); e.stopPropagation();
    li.classList.add('menu-open');
    menu(more, conversationMenuItems(c), { align: 'right' });
    document.addEventListener('menus-closed', () => li.classList.remove('menu-open'), { once: true });
  });
  li.append(more);
  return li;
}

function highlightActive() {
  document.querySelectorAll('.conv-item').forEach((el) => el.classList.toggle('active', el.dataset.id === state.currentId));
}

export function conversationMenuItems(c) {
  return [
    { label: 'Rename', icon: 'edit', onSelect: async () => {
      if (window.matchMedia('(max-width: 860px)').matches || !document.querySelector(`.conv-item[data-id="${c.id}"]`)) {
        const v = await promptDialog({ title: 'Rename conversation', label: 'Title', value: c.title });
        if (v) { try { await api.patchConversation(c.id, { title: v }); refreshConversations(); if (c.id === state.currentId) $('title-text').textContent = v; } catch (e) { toast(e.message, 'error'); } }
      } else { renamingId = c.id; render(); }
    } },
    { label: c.pinned ? 'Unpin' : 'Pin to top', icon: 'pin', onSelect: async () => { try { await api.patchConversation(c.id, { pinned: !c.pinned }); refreshConversations(); } catch (e) { toast(e.message, 'error'); } } },
    'sep',
    { label: 'Export as Markdown', icon: 'download', onSelect: () => exportConversation(c, 'md') },
    { label: 'Export as JSON', icon: 'download', onSelect: () => exportConversation(c, 'json') },
    'sep',
    { label: 'Clear messages', icon: 'refresh', onSelect: async () => {
      if (!(await confirmDialog({ title: 'Clear this conversation?', message: 'All messages in this conversation will be deleted. Answers you marked as good stay in Best Answers.', confirmLabel: 'Clear messages', danger: true }))) return;
      try { await api.clearConversation(c.id); toast('Conversation cleared', 'success'); refreshConversations(); document.dispatchEvent(new CustomEvent('conversation-cleared', { detail: c.id })); } catch (e) { toast(e.message, 'error'); }
    } },
    { label: 'Delete', icon: 'trash', danger: true, onSelect: async () => {
      if (!(await confirmDialog({ title: 'Delete conversation?', message: `“${truncate(c.title, 60)}” will be permanently deleted. Answers you marked as good stay in Best Answers; remove them there if you want them gone too.`, confirmLabel: 'Delete', danger: true }))) return;
      try { await api.deleteConversation(c.id); refreshConversations(); refreshSaved(); document.dispatchEvent(new CustomEvent('conversation-deleted', { detail: c.id })); toast('Conversation deleted', 'success'); } catch (e) { toast(e.message, 'error'); }
    } },
  ];
}

async function exportConversation(c, format) {
  try {
    const res = await fetch(api.exportUrl(c.id, format));
    if (!res.ok) throw new Error('Export failed.');
    const name = (res.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || `conversation.${format}`;
    download(name, await res.blob());
  } catch (e) { toast(e.message, 'error'); }
}

function updateTopbar(conv) {
  $('title-text').textContent = conv ? conv.title : 'New chat';
  $('conv-menu-btn').hidden = !conv || state.view !== 'chat';
  $('conv-menu-btn')._conv = conv;
}

export async function refreshSaved() {
  try {
    const { items, stats } = await api.bestAnswers({ sort: 'quality' });
    const badge = $('best-count');
    badge.hidden = !stats.total;
    badge.textContent = stats.total;
    $('list-saved').replaceChildren(...items.slice(0, 5).map((b) => h('li', {}, h('a', { href: `#/best/${b.id}`, title: b.question }, h('span', { class: 'q' }, truncate(b.question, 38)), h('span', { class: 's' }, `★ ${b.quality_score}`)))));
    $('sec-saved').hidden = !!searchTerm || !items.length;
  } catch { /* sidebar is non-critical */ }
}
