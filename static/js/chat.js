import { api, streamSSE, ApiError } from './api.js';
import { icon } from './icons.js';
import { installCodeCopy, renderMarkdown } from './markdown.js';
import { state } from './store.js';
import { closeMenus, menu, modal, toast } from './ui.js';
import { copyText, fmtBytes, h, ico, truncate } from './util.js';

const $ = (id) => document.getElementById(id);
const REASONS = ['Incorrect information', 'Explanation was unclear', 'Not enough detail', 'Missing code examples', 'Did not answer my question', 'Poor structure', 'Other'];
const THANKS = 'Thanks for your feedback! This answer has been saved to improve future responses.';

const PROMPTS = [
  { icon: 'code', title: 'Explain a programming concept', sub: 'Clear explanations with examples', text: 'Explain closures in JavaScript with a simple example.', send: true },
  { icon: 'lightbulb', title: 'Help me solve a coding problem', sub: 'Debug, design or optimise code', text: "I'm trying to solve this coding problem:\n\n", send: false },
  { icon: 'globe', title: 'Research a topic', sub: 'Sourced answers from the web', text: 'Research the latest developments in ', send: false, research: 'on' },
  { icon: 'file', title: 'Summarize a document', sub: 'Attach a file, get the key points', text: 'Summarize the attached document in 5 key points.', send: false, attach: true },
  { icon: 'sparkles', title: 'Generate creative ideas', sub: 'Brainstorm without limits', text: 'Give me 10 creative project ideas for a weekend hackathon, grouped by difficulty.', send: true },
  { icon: 'list', title: 'Explain something step by step', sub: 'Break complex topics down', text: 'Explain step by step how ', send: false },
];

let streaming = null; // { controller }
let stick = true;
let pending = []; // composer attachments {id, name, size, status}
const badUi = new Map(); // messageId -> { reasons:Set, comment, weaknesses, dismissed }
let renderQueued = 0;
let lastDoneId = null;

// ---------------------------------------------------------------- init
export function initChat() {
  const input = $('input');
  installCodeCopy($('thread'));

  // Welcome prompts
  const grid = $('prompt-grid');
  PROMPTS.forEach((p) => grid.append(h('button', { class: 'prompt-card', type: 'button', onclick: () => usePrompt(p) },
    h('span', { class: 'pc-ico', html: icon(p.icon, 18) }), h('strong', {}, p.title), h('span', { class: 'pc-sub' }, p.sub))));

  $('composer').addEventListener('submit', (e) => { e.preventDefault(); if (streaming) stopStreaming(); else send(); });
  input.addEventListener('input', () => { autosize(); syncSend(); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!streaming) send(); }
  });
  $('attach-btn').addEventListener('click', () => $('file-input').click());
  $('file-input').addEventListener('change', (e) => { [...e.target.files].forEach(addAttachment); e.target.value = ''; });
  $('research-btn').addEventListener('click', openResearchMenu);
  const composer = $('composer');
  ['dragover', 'dragenter'].forEach((t) => composer.addEventListener(t, (e) => { if (e.dataTransfer?.types?.includes('Files')) e.preventDefault(); }));
  composer.addEventListener('drop', (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); [...e.dataTransfer.files].forEach(addAttachment); } });
  const scroll = $('chat-scroll');
  scroll.addEventListener('scroll', () => {
    stick = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
    $('scroll-down').hidden = stick || !state.messages.length;
  });
  $('scroll-down').addEventListener('click', () => { scroll.scrollTo({ top: scroll.scrollHeight, behavior: 'smooth' }); });
  $('send-btn').innerHTML = icon('send', 19);
  $('attach-btn').innerHTML = icon('paperclip', 19);
  $('scroll-down').innerHTML = icon('chevron', 18);
  updateResearchLabel();
  syncSend();
  renderThread();
}

