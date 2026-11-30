/*
 * 全局待办轮询与通知（方案 A）
 *
 * 挂在登录后的角色壳页面：定时拉取后端 todo 聚合接口，更新顶栏角标，
 * 有新待办时弹出全局通知窗，点击跳转到对应业务页。聊天/视频信令
 * 各自有独立轮询，本脚本只负责待办提醒，不干预其状态。
 *
 * 容器 data 属性：
 *  - data-todo-url：todo 聚合接口地址（GET，返回 {calls:[...], badges:{...}}）。
 * 角标：页面内任意 [data-badge="键名"] 元素，脚本按 badges 更新其文本与显隐。
 */
(function () {
    'use strict';

    var mask = document.getElementById('globalTodoMask');
    var todoUrl = mask && mask.getAttribute('data-todo-url');
    if (!mask || !todoUrl) return;

    var titleEl = document.getElementById('globalTodoTitle');
    var descEl = document.getElementById('globalTodoDesc');
    var goBtn = document.getElementById('globalTodoGo');
    var ignoreBtn = document.getElementById('globalTodoIgnore');

    var currentUrl = null;
    var lastFingerprint = '';

    function ignored(url) {
        try { return sessionStorage.getItem('todo_ignored_' + url) === '1'; }
        catch (e) { return false; }
    }

    function markIgnored(url) {
        try { sessionStorage.setItem('todo_ignored_' + url, '1'); } catch (e) { }
    }

    function hide() {
        mask.hidden = true;
        currentUrl = null;
    }

    function applyBadges(badges) {
        badges = badges || {};
        Object.keys(badges).forEach(function (key) {
            var el = document.querySelector('[data-badge="' + key + '"]');
            if (!el) return;
            var n = badges[key] || 0;
            el.textContent = n > 0 ? n : '';
            el.classList.toggle('hidden', n === 0);
        });
    }

    function show(call) {
        currentUrl = call.url;
        if (titleEl) { titleEl.textContent = call.title || '新提醒'; }
        if (descEl) { descEl.textContent = call.desc || ''; }
        mask.hidden = false;
    }

    function poll() {
        fetch(todoUrl, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                var calls = (data && data.calls) || [];
                applyBadges(data && data.badges);
                var active = calls.filter(function (c) { return !ignored(c.url); });
                var fingerprint = active.map(function (c) { return c.url; }).join('|');

                if (active.length) {
                    // 待办集合变化，或弹窗被关掉后仍有待办时，再弹出；不重复打断
                    if (fingerprint !== lastFingerprint || mask.hidden) {
                        show(active[0]);
                    }
                } else {
                    hide();
                }
                lastFingerprint = fingerprint;
            })
            .catch(function () { })
            .finally(function () {
                setTimeout(poll, document.hidden ? 15000 : 6000);
            });
    }

    if (goBtn) {
        goBtn.addEventListener('click', function (e) {
            e.preventDefault();
            if (currentUrl) { window.location.href = currentUrl; }
        });
    }
    if (ignoreBtn) {
        ignoreBtn.addEventListener('click', function (e) {
            e.preventDefault();
            if (currentUrl) { markIgnored(currentUrl); }
            hide();
        });
    }
    mask.addEventListener('click', function (e) {
        if (e.target === mask) { hide(); }
    });

    // 切回前台立即拉一次，避免后台节流漏掉待办
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { poll(); }
    });

    setTimeout(poll, 1500);
})();
