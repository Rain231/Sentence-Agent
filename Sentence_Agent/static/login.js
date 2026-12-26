// 登录页逻辑（V1.0.1）：登录成功后跳转到 next 或学习区 /app
(function () {
  const params = new URLSearchParams(window.location.search);
  const errorEl = document.getElementById('error');

  // 只接受站内相对路径，避免开放重定向
  function safeNext() {
    const next = params.get('next') || '';
    if (next && next.charAt(0) === '/' && next.charAt(1) !== '/' &&
        next.indexOf('/login') !== 0) {
      return next;
    }
    return '';
  }
  const targetAfterLogin = safeNext() || '/app';

  // 登录过期/服务重启后回到这里时，给出明确提示（K-01）
  if (params.get('expired') === '1') {
    errorEl.textContent = '登录已过期或服务已重启，请重新登录。';
  }

  // 若已登录，直接进入学习区（或 next 指定页面），不再落在公开首页（K-03）
  fetch('/api/auth/status', { credentials: 'same-origin' })
    .then(r => r.json())
    .then(d => {
      if (d && d.authenticated) window.location.replace(targetAfterLogin);
    })
    .catch(() => {});

  document.getElementById('login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const username = document.getElementById('username').value.trim();
    const password = document.getElementById('password').value;
    errorEl.textContent = '';

    if (!username || !password) {
      errorEl.textContent = '请输入用户名和密码';
      return;
    }

    const btn = document.getElementById('login-btn');
    btn.disabled = true;
    btn.textContent = '登录中…';

    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      let data = null;
      try { data = await res.json(); } catch (err) { data = null; }

      if (!res.ok || !data || !data.ok) {
        errorEl.textContent = (data && data.error)
          ? data.error
          : ('登录失败（HTTP ' + res.status + '），请稍后重试');
        btn.disabled = false;
        btn.textContent = '登录';
        return;
      }

      try { sessionStorage.setItem('csrf_token', data.csrf_token); } catch (err) { /* 忽略 */ }
      btn.disabled = false;
      btn.textContent = '登录';
      window.location.replace(targetAfterLogin);
    } catch (err) {
      errorEl.textContent = '网络错误，无法连接服务，请确认服务已启动后重试';
      btn.disabled = false;
      btn.textContent = '登录';
    }
  });
})();