function usePrompt(p) {
  const input = $('input');
  if (p.research) setResearch(p.research);
  input.value = p.text;
  autosize();
  syncSend();
  if (p.attach) { $('file-input').click(); }
  if (p.send) { send(); return; }
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

function autosize() {
  const i = $('input');
  i.style.height = 'auto';
  i.style.height = `${Math.min(i.scrollHeight, 220)}px`;
}

function syncSend() {
  const btn = $('send-btn');
  const busyUpload = pending.some((p) => p.status === 'loading');
  btn.classList.toggle('stop', !!streaming);
  btn.innerHTML = streaming ? icon('stop', 18) : icon('send', 19);
  btn.setAttribute('aria-label', streaming ? 'Stop generating' : 'Send message');
  btn.disabled = streaming ? false : (!$('input').value.trim() || busyUpload);
}

// ---------------------------------------------------------------- research mode
function updateResearchLabel() {
  const names = { auto: 'Auto', on: 'On', off: 'Off' };
  $('research-label').textContent = `Research: ${names[state.research]}`;
  $('research-btn').classList.toggle('active', state.research === 'on');
}
export function setResearch(mode) { state.research = mode; updateResearchLabel(); }

function openResearchMenu(e) {
  const configured = state.config.research.configured;
  const item = (id, label, hint) => ({ label, hint, checked: state.research === id, onSelect: () => { setResearch(id); if (id !== 'off' && !configured) toast('Web research is not configured on this server, so Clarity will say so instead of searching. See the README.', 'info', 5500); } });
  menu(e.currentTarget, [
    { head: configured ? 'Web research' : 'Web research · not configured yet' },
    item('auto', 'Auto', 'Search only when the question needs current or verifiable information'),
    item('on', 'Always research', 'Search the web and cite sources for this message'),
    item('off', 'Off', 'Answer from the model’s own knowledge'),
  ], { direction: 'up' });
}

// ---------------------------------------------------------------- attachments
async function addAttachment(file) {
  if (pending.length >= 5) { toast('You can attach up to 5 files per message.', 'error'); return; }
  const entry = { id: null, name: file.name, size: file.size, status: 'loading' };
  pending.push(entry);
  renderChips();
  syncSend();
  try {
    const res = await api.uploadAttachment(file);
    entry.id = res.id; entry.status = 'ready';
    if (res.truncated) toast(`“${file.name}” is long, so only the first part will be used.`, 'info', 4500);
  } catch (err) {
    pending = pending.filter((p) => p !== entry);
    toast(err.message, 'error', 5000);
  }
  renderChips();
  syncSend();
}

function renderChips() {
  const box = $('attach-chips');
  box.replaceChildren(...pending.map((p) => h('span', { class: `file-chip${p.status === 'loading' ? ' loading' : ''}` },
    h('span', { html: icon('file', 14) }), h('span', { class: 'n' }, p.name), h('small', {}, p.status === 'loading' ? 'uploading…' : fmtBytes(p.size)),
    h('button', { type: 'button', 'aria-label': `Remove ${p.name}`, html: icon('x', 12), onclick: () => { if (p.id) api.deleteAttachment(p.id).catch(() => {}); pending = pending.filter((x) => x !== p); renderChips(); syncSend(); } }))));
}

// ---------------------------------------------------------------- conversation lifecycle
export function newChat() {
  if (streaming) streaming.controller.abort();
  state.currentId = null;
  state.messages = [];
  badUi.clear();
  stick = true;
  renderThread();
  document.dispatchEvent(new CustomEvent('conversation-opened', { detail: null }));
  $('input').focus();
}

export async function openConversation(id, { focusMessage } = {}) {
  if (streaming) streaming.controller.abort();
  try {
    const data = await api.conversation(id);
    state.currentId = id;
    state.messages = data.messages;
    badUi.clear();
    document.dispatchEvent(new CustomEvent('conversation-opened', { detail: data.conversation }));
    renderThread();
    const scroll = $('chat-scroll');
    const target = focusMessage && document.querySelector(`[data-id="${focusMessage}"]`);
    if (target) { target.scrollIntoView({ block: 'center' }); target.classList.add('flash'); }
    else scroll.scrollTop = scroll.scrollHeight;
    return true;
  } catch (err) {
    toast(err.message, 'error');
    return false;
  }
}

export function isStreaming() { return !!streaming; }

function stopStreaming() { streaming?.controller.abort(); }

// ---------------------------------------------------------------- sending
async function send() {
  const input = $('input');
  const text = input.value.trim();
  if (!text || streaming) return;
  const ready = pending.filter((p) => p.status === 'ready');
  const body = { conversation_id: state.currentId, message: text, research: state.research, attachment_ids: ready.map((p) => p.id) };
  // Optimistic user bubble
  state.messages.push({ id: 'tmp-user', role: 'user', kind: 'normal', content: text, status: 'complete', attachments: ready.map((p) => ({ filename: p.name, size: p.size })), feedback: null });
  input.value = ''; autosize();
  pending = []; renderChips();
  stick = true;
  renderThread();
  await runStream('/api/chat', body);
}

async function runStream(url, body, { onFail } = {}) {
  const controller = new AbortController();
  streaming = { controller };
  closeMenus();
  syncSend();
  let sawError = false;
  try {
    await streamSSE(url, body, (ev) => { if (ev.type === 'error') sawError = true; handleEvent(ev); }, controller.signal);
  } catch (err) {
    if (err.name !== 'AbortError') {
      sawError = true;
      toast(err instanceof ApiError ? err.message : 'The connection was interrupted.', 'error', 5000);
    }
    // Re-sync from the server: it persisted whatever was generated (including partial answers).
    if (state.currentId) await resync(); else { state.messages = state.messages.filter((m) => m.id !== 'tmp-user'); renderThread(); }
    onFail?.(err);
  } finally {
    streaming = null;
    syncSend();
    document.dispatchEvent(new CustomEvent('conversations-changed'));
    renderThread();
  }
  return !sawError;
}

async function resync() {
  // After Stop or a dropped connection the server may need a moment to finalise the partial answer.
  for (let attempt = 0; attempt < 8; attempt += 1) {
    try {
      const data = await api.conversation(state.currentId);
      state.messages = data.messages;
      if (!data.messages.some((m) => m.status === 'streaming')) break;
    } catch { break; /* keep local state */ }
    await new Promise((r) => setTimeout(r, 400));
  }
  renderThread();
}

function liveMsg() { return [...state.messages].reverse().find((m) => m.status === 'streaming'); }

function handleEvent(ev) {
  switch (ev.type) {
    case 'conversation':
      state.currentId = ev.conversation.id;
      history.replaceState(null, '', `#/c/${ev.conversation.id}`);
      document.dispatchEvent(new CustomEvent('conversation-opened', { detail: ev.conversation }));
      break;
    case 'user_message': {
      const i = state.messages.findIndex((m) => m.id === 'tmp-user' || m.id === ev.message.id);
      if (i >= 0) state.messages.splice(i, 1, ev.message); else state.messages.push(ev.message);
      renderThread();
      break;
    }
    case 'meta': {
      const m = { id: ev.message_id, role: 'assistant', kind: ev.kind, parent_id: ev.parent_id, question_id: ev.question_id, content: '', status: 'streaming', sources: [], followups: [], feedback: null, _status: { phase: 'start', message: 'Thinking…' } };
      state.messages.push(m);
      renderThread();
      break;
    }
    case 'learning': { const m = liveMsg(); if (m) { m.learning = { saved_answers: ev.saved_answers, corrections: ev.corrections }; m.examples_used = ev.saved_answers.length + ev.corrections.length; refreshLive(m); } break; }
    case 'status': { const m = liveMsg(); if (m) { m._status = ev; refreshLive(m); } break; }
    case 'research': { const m = liveMsg(); if (m) { m._researching = true; m.research_used = true; m._status = { phase: 'searching', message: 'Searching the web…' }; refreshLive(m); } break; }
    case 'notice': { const m = liveMsg(); if (m) { (m._notices ||= []).push(ev.message); refreshLive(m); } break; }
    case 'sources': { const m = liveMsg(); if (m) { m.sources = ev.sources; m.research_used = true; refreshLive(m); } break; }
    case 'reset': { const m = liveMsg(); if (m) { m.content = ''; refreshLive(m); } break; }
    case 'token': { const m = liveMsg(); if (m) { m.content += ev.text; m._status = null; queueBody(m); } break; }
    case 'done': {
      lastDoneId = ev.message.id;
      const i = state.messages.findIndex((x) => x.id === ev.message.id);
      if (i >= 0) state.messages[i] = ev.message; else state.messages.push(ev.message);
      renderThread();
      break;
    }
    case 'verification': {
      const m = state.messages.find((x) => x.id === lastDoneId);
      if (m) { m.verification = ev.verification; renderThread(); }
      break;
    }
    case 'error': {
      if (ev.message_obj) {
        const i = state.messages.findIndex((x) => x.id === ev.message_obj.id);
        if (i >= 0) state.messages[i] = ev.message_obj; else state.messages.push(ev.message_obj);
      }
      renderThread();
      break;
    }
    default: break;
  }
}

// ---------------------------------------------------------------- rendering
function scrollIfStuck() {
  if (!stick) return;
  const s = $('chat-scroll');
  s.scrollTop = s.scrollHeight;
}

function queueBody(m) {
  if (renderQueued) return;
  renderQueued = requestAnimationFrame(() => {
    renderQueued = 0;
    if (m.status !== 'streaming' || !state.messages.includes(m)) return; // finished or replaced meanwhile
    const node = document.querySelector(`[data-id="${m.id}"]`);
    const body = node?.querySelector('.md');
    if (!body) { refreshLive(m); return; }
    node.querySelector('.progress')?.remove();
    body.replaceChildren(renderMarkdown(m.content, m.sources));
    body.classList.add('cursor');
    scrollIfStuck();
  });
}

function refreshLive(m) {
  const old = document.querySelector(`[data-id="${m.id}"]`);
  if (!old || m.status !== 'streaming') { renderThread(); return; }
  const fresh = assistantNode(m, {});
  old.replaceWith(fresh.matches('.msg-ai') ? fresh : fresh.querySelector('.msg-ai'));
  scrollIfStuck();
}

export function renderThread() {
  const thread = $('thread');
  const welcome = $('welcome');
  const empty = state.messages.length === 0;
  welcome.hidden = !empty;
  thread.hidden = empty;
  const byParent = {};
  state.messages.filter((m) => m.kind === 'improved' && m.parent_id).forEach((m) => { (byParent[m.parent_id] ||= []).push(m); });
  const normals = state.messages.filter((m) => m.kind !== 'improved');
  const lastNormalAssistant = [...normals].reverse().find((m) => m.role === 'assistant');
  const lastOverall = [...state.messages].reverse().find((m) => m.role === 'assistant');
  const nodes = normals.map((m) => (m.role === 'user' ? userNode(m, state.messages) : assistantNode(m, { byParent, lastNormal: lastNormalAssistant && m.id === lastNormalAssistant.id && state.messages[state.messages.length - 1] === (byParent[m.id]?.slice(-1)[0] ?? m) })));
  thread.replaceChildren(...nodes);
  if (lastOverall && lastOverall.status === 'complete' && lastOverall.followups?.length && !streaming) {
    thread.append(h('div', { class: 'followups' }, lastOverall.followups.map((f) => h('button', { class: 'followup', type: 'button', onclick: () => { $('input').value = f; autosize(); syncSend(); send(); } }, f))));
  }
  scrollIfStuck();
}

function userNode(m) {
  const wrap = h('div', { class: 'msg msg-user', 'data-id': m.id });
  if (m.attachments?.length) wrap.append(h('div', { class: 'user-attach' }, m.attachments.map((a) => h('span', { class: 'file-chip' }, h('span', { html: icon('file', 14) }), h('span', { class: 'n' }, a.filename)))));
  const bubble = h('div', { class: 'user-bubble' }, m.content);
  wrap.append(bubble);
  if (!m.id.startsWith('tmp')) {
    wrap.append(h('div', { class: 'user-actions' },
      h('button', { class: 'act', type: 'button', 'aria-label': 'Edit and resend', title: 'Edit and resend', html: icon('edit', 15), onclick: () => startEdit(m, wrap) }),
      h('button', { class: 'act', type: 'button', 'aria-label': 'Copy message', title: 'Copy', html: icon('copy', 15), onclick: async (e) => { const b = e.currentTarget; if (await copyText(m.content)) flashDone(b, icon('check', 15), icon('copy', 15)); } })));
  }
  return wrap;
}

function flashDone(btn, doneHtml, restoreHtml) {
  btn.classList.add('done'); btn.innerHTML = doneHtml;
  setTimeout(() => { btn.classList.remove('done'); btn.innerHTML = restoreHtml; }, 1400);
}

function startEdit(m, wrap) {
  if (streaming) { toast('Wait for the current answer to finish, or press Stop.', 'info'); return; }
  const ta = h('textarea', { 'aria-label': 'Edit message', maxlength: '12000' });
  ta.value = m.content;
  const save = h('button', { class: 'btn btn-primary btn-sm', type: 'button' }, 'Save & resend');
  const cancel = h('button', { class: 'btn btn-sm', type: 'button' }, 'Cancel');
  const box = h('div', { class: 'edit-box' }, ta, h('div', { class: 'row' }, cancel, save));
  wrap.replaceChildren(box);
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  cancel.addEventListener('click', renderThread);
  const go = async () => {
    const text = ta.value.trim();
    if (!text) return;
    const idx = state.messages.findIndex((x) => x.id === m.id);
    state.messages = state.messages.slice(0, idx + 1);
    state.messages[idx] = { ...m, content: text };
    stick = true;
    renderThread();
    await runStream(`/api/messages/${m.id}/edit`, { content: text, research: state.research });
  };
  save.addEventListener('click', go);
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) go(); if (e.key === 'Escape') renderThread(); });
}

