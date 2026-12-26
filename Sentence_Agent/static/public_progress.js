// 成长页：加载脱敏数据
(async function () {
  try {
    const res = await fetch('/api/public/progress');
    const d = await res.json();
    const nums = document.querySelectorAll('#stats-row .num');
    const vals = [d.learning_days, d.total_vocabulary, d.total_practice, d.sentence_accuracy + '%', d.dialogue_sessions];
    nums.forEach((el, i) => { el.textContent = vals[i] ?? '—'; });
  } catch (e) { /* 静默 */ }
})();
