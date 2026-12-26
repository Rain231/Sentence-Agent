// 公开首页：加载脱敏成长数据；已登录时把右上角「登录」换成「进入学习区」（K-03）
(async function () {
  try {
    const res = await fetch('/api/public/progress');
    const d = await res.json();
    const nums = document.querySelectorAll('#stats-row .num');
    if (nums.length >= 4) {
      nums[0].textContent = d.learning_days ?? '—';
      nums[1].textContent = d.total_vocabulary ?? '—';
      nums[2].textContent = d.total_practice ?? '—';
      nums[3].textContent = (d.sentence_accuracy != null ? d.sentence_accuracy + '%' : '—');
    }
  } catch (e) {
    // 静默失败，保持占位符
  }

  try {
    const res = await fetch('/api/auth/status', { credentials: 'same-origin' });
    const s = await res.json();
    if (s && s.authenticated) {
      const btn = document.querySelector('.login-btn');
      if (btn) {
        btn.textContent = '进入学习区';
        btn.setAttribute('href', '/app');
      }
    }
  } catch (e) {
    // 未登录或服务不可用时保持默认「登录」按钮
  }
})();