function avatarSvg() {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'ai-avatar');
  svg.setAttribute('viewBox', '0 0 32 32');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(NS, 'use');
  use.setAttribute('href', '#logo-mark');
  svg.append(use);
  return svg;
}

function tagEl(cls, iconName, text, title) {
  return h('span', { class: `tag ${cls}`, title: title || null }, h('span', { html: icon(iconName, 12) }), text);
}

function assistantNode(m, ctx = {}) {
  const byParent = ctx.byParent || {};
  const improved = m.kind === 'improved';
  const live = m.status === 'streaming';
  const card = h('div', { class: 'ai-card' });

  // header + tags
  const head = h('div', { class: 'ai-head' });
  if (improved) head.append(h('span', { class: 'improved-title', style: 'margin:0' }, h('span', { html: icon('sparkles', 16) }), 'Improved Response'));
  else head.append('Clarity');
  if (m.research_used) head.append(tagEl('tag-research', 'globe', m.sources?.length ? `Researched ${m.sources.length} sources` : 'Research mode'));
  const L = m.learning;
  if (L && (L.saved_answers?.length || L.corrections?.length)) {
    const parts = [];
    if (L.saved_answers.length) parts.push(`${L.saved_answers.length} saved answer${L.saved_answers.length > 1 ? 's' : ''}`);
    if (L.corrections.length) parts.push(`${L.corrections.length} past correction${L.corrections.length > 1 ? 's' : ''}`);
    const title = ['Used as guidance for this answer:', ...L.saved_answers.map((x) => `• ${truncate(x.question, 70)} (${Math.round(x.similarity * 100)}% similar)`), ...L.corrections.map((x) => `• Avoided mistake from: ${truncate(x.question, 60)}`)].join('\n');
    head.append(tagEl('tag-learn', 'brain', `Informed by ${parts.join(' + ')}`, title));
  }
  card.append(head);

  for (const note of [m.research_note, ...(m._notices || [])].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i)) {
    card.append(h('div', { class: 'notice' }, h('span', { html: icon('alert', 17) }), h('span', {}, note)));
  }

  if (live && !m.content) {
    const researching = m._researching && ['searching', 'reading', 'verifying'].includes(m._status?.phase);
    card.append(researching
      ? h('div', { class: 'progress research' }, h('span', { class: 'ico', html: icon('globe', 16) }), h('span', {}, `Research mode · ${m._status.message}`))
      : (m._status && m._status.phase !== 'start' && m._status.phase !== 'writing'
        ? h('div', { class: 'progress' }, h('span', {}, m._status.message))
        : h('div', { class: 'typing', 'aria-label': 'Clarity is thinking' }, h('i'), h('i'), h('i'))));
  }

  const body = h('div', { class: `md${live && m.content ? ' cursor' : ''}` });
  if (m.content) body.append(renderMarkdown(m.content, m.sources));
  if (m.content || !live) card.append(body);

  if (m.status === 'error') {
    card.append(h('div', { class: 'notice error' }, h('span', { html: icon('alert', 17) }), h('span', {}, m.error || 'Something went wrong.'),
      !improved ? h('button', { class: 'btn btn-sm retry', type: 'button', onclick: () => regenerate(m) }, h('span', { html: icon('refresh', 14) }), 'Retry') : null));
  }
  if (m.status === 'stopped') card.append(h('div', { class: 'stopped-note' }, 'Generation stopped.'));

  if (m.sources?.length) card.append(sourcesPanel(m));
  if (m.verification) card.append(verificationPanel(m));

  if (m.status === 'complete') {
    const actions = h('div', { class: 'ai-actions' },
      h('button', { class: 'act', type: 'button', onclick: async (e) => { const b = e.currentTarget; if (await copyText(m.content)) { b.classList.add('done'); b.lastChild.textContent = 'Copied'; setTimeout(() => { b.classList.remove('done'); b.lastChild.textContent = 'Copy answer'; }, 1400); } } }, h('span', { html: icon('copy', 15) }), h('span', {}, 'Copy answer')));
    if (ctx.lastNormal && !improved && !byParent[m.id]) actions.append(h('button', { class: 'act', type: 'button', onclick: () => regenerate(m) }, h('span', { html: icon('refresh', 15) }), h('span', {}, 'Regenerate')));
    card.append(actions, feedbackNode(m, !!byParent[m.id]));
  }

  const row = h('div', { class: 'msg msg-ai', 'data-id': m.id }, improved ? null : avatarSvg(), card);
  const kids = byParent[m.id];
  if (!kids?.length) return improved ? h('div', { class: 'improved-wrap' }, row) : row;
  const frag = h('div', { class: improved ? 'improved-wrap' : '' }, row, ...kids.map((k) => assistantNode(k, { byParent, lastNormal: false })));
  if (!improved) frag.dataset.group = m.id;
  return frag;
}

