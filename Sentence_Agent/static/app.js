// 造句训练 Agent 前端逻辑（V1.0.1）
(function () {
  'use strict';

  const MODE_MAP = {
    train: 'sentence',
    word: 'word',
    translation: 'translation',
    grammar: 'grammar',
    review: 'review',
  };

  let currentQuestion = null; // 当前题目数据
  let answered = false;       // 当前题是否已作答
  let reviewQueue = [];       // 统一复习队列
  let reviewIndex = 0;        // 当前复习到第几题

  // ---------- 工具 ----------
  function $(sel) { return document.querySelector(sel); }
  function $$(sel) { return document.querySelectorAll(sel); }

  // 统一 API 封装：网络错误 / 非 2xx / 非 JSON 都返回 {error: 明确提示}
  async function api(path, opts) {
    let res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      return { error: (err && err.message) ? err.message : '网络错误，请检查服务是否已启动' };
    }
    let data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (!res.ok) {
      const msg = (data && data.error) ? data.error : ('请求失败（HTTP ' + res.status + '）');
      return { error: msg, _status: res.status };
    }
    if (!data || typeof data !== 'object') return { error: '服务返回了无法解析的数据' };
    return data;
  }

  // ---------- Tab 切换 ----------
  function setupTabs() {
    $$('.tab').forEach(tab => {
      tab.addEventListener('click', () => {
        $$('.tab').forEach(t => t.classList.remove('active'));
        tab.classList.add('active');
        const key = tab.dataset.tab;
        $$('.panel').forEach(p => p.classList.remove('active'));
        const panel = $('#panel-' + key);
        panel.classList.add('active');
        onTabChange(key);
      });
    });
  }

  function onTabChange(key) {
    if (key === 'stats') { loadStats(); return; }
    if (key === 'review') { loadReview(); return; }
    reviewQueue = [];
    reviewIndex = 0;
    // 训练类 tab：加载一道新题
    const mode = MODE_MAP[key];
    loadQuestion(mode);
  }

  // ---------- 今日训练目标 ----------
  async function loadTodayGoal() {
    const goalEl = $('#today-goal');
    const plan = await api('/api/coach/plan');
    if (plan.error) {
      goalEl.textContent = '今日目标加载失败';
      return;
    }
    const sentenceTask = (plan.tasks || []).find(t => t.key === 'sentence');
    if (!sentenceTask) {
      goalEl.textContent = '今日造句目标暂不可用';
      return;
    }
    const minutes = Math.max(1, Number(sentenceTask.minutes) || 0);
    goalEl.textContent = '今日句子目标：' + minutes + ' 句（约 ' + minutes + ' 分钟）';
  }

  // ---------- 出题 ----------
  async function loadQuestion(mode) {
    answered = false;
    resetFeedback();
    // K-08：每次加载新题都恢复输入框（包括从「暂无错题」切回时）
    $('#answer').disabled = false;
    $('#answer').value = '';
    $('#submit-btn').disabled = false;
    $('#show-btn').style.display = 'none';

    const data = await api('/api/question?mode=' + encodeURIComponent(mode));
    if (data.error) {
      showEmpty('⚠️ ' + data.error);
      return;
    }
    currentQuestion = data;
    renderQuestion(data);
  }

  function renderQuestion(data) {
    const tagEl = $('#tag');
    const qEl = $('#question');
    const hintEl = $('#hint');

    const tag = data.tag || '训练';
    tagEl.textContent = tag;

    if (data.mode === 'word') {
      qEl.textContent = 'Word: ' + data.word;
      hintEl.textContent = `${data.word_zh} ${data.pos ? '（' + data.pos + '）' : ''} ${data.ipa ? data.ipa : ''} · 请用这个词造一个句子`;
      $('#panel-word').innerHTML = '';
    } else if (data.mode === 'grammar') {
      qEl.textContent = data.title || '语法专项';
      hintEl.textContent = data.question || '';
    } else {
      qEl.textContent = data.question;
      hintEl.textContent = data.chapter ? '主题：' + data.chapter : '';
    }
  }

  function showEmpty(msg) {
    $('#tag').textContent = '';
    $('#question').textContent = msg;
    $('#hint').textContent = '';
    $('#answer').disabled = true;
    $('#submit-btn').disabled = true;
  }

  // ---------- 提交 ----------
  async function submit() {
    if (!currentQuestion || answered) return;
    const answer = $('#answer').value.trim();
    if (!answer) { alert('请先输入你的英文回答'); return; }

    const independent = $('#independent').checked;
    const payload = {
      mode: currentQuestion.mode === 'review' ? 'sentence' : (currentQuestion.mode || 'sentence'),
      question: currentQuestion.mode === 'word' ? currentQuestion.word : (currentQuestion.question || currentQuestion.title || ''),
      reference: currentQuestion.reference || currentQuestion.correct_answer || '',
      answer: answer,
      word: currentQuestion.word || '',
      chapter: currentQuestion.chapter || '',
      independent: independent,
    };

    $('#submit-btn').disabled = true;
    const result = await api('/api/submit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    // K-01 / K-02 / K-10：失败时给出明确错误提示，不把失败当成「❌ 需要改进」渲染
    if (result.error) {
      renderError(result.error);
      $('#submit-btn').disabled = false;
      answered = false;
      return;
    }

    answered = true;
    renderFeedback(result);
    if (currentQuestion.mode === 'review' && currentQuestion.error_id && result.correct) {
      const mark = await api('/api/mark_reviewed', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ error_id: currentQuestion.error_id }),
      });
      if (mark.error) {
        $('#feedback').insertAdjacentHTML('beforeend',
          '<div class="error-item">⚠️ 答案已保存，但标记错题已复习失败：' + escapeHtml(mark.error) + '</div>');
      }
    }
  }

  function renderError(msg) {
    const fb = $('#feedback');
    fb.style.display = 'block';
    fb.className = 'card feedback error-state';
    fb.innerHTML = '<h3>⚠️ 提交失败</h3>' +
      '<div class="fb-line">' + escapeHtml(msg || '请求失败，请稍后重试') + '</div>' +
      '<div class="fb-line">你的回答还保留在输入框里，可以直接再次点击「提交答案」。</div>';
  }

  function renderFeedback(result) {
    const fb = $('#feedback');
    fb.style.display = 'block';
    fb.className = 'card feedback ' + (result.correct ? 'correct' : 'wrong');

    let html = '';
    html += '<h3>' + (result.correct ? '✅ 回答正确！' : '❌ 需要改进') + '</h3>';

    if (!result.correct) {
      html += '<div class="fb-line"><span class="fb-label">你的回答：</span>' + escapeHtml($('#answer').value) + '</div>';
      html += '<div class="fb-line"><span class="fb-label">正确表达：</span></div>';
      html += '<div class="correct-answer">' + escapeHtml(result.correct_answer) + '</div>';

      if (result.errors && result.errors.length) {
        html += '<div class="fb-line"><span class="fb-label">具体错误：</span></div>';
        result.errors.forEach(e => {
          const token = Array.isArray(e) ? e[0] : e;
          const explain = Array.isArray(e) ? e[1] : '';
          html += '<div class="error-item"><b>' + escapeHtml(token) + '</b>：' + escapeHtml(explain) + '</div>';
        });
      }
      if (result.explanation) {
        html += '<div class="fb-line"><span class="fb-label">语法解释：</span>' + escapeHtml(result.explanation) + '</div>';
      }
    } else {
      html += '<div class="fb-line"><span class="fb-label">正确表达：</span></div>';
      html += '<div class="correct-answer">' + escapeHtml(result.correct_answer) + '</div>';
      if (result.explanation) {
        html += '<div class="fb-line"><span class="fb-label">点评：</span>' + escapeHtml(result.explanation) + '</div>';
      }
    }

    if (result.similar_sentence) {
      html += '<div class="fb-line"><span class="fb-label">再练一句：</span>' + escapeHtml(result.similar_sentence) + '</div>';
    }

    fb.innerHTML = html;
  }

  function resetFeedback() {
    const fb = $('#feedback');
    fb.style.display = 'none';
    fb.innerHTML = '';
  }

  function escapeHtml(s) {
    if (s === null || s === undefined) return '';
    return String(s).replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  // ---------- 统计 ----------
  async function loadStats() {
    const panel = $('#panel-stats');
    const data = await api('/api/stats');
    if (data.error) {
      panel.innerHTML = '<div class="empty">⚠️ ' + escapeHtml(data.error) + '</div>';
      return;
    }

    let html = '<div class="stats-grid">';
    html += statCard(data.total, '总练习次数', '');
    html += statCard(data.correct, '答对次数', 'green');
    html += statCard(data.wrong, '答错次数', 'red');
    html += statCard(data.accuracy + '%', '正确率', '');
    html += '</div>';

    html += '<div class="section-title">易错知识点 TOP</div>';
    const dist = data.error_type_dist || {};
    const entries = Object.entries(dist);
    if (entries.length) {
      entries.forEach(([k, v]) => {
        html += '<div class="dist-row"><span>' + escapeHtml(k) + '</span><span>' + v + ' 次</span></div>';
      });
    } else {
      html += '<div class="empty">暂无错误记录</div>';
    }

    html += '<div class="section-title">错题总数</div>';
    html += '<div class="dist-row"><span>错题库中待复习题目</span><span>' + data.error_bank_count + ' 道</span></div>';

    panel.innerHTML = html;
  }

  function statCard(num, label, colorCls) {
    return '<div class="stat"><div class="num ' + colorCls + '">' + num + '</div><div class="lbl">' + label + '</div></div>';
  }

  // ---------- 错题复习 ----------
  async function loadReview() {
    const panel = $('#panel-review');
    const data = await api('/api/errors');
    if (data.error) {
      panel.innerHTML = '<div class="empty">⚠️ ' + escapeHtml(data.error) + '</div>';
      return;
    }
    const items = data.items || [];

    if (!items.length) {
      panel.innerHTML = '<div class="empty">🎉 太棒了，还没有错题！<br><span style="font-size:13px;color:#6b7280">切回「今日训练」等标签即可继续练习。</span></div>';
      return;
    }

    let html = '<div class="section-title">错题复习（点击一道题开始重新练习）</div>';
    html += '<div class="review-actions"><button id="review-all-btn" class="btn primary">📚 统一复习所有错题</button></div>';
    items.forEach((e, i) => {
      html += '<div class="err-card">';
      html += '<div class="err-q">' + (i + 1) + '. ' + escapeHtml(e.question) + '</div>';
      html += '<div class="err-a err-ans-wrong">你的回答：' + escapeHtml(e.user_answer) + '</div>';
      html += '<div class="err-a err-ans-right">正确答案：' + escapeHtml(e.correct_answer) + '</div>';
      if (e.error_reason) {
        html += '<div class="err-a">错误原因：' + escapeHtml(e.error_reason) + '</div>';
      }
      html += '<button class="btn primary" data-review-id="' + e.id + '" data-question="' + escapeHtml(e.question) + '" data-ref="' + escapeHtml(e.correct_answer) + '">重新练习</button>';
      html += '</div>';
    });

    panel.innerHTML = html;

    const allBtn = $('#review-all-btn');
    if (allBtn) {
      allBtn.addEventListener('click', () => startReview(items));
    }

    // 绑定单题重新练习
    $$('#panel-review .btn.primary[data-review-id]').forEach(btn => {
      btn.addEventListener('click', () => {
        startReview([{
          id: parseInt(btn.dataset.reviewId, 10),
          question: btn.dataset.question,
          reference: btn.dataset.ref,
          correct_answer: btn.dataset.ref,
        }]);
      });
    });
  }

  function startReview(items) {
    if (!items.length) return;
    reviewQueue = items;
    reviewIndex = 0;
    switchToTab('train');
    showReviewItem(reviewQueue[0]);
  }

  function showReviewItem(item) {
    currentQuestion = {
      mode: 'review',
      question: item.question,
      reference: item.correct_answer || item.reference || '',
      correct_answer: item.correct_answer || '',
      error_id: item.id,
    };
    renderReviewQuestion(currentQuestion);
  }

  function switchToTab(key) {
    $$('.tab').forEach(t => t.classList.remove('active'));
    $$('.tab').forEach(t => { if (t.dataset.tab === key) t.classList.add('active'); });
    $$('.panel').forEach(p => p.classList.remove('active'));
    $('#panel-' + key).classList.add('active');
  }

  function renderReviewQuestion(data) {
    answered = false;
    resetFeedback();
    $('#answer').disabled = false;
    $('#answer').value = '';
    $('#submit-btn').disabled = false;
    $('#show-btn').style.display = 'none';
    const total = reviewQueue.length;
    $('#tag').textContent = '错题复习' + (total > 0 ? '（第 ' + (reviewIndex + 1) + ' / ' + total + ' 题）' : '');
    $('#question').textContent = data.question;
    $('#hint').textContent = total > 0
      ? '统一复习模式：答对后点「下一题」继续'
      : '上次你答错了，再试一次吧';
  }

  // ---------- 事件绑定 ----------
  function bindEvents() {
    $('#submit-btn').addEventListener('click', submit);
    $('#next-btn').addEventListener('click', () => {
      if (currentQuestion && currentQuestion.mode === 'review' && reviewQueue.length) {
        if (reviewIndex + 1 < reviewQueue.length) {
          reviewIndex += 1;
          showReviewItem(reviewQueue[reviewIndex]);
        } else {
          reviewQueue = [];
          reviewIndex = 0;
          switchToTab('review');
          loadReview();
        }
        return;
      }
      const activeTab = document.querySelector('.tab.active').dataset.tab;
      const mode = MODE_MAP[activeTab] || 'sentence';
      if (activeTab === 'stats') { loadStats(); return; }
      if (activeTab === 'review') { loadReview(); return; }
      loadQuestion(mode);
    });
    // 回车提交（Ctrl+Enter）
    $('#answer').addEventListener('keydown', e => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        submit();
      }
    });
  }

  // ---------- 初始化 ----------
  async function init() {
    setupTabs();
    bindEvents();
    // 健康检查 + 知识库统计展示
    const health = await api('/api/health');
    if (health.status === 'ok') {
      console.log('知识库统计：', health.kb);
    }
    loadTodayGoal();
    // 默认加载今日训练
    loadQuestion('sentence');
  }

  document.addEventListener('DOMContentLoaded', init);
})();
