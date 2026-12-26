// Learning Coach 前端逻辑（V1.0.1）
const API = {
  summary: '/api/coach/summary',
  abilities: '/api/coach/abilities',
  plan: '/api/coach/plan',
  review: '/api/coach/review',
  weekly: '/api/coach/weekly',
  advice: '/api/coach/advice',
  export: '/api/coach/export',
};

function escapeHtml(s) {
  if (s === null || s === undefined) return '';
  return String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

async function requestJSON(url, opts) {
  let res;
  try {
    res = await fetch(url, opts);
  } catch (err) {
    throw new Error((err && err.message) ? err.message : '网络错误，请检查服务是否已启动');
  }
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) {
    const msg = (data && data.error) ? data.error : ('请求失败（HTTP ' + res.status + '）');
    throw new Error(msg);
  }
  if (!data || typeof data !== 'object') throw new Error('服务返回了无法解析的数据');
  return data;
}

async function getJSON(url) {
  return requestJSON(url);
}

async function postJSON(url, body) {
  return requestJSON(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

function showBlockError(el, msg) {
  el.innerHTML = '<div class="load-error">⚠️ ' + escapeHtml(msg || '加载失败，请稍后重试') + '</div>';
}

// ---------- 今日计划 ----------
async function loadPlan(minutes) {
  const totalEl = document.getElementById('plan-total');
  const list = document.getElementById('plan-list');
  const reason = document.getElementById('plan-reason');
  try {
    const url = minutes ? `${API.plan}?minutes=${encodeURIComponent(minutes)}` : API.plan;
    const plan = await getJSON(url);
    totalEl.textContent = `今日共 ${plan.total_minutes} 分钟（可按下方调整时长）`;

    list.innerHTML = plan.tasks.map(t => `
      <div class="plan-item">
        <span class="mins">${escapeHtml(t.minutes)} 分钟</span>
        <div class="body">
          <div class="name">${escapeHtml(t.name)}</div>
          <div class="focus">${escapeHtml(t.action)}${t.focus ? ' · ' + escapeHtml(t.focus) : ''}</div>
        </div>
      </div>`).join('');

    const weakest = plan.reasons && plan.reasons.weakest;
    if (weakest) {
      const name = {vocabulary:'词汇',sentence:'造句',speaking:'口语',listening:'听力'}[weakest] || weakest;
      reason.textContent = `💡 调整原因：你的薄弱项是「${name}」（${(plan.reasons.notes||{})[weakest] || ''}），已自动增加该项时间、相应减少较强项时间。`;
    } else {
      reason.textContent = '💡 目前训练样本较少，先按默认 20 分钟均衡分配。';
    }
  } catch (err) {
    totalEl.textContent = '⚠️ 今日计划加载失败：' + err.message;
    list.innerHTML = '';
    reason.textContent = '';
  }
}

// ---------- 能力概览 ----------
const KEY_NAME = {vocabulary:'词汇能力', sentence:'造句能力', speaking:'口语能力', listening:'听力能力'};

async function loadAbilities() {
  const grid = document.getElementById('abilities');
  const note = document.getElementById('abilities-note');
  let ab;
  try {
    ab = await getJSON(API.abilities);
  } catch (err) {
    showBlockError(grid, '能力概览加载失败：' + err.message);
    note.textContent = '';
    return;
  }
  const cards = [];

  for (const [key, name] of Object.entries(KEY_NAME)) {
    const a = ab[key];
    if (a.sample_insufficient) {
      cards.push(`
        <div class="ability-card insufficient">
          <h3>${escapeHtml(name)}</h3>
          <div class="score">样本不足</div>
          <div class="detail">${escapeHtml(a.note || '记录太少，暂不评估')}</div>
        </div>`);
    } else {
      // 取一个代表性分数展示
      let score = '—', label = '';
      if (key === 'vocabulary') { score = a.active_rate + '%'; label = '主动使用率'; }
      if (key === 'sentence') { score = a.accuracy + '%'; label = `独立造句正确率（${a.sample_count}题）`; }
      if (key === 'speaking') { score = a.independence + '%'; label = `独立表达率（${a.turn_count}轮）`; }
      if (key === 'listening') { score = '—'; label = ''; }
      cards.push(`
        <div class="ability-card">
          <h3>${escapeHtml(name)}</h3>
          <div class="score">${escapeHtml(score)}</div>
          <div class="detail">${escapeHtml(label)}</div>
        </div>`);
    }
  }
  grid.innerHTML = cards.join('');

  const insuf = Object.entries(ab).filter(([k,a]) => a.sample_insufficient).map(([k]) => KEY_NAME[k]);
  note.textContent = insuf.length
    ? `注：${insuf.join('、')} 数据不足，已如实标记「样本不足」，未编造分数。`
    : '';
}

// ---------- 薄弱点 ----------
async function loadWeakness() {
  const box = document.getElementById('weakness');
  let summary;
  try {
    summary = await getJSON(API.summary);
  } catch (err) {
    showBlockError(box, '薄弱点加载失败：' + err.message);
    return;
  }
  const weakPoints = summary.weak_points || [];
  const topErrors = (summary.sentence && summary.sentence.error_type_dist) || {};

  const chips = [];
  weakPoints.slice(0, 6).forEach(w => chips.push(`${w.point}（${w.count}次）`));
  Object.entries(topErrors).slice(0, 6).forEach(([t, c]) => chips.push(`语法·${t}（${c}次）`));

  box.innerHTML = chips.length
    ? chips.map(c => `<span class="weak-chip">${escapeHtml(c)}</span>`).join('')
    : '<span style="color:#6b7280;font-size:13px">暂无薄弱点记录，开始训练后会自动识别。</span>';
}

// ---------- 待复习 ----------
async function loadReview() {
  const box = document.getElementById('review');
  let data;
  try {
    data = await getJSON(API.review);
  } catch (err) {
    showBlockError(box, '待复习内容加载失败：' + err.message);
    return;
  }
  if (!data.items.length) {
    box.innerHTML = '<span style="color:#6b7280;font-size:13px">暂无待复习内容。复习队列会优先安排多次答错、反复语法错误、听不懂和不会表达的内容。</span>';
    return;
  }
  box.innerHTML = data.items.map(it => `
    <div class="review-item">
      <span class="type">${escapeHtml(it.type)}</span>
      <span class="content">${escapeHtml(it.content)}</span>
      <span class="reason">${escapeHtml(it.reason)} · ${escapeHtml(it.hint)}</span>
    </div>`).join('');
}

// ---------- 每周报告 ----------
async function loadWeekly() {
  const box = document.getElementById('weekly');
  let w;
  try {
    w = await getJSON(API.weekly);
  } catch (err) {
    showBlockError(box, '每周报告加载失败：' + err.message);
    return;
  }
  const tw = w.this_week, cmp = w.comparison;

  const stat = (num, lbl, delta) => {
    const dClass = delta === '新增' ? 'up' : (delta && delta.startsWith('+') ? 'up' : 'down');
    return `<div class="weekly-stat">
      <div class="num">${escapeHtml(num)}</div>
      <div class="lbl">${escapeHtml(lbl)}</div>
      <div class="delta ${dClass}">${delta ? '较上周 ' + escapeHtml(delta) : ''}</div>
    </div>`;
  };

  const topErrors = (w.top_errors || []).map(([t, c]) => `${t}(${c}次)`).join('、') || '无';

  box.innerHTML = `
    <div class="weekly-grid">
      ${stat(tw.practice_count, '完成题目', cmp.practice_count)}
      ${stat(tw.accuracy + '%', '造句正确率', cmp.accuracy)}
      ${stat(tw.dialogue_sessions, '口语训练次数', cmp.dialogue_sessions)}
      ${stat(tw.estimated_minutes + '分', '学习时长(估)', cmp.estimated_minutes)}
    </div>
    <div style="font-size:13px;margin-top:8px">
      <strong>高频错误：</strong>${escapeHtml(topErrors)}
    </div>
    <div style="font-size:13px">
      <strong>下周重点：</strong>${escapeHtml(({vocabulary:'词汇',sentence:'造句',speaking:'口语',listening:'听力'}[w.next_focus] || w.next_focus))}
    </div>
    <div class="weekly-note">${escapeHtml(w.note || '')}</div>`;
}

// ---------- AI 顾问 ----------
const PRESETS = [
  '我最近有什么进步？',
  '我最大的短板是什么？',
  '为什么认识单词却不会造句？',
  '我应该如何提高听力？',
  '今天应该重点学习什么？',
];

function initAdvisor() {
  const chat = document.getElementById('advisor-chat');
  const input = document.getElementById('advisor-input');
  const presets = document.getElementById('advisor-presets');

  presets.innerHTML = PRESETS.map(p => `<span class="preset">${escapeHtml(p)}</span>`).join('');
  presets.addEventListener('click', e => {
    if (e.target.classList.contains('preset')) ask(e.target.textContent);
  });
  document.getElementById('advisor-btn').addEventListener('click', () => ask(input.value));
  input.addEventListener('keydown', e => { if (e.key === 'Enter') ask(input.value); });

  function addMsg(text, who) {
    const div = document.createElement('div');
    div.className = 'chat-msg ' + who;
    div.textContent = text;
    chat.appendChild(div);
    chat.scrollTop = chat.scrollHeight;
  }

  async function ask(q) {
    q = (q || '').trim();
    if (!q) return;
    addMsg(q, 'user');
    input.value = '';
    addMsg('思考中…', 'ai');
    try {
      const res = await postJSON(API.advice, { question: q });
      chat.removeChild(chat.lastChild); // 移除"思考中"
      addMsg(res.answer || '抱歉，暂时无法回答。', 'ai');
    } catch (err) {
      chat.removeChild(chat.lastChild);
      addMsg('⚠️ 提问失败：' + err.message, 'ai');
    }
  }
}

// ---------- 导出报告 ----------
async function exportReport() {
  const statusEl = document.getElementById('export-status');
  const btn = document.getElementById('export-btn');
  if (statusEl) { statusEl.textContent = ''; statusEl.className = 'export-status'; }
  btn.disabled = true;
  try {
    const res = await getJSON(API.export);
    if (!res.report) throw new Error('服务未返回报告内容');
    const blob = new Blob([res.report], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `学习报告_${new Date().toISOString().slice(0,10)}.md`;
    a.click();
    URL.revokeObjectURL(url);
    if (statusEl) statusEl.textContent = '✅ 已生成报告文件，请查看浏览器下载。';
  } catch (err) {
    if (statusEl) {
      statusEl.textContent = '⚠️ 导出失败：' + err.message;
      statusEl.className = 'export-status error';
    }
  } finally {
    btn.disabled = false;
  }
}

// ---------- 时长调整 ----------
function initTimeAdjust() {
  document.getElementById('minutes-btn').addEventListener('click', () => {
    const v = parseInt(document.getElementById('minutes-input').value, 10);
    if (v && v >= 5 && v <= 240) {
      loadPlan(v);
    } else {
      const totalEl = document.getElementById('plan-total');
      totalEl.textContent = '⚠️ 请输入 5–240 之间的整数分钟。';
    }
  });
}

// ---------- 初始化 ----------
async function init() {
  initAdvisor();
  initTimeAdjust();
  document.getElementById('export-btn').addEventListener('click', exportReport);
  await Promise.all([
    loadPlan(),
    loadAbilities(),
    loadWeakness(),
    loadReview(),
    loadWeekly(),
  ]);
}

init();