function sourcesPanel(m) {
  const list = h('div', { class: 'source-grid' }, m.sources.map((s) => h('a', { class: 'source', href: s.url, target: '_blank', rel: 'noopener noreferrer nofollow', title: s.title },
    h('div', { class: 'source-top' }, h('span', { class: 'source-n' }, s.idx), h('span', { class: 'source-domain' }, s.domain)),
    h('div', { class: 'source-title' }, s.title),
    h('div', { class: 'source-meta' },
      h('span', { class: `rel rel-${s.reliability}` }, `${s.reliability} reliability`),
      s.published ? h('span', { class: 'rel rel-neutral' }, s.published) : null,
      h('span', { class: 'rel rel-neutral' }, s.fetched ? 'page read' : 'snippet only')))));
  const open = m.status === 'streaming' || !!m._justResearched || true;
  return h('details', { class: 'panel', open }, h('summary', {}, h('span', { html: icon('globe', 16) }), `Sources (${m.sources.length})`, h('span', { class: 'chev', html: icon('chevron', 16) })),
    h('div', { class: 'panel-body' }, list, h('p', { class: 'verify-foot' }, 'Links come from live search results. Clarity does not claim to have checked every website.')));
}

function verificationPanel(m) {
  const v = m.verification;
  const counts = v.claims.reduce((a, c) => { a[c.status] = (a[c.status] || 0) + 1; return a; }, {});
  const labels = { supported: ['Supported by 2+ sources', 'rel-high', 'check'], single_source: ['Single source', 'rel-medium', 'info'], conflicting: ['Sources conflict', 'rel-low', 'alert'], unsupported: ['Not found in sources', 'rel-low', 'alert'] };
  const summary = Object.entries(counts).map(([k, n]) => `${n} ${labels[k][0].toLowerCase()}`).join(' · ');
  return h('details', { class: 'panel' }, h('summary', {}, h('span', { html: icon('shield', 16) }), 'Verification', h('small', { style: 'color:var(--text-3);font-weight:500' }, summary), h('span', { class: 'chev', html: icon('chevron', 16) })),
    h('div', { class: 'panel-body' },
      v.claims.map((c) => h('div', { class: 'verify-row' }, h('span', { class: `rel ${labels[c.status][1]} verify-status` }, labels[c.status][0]),
        h('div', {}, h('div', {}, c.claim, c.sources.length ? h('span', { class: 'verify-note' }, `  · sources ${c.sources.join(', ')}`) : null), c.note ? h('div', { class: 'verify-note' }, c.note) : null))),
      v.conflicts?.length ? h('div', { class: 'conflict' }, h('b', {}, 'Conflicting information: '), v.conflicts.join(' ')) : null,
      h('p', { class: 'verify-foot' }, 'This is a model-assisted cross-check of the answer against the retrieved sources. It reduces, but does not remove, the risk of errors.')));
}

