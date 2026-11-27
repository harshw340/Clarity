import { icon } from './icons.js';
import { h } from './util.js';

const marked = window.marked?.marked || window.marked;
marked.use({ gfm: true, breaks: false });

// Every link in rendered content opens safely in a new tab.
window.DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') {
    node.setAttribute('target', '_blank');
    node.setAttribute('rel', 'noopener noreferrer nofollow');
  }
});

function highlight(code) {
  const lang = [...code.classList].find((c) => c.startsWith('language-'))?.slice(9);
  try {
    if (lang && window.hljs.getLanguage(lang)) {
      code.innerHTML = window.hljs.highlight(code.textContent, { language: lang, ignoreIllegals: true }).value;
    } else {
      code.innerHTML = window.hljs.highlightAuto(code.textContent).value;
    }
    code.classList.add('hljs');
  } catch { /* leave unhighlighted */ }
  return lang;
}

function enhanceCode(root) {
  root.querySelectorAll('pre').forEach((pre) => {
    const code = pre.querySelector('code') || pre;
    const lang = highlight(code) || 'text';
    const block = h('div', { class: 'code-block' },
      h('div', { class: 'code-head' }, h('span', {}, lang),
        h('button', { class: 'code-copy', type: 'button', 'aria-label': 'Copy code', html: `${icon('copy', 14)}<span>Copy code</span>` })),
    );
    pre.replaceWith(block);
    block.append(pre);
  });
}

function linkCitations(root, sources) {
  const byIdx = new Map((sources || []).map((s) => [s.idx, s]));
  if (!byIdx.size) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (n.parentElement?.closest('pre, code, a') ? NodeFilter.FILTER_REJECT : /\[\d{1,2}\]/.test(n.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    const frag = document.createDocumentFragment();
    let last = 0;
    node.nodeValue.replace(/\[(\d{1,2})\]/g, (m, n, offset) => {
      const src = byIdx.get(Number(n));
      if (!src) return m;
      frag.append(node.nodeValue.slice(last, offset));
      frag.append(h('a', { class: 'cite', href: src.url, title: `${src.title} — ${src.domain}` }, n));
      last = offset + m.length;
      return m;
    });
    frag.append(node.nodeValue.slice(last));
    node.replaceWith(frag);
  }
}

/** Markdown -> sanitised DocumentFragment with code blocks, tables and citation chips. */
export function renderMarkdown(text, sources = []) {
  const html = window.DOMPurify.sanitize(marked.parse(text || ''), { USE_PROFILES: { html: true } });
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  const root = tpl.content;
  root.querySelectorAll('table').forEach((t) => {
    const wrap = h('div', { class: 'table-wrap' });
    t.replaceWith(wrap);
    wrap.append(t);
  });
  enhanceCode(root);
  linkCitations(root, sources);
  return root;
}

/** Event delegation for the "Copy code" buttons inside rendered markdown. */
export function installCodeCopy(container) {
  container.addEventListener('click', async (e) => {
    const btn = e.target.closest('.code-copy');
    if (!btn) return;
    const code = btn.closest('.code-block').querySelector('pre').innerText;
    try { await navigator.clipboard.writeText(code); } catch { return; }
    btn.classList.add('done');
    btn.querySelector('span').textContent = 'Copied';
    setTimeout(() => { btn.classList.remove('done'); btn.querySelector('span').textContent = 'Copy code'; }, 1600);
  });
}
