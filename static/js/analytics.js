import { api } from './api.js';
import { icon } from './icons.js';
import { emptyState } from './ui.js';
import { h } from './util.js';

let charts = [];
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export async function renderAnalytics() {
  const root = document.getElementById('view-analytics');
  charts.forEach((c) => c.destroy());
  charts = [];
  let a;
  try { a = await api.analytics(); } catch (e) { root.replaceChildren(emptyState({ iconName: 'alert', title: 'Could not load analytics', text: e.message })); return; }
  const page = h('div', { class: 'page' }, h('div', { class: 'page-head' }, h('div', {}, h('h2', {}, 'Learning Analytics'),
    h('p', {}, 'Every number here is calculated from your stored conversations and feedback. Nothing is simulated.'))));
  if (!a.has_data) {
    page.append(emptyState({ iconName: 'chart', title: 'No data yet', text: 'Ask a few questions and rate the answers. Statistics and trends appear here as soon as there is something to measure.',
      action: h('button', { class: 'btn btn-primary', type: 'button', onclick: () => { location.hash = '#/'; } }, 'Start a conversation') }));
    root.replaceChildren(page);
    return;
  }
  const t = a.totals;
  const stat = (v, l, cls = '') => h('div', { class: `stat ${cls}` }, h('div', { class: 'v' }, String(v)), h('div', { class: 'l' }, l));
  page.append(h('div', { class: 'stat-grid' },
    stat(t.conversations, 'Total conversations'), stat(t.questions_answered, 'Questions answered'),
    stat(t.positive, 'Positive feedback', 'good'), stat(t.negative, 'Negative feedback', 'bad'),
    stat(t.improved_responses, 'Improved responses'), stat(t.positive_percentage == null ? '—' : `${t.positive_percentage}%`, 'Positive feedback rate', 'accent')));

  const grid = h('div', { class: 'chart-grid' });
  const card = (cls, title, sub, content) => h('div', { class: `card ${cls}` }, h('h4', {}, title), h('p', { class: 'sub' }, sub), content);
  const canvasBox = () => h('div', { class: 'chart-box' }, h('canvas'));

  // Trend
  const trendBox = canvasBox();
  grid.append(card('span-8', 'Feedback over time', 'Good vs. needs-improvement ratings per day (last 30 days)', a.has_feedback ? trendBox : emptyState({ iconName: 'chart', title: 'No feedback yet', text: 'Rate an answer to start the trend line.', small: true })));
  // Split
  const splitBox = canvasBox();
  grid.append(card('span-4', 'Feedback split', 'Share of rated answers', a.has_feedback ? splitBox : emptyState({ iconName: 'star', title: 'Nothing rated', text: 'No ratings so far.', small: true })));
  // Topics
  const topicBox = canvasBox();
  grid.append(card('span-6', 'Most discussed topics', 'Based on your questions', a.topics.length ? topicBox : emptyState({ iconName: 'list', title: 'No topics yet', text: 'Topics appear after your first question.', small: true })));
  // Library + impact
  const lib = h('div', {}, h('div', { class: 'impact' },
    stat(t.saved_best_answers, 'Saved best answers', 'accent'), stat(t.recorded_corrections, 'Recorded corrections'),
    stat(t.answers_using_saved_examples, 'Answers guided by saved examples'), stat(t.research_answers, 'Answers using web research')));
  if (a.learning_impact) {
    const w = a.learning_impact.with_examples, wo = a.learning_impact.without_examples;
    lib.append(h('p', { class: 'sub', style: 'margin-top:14px' }, `Positive rate when guided by saved examples: ${w.positive_pct}% (${w.rated} rated) vs. ${wo.positive_pct}% without (${wo.rated} rated). Small samples are noisy; treat this as an indicator, not proof.`));
  } else {
    lib.append(h('p', { class: 'sub', style: 'margin-top:14px' }, 'A comparison of ratings with and without saved examples appears once both groups have rated answers.'));
  }
  grid.append(card('span-6', 'Learning library', 'What the feedback loop has collected', lib));
  page.append(grid);
  root.replaceChildren(page);

  const text = css('--text-2'), grid_c = css('--border'), accent = css('--accent'), good = css('--good'), bad = css('--bad');
  const base = { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { color: text, usePointStyle: true, boxWidth: 8 } } } };
  if (a.has_feedback) {
    charts.push(new Chart(trendBox.querySelector('canvas'), { type: 'line', data: { labels: a.trend.map((d) => d.date.slice(5)),
      datasets: [{ label: 'Good', data: a.trend.map((d) => d.good), borderColor: good, backgroundColor: `${good}33`, fill: true, tension: .35, pointRadius: 2 },
        { label: 'Needs improvement', data: a.trend.map((d) => d.bad), borderColor: bad, backgroundColor: `${bad}22`, fill: true, tension: .35, pointRadius: 2 }] },
      options: { ...base, interaction: { mode: 'index', intersect: false }, scales: { x: { ticks: { color: text, maxTicksLimit: 8 }, grid: { color: grid_c } }, y: { beginAtZero: true, ticks: { color: text, precision: 0 }, grid: { color: grid_c } } } } }));
    charts.push(new Chart(splitBox.querySelector('canvas'), { type: 'doughnut', data: { labels: ['Good', 'Needs improvement'], datasets: [{ data: [t.positive, t.negative], backgroundColor: [good, bad], borderWidth: 0 }] },
      options: { ...base, cutout: '68%', plugins: { legend: { position: 'bottom', labels: { color: text, usePointStyle: true } } } } }));
  }
  if (a.topics.length) {
    charts.push(new Chart(topicBox.querySelector('canvas'), { type: 'bar', data: { labels: a.topics.map((x) => x.topic), datasets: [{ label: 'Questions', data: a.topics.map((x) => x.count), backgroundColor: accent, borderRadius: 8 }] },
      options: { ...base, indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, ticks: { color: text, precision: 0 }, grid: { color: grid_c } }, y: { ticks: { color: text }, grid: { display: false } } } } }));
  }
}

document.addEventListener('theme-changed', () => { if (charts.length && !document.getElementById('view-analytics').hidden) renderAnalytics(); });