// ---------------------------------------------------------------- feedback
function feedbackNode(m, hasImproved) {
  const box = h('div', { class: 'feedback' });
  const fb = m.feedback;
  if (!fb) {
    const good = h('button', { class: 'fb-btn good', type: 'button', 'aria-label': 'Good answer' }, h('span', { html: icon('thumbUp', 16) }), 'Good Answer');
    const bad = h('button', { class: 'fb-btn bad', type: 'button', 'aria-label': 'Needs improvement' }, h('span', { html: icon('thumbDown', 16) }), 'Needs Improvement');
    box.append(h('span', { class: 'q' }, 'Was this answer helpful?'), good, bad);
    good.addEventListener('click', () => rate(m, 'good', [good, bad]));
    bad.addEventListener('click', () => rate(m, 'bad', [good, bad]));
    return box;
  }
  if (fb.rating === 'good') {
    box.append(h('div', { class: 'fb-result good' }, h('span', { html: icon('check', 18) }), h('span', {}, THANKS),
      m.saved_answer_id ? h('a', { href: `#/best/${m.saved_answer_id}` }, 'View in Best Answers') : null,
      h('span', { class: 'spacer' }),
      h('button', { class: 'linkish', type: 'button', onclick: () => undoRating(m) }, 'Undo')));
    return box;
  }
  // bad
  if (hasImproved) {
    box.append(h('div', { class: 'fb-result bad' }, h('span', { html: icon('thumbDown', 16) }), h('span', {}, 'Feedback saved. See the Improved Response below.'),
      h('span', { class: 'spacer' }), h('button', { class: 'linkish', type: 'button', onclick: () => { badUi.set(m.id, { reasons: new Set(fb.reasons || []), comment: fb.comment || '', weaknesses: [] }); improveAgainPanel(m); } }, 'Improve again')));
    return box;
  }
  const ui = badUi.get(m.id) || { reasons: new Set(fb.reasons || []), comment: fb.comment || '', weaknesses: [], dismissed: false };
  badUi.set(m.id, ui);
  if (ui.dismissed) {
    box.append(h('div', { class: 'fb-result bad' }, h('span', { html: icon('thumbDown', 16) }), h('span', {}, 'Feedback saved.'), h('span', { class: 'spacer' }),
      h('button', { class: 'linkish', type: 'button', onclick: () => { ui.dismissed = false; renderThread(); } }, 'Improve this answer')));
    return box;
  }
  box.append(improvePanel(m, ui));
  return box;
}

