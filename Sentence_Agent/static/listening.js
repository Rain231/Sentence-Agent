// Listening Agent V1.0 —— 听力听写页面脚本（无内联脚本/事件，CSP 合规）
// 仅打字听写，不接入语音识别；提交后由后端做文本规则比对并返回五类标签。
(function () {
  'use strict';

  const FOCUS_ZH = {
    all: '综合', weak_form: '弱读', linking: '连读', stress: '重音', review: '错题复习'
  };
  const SHORT_TAGS = {
    ok: '正确',
    spelling: '拼写错误（规则）',
    wrong: '疑似听错（启发式）',
    missing: '漏写',
    extra: '多写'
  };
  const COUNT_CLASSES = {
    ok: 'c-ok', spelling: 'c-spelling', wrong: 'c-wrong', missing: 'c-missing', extra: 'c-extra'
  };
  const COUNT_ORDER = ['ok', 'spelling', 'wrong', 'missing', 'extra'];

  const $ = function (id) { return document.getElementById(id); };

  const state = {
    focus: 'all',
    quiz: null,
    index: 0,
    submitted: false,
    lastResult: null,
    round: [],
    plays: 0,
    lastRate: 'normal',
    ratesUsed: new Set(),
    audioCache: {},
    busy: false,
    historyBusy: false,
    playToken: 0
  };

  // ------------------------------------------------------------------
  // 基础工具
  // ------------------------------------------------------------------
  function showError(el, msg) {
    if (!el) return;
    el.textContent = msg || '操作失败，请稍后重试';
    el.hidden = false;
  }
  function clearError(el) {
    if (!el) return;
    el.textContent = '';
    el.hidden = true;
  }
  function clearGlobalErrors() {
    clearError($('global-error'));
    clearError($('play-error'));
    clearError($('answer-error'));
  }

  async function parseJsonResponse(res) {
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      let msg = '';
      if (data && (data.error || data.message)) msg = data.error || data.message;
      if (res.status === 401) msg = '登录已过期，请重新登录';
      if (!msg) msg = '请求失败（HTTP ' + res.status + '）';
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    if (data && data.error && !data.ok) {
      const err = new Error(data.error);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function apiGet(url) {
    const res = await window.fetch(url, {
      method: 'GET', credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }, cache: 'no-store'
    });
    return parseJsonResponse(res);
  }

  async function apiPost(url, body) {
    const res = await window.fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify(body || {})
    });
    return parseJsonResponse(res);
  }

  function currentQuestion() {
    if (!state.quiz || !Array.isArray(state.quiz.items)) return null;
    return state.quiz.items[state.index] || null;
  }

  // ------------------------------------------------------------------
  // 音频缓存释放
  // ------------------------------------------------------------------
  function clearAudioCache() {
    Object.keys(state.audioCache).forEach(function (k) {
      try { URL.revokeObjectURL(state.audioCache[k]); } catch (e) { /* 忽略 */ }
    });
    state.audioCache = {};
  }

  function stopAudio() {
    state.playToken += 1;  // 让旧的 play() Promise / 事件回调失效，避免切题后误报错
    const audio = $('audio-player');
    if (!audio) return;
    audio.onplaying = null;
    audio.onended = null;
    audio.onerror = null;
    try { audio.pause(); } catch (e) { /* 忽略 */ }
    audio.removeAttribute('src');
  }

  function rateLabel(rate) {
    return rate === 'slow' ? '慢速 120' : '常速 170';
  }

  function setPlayButtonsDisabled(disabled) {
    ['play-btn', 'slow-btn', 'repeat-btn'].forEach(function (id) {
      const b = $(id);
      if (b) b.disabled = !!disabled;
    });
  }

  function setQuizControlsEnabled(enabled) {
    ['play-btn', 'slow-btn', 'repeat-btn', 'submit-btn'].forEach(function (id) {
      const b = $(id);
      if (b) b.disabled = !enabled;
    });
    if (!enabled) $('next-btn').disabled = true;
  }

  // ------------------------------------------------------------------
  // 组卷与题目渲染
  // ------------------------------------------------------------------
  async function loadQuiz(resetRound) {
    clearGlobalErrors();
    clearAudioCache();
    stopAudio();
    state.busy = false;
    if (resetRound) {
      state.round = [];
      state.submitted = false;
      state.lastResult = null;
    }
    $('quiz-empty').hidden = true;
    $('quiz-note').hidden = true;
    $('result-card').hidden = true;
    $('quiz-progress').textContent = '正在准备题目…';
    $('quiz-tag').textContent = '';
    setQuizControlsEnabled(false);
    try {
      const url = '/api/listening/quiz?focus=' + encodeURIComponent(state.focus) + '&count=5';
      const data = await apiGet(url);
      state.quiz = data;
      state.index = 0;
      if (!data || !Array.isArray(data.items) || data.items.length === 0) {
        $('quiz-progress').textContent = '暂无可用题目';
        $('quiz-empty').hidden = false;
        return;
      }
      if (data.message) {
        $('quiz-note').textContent = data.message;
        $('quiz-note').hidden = false;
      }
      renderRound();
      resetQuestionView();
    } catch (err) {
      state.quiz = null;
      $('quiz-progress').textContent = '题目加载失败';
      showError($('global-error'), '题目加载失败：' + (err && err.message ? err.message : '网络错误'));
      $('quiz-empty').hidden = false;
    }
  }

  function resetQuestionView() {
    const q = currentQuestion();
    clearError($('play-error'));
    clearError($('answer-error'));
    if (!q) {
      setQuizControlsEnabled(false);
      return;
    }
    state.submitted = false;
    state.lastResult = null;
    state.plays = 0;
    state.lastRate = 'normal';
    state.ratesUsed = new Set();
    stopAudio();

    const total = state.quiz.items.length;
    $('quiz-progress').textContent = '第 ' + (state.index + 1) + ' / ' + total + ' 句';
    const stars = '★'.repeat(Math.max(1, Math.min(3, q.difficulty || 1)));
    $('quiz-tag').textContent = (q.focus_zh || FOCUS_ZH[q.focus] || '听力') + ' · 难度 ' + stars;

    const answer = $('answer');
    answer.value = '';
    answer.disabled = false;
    answer.focus();
    $('submit-btn').textContent = '提交对照';
    $('submit-btn').disabled = false;
    $('next-btn').disabled = true;
    $('next-btn').textContent = '下一句';
    $('next-btn-bottom').textContent = '下一句';
    $('result-card').hidden = true;
    setPlayButtonsDisabled(false);
    $('play-status').textContent = '尚未播放：点击「播放常速」开始听';
  }

  // ------------------------------------------------------------------
  // 播放
  // ------------------------------------------------------------------
  async function playAudio(rate) {
    const q = currentQuestion();
    if (!q || state.busy) return;
    clearError($('play-error'));
    const key = q.id + ':' + rate;
    if (state.audioCache[key]) {
      startPlayback(state.audioCache[key], rate);
      return;
    }
    state.busy = true;
    const tokenAtStart = state.playToken;
    setPlayButtonsDisabled(true);
    $('play-status').textContent = '正在生成 / 加载' + rateLabel(rate) + '音频…（首次约 1 秒）';
    try {
      const res = await window.fetch(
        '/api/listening/audio?qid=' + encodeURIComponent(q.id) + '&rate=' + encodeURIComponent(rate),
        { method: 'GET', credentials: 'same-origin', cache: 'no-store' }
      );
      if (!res.ok) {
        let msg = '';
        try {
          const data = await res.json();
          if (data && (data.error || data.message)) msg = data.error || data.message;
        } catch (e) { /* 非 JSON */ }
        if (res.status === 401) msg = '登录已过期，请重新登录';
        if (!msg) msg = '音频加载失败（HTTP ' + res.status + '）';
        throw new Error(msg);
      }
      const blob = await res.blob();
      if (!blob || blob.size === 0) throw new Error('音频文件为空，请重试');
      const url = URL.createObjectURL(blob);
      if (tokenAtStart !== state.playToken || currentQuestion() !== q) {
        // 期间切换了题目/题型：丢弃这次结果，不覆盖新题状态
        try { URL.revokeObjectURL(url); } catch (e) { /* 忽略 */ }
        return;
      }
      state.audioCache[key] = url;
      state.busy = false;
      startPlayback(url, rate);
    } catch (err) {
      if (tokenAtStart !== state.playToken) return;  // 已切题，旧请求失败不打扰新题
      state.busy = false;
      setPlayButtonsDisabled(false);
      $('play-status').textContent = '尚未播放';
      showError($('play-error'), '播放失败：' + (err && err.message ? err.message : '网络错误'));
    }
  }

  function startPlayback(url, rate) {
    const audio = $('audio-player');
    const token = state.playToken + 1;
    state.playToken = token;
    state.busy = true;
    setPlayButtonsDisabled(true);
    state.lastRate = rate;
    state.ratesUsed.add(rate);
    $('play-status').textContent = '正在播放（' + rateLabel(rate) + '）…';

    audio.onplaying = function () {
      if (state.playToken !== token) return;
      state.plays += 1;
      $('play-status').textContent = '正在播放（' + rateLabel(rate) + '）· 本句已播放 ' + state.plays + ' 次';
    };
    audio.onended = function () {
      if (state.playToken !== token) return;
      state.busy = false;
      setPlayButtonsDisabled(false);
      $('play-status').textContent = '播放结束（' + rateLabel(rate) + '）· 本句已播放 ' + state.plays + ' 次，可重复或切慢速';
    };
    audio.onerror = function () {
      if (state.playToken !== token) return;
      state.busy = false;
      setPlayButtonsDisabled(false);
      $('play-status').textContent = '音频播放失败';
      showError($('play-error'), '音频播放失败，请点击重试或换慢速播放');
    };
    audio.src = url;
    let p = null;
    try {
      p = audio.play();
    } catch (e) {
      p = Promise.reject(e);
    }
    if (p && typeof p.catch === 'function') {
      p.catch(function (err) {
        if (state.playToken !== token) return;  // 已被新的播放/切题取代，旧 Promise 的结果丢弃
        state.busy = false;
        setPlayButtonsDisabled(false);
        if (err && err.name === 'NotAllowedError') {
          $('play-status').textContent = '音频已就绪，请再点一次播放按钮';
          showError($('play-error'), '浏览器未允许自动播放，请再点一次播放按钮');
        } else {
          $('play-status').textContent = '音频播放失败';
          showError($('play-error'), '音频播放失败，请点击重试');
        }
      });
    }
  }

  // ------------------------------------------------------------------
  // 提交与结果
  // ------------------------------------------------------------------
  async function submitAnswer() {
    const q = currentQuestion();
    if (!q || state.submitted) return;
    clearError($('answer-error'));
    clearError($('global-error'));
    const answer = $('answer');
    const text = answer.value.trim();
    if (!text) {
      showError($('answer-error'), '请先输入你听到的内容再提交（只支持打字听写）');
      answer.focus();
      return;
    }
    let rate = 'normal';
    if (state.ratesUsed.size === 1) {
      rate = Array.from(state.ratesUsed)[0];
    } else if (state.ratesUsed.size > 1) {
      rate = 'mixed';
    }
    const btn = $('submit-btn');
    btn.disabled = true;
    btn.textContent = '正在对照…';
    const quizAtSubmit = state.quiz;
    const indexAtSubmit = state.index;
    try {
      const res = await apiPost('/api/listening/submit', {
        question_id: q.id,
        answer: text,
        rate: rate,
        plays: state.plays
      });
      if (state.quiz !== quizAtSubmit || state.index !== indexAtSubmit) {
        // 提交期间已切换题目/题型：成绩已入库，但不把旧结果渲染到新题上
        loadHistory();
        return;
      }
      state.submitted = true;
      state.lastResult = res;
      answer.disabled = true;
      btn.textContent = '已提交';
      $('next-btn').disabled = false;
      renderResult(res);
      const isLast = state.index + 1 >= state.quiz.items.length;
      const nextText = isLast ? '本轮完成 · 换一组新题' : '下一句';
      $('next-btn').textContent = nextText;
      $('next-btn-bottom').textContent = nextText;
      state.round.push({
        index: state.index + 1,
        question_id: res.question_id,
        focus_zh: res.focus_zh,
        score: res.score,
        is_perfect: res.is_perfect
      });
      renderRound();
      $('result-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
      loadHistory();
    } catch (err) {
      if (state.quiz !== quizAtSubmit || state.index !== indexAtSubmit) return;
      btn.disabled = false;
      btn.textContent = '提交对照';
      const msg = err && err.message ? err.message : '网络错误，请检查服务是否已启动';
      showError($('answer-error'), '提交失败：' + msg);
    }
  }

  function renderResult(res) {
    const card = $('result-card');
    card.hidden = false;
    card.classList.remove('correct', 'wrong');
    card.classList.add(res.is_perfect ? 'correct' : 'wrong');

    $('result-title').textContent = res.is_perfect
      ? '✅ 全对！'
      : '📋 对照结果（文本规则比对，不是语音识别评分）';

    const c = res.counts || {};
    const totalRef = (c.ok || 0) + (c.missing || 0) + (c.wrong || 0) + (c.spelling || 0);
    const totalHyp = (c.ok || 0) + (c.wrong || 0) + (c.spelling || 0) + (c.extra || 0);
    $('result-score').textContent =
      '得分 ' + res.score + ' 分（原文 ' + totalRef + ' 词，你写了 ' + totalHyp + ' 词）' +
      (res.is_perfect ? ' · 完全正确' : ' · 还有需要改进的地方');

    // 五类计数（始终展示全部五类，文字标签，不只靠颜色）
    const countsBox = $('result-counts');
    countsBox.textContent = '';
    const labels = res.labels || {};
    COUNT_ORDER.forEach(function (type) {
      const chip = document.createElement('span');
      chip.className = 'count-chip ' + COUNT_CLASSES[type];
      const label = document.createElement('span');
      label.textContent = labels[type] || SHORT_TAGS[type] || type;
      const num = document.createElement('strong');
      num.textContent = String(c[type] || 0);
      chip.appendChild(label);
      chip.appendChild(num);
      countsBox.appendChild(chip);
    });

    // 逐词对照
    const diffBox = $('diff-words');
    diffBox.textContent = '';
    (res.items || []).forEach(function (it) {
      const span = document.createElement('span');
      span.className = 'diff-word w-' + it.type;
      span.setAttribute('data-tag', SHORT_TAGS[it.type] || it.label || it.type);
      if (it.note) span.title = it.note;
      if (it.type === 'spelling' || it.type === 'wrong') {
        span.textContent = (it.ref || '') + ' → ' + (it.hyp || '');
      } else if (it.type === 'extra') {
        span.textContent = '+' + (it.hyp || '');
      } else {
        span.textContent = it.ref || '';
      }
      diffBox.appendChild(span);
    });

    $('ref-text').textContent = res.ref_text || '';
    $('ref-zh').textContent = res.zh ? ('中文：' + res.zh) : '';

    const tips = $('tips-list');
    tips.textContent = '';
    (res.tips || []).forEach(function (t) {
      const li = document.createElement('li');
      li.textContent = t;
      tips.appendChild(li);
    });
    if (!res.tips || res.tips.length === 0) {
      const li = document.createElement('li');
      li.textContent = '本句没有额外训练点说明，可再听一遍体会发音。';
      tips.appendChild(li);
    }

    const rs = $('review-status');
    if (res.added_to_review) {
      rs.textContent = '已加入复习队列：这道题会出现在「错题复习」和 Coach 复习页里，答对后可移出。';
    } else if (res.mistake_id) {
      rs.textContent = '全对！这道题之前在错题本中，已标记为已掌握。';
    } else {
      rs.textContent = '全对，无需加入复习队列。';
    }
    rs.hidden = false;
  }

  function renderRound() {
    const card = $('round-card');
    const list = $('round-list');
    list.textContent = '';
    if (!state.round.length) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    let sum = 0;
    state.round.forEach(function (r) {
      sum += r.score;
      const li = document.createElement('li');
      const left = document.createElement('span');
      left.textContent = '第 ' + r.index + ' 句 · ' + r.focus_zh + ' · ' + r.question_id + ' · ' + r.score + ' 分 · ';
      const right = document.createElement('span');
      right.className = r.is_perfect ? 'round-good' : 'round-bad';
      right.textContent = r.is_perfect ? '全对' : '有错误';
      li.appendChild(left);
      li.appendChild(right);
      list.appendChild(li);
    });
    const avg = Math.round(sum / state.round.length * 10) / 10;
    $('round-summary').textContent =
      '本轮已完成 ' + state.round.length + ' 句，平均分 ' + avg + ' 分。';
  }

  function goNext() {
    if (!state.quiz || !Array.isArray(state.quiz.items) || state.quiz.items.length === 0) return;
    const isLast = state.index + 1 >= state.quiz.items.length;
    if (isLast) {
      const focus = state.focus;
      loadQuiz(true).then(function () {
        if (focus && state.focus !== focus) return;
        if (window.scrollTo) window.scrollTo(0, 0);
      });
      return;
    }
    state.index += 1;
    resetQuestionView();
    const card = $('quiz-card');
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // ------------------------------------------------------------------
  // 历史记录与错题本
  // ------------------------------------------------------------------
  async function loadHistory() {
    if (state.historyBusy) { state.historyPending = true; return; }
    state.historyBusy = true;
    clearError($('history-error'));
    try {
      const results = await Promise.all([
        apiGet('/api/listening/history?limit=10'),
        apiGet('/api/listening/mistakes?limit=50')
      ]);
      const hist = results[0] || {};
      const mis = results[1] || {};
      renderHistory(hist);
      renderMistakes(mis);
    } catch (err) {
      showError($('history-error'), '历史记录加载失败：' + (err && err.message ? err.message : '网络错误'));
    } finally {
      state.historyBusy = false;
      if (state.historyPending) {
        state.historyPending = false;
        loadHistory();
      }
    }
  }

  function renderHistory(hist) {
    const stats = hist.stats || {};
    const total = stats.total || 0;
    if (!total) {
      $('history-stats').textContent = '还没有听力练习记录（累计 0 次）。完成一轮听写后会显示真实统计。';
    } else {
      $('history-stats').textContent =
        '累计练习 ' + total + ' 次 · 平均分 ' + (stats.avg_score == null ? '—' : stats.avg_score) +
        ' · 全对率 ' + (stats.perfect_rate == null ? '—' : stats.perfect_rate + '%') +
        ' · 全对 ' + (stats.perfect_count || 0) + ' 次';
    }
    const list = $('history-list');
    list.textContent = '';
    const items = hist.items || [];
    if (!items.length) {
      const li = document.createElement('li');
      li.className = 'empty-hint';
      li.textContent = '暂无听写记录。';
      list.appendChild(li);
      return;
    }
    items.forEach(function (r) {
      const li = document.createElement('li');
      const when = String(r.date || '').replace('T', ' ').slice(0, 16);
      const ok = r.is_perfect === 1 || r.is_perfect === true;
      li.textContent = when + ' · ' + r.question_id + ' · ' + (FOCUS_ZH[r.focus] || r.focus || '听力') +
        ' · ' + r.score + ' 分 · ' + (ok ? '全对' : '有错误') +
        ' · 漏写 ' + (r.missing_count || 0) + ' / 疑似听错 ' + (r.wrong_count || 0) +
        ' / 拼写 ' + (r.spelling_count || 0) + ' / 多写 ' + (r.extra_count || 0);
      list.appendChild(li);
    });
  }

  function renderMistakes(mis) {
    const list = $('mistakes-list');
    list.textContent = '';
    const items = mis.items || [];
    if (!items.length) {
      const li = document.createElement('li');
      li.className = 'empty-hint';
      li.textContent = '暂无待复习的听力错题。';
      list.appendChild(li);
      return;
    }
    const typeZh = {
      spelling: '拼写错误（规则判断）', wrong: '疑似听错（启发式判断）',
      missing: '漏写', extra: '多写'
    };
    items.forEach(function (m) {
      const li = document.createElement('li');
      const text = document.createElement('div');
      text.className = 'mistake-text';
      text.textContent = m.ref_text || '';
      const meta = document.createElement('div');
      meta.className = 'mistake-meta';
      const types = (m.mistake_types || []).map(function (t) { return typeZh[t] || t; }).join('、');
      meta.textContent = '错因：' + (types || '有错误') + ' · 累计答错/复习 ' + (m.review_count || 0) +
        ' 次 · ' + String(m.date || '').replace('T', ' ').slice(0, 16);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn ghost';
      btn.textContent = '标记已掌握';
      btn.dataset.mistakeId = String(m.id);
      btn.addEventListener('click', function () { markReviewed(m.id, btn); });
      li.appendChild(text);
      li.appendChild(meta);
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  async function markReviewed(mistakeId, btn) {
    if (state.historyBusy) return;
    clearError($('history-error'));
    if (btn) { btn.disabled = true; btn.textContent = '处理中…'; }
    try {
      await apiPost('/api/listening/review', { mistake_id: Number(mistakeId) });
      await loadHistory();
    } catch (err) {
      showError($('history-error'), '标记失败：' + (err && err.message ? err.message : '网络错误'));
      if (btn) { btn.disabled = false; btn.textContent = '标记已掌握'; }
    }
  }

  // ------------------------------------------------------------------
  // 事件绑定与初始化
  // ------------------------------------------------------------------
  function bindEvents() {
    const tabs = document.querySelectorAll('#focus-tabs .tab');
    Array.prototype.forEach.call(tabs, function (tab) {
      tab.addEventListener('click', function () {
        // 播放中切换题型：loadQuiz 会先停掉当前音频并重置 busy，不静默拦截点击
        const focus = tab.dataset.focus || 'all';
        if (focus === state.focus && state.quiz) return;
        state.focus = focus;
        Array.prototype.forEach.call(tabs, function (t) {
          t.classList.toggle('active', t === tab);
        });
        loadQuiz(true);
      });
    });
    $('play-btn').addEventListener('click', function () { playAudio('normal'); });
    $('slow-btn').addEventListener('click', function () { playAudio('slow'); });
    $('repeat-btn').addEventListener('click', function () { playAudio(state.lastRate === 'slow' ? 'slow' : 'normal'); });
    $('submit-btn').addEventListener('click', submitAnswer);
    $('next-btn').addEventListener('click', goNext);
    $('next-btn-bottom').addEventListener('click', goNext);
    $('reload-quiz-btn').addEventListener('click', function () { loadQuiz(true); });
    $('refresh-history-btn').addEventListener('click', function () { loadHistory(); });
    $('answer').addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        submitAnswer();
      }
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    bindEvents();
    loadQuiz(true);
    loadHistory();
  });
})();