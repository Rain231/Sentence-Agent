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
  let batchQuestions = [];    // 今日训练 5 题
  let batchAnswers = [];      // 5 题输入
  let batchResults = [];      // 5 题批改结果
  let batchLoading = false;
  let batchSubmitting = false;
  let batchError = '';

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

  function normalizeErrorKeyPart(value) {
    return String(value || '').trim().toLowerCase().replace(/\s+/g, ' ');
  }

  function dedupeErrors(items) {
    const seen = new Set();
    return (items || []).filter(item => {
      const correct = normalizeErrorKeyPart(item.correct_answer || item.reference);
      const meaning = normalizeErrorKeyPart(item.question);
      const key = correct + '\u0000' + meaning;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  // ---------- Tab 切换 ----------
  function panelIdForTab(key) {
    if (key === 'train') return 'panel-train';
    if (key === 'review') return 'panel-review';
    if (key === 'stats') return 'panel-stats';
    return 'panel-single';
  }

  function setupTabs() {
    $$('.tab').forEach(tab => {
      tab.addEventListener('click', () => {
        $$('.tab').forEach(t => t.classList.remove('active'));
        tab.classList.add('active');
        const key = tab.dataset.tab;
        $$('.panel').forEach(p => p.classList.remove('active'));
        const panel = $('#' + panelIdForTab(key));
        panel.classList.add('active');
        onTabChange(key);
      });
    });
  }

  function onTabChange(key) {
    if (key === 'stats') { loadStats(); return; }
    if (key === 'review') { loadReview(); return; }
    if (key === 'train') {
      if (!batchQuestions.length) loadBatchQuestions();
      else renderBatch();
      return;
    }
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

  // ---------- 今日训练：5 题批量 ----------
  function batchTagClass(tag) {
    const text = String(tag || '');
    if (text.includes('新句')) return 'batch-tag-new';
    if (text.includes('迁移')) return 'batch-tag-transfer';
    if (text.includes('复习')) return 'batch-tag-review';
    if (text.includes('挑战')) return 'batch-tag-challenge';
    return 'batch-tag-consolidate';
  }

  function renderBatchFeedback(result) {
    if (!result) return '';
    if (result.error) {
      return '<div class="batch-result-status fail">⚠️ 提交失败</div>' +
        '<div class="batch-result-note">' + escapeHtml(result.error) + '</div>';
    }
    const autoAnalysis = $('#batch-auto-analysis') && $('#batch-auto-analysis').checked;
    let html = '<div class="batch-result-status ' + (result.correct ? 'ok' : 'bad') + '">' +
      (result.correct ? '✅ 回答正确' : '❌ 需要改进') + '</div>';
    html += '<div class="batch-result-answer"><b>正确答案：</b>' +
      escapeHtml(result.correct_answer || '') + '</div>';
    if (autoAnalysis && result.explanation) {
      html += '<div class="batch-result-note">' + escapeHtml(result.explanation) + '</div>';
    }
    return html;
  }

  function renderBatch() {
    const list = $('#batch-list');
    if (!list) return;
    if (batchLoading) {
      list.innerHTML = '<div class="batch-loading">正在生成 5 道句子…</div>';
      updateBatchButtons();
      return;
    }
    if (batchError) {
      list.innerHTML = '<div class="batch-loading batch-error">⚠️ ' +
        escapeHtml(batchError) + '<br><span>可点击左下角“重新生成”重试。</span></div>';
      updateBatchProgress();
      updateBatchButtons();
      return;
    }
    if (!batchQuestions.length) {
      list.innerHTML = '<div class="batch-loading">还没有题目，点击“重新生成”开始。</div>';
      updateBatchProgress();
      updateBatchButtons();
      return;
    }

    const topic = batchQuestions[0] && batchQuestions[0].chapter
      ? batchQuestions[0].chapter : '综合训练';
    const topicEl = $('#batch-topic');
    if (topicEl) topicEl.textContent = topic;

    let html = '';
    batchQuestions.forEach((question, index) => {
      const result = batchResults[index];
      const completed = result && !result.error;
      const answer = batchAnswers[index] || '';
      const rowClass = completed
        ? (result.correct ? ' batch-row-correct' : ' batch-row-wrong')
        : '';
      const disabled = batchSubmitting || completed ? ' disabled' : '';
      const tag = question.tag || '今日训练';
      html += '<div class="batch-row' + rowClass + '" data-batch-row="' + index + '">';
      html += '<div class="batch-number">' + (index + 1) + '</div>';
      html += '<div class="batch-tag ' + batchTagClass(tag) + '">' + escapeHtml(tag) + '</div>';
      html += '<div class="batch-question">' +
        escapeHtml(question.question || question.title || question.word || '') + '</div>';
      html += '<div class="batch-answer-box">';
      html += '<input id="batch-answer-' + index + '" class="batch-answer-input" ' +
        'data-batch-answer="' + index + '" type="text" autocomplete="off" ' +
        'placeholder="请输入你的英文答案..." value="' + escapeHtml(answer) + '"' + disabled + '>';
      html += '<span class="batch-keyboard" aria-hidden="true">⌨</span>';
      html += '</div>';
      html += '<div id="batch-feedback-' + index + '" class="batch-feedback">' +
        renderBatchFeedback(result) + '</div>';
      html += '</div>';
    });
    list.innerHTML = html;
    updateBatchProgress();
    updateBatchButtons();
  }

  async function loadBatchQuestions() {
    if (batchLoading || batchSubmitting) return;
    batchLoading = true;
    batchError = '';
    batchQuestions = [];
    batchAnswers = Array(5).fill('');
    batchResults = Array(5).fill(null);
    renderBatch();

    for (let index = 0; index < 5; index += 1) {
      const data = await api('/api/question?mode=sentence');
      if (data.error) {
        batchError = data.error;
        batchQuestions = [];
        break;
      }
      batchQuestions.push(data);
    }
    batchLoading = false;
    renderBatch();
  }

  function updateBatchProgress() {
    const doneEl = $('#batch-done');
    const barEl = $('#batch-progress-bar');
    if (!doneEl || !barEl) return;
    const completed = batchAnswers.filter(answer => String(answer || '').trim()).length;
    doneEl.textContent = String(completed);
    barEl.style.width = Math.min(100, completed / 5 * 100) + '%';
  }

  function updateBatchButtons() {
    const submitBtn = $('#batch-submit');
    const regenerateBtn = $('#batch-regenerate');
    if (!submitBtn || !regenerateBtn) return;
    const completed = batchResults.filter(result => result && !result.error).length;
    const allDone = completed === 5 && batchQuestions.length === 5;
    submitBtn.disabled = batchLoading || batchSubmitting || !batchQuestions.length || allDone;
    regenerateBtn.disabled = batchLoading || batchSubmitting;
    if (allDone) {
      submitBtn.innerHTML = '<span class="batch-btn-icon">✓</span><span>已提交 5 道题<small>可以重新生成下一组</small></span>';
    } else if (completed > 0) {
      submitBtn.innerHTML = '<span class="batch-btn-icon">✈</span><span>提交剩余 ' + (5 - completed) +
        ' 道题<small>继续完成批改</small></span>';
    } else {
      submitBtn.innerHTML = '<span class="batch-btn-icon">✈</span><span>提交 5 道题<small>让 AI 为你批改</small></span>';
    }
  }

  async function submitBatch() {
    if (batchLoading || batchSubmitting || !batchQuestions.length) return;
    const pending = batchQuestions.map((_, index) => index).filter(index => {
      const result = batchResults[index];
      return !(result && !result.error);
    });
    for (const index of pending) {
      if (!String(batchAnswers[index] || '').trim()) {
        alert('请先完成第 ' + (index + 1) + ' 题');
        const input = $('#batch-answer-' + index);
        if (input) input.focus();
        return;
      }
    }

    batchSubmitting = true;
    renderBatch();
    for (const index of pending) {
      const question = batchQuestions[index];
      const result = await api('/api/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: 'sentence',
          question: question.question || question.title || '',
          reference: question.reference || question.correct_answer || '',
          answer: String(batchAnswers[index] || '').trim(),
          chapter: question.chapter || '',
          independent: true,
          item_key: question.sentence_id || '',
        }),
      });
      batchResults[index] = result.error ? { error: result.error } : result;
      renderBatch();
    }
    batchSubmitting = false;
    renderBatch();
  }

  function regenerateBatch() {
    if (batchLoading || batchSubmitting) return;
    const hasWork = batchAnswers.some(answer => String(answer || '').trim())
      || batchResults.some(Boolean);
    if (hasWork && !window.confirm('重新生成会清空当前 5 题和输入，确定继续吗？')) return;
    loadBatchQuestions();
  }

  function bindBatchEvents() {
    const submitBtn = $('#batch-submit');
    const regenerateBtn = $('#batch-regenerate');
    const list = $('#batch-list');
    const autoAnalysis = $('#batch-auto-analysis');
    if (submitBtn) submitBtn.addEventListener('click', submitBatch);
    if (regenerateBtn) regenerateBtn.addEventListener('click', regenerateBatch);
    if (list) {
      list.addEventListener('input', event => {
        const target = event.target;
        if (!target || !target.matches('[data-batch-answer]')) return;
        const index = parseInt(target.dataset.batchAnswer, 10);
        if (Number.isInteger(index)) {
          batchAnswers[index] = target.value;
          updateBatchProgress();
        }
      });
    }
    if (autoAnalysis) autoAnalysis.addEventListener('change', renderBatch);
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
      item_key: currentQuestion.sentence_id || currentQuestion.grammar_id
        || currentQuestion.word_id || '',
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
    const items = dedupeErrors(data.items || []);

    if (!items.length) {
      panel.innerHTML = '<div class="empty">🎉 太棒了，还没有错题！<br><span style="font-size:13px;color:#6b7280">切回「今日训练」等标签即可继续练习。</span></div>';
      return;
    }

    let html = '<div class="section-title">错题复习</div>';
    html += '<div class="review-actions">';
    html += '<button id="review-all-btn" class="btn primary">📚 统一复习所有错题</button>';
    html += '<span class="review-summary">共 ' + items.length + ' 条，重复内容已合并</span>';
    html += '</div>';
    html += '<div class="error-table-wrap"><table class="error-table">';
    html += '<thead><tr><th>错误句型</th><th>正确句型</th><th>意思</th><th>操作</th></tr></thead><tbody>';
    items.forEach(e => {
      const wrong = e.user_answer || '（未作答）';
      const correct = e.correct_answer || e.reference || '';
      html += '<tr>';
      html += '<td class="error-wrong">' + escapeHtml(wrong) + '</td>';
      html += '<td class="error-correct">' + escapeHtml(correct) + '</td>';
      html += '<td class="error-meaning">' + escapeHtml(e.question || '') + '</td>';
      html += '<td><div class="error-row-actions">';
      html += '<button class="btn primary btn-sm" data-review-id="' + e.id + '" data-question="' + escapeHtml(e.question) + '" data-ref="' + escapeHtml(correct) + '" data-sentence-id="' + escapeHtml(e.sentence_id || '') + '">重新练习</button>';
      html += '<button class="btn btn-sm btn-ignore" data-ignore-id="' + e.id + '" data-item-id="' + escapeHtml(e.sentence_id || '') + '">不用学</button>';
      html += '</div></td></tr>';
    });
    html += '</tbody></table></div>';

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
          sentence_id: btn.dataset.sentenceId || '',
        }]);
      });
    });

    $$('#panel-review .btn-ignore[data-ignore-id]').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (!window.confirm('标记为“不用学”后，这类句子不会再出现在错题和训练中。确定吗？')) return;
        btn.disabled = true;
        const result = await api('/api/ignore_error', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            error_id: parseInt(btn.dataset.ignoreId, 10),
            item_id: btn.dataset.itemId || '',
          }),
        });
        if (result.error) {
          btn.disabled = false;
          alert('标记失败：' + result.error);
          return;
        }
        await loadReview();
      });
    });
  }

  function startReview(items) {
    if (!items.length) return;
    reviewQueue = items;
    reviewIndex = 0;
    $$('.panel').forEach(panel => panel.classList.remove('active'));
    $('#panel-single').classList.add('active');
    showReviewItem(reviewQueue[0]);
  }

  function showReviewItem(item) {
    currentQuestion = {
      mode: 'review',
      question: item.question,
      reference: item.correct_answer || item.reference || '',
      correct_answer: item.correct_answer || '',
      error_id: item.id,
      sentence_id: item.sentence_id || '',
    };
    renderReviewQuestion(currentQuestion);
  }

  function switchToTab(key) {
    $$('.tab').forEach(t => t.classList.remove('active'));
    $$('.tab').forEach(t => { if (t.dataset.tab === key) t.classList.add('active'); });
    $$('.panel').forEach(p => p.classList.remove('active'));
    $('#' + panelIdForTab(key)).classList.add('active');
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
    bindBatchEvents();
    // 健康检查 + 知识库统计展示
    const health = await api('/api/health');
    if (health.status === 'ok') {
      console.log('知识库统计：', health.kb);
    }
    loadTodayGoal();
    // 默认加载今日训练
    loadBatchQuestions();
  }

  document.addEventListener('DOMContentLoaded', init);
})();