function improveAgainPanel(m) {
  const ui = badUi.get(m.id);
  const target = document.querySelector(`[data-id="${m.id}"] .feedback`);
  if (target) target.replaceChildren(improvePanel(m, ui));
}

function improvePanel(m, ui) {
  const chips = REASONS.map((r) => {
    const b = h('button', { class: 'reason', type: 'button', 'aria-pressed': ui.reasons.has(r) ? 'true' : 'false' }, r);
    b.addEventListener('click', () => { ui.reasons.has(r) ? ui.reasons.delete(r) : ui.reasons.add(r); b.setAttribute('aria-pressed', ui.reasons.has(r)); });
    return b;
  });
  const ta = h('textarea', { class: 'input', placeholder: 'Tell us more (optional) — what was wrong or missing?', maxlength: '2000', 'aria-label': 'Additional explanation' });
  ta.value = ui.comment || '';
  ta.addEventListener('input', () => { ui.comment = ta.value; });
  const go = h('button', { class: 'btn btn-primary', type: 'button' }, h('span', { html: icon('sparkles', 16) }), 'Generate improved answer');
  const skip = h('button', { class: 'btn btn-ghost', type: 'button' }, 'Not now');
  go.addEventListener('click', () => improve(m, ui));
  skip.addEventListener('click', () => { ui.dismissed = true; renderThread(); });
  return h('div', { class: 'improve-panel' },
    h('h4', {}, 'What could be improved?'),
    h('p', { class: 'sub' }, 'Your feedback has been saved. Pick anything that applies and Clarity will rewrite the answer.'),
    h('div', { class: 'reason-chips' }, chips),
    ui.weaknesses?.length ? h('ul', { class: 'weak-list' }, h('b', {}, 'Possible weaknesses we noticed'), ui.weaknesses.map((w) => h('li', {}, w))) : null,
    ta, h('div', { class: 'row' }, go, skip));
}

