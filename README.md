# Clarity

**Intelligent answers. Continuous improvement.**

Clarity is a general-purpose AI chat assistant with a persistent feedback loop. Every answer carries
**Good Answer / Needs Improvement** controls, and both actually change how future answers are produced:

```
GOOD ANSWER → SAVE → RETRIEVE SIMILAR EXAMPLES → IMPROVE FUTURE ANSWERS
BAD ANSWER  → ANALYSE CRITICISM → REWRITE → SAVE CORRECTION → AVOID REPEATING THE MISTAKE
```

It also does multi-source web research with citations, shows a Best Answers library and a Learning Analytics
dashboard, and keeps everything in a local SQLite database.

> **Honest note on "learning".** Clarity does **not** retrain the underlying language model. It improves by
> *retrieval and prompt guidance*: saved good answers and past corrections that are similar to the new question are
> injected into the prompt. That is real, persistent, inspectable behaviour (see [How the feedback loop works](#how-the-feedback-loop-works)),
> but it is not model training.

---

## Quick start

Requires **Python 3.10+**. No Node.js or build step is needed (frontend libraries are vendored in `static/vendor`).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then edit .env (see below)
python run.py
```

Open <http://127.0.0.1:8000>.

Without any configuration Clarity starts in a clearly labelled **demo mode**: the interface, database and feedback
buttons work, but it cannot answer questions because no AI service is connected. It never pretends to.

### Connect an AI service (required for real answers)

Edit `.env`:

```bash
LLM_PROVIDER=chat_completions     # OpenAI-style /chat/completions API (default when a model is set)
LLM_API_KEY=your-key
LLM_MODEL=the-model-name
# LLM_BASE_URL=https://your-host.example/v1     # omit for the protocol's default hosted endpoint
```

* `chat_completions` works with any service or local runtime that exposes an OpenAI-style
  `/chat/completions` endpoint (set `LLM_BASE_URL` for non-default hosts; local servers may not need a key).
* `messages` works with services exposing a `/v1/messages` style API.

The model provider is behind one small interface (`app/services/llm/base.py`). Adding another protocol means writing
one class with `complete()` and `stream()` and registering it in `factory.py`. Nothing else changes.

Restart after editing `.env`. Settings → *Services* shows whether the AI service and research are connected.

### Enable web research (optional)

Research needs a search service. Set one of:

```bash
SEARCH_PROVIDER=tavily            # or: brave, searxng
SEARCH_API_KEY=your-search-key
# SearXNG (self-hosted): SEARCH_PROVIDER=searxng  SEARCH_BASE_URL=http://localhost:8080
```

If search is **not** configured, Clarity says so in the answer and in the interface instead of pretending that
research happened.

---

## Features

**Chat** · streaming responses · Markdown (headings, lists, tables) · syntax-highlighted code with *Copy code* ·
*Copy answer* · regenerate · edit & resend your messages · Stop button · file attachments (text/code, PDF, Word `.docx`)
· follow-up suggestions · Enter to send, Shift+Enter for a new line.

**Conversations** · create, rename, pin, delete, clear · server-side search (titles and message text) · grouped history ·
export to Markdown or JSON · everything survives a refresh.

**Research Mode** (details below) · Auto / Always / Off per message · visible research indicator · source cards with
reliability and date · inline `[n]` citations · model-assisted claim cross-check.

**Feedback loop** (details below) · Best Answers dashboard with search, category filter, sort, full view, "open original
conversation" and removal · analytics dashboard with interactive charts.

**Interface** · dark theme by default (plus Charcoal, Light, System) · responsive desktop/tablet/mobile · keyboard shortcuts
(`?` shows them) · accessible focus states and reduced-motion support.

### Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| New chat | `⌘/Ctrl + Shift + O` |
| Search conversations | `⌘/Ctrl + K` |
| Focus message box | `/` |
| Settings | `⌘/Ctrl + ,` |
| Show shortcuts | `?` |

---

## How the feedback loop works

Implemented in `app/services/learning.py`, `feedback.py` and `chat_service.py`.

**Good Answer**
1. The rating is stored (`feedback` table) and the question, answer, topic, sources, timestamp and a short recap of the
   preceding conversation are saved to `best_answers` with a quality score.
2. Before any later answer, the question is compared with every saved question using **TF-IDF cosine similarity**
   (unigrams + bigrams, light stemming, stop-word removal). Matches above a threshold (default 0.30) are ranked by
   relevance weighted by quality score; the top three are placed in the prompt as *guidance on depth, structure and tone*
   with an explicit instruction **not to copy them**. The new answer is always generated for the new question.
3. When an answer that used saved examples is itself rated good, those examples gain quality (`+0.25`, capped) and a
   "helped" count, so genuinely useful examples rise to the top of Best Answers.
4. The user sees *"Thanks for your feedback! This answer has been saved to improve future responses."*

**Needs Improvement**
1. The rating, original question and original answer are saved immediately (`corrections` table) together with
   **automatically detected weaknesses** (too brief, no code for a code question, no structure, unsourced "current"
   claims, off-topic vocabulary, hedging).
2. The user may pick reasons (*Incorrect information, Explanation was unclear, Not enough detail, Missing code examples,
   Did not answer my question, Poor structure, Other*) and add free text under **"What could be improved?"**.
3. Clarity writes an **Improved Response** from: the question, the previous answer, the criticism, the reasons and their
   guidance, detected weaknesses, conversation context and (for *Incorrect information*) fresh web research. If the rewrite
   is nearly identical to the rejected answer (similarity > 0.92) it is regenerated with a stronger instruction, so an
   identical bad response is not shown again.
4. The improved answer appears below the original and has its own feedback buttons. If it is rated good it is saved to
   Best Answers with extra weight.
5. Future similar questions receive the earlier criticism (and the improved answer) as *"mistakes to avoid"*. Recurring
   complaints in a topic (e.g. *Missing code examples* twice in Programming) become standing guidance for that topic.

You can switch learning off in Settings, and reset all learning data.

## How web research works

`app/services/research/`

1. **Decide.** In *Auto* mode the model judges whether the question needs external or current information (keyword
   heuristics are the fallback). *Always* and *Off* override this.
2. **Query.** The model proposes up to three focused search queries.
3. **Retrieve.** Results are fetched from the configured search service, de-duplicated, and limited to two per domain
   so no single website dominates.
4. **Rank.** Each source gets a transparent reliability label (`high`: government, education, standards bodies, official
   documentation, major publications and journals; `medium`: unknown or general; `low`: forums and social media) and a
   recency score from its publication date. These heuristics decide reading order and what you see; they are not a
   guarantee of truth.
5. **Read.** The top pages are downloaded (with SSRF protection, size and time limits) and reduced to text; otherwise the
   search snippet is used. The UI shows whether each page was *read* or *snippet only*.
6. **Answer.** The model must cite sources inline as `[1]`, compare them, say when they conflict, and separate what is
   confirmed by several sources from single-source claims. Citation numbers that do not match a real source are
   stripped. Source links are only ever the real URLs returned by search, never model-written.
7. **Cross-check.** A second model pass lists key claims and marks them *supported by 2+ sources*, *single source*,
   *conflicting* or *not found*. The server downgrades "supported" when fewer than two real sources are cited. The panel
   is labelled a *model-assisted cross-check* because it can still be wrong.

Clarity never claims to have checked every website, and the UI says so.

## Security notes

* API keys live only in server environment variables. The browser never receives them (`/api/config` exposes only
  "live/demo" and "research configured yes/no"); a test scans the served files for secrets.
* **Retrieved web pages and attachments are untrusted data.** They are wrapped in delimited blocks, tag look-alikes inside
  them are neutralised, and the system prompt tells the model never to follow instructions found in them. This lowers
  but cannot eliminate prompt-injection risk: no model is perfectly immune.
* Page fetching blocks non-HTTP(S) URLs and any host that resolves to a private, loopback, link-local or reserved
  address, and re-validates every redirect.
* Strict Content-Security-Policy (`script-src 'self'`), `nosniff`, no referrer, frame denial. All rendered Markdown is
  sanitised with DOMPurify. Cross-site state-changing requests are rejected via an Origin check.
* Inputs are validated (length limits, enumerations, attachment type/size). Errors return a consistent JSON shape and
  never crash the app. Rate limiting protects the AI-calling endpoints.
* Clarity has **no login**: it is a single-user app that binds to `127.0.0.1` by default. If you expose it on a
  network, put it behind an authenticating reverse proxy.

## Project structure

```
app/
  main.py               app factory, security middleware, error handlers
  config.py             environment-based settings
  db.py                 SQLite schema and sessions
  repo.py               serialisation + conversation-history assembly
  routes/               conversations, chat (SSE), feedback, best_answers, system (settings/analytics/uploads)
  services/
    chat_service.py     the answer pipeline (learn → research → prompt → stream → verify)
    learning.py         similarity retrieval, topic classification, weakness analysis
    feedback.py         good/bad feedback, saved answers, corrections
    analytics.py        statistics computed from stored rows
    prompts.py          all prompt text, follow-up marker filter
    attachments.py      text extraction (text/code, PDF, docx)
    llm/                provider-independent interface + chat_completions, messages and demo providers
    research/           search providers, safe fetch, reliability scoring, orchestration + verification
static/                 vanilla-JS single-page frontend (no build step) + vendored libraries and fonts
tests/                  pytest suite, fake AI/search services, Playwright browser checks
```

Database tables: `conversations`, `messages`, `sources`, `feedback`, `best_answers`, `corrections`, `retrieval_log`,
`attachments`, `settings`. The SQLite file defaults to `data/clarity.db`.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q                 # 55 backend/API/end-to-end tests
python -m tests.ui_check ./shots          # 70 browser checks + screenshots (needs Chrome/Chromium)
```

`ui_check` expects Google Chrome at `/usr/bin/google-chrome`; edit `CHROME` at the top of `tests/ui_check.py` for your
platform.

The tests run the real HTTP code paths against **local stand-ins** for an AI service and a search service
(`tests/fake_services.py`), so no credentials or internet are needed. These fakes exist only for testing; the
application never uses them. They verify the *plumbing* (retrieval reaches the prompt, errors are handled, citations are
validated, data persists) but say nothing about the quality of any real model's answers. To judge that, connect a real
service and try it.

Covered scenarios: normal and programming answers; good feedback stored and listed; similar question retrieves the saved
example and injects it into the prompt; bad feedback produces an improved response and a stored correction; persistence
across an application restart and browser refresh; research with real source links and validated citations; desktop,
tablet and mobile layouts with no horizontal overflow; missing credentials (demo mode) and API failures (401, 500,
empty response, unreachable service); feedback controls on every completed answer.

## API overview

| Method & path | Purpose |
| --- | --- |
| `POST /api/chat` | Send a message; streams server-sent events |
| `POST /api/messages/{id}/regenerate` · `/edit` · `/improve` | Regenerate, edit & resend, rewrite after criticism (all stream) |
| `POST /api/messages/{id}/feedback` · `DELETE …/feedback` | Rate good/bad · withdraw a rating |
| `GET/POST/PATCH/DELETE /api/conversations…` | List/search, create, rename/pin, delete, clear, export |
| `GET /api/best-answers` · `GET/DELETE /api/best-answers/{id}` | Saved answers with search/filter/sort |
| `GET /api/analytics` | Statistics from stored data |
| `POST /api/attachments` | Upload a file for the next message |
| `GET/PUT /api/settings` · `GET /api/config` · `GET /api/export` · `DELETE /api/data` | Settings, capabilities, data export/reset |

## Known limitations

* Similarity is lexical (TF-IDF). It handles rephrasings that share key terms ("explain recursion" ↔ "what is recursion")
  but not purely semantic paraphrases with no shared vocabulary. Swapping in embeddings would be a contained change in
  `learning.py`.
* Topic categories come from a keyword classifier, so unusual subjects fall under "General".
* Reliability labels are domain heuristics. Quality of research depends on the search service and the model.
* Images are not supported as attachments; scanned PDFs without a text layer cannot be read.
* Single user, no authentication, SQLite storage.
