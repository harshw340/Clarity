import { icon } from './icons.js';
import { h, ico } from './util.js';

export function toast(message, kind = 'info', ms = 3600) {
  const el = h('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status' },
    h('span', { html: icon(kind === 'error' ? 'alert' : kind === 'success' ? 'check' : 'info', 18) }), h('span', {}, message));
  document.getElementById('toasts').append(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .25s'; setTimeout(() => el.remove(), 260); }, ms);
}

/** Show a modal. Returns {close, el, body}. */
export function modal({ title, body, footer, wide = false, onClose }) {
  const root = document.getElementById('modal-root');
  const prevFocus = document.activeElement;
  const closeBtn = h('button', { class: 'icon-btn', 'aria-label': 'Close', html: icon('x', 18) });
  const dialog = h('div', { class: `modal${wide ? ' wide' : ''}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
    h('div', { class: 'modal-head' }, h('h3', {}, title), closeBtn),
    h('div', { class: 'modal-body' }, body),
    footer ? h('div', { class: 'modal-foot' }, footer) : null);
  const backdrop = h('div', { class: 'modal-backdrop' }, dialog);
  const close = () => {
    document.removeEventListener('keydown', onKey, true);
    backdrop.remove();
    prevFocus?.focus?.();
    onClose?.();
  };
  const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
  document.addEventListener('keydown', onKey, true);
  backdrop.addEventListener('mousedown', (e) => { if (e.target === backdrop) close(); });
  closeBtn.addEventListener('click', close);
  root.append(backdrop);
  (dialog.querySelector('[autofocus]') || closeBtn).focus();
  return { close, el: dialog, body: dialog.querySelector('.modal-body') };
}

export function confirmDialog({ title, message, confirmLabel = 'Confirm', danger = false }) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (v) => { if (!settled) { settled = true; resolve(v); } };
    const cancel = h('button', { class: 'btn', type: 'button' }, 'Cancel');
    const ok = h('button', { class: `btn ${danger ? 'btn-danger' : 'btn-primary'}`, type: 'button', autofocus: true }, confirmLabel);
    const m = modal({ title, body: h('p', { style: 'margin:0;color:var(--text-2)' }, message), footer: [cancel, ok], onClose: () => done(false) });
    cancel.addEventListener('click', () => { done(false); m.close(); });
    ok.addEventListener('click', () => { done(true); m.close(); });
  });
}

/**
 * Anchored popover menu. items: [{label, icon, hint, danger, checked, onSelect} | 'sep' | {head}]
 */
export function menu(anchor, items, { align = 'left', direction = 'down' } = {}) {
  closeMenus();
  const root = document.getElementById('popover-root');
  const pop = h('div', { class: 'popover', role: 'menu' });
  for (const it of items) {
    if (it === 'sep') { pop.append(h('div', { class: 'menu-sep' })); continue; }
    if (it.head) { pop.append(h('div', { class: 'menu-head' }, it.head)); continue; }
    const b = h('button', { class: `menu-item${it.danger ? ' danger' : ''}`, role: 'menuitem', type: 'button' },
      it.icon ? ico(it.icon, 17) : null,
      h('span', { style: 'flex:1' }, it.label, it.hint ? h('small', {}, it.hint) : null),
      it.checked ? h('span', { class: 'check', html: icon('check', 16) }) : null);
    b.addEventListener('click', () => { closeMenus(); it.onSelect?.(); });
    pop.append(b);
  }
  root.append(pop);
  const r = anchor.getBoundingClientRect();
  const pw = pop.offsetWidth, ph = pop.offsetHeight, m = 8;
  let left = align === 'right' ? r.right - pw : r.left;
  left = Math.max(m, Math.min(left, window.innerWidth - pw - m));
  let top = direction === 'up' ? r.top - ph - 6 : r.bottom + 6;
  if (top + ph > window.innerHeight - m) top = Math.max(m, r.top - ph - 6);
  if (top < m) top = m;
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
  anchor.setAttribute('aria-expanded', 'true');
  const onDoc = (e) => { if (!pop.contains(e.target)) closeMenus(); };
  const onKey = (e) => { if (e.key === 'Escape') { closeMenus(); anchor.focus?.(); } };
  setTimeout(() => document.addEventListener('mousedown', onDoc), 0);
  document.addEventListener('keydown', onKey);
  pop._cleanup = () => { document.removeEventListener('mousedown', onDoc); document.removeEventListener('keydown', onKey); anchor.removeAttribute('aria-expanded'); };
  pop.querySelector('button')?.focus();
  return pop;
}

export function closeMenus() {
  document.querySelectorAll('#popover-root .popover').forEach((p) => { p._cleanup?.(); p.remove(); });
  document.dispatchEvent(new CustomEvent('menus-closed'));
}

export function emptyState({ iconName, title, text, action, small = false }) {
  return h('div', { class: `empty${small ? ' small' : ''}` },
    h('div', { class: 'e-ico', html: icon(iconName, 26) }), h('h3', {}, title), h('p', {}, text), action || null);
}

export function promptDialog({ title, label, value = '', confirmLabel = 'Save', maxLength = 120 }) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (v) => { if (!settled) { settled = true; resolve(v); } };
    const input = h('input', { class: 'input', type: 'text', value, maxlength: String(maxLength), autofocus: true, 'aria-label': label });
    const cancel = h('button', { class: 'btn', type: 'button' }, 'Cancel');
    const ok = h('button', { class: 'btn btn-primary', type: 'button' }, confirmLabel);
    const m = modal({ title, body: h('div', { class: 'field' }, h('label', {}, label), input), footer: [cancel, ok], onClose: () => done(null) });
    const submit = () => { const v = input.value.trim(); if (v) { done(v); m.close(); } };
    ok.addEventListener('click', submit);
    cancel.addEventListener('click', () => { done(null); m.close(); });
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
    setTimeout(() => { input.focus(); input.select(); }, 30);
  });
}