async function rate(m, rating, buttons) {
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const res = await api.feedback(m.id, rating);
    m.feedback = { rating, reasons: [], comment: '' };
    if (rating === 'good') {
      m.saved_answer_id = res.best_answer_id;
      toast('Saved to Best Answers', 'success');
      document.dispatchEvent(new CustomEvent('saved-changed'));
    } else {
      m.saved_answer_id = null;
      badUi.set(m.id, { reasons: new Set(), comment: '', weaknesses: res.weaknesses || [], dismissed: false });
      document.dispatchEvent(new CustomEvent('saved-changed'));
    }
    renderThread();
    if (rating === 'bad') document.querySelector(`[data-id="${m.id}"] .improve-panel`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } catch (err) {
    buttons.forEach((b) => { b.disabled = false; });
    toast(err.message, 'error');
  }
}

async function undoRating(m) {
  try {
    await api.clearFeedback(m.id);
    m.feedback = null; m.saved_answer_id = null;
    document.dispatchEvent(new CustomEvent('saved-changed'));
    renderThread();
  } catch (err) { toast(err.message, 'error'); }
}

async function improve(m, ui) {
  if (streaming) { toast('Please wait for the current response to finish.', 'info'); return; }
  m.feedback = { rating: 'bad', reasons: [...ui.reasons], comment: ui.comment };
  stick = true;
  await runStream(`/api/messages/${m.id}/improve`, { reasons: [...ui.reasons], comment: ui.comment, research: state.research });
  badUi.delete(m.id);
  document.dispatchEvent(new CustomEvent('saved-changed'));
}

async function regenerate(m) {
  if (streaming) return;
  const idx = state.messages.findIndex((x) => x.id === m.id);
  state.messages = state.messages.slice(0, idx);
  stick = true;
  renderThread();
  await runStream(`/api/messages/${m.id}/regenerate`, { research: state.research });
}
