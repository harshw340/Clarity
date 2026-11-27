import { api } from './api.js';
import { icon } from './icons.js';
import { renderMarkdown, installCodeCopy } from './markdown.js';
import { state } from './store.js';
import { confirmDialog, emptyState, modal, toast } from './ui.js';
import { copyText, debounce, fmtDate, h, truncate } from './util.js';

const $ = (id) => document.getElementById(id);
const filters = { q: '', category: '', sort: 'quality' };
let wired = false;

export async function renderBest(detailId) {
  const root = $('view-best');
  if (!wired) { installCodeCopy(document.getElementById('modal-root')); wired = true; }
  let data;
  try { data = await api.bestAnswers(filters); } catch (e) { root.replaceChildren(emptyState({ iconName: 'alert', title: 'Could not load Best Answers', text: e.message })); return; }
  const { items, stats } = data;
  const page = h('div', { class: 'page' });
  page.append(h('div', { class: 'page-head' }, h('div', {}, h('h2', {}, 'Best Answers'),
    h('p', {}, 'Answers you rated as good. Clarity retrieves the most relevant ones as guidance whenever you ask a similar question.'))));

  if (!stats.total && !filters.q && !filters.category) {
    page.append(emptyState({ iconName: 'star', title: 'No saved answers yet', text: 'When you press “Good Answer” under a response it is saved here and used to improve future answers.',
      action: h('button', { class: 'btn btn-primary', type: 'button', onclick: () => { location.hash = '#/'; } }, 'Start a conversation') }));
    root.replaceChildren(page);
    return;
  }

  page.append(h('div', { class: 'stat-grid' },
    stat(stats.total, 'Saved answers', 'accent'), stat(stats.average_quality.toFixed(2), 'Average quality score'),
    stat(stats.times_used, 'Times used as reference'), stat(stats.times_helped, 'Times a reference helped'),
    stat(stats.positive_feedback, 'Positive ratings', 'good'), stat(stats.negative_feedback, 'Negative ratings', 'bad')));

  const search = h('input', { type: 'search', placeholder: 'Search saved answers', 'aria-label': 'Search saved answers', value: filters.q });
  search.addEventListener('input', debounce(() => { filters.q = search.value.trim(); renderBest(); }, 250));
  const cat = h('select', { 'aria-label': 'Filter by category' }, h('option', { value: '' }, 'All categories'), stats.categories.map((c) => h('option', { value: c.category, selected: c.category === filters.category }, `${c.category} (${c.count})`)));
  cat.addEventListener('change', () => { filters.category = cat.value; renderBest(); });
  const sort = h('select', { 'aria-label': 'Sort order' }, [['quality', 'Highest quality'], ['recent', 'Most recent'], ['used', 'Most reused']].map(([v, l]) => h('option', { value: v, selected: v === filters.sort }, l)));
  sort.addEventListener('change', () => { filters.sort = sort.value; renderBest(); });
  page.append(h('div', { class: 'toolbar' }, h('div', { class: 'search-box' }, h('span', { class: 'ico', html: icon('search', 18) }), search), cat, sort));

  if (!items.length) page.append(emptyState({ iconName: 'search', title: 'No matching answers', text: 'Try a different search or category.', small: true }));
  else page.append(h('div', { class: 'ba-list' }, items.map(card)));
  root.replaceChildren(page);
  if (filters.q) { const i = root.querySelector('input[type=search]'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  if (detailId) openDetail(detailId);
}

const stat = (v, l, cls = '') => h('div', { class: `stat ${cls}` }, h('div', { class: 'v' }, String(v)), h('div', { class: 'l' }, l));

function card(b) {
  return h('article', { class: 'ba-card' },
    h('div', { class: 'ba-top' }, h('span', { class: 'tag' }, b.category), b.is_improved ? h('span', { class: 'tag tag-improved' }, 'Improved') : null, b.research_used ? h('span', { class: 'tag tag-research' }, 'Researched') : null,
      h('span', { class: 'score', title: 'Quality score: rises when this answer helps produce further good answers' }, h('span', { html: icon('star', 15) }), b.quality_score.toFixed(2))),
    h('h3', { class: 'ba-q' }, b.question), h('p', { class: 'ba-prev' }, b.preview),
    h('div', { class: 'ba-meta' }, h('span', {}, `Saved ${fmtDate(b.created_at)}`), h('span', {}, `Used as reference ${b.times_used}×`), h('span', {}, `Helped ${b.helped_count}×`)),
    h('div', { class: 'ba-actions' },
      h('button', { class: 'btn btn-sm', type: 'button', onclick: () => openDetail(b.id) }, 'View full answer'),
      b.conversation_id && b.message_id ? h('button', { class: 'btn btn-sm', type: 'button', onclick: () => { location.hash = `#/c/${b.conversation_id}`; sessionStorage.setItem('focus-msg', b.message_id); } }, 'Open conversation') : null,
      h('button', { class: 'btn btn-sm btn-ghost', type: 'button', onclick: () => remove(b) }, h('span', { html: icon('trash', 15) }), 'Remove')));
}

async function remove(b) {
  if (!(await confirmDialog({ title: 'Remove from Best Answers?', message: `“${truncate(b.question, 70)}” will no longer be used as a reference for future answers, and its rating is withdrawn.`, confirmLabel: 'Remove', danger: true }))) return;
  try {
    await api.deleteBest(b.id);
    toast('Removed from Best Answers', 'success');
    document.dispatchEvent(new CustomEvent('saved-changed'));
    if (location.hash.startsWith('#/best/')) history.replaceState(null, '', '#/best');
    renderBest();
  } catch (e) { toast(e.message, 'error'); }
}

export async function openDetail(id) {
  let b;
  try { b = await api.bestAnswer(id); } catch (e) { toast(e.message, 'error'); history.replaceState(null, '', '#/best'); return; }
  const body = h('div', {},
    h('div', { class: 'ba-top', style: 'margin-bottom:10px' }, h('span', { class: 'tag' }, b.category), b.is_improved ? h('span', { class: 'tag tag-improved' }, 'Improved') : null,
      h('span', { class: 'score' }, h('span', { html: icon('star', 15) }), b.quality_score.toFixed(2))),
    h('p', { style: 'margin:0 0 4px;color:var(--text-3);font-size:12.5px;font-weight:600;text-transform:uppercase;letter-spacing:.06em' }, 'Original question'),
    h('p', { style: 'margin:0 0 16px;font-weight:600;font-size:16px' }, b.question),
    h('div', { class: 'md' }, renderMarkdown(b.answer, b.sources.map((s, i) => ({ ...s, idx: i + 1 })))),
    b.sources.length ? h('div', { class: 'panel', style: 'padding:12px 14px' }, h('b', { style: 'font-size:13px' }, 'Sources used'), h('ol', { style: 'margin:8px 0 0;padding-left:20px;font-size:13.5px' }, b.sources.map((s) => h('li', {}, h('a', { href: s.url, target: '_blank', rel: 'noopener noreferrer nofollow', style: 'color:var(--accent-2)' }, s.title), h('span', { style: 'color:var(--text-3)' }, ` · ${s.domain}`))))) : null,
    h('p', { style: 'margin-top:14px;color:var(--text-3);font-size:12.5px' }, `Saved ${fmtDate(b.created_at)} · used as reference ${b.times_used}× · helped ${b.helped_count}×`));
  const copy = h('button', { class: 'btn', type: 'button' }, 'Copy answer');
  const open = b.conversation_id && b.message_id ? h('button', { class: 'btn', type: 'button' }, 'Open conversation') : null;
  const m = modal({ title: 'Saved answer', body, footer: [copy, open], wide: true, onClose: () => { if (location.hash.startsWith('#/best/')) history.replaceState(null, '', '#/best'); } });
  copy.addEventListener('click', async () => { if (await copyText(b.answer)) toast('Answer copied', 'success'); });
  open?.addEventListener('click', () => { sessionStorage.setItem('focus-msg', b.message_id); m.close(); location.hash = `#/c/${b.conversation_id}`; });
}
