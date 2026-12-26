// 口语陪练前端逻辑（V1.0.1）
(function () {
  'use strict';

  function $(sel) { return document.querySelector(sel); }

  let sessionId = null;
  let currentScene = null;
  let currentLevel = 1;
  let currentAiText = '';       // 最近一次 AI 说的话（用于重复播放）
  let correctStreak = 0;
  let shortAnswers = 0;
  let audioPlayer = new Audio();
  let mediaRecorder = null;
  let audioChunks = [];
  let recording = false;
  const sceneZh = {};

  const SCENE_ICONS = {
    Greeting: '👋', Airport: '✈️', Hotel: '🏨', Restaurant: '🍽️',
    Shopping: '🛍️', 'Daily Life': '🏠', Work: '💼', Travel: '🧳',
  };

  // ---------- API ----------
  // 统一封装：网络错误 / 非 2xx / 非 JSON 都返回 {error: 明确提示}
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

  // ---------- 明确错误提示 ----------
  function showError(msg) {
    const el = $('#global-error');
    if (el) {
      el.textContent = '⚠️ ' + msg;
      el.style.display = 'block';
    }
    if ($('#setup-panel').style.display !== 'none') {
      const tip = $('#setup-tip');
      tip.textContent = '⚠️ ' + msg;
      tip.style.color = '#dc2626';
    }
  }

  function clearError() {
    const el = $('#global-error');
    if (el) { el.style.display = 'none'; el.textContent = ''; }
    const tip = $('#setup-tip');
    if (tip && tip.textContent.indexOf('⚠️') === 0) {
      tip.textContent = '选择一个场景，然后点击「开始对话」，AI 老师会先和你打招呼。';
      tip.style.color = '';
    }
  }

  // ---------- 场景加载 ----------
  async function loadScenes() {
    const data = await api('/api/dialogue/scenes');
    const grid = $('#scene-grid');
    if (data.error) { showError('场景加载失败：' + data.error); return; }
    grid.innerHTML = '';
    (data.scenes || []).forEach(s => {
      sceneZh[s.key] = s.zh;
      const div = document.createElement('div');
      div.className = 'scene-item';
      div.dataset.scene = s.key;
      div.innerHTML = `<span class="icon">${SCENE_ICONS[s.key] || '💬'}</span><span class="name">${escapeHtml(s.zh)}</span>`;
      div.addEventListener('click', () => selectScene(s.key, div));
      grid.appendChild(div);
    });
    // 默认选中第一个
    if (data.scenes && data.scenes.length) {
      const first = grid.querySelector('.scene-item');
      selectScene(data.scenes[0].key, first);
    }
  }

  function selectScene(key, el) {
    document.querySelectorAll('.scene-item').forEach(e => e.classList.remove('selected'));
    el.classList.add('selected');
    currentScene = key;
  }

  // ---------- 开始对话 ----------
  async function startDialogue() {
    if (!currentScene) { showError('请先选择一个场景'); return; }
    clearError();
    currentLevel = parseInt($('#level-select').value, 10) || 1;
    correctStreak = 0;
    shortAnswers = 0;

    const data = await api('/api/dialogue/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scene: currentScene, level: currentLevel }),
    });
    if (data.error) { showError('开始对话失败：' + data.error); return; }

    sessionId = data.session_id;
    $('#setup-panel').style.display = 'none';
    $('#report-panel').style.display = 'none';
    $('#chat-panel').style.display = 'flex';
    $('#chat-log').innerHTML = '';
    const zh = sceneZh[currentScene] || currentScene;
    $('#chat-scene-label').textContent = (SCENE_ICONS[currentScene] || '💬') + ' ' + zh;
    // K-06：本地模板模式明确标注纠错能力有限
    const modeNote = $('#mode-note');
    if (modeNote) {
      if (data.used_llm === false) {
        modeNote.textContent = 'ℹ️ 本地模板模式：纠错只覆盖常见语法点，不是完整语法检查；配置 DEEPSEEK_API_KEY 后可获得完整 AI 纠错。';
        modeNote.style.display = 'block';
      } else {
        modeNote.style.display = 'none';
      }
    }
    updateLevelBadge(data.level);

    appendAI(data.ai_question, data.new_words);
    speakAI(data.ai_question, 170);
  }

  function updateLevelBadge(level) {
    currentLevel = level;
    $('#level-badge').textContent = 'Level ' + level;
  }

  // ---------- 消息展示 ----------
  function appendAI(text, newWords) {
    currentAiText = text;
    const log = $('#chat-log');
    const msg = document.createElement('div');
    msg.className = 'msg ai';
    msg.innerHTML = `<div class="role-label">🤖 英语老师</div><div class="bubble">${escapeHtml(text)}</div>`;
    log.appendChild(msg);
    if (newWords && newWords.length) {
      const nw = document.createElement('div');
      nw.className = 'new-words';
      nw.innerHTML = newWords.map(w => `<span class="new-word">${escapeHtml(w)}</span>`).join('');
      log.appendChild(nw);
    }
    log.scrollTop = log.scrollHeight;
  }

  function appendUser(text) {
    const log = $('#chat-log');
    const msg = document.createElement('div');
    msg.className = 'msg user';
    msg.innerHTML = `<div class="role-label">👤 你</div><div class="bubble">${escapeHtml(text)}</div>`;
    log.appendChild(msg);
    log.scrollTop = log.scrollHeight;
  }

  function appendCorrection(correction, zh) {
    const log = $('#chat-log');
    const card = document.createElement('div');
    card.className = 'correction-card';
    let html = '<span class="good">Good try!</span> You should say:<br><span class="correct">' + escapeHtml(correction) + '</span>';
    if (zh) html += '<div class="zh">' + escapeHtml(zh) + '</div>';
    card.innerHTML = html;
    log.appendChild(card);
    log.scrollTop = log.scrollHeight;
  }

  function escapeHtml(s) {
    if (s === null || s === undefined) return '';
    return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }

  // ---------- 语音合成 ----------
  async function speakAI(text, rate) {
    if (!text) return;
    showTtsStatus('🔊 正在合成语音…');
    const data = await api('/api/dialogue/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text, rate: rate }),
    });
    if (data.error) {
      showTtsStatus('⚠️ 语音合成失败，可查看文字：' + data.error, true);
      return;
    }
    if (data.audio) {
      audioPlayer.src = data.audio;
      audioPlayer.play().catch(() => showTtsStatus('⚠️ 无法自动播放，请点「重复播放」', true));
      showTtsStatus('');
      setTimeout(() => { $('#tts-status').style.display = 'none'; }, 500);
    }
  }

  function showTtsStatus(text, isError) {
    const el = $('#tts-status');
    if (!text) { el.style.display = 'none'; return; }
    el.style.display = 'block';
    el.textContent = text;
    el.className = 'tts-status' + (isError ? ' error' : '');
  }

  function repeatPlay() {
    if (currentAiText) speakAI(currentAiText, 170);
  }

  function slowPlay() {
    if (currentAiText) speakAI(currentAiText, 120); // 120 = 更慢
  }

  // ---------- 发送消息 ----------
  async function sendMessage() {
    const input = $('#user-input');
    const text = input.value.trim();
    if (!text || !sessionId) return;
    clearError();
    input.value = '';
    appendUser(text);

    // 统计信号
    const wordCount = text.split(/\s+/).filter(Boolean).length;
    if (wordCount <= 1) shortAnswers++; else shortAnswers = 0;

    const data = await api('/api/dialogue/message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        text: text,
        signals: { correct_streak: correctStreak, short_answers: shortAnswers },
      }),
    });
    if (data.error) {
      // 失败时把文字放回输入框，避免用户重打
      input.value = text;
      showError('发送失败：' + data.error);
      return;
    }

    // 更新难度
    if (data.level !== currentLevel) {
      updateLevelBadge(data.level);
    }

    // 纠错
    if (data.correction) {
      appendCorrection(data.correction, data.correction_zh);
      correctStreak = 0;
    } else {
      correctStreak++;
    }

    // AI 回复
    if (data.ai_reply) {
      appendAI(data.ai_reply, data.new_words);
      speakAI(data.ai_reply, 170);
    }
  }

  // ---------- 录音（MediaRecorder，识别暂未接入，录音后可输入） ----------
  async function toggleRecord() {
    const recBtn = $('#rec-btn');
    if (recording) {
      stopRecord();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaRecorder = new MediaRecorder(stream);
      audioChunks = [];
      mediaRecorder.ondataavailable = e => audioChunks.push(e.data);
      mediaRecorder.onstop = () => {
        const blob = new Blob(audioChunks, { type: 'audio/webm' });
        stream.getTracks().forEach(t => t.stop());
        onRecordStop(blob);
      };
      mediaRecorder.start();
      recording = true;
      recBtn.textContent = '⏹️ 停止录音';
      recBtn.classList.add('recording');
      showTtsStatus('🎙️ 正在录音…（语音识别暂未接入，录音后请手动输入文字）');
    } catch (e) {
      showTtsStatus('⚠️ 无法访问麦克风：' + e.message + '。请改用文字输入。', true);
    }
  }

  function stopRecord() {
    if (mediaRecorder && recording) {
      mediaRecorder.stop();
      recording = false;
      $('#rec-btn').textContent = '🎙️ 录音';
      $('#rec-btn').classList.remove('recording');
    }
  }

  function onRecordStop(blob) {
    // 语音识别暂未接入，提示用户用文字输入
    showTtsStatus('⚠️ 语音识别暂未接入，请把刚才说的话输入到文本框（录音功能已就绪，待接入 ASR 后可直接识别）', true);
    // 预留：后续可在此调用 ASR 接口
    // const text = await api('/api/dialogue/asr', {method:'POST', body: blob});
  }

  // ---------- 结束对话 ----------
  async function endDialogue() {
    if (!sessionId) return;
    clearError();
    const data = await api('/api/dialogue/end', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (data.error) { showError('结束对话失败：' + data.error); return; }

    $('#chat-panel').style.display = 'none';
    const report = $('#report-panel');
    report.style.display = 'block';
    report.innerHTML = buildReport(data);
    const restartBtn = $('#restart-btn');
    if (restartBtn) restartBtn.addEventListener('click', () => location.reload());
    sessionId = null;
  }

  function buildReport(data) {
    let html = '<div class="card report-card"><h2>📊 本次学习报告</h2>';
    html += statRow('对话场景', sceneZh[data.scene] || data.scene);
    html += statRow('对话轮数', data.total_turns);
    html += statRow('纠正次数', data.correction_count);
    html += statRow('没听懂次数', data.not_understood_count);
    if (data.new_words && data.new_words.length) {
      html += statRow('新词', escapeHtml(data.new_words.join('、')));
    }
    html += '</div>';

    if (data.corrections && data.corrections.length) {
      html += '<div class="card report-card"><h3>需要改进的地方</h3>';
      data.corrections.forEach(c => {
        html += '<div class="correction-card"><span class="correct">' + escapeHtml(c.correction) + '</span>';
        if (c.note) html += '<div class="zh">' + escapeHtml(c.note) + '</div></div>';
      });
      html += '</div>';
    }

    html += '<div class="suggestion-box">💡 <b>学习建议：</b>' + escapeHtml(data.suggestion || '') + '</div>';
    html += '<div class="btn-row" style="margin-top:16px"><button class="btn primary" id="restart-btn">再来一段对话</button></div>';
    return html;
  }

  function statRow(label, value) {
    return '<div class="dist-row"><span>' + label + '</span><span>' + value + '</span></div>';
  }

  // ---------- 事件绑定 ----------
  function bindEvents() {
    $('#start-btn').addEventListener('click', startDialogue);
    $('#send-btn').addEventListener('click', sendMessage);
    $('#end-btn').addEventListener('click', endDialogue);
    $('#repeat-btn').addEventListener('click', repeatPlay);
    $('#slow-btn').addEventListener('click', slowPlay);
    $('#rec-btn').addEventListener('click', toggleRecord);
    $('#user-input').addEventListener('keydown', e => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sendMessage(); }
    });
  }

  // ---------- 初始化 ----------
  async function init() {
    bindEvents();
    await loadScenes();
    // 显示 ASR 状态提示
    const asr = await api('/api/dialogue/asr_status');
    if (!asr.error && !asr.available) {
      $('#setup-tip').textContent = '选择一个场景，点击「开始对话」。当前语音识别暂未接入，请用文字输入英语（录音和播放功能已就绪）。';
    } else if (asr.error) {
      showError('初始化失败：' + asr.error);
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();