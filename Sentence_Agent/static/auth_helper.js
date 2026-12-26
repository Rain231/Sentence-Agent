// 全局认证辅助（V1.0.1）
// - 自动为同源 POST 请求注入 CSRF token（X-CSRF-Token）
// - 新标签页 / 刷新 / 浏览器重启后：sessionStorage 里没有 token 时，凭 HttpOnly 会话 Cookie
//   向 GET /api/auth/csrf 取回当前会话的 token（K-01）
// - 403 时刷新令牌自动重试一次；401 时带 next 跳回登录页并提示登录已过期
// - 退出登录：POST + CSRF，成功后清除本地令牌
(function () {
  const originalFetch = window.fetch.bind(window);
  const LOGIN_PATH = '/login';
  let csrfInFlight = null;

  function storageGet(key) {
    try { return sessionStorage.getItem(key) || ''; } catch (e) { return ''; }
  }
  function storageSet(key, val) {
    try { sessionStorage.setItem(key, val); } catch (e) { /* 无痕模式等忽略 */ }
  }
  function storageRemove(key) {
    try { sessionStorage.removeItem(key); } catch (e) { /* 忽略 */ }
  }

  function isOnLoginPage() {
    return window.location.pathname === LOGIN_PATH || window.location.pathname === '/login.html';
  }

  function redirectToLogin() {
    if (isOnLoginPage()) return;
    const next = window.location.pathname + window.location.search;
    window.location.href = LOGIN_PATH + '?next=' + encodeURIComponent(next) + '&expired=1';
  }

  async function fetchCsrfToken(force) {
    if (!force) {
      const cached = storageGet('csrf_token');
      if (cached) return cached;
    }
    if (csrfInFlight) return csrfInFlight;
    csrfInFlight = (async () => {
      let res;
      try {
        res = await originalFetch('/api/auth/csrf', {
          method: 'GET',
          credentials: 'same-origin',
          headers: { 'Accept': 'application/json' },
          cache: 'no-store',
        });
      } catch (err) {
        throw new Error('无法连接服务获取安全令牌，请检查服务是否已启动后重试');
      }
      if (res.status === 401) {
        storageRemove('csrf_token');
        redirectToLogin();
        return '';
      }
      if (!res.ok) {
        throw new Error('安全令牌获取失败（HTTP ' + res.status + '），请刷新页面后重试');
      }
      let data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!data || !data.csrf_token) {
        throw new Error('安全令牌响应异常，请刷新页面后重试');
      }
      storageSet('csrf_token', data.csrf_token);
      return data.csrf_token;
    })();
    try {
      return await csrfInFlight;
    } finally {
      csrfInFlight = null;
    }
  }

  window.fetch = async function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const method = ((init && init.method) || 'GET').toUpperCase();
    const isApi = url.indexOf('/api/') !== -1;
    const isLogin = url.indexOf('/api/auth/login') !== -1;
    const isLogout = url.indexOf('/api/auth/logout') !== -1 && method === 'POST';
    const needsCsrf = (isApi && method === 'POST' && !isLogin) || isLogout;

    let opts = init || {};
    if (needsCsrf) {
      const token = await fetchCsrfToken(false);
      const headers = new Headers(opts.headers || {});
      if (token && !headers.has('X-CSRF-Token')) headers.set('X-CSRF-Token', token);
      opts = Object.assign({}, opts, { headers: headers, credentials: 'same-origin' });
    }

    let res;
    try {
      res = await originalFetch(input, opts);
    } catch (err) {
      throw new Error(err && err.message ? err.message : '网络错误，请检查服务是否已启动');
    }

    // 令牌失效（例如在另一个标签页重新登录过）：刷新令牌后自动重试一次
    const canRetry = needsCsrf && (typeof opts.body === 'string' || opts.body === undefined);
    if (canRetry && res.status === 403) {
      let newToken = '';
      try { newToken = await fetchCsrfToken(true); } catch (e) { return res; }
      if (newToken) {
        const headers = new Headers(opts.headers || {});
        headers.set('X-CSRF-Token', newToken);
        try {
          res = await originalFetch(input, Object.assign({}, opts, { headers: headers }));
        } catch (err) {
          throw new Error(err && err.message ? err.message : '网络错误，请检查服务是否已启动');
        }
      }
    }

    // 401（未登录/登录过期）且不是登录/状态接口 → 跳回登录页并带上返回地址
    if (res.status === 401 && isApi && !isLogin && url.indexOf('/api/auth/status') === -1) {
      storageRemove('csrf_token');
      redirectToLogin();
    }

    return res;
  };

  // 退出登录（需 CSRF，由上面的 fetch 包装自动注入）
  document.addEventListener('DOMContentLoaded', () => {
    const logoutLink = document.getElementById('logout-link');
    if (!logoutLink) return;
    logoutLink.addEventListener('click', async (e) => {
      e.preventDefault();
      try {
        const res = await window.fetch('/api/auth/logout', {
          method: 'POST',
          credentials: 'same-origin',
        });
        if (!res.ok && res.status !== 401) {
          let msg = 'HTTP ' + res.status;
          try {
            const data = await res.json();
            if (data && data.error) msg = data.error;
          } catch (err) { /* 忽略 */ }
          alert('退出登录失败：' + msg + '，请刷新页面后重试');
          return;
        }
      } catch (err) {
        alert('退出登录失败：' + (err.message || '网络错误') + '，请刷新页面后重试');
        return;
      }
      storageRemove('csrf_token');
      window.location.href = LOGIN_PATH;
    });
  });
})();