export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function parseError(res) {
  try {
    const data = await res.json();
    return new ApiError(data?.error?.message || `Request failed (${res.status})`, res.status);
  } catch {
    return new ApiError(`Request failed (${res.status})`, res.status);
  }
}

async function request(method, url, body) {
  let res;
  try {
    res = await fetch(url, {
      method,
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError('Cannot reach the Clarity server. Check that it is running.', 0);
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return null;
  return res.json();
}

const qs = (params) => {
  const p = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v); });
  const s = p.toString();
  return s ? `?${s}` : '';
};

/**
 * POST and read a server-sent-event stream. Calls onEvent for every parsed event.
 * Resolves when the stream ends; rejects with ApiError for HTTP-level failures.
 */
export async function streamSSE(url, body, onEvent, signal) {
  let res;
  try {
    res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}), signal });
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new ApiError('Cannot reach the Clarity server. Check that it is running.', 0);
  }
  if (!res.ok) throw await parseError(res);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) !== -1) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      for (const line of chunk.split('\n')) {
        if (!line.startsWith('data:')) continue;
        try { onEvent(JSON.parse(line.slice(5).trim())); } catch (err) { console.error('Bad stream event', err); }
      }
    }
  }
}

export const api = {
  config: () => request('GET', '/api/config'),
  settings: () => request('GET', '/api/settings'),
  saveSettings: (s) => request('PUT', '/api/settings', s),
  conversations: (q) => request('GET', `/api/conversations${qs({ q })}`),
  conversation: (id) => request('GET', `/api/conversations/${id}`),
  patchConversation: (id, body) => request('PATCH', `/api/conversations/${id}`, body),
  deleteConversation: (id) => request('DELETE', `/api/conversations/${id}`),
  clearConversation: (id) => request('POST', `/api/conversations/${id}/clear`, {}),
  exportUrl: (id, format) => `/api/conversations/${id}/export?format=${format}`,
  feedback: (id, rating) => request('POST', `/api/messages/${id}/feedback`, { rating }),
  clearFeedback: (id) => request('DELETE', `/api/messages/${id}/feedback`),
  bestAnswers: (params) => request('GET', `/api/best-answers${qs(params)}`),
  bestAnswer: (id) => request('GET', `/api/best-answers/${id}`),
  deleteBest: (id) => request('DELETE', `/api/best-answers/${id}`),
  analytics: () => request('GET', '/api/analytics'),
  clearData: (scope) => request('DELETE', `/api/data${qs({ scope })}`),
  async uploadAttachment(file) {
    const fd = new FormData();
    fd.append('file', file);
    let res;
    try { res = await fetch('/api/attachments', { method: 'POST', body: fd }); }
    catch { throw new ApiError('Upload failed: cannot reach the server.', 0); }
    if (!res.ok) throw await parseError(res);
    return res.json();
  },
  deleteAttachment: (id) => request('DELETE', `/api/attachments/${id}`),
};
