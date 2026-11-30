/*
 * 全局视频来电通知（跨页面轮询）
 *
 * 挂在登录后的角色壳页面：用户不在问诊聊天页时，也能轮询后端“待接呼叫”
 * 接口并弹出邀请窗；点击接听跳转到对应问诊页，由该页 video_call.js 建立
 * WebRTC 连接。聊天页自身已有 #videoMask，本脚本让位，不重复轮询。
 *
 * 容器 data 属性：
 *  - data-incoming-url：待接呼叫接口地址（GET，返回 {calls:[{consult_id,peer,url}]}）。
 */
(function () {
    'use strict';

    var mask = document.getElementById('globalCallMask');
    if (!mask) return;
    // 聊天页由 video_call.js 接管，这里不重复监听
    if (document.getElementById('videoMask')) return;

    var incomingUrl = mask.getAttribute('data-incoming-url');
    if (!incomingUrl) return;

    var peerEl = document.getElementById('globalCallPeer');
    var answerBtn = document.getElementById('globalCallAnswer');
    var ignoreBtn = document.getElementById('globalCallIgnore');

    var currentId = null;
    var currentUrl = null;
    var timer = null;
    var audioCtx = null;

    function ignored(id) {
        try { return sessionStorage.getItem('call_ignored_' + id) === '1'; }
        catch (e) { return false; }
    }

    function markIgnored(id) {
        try { sessionStorage.setItem('call_ignored_' + id, '1'); } catch (e) { }
    }

    function hide() {
        mask.hidden = true;
        currentId = null;
        currentUrl = null;
    }

    // 来电振铃：WebAudio 短振铃，受自动播放策略限制，失败则静默
    function ring() {
        try {
            var Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) return;
            audioCtx = audioCtx || new Ctx();
            if (audioCtx.state === 'suspended') { audioCtx.resume(); }
            var osc = audioCtx.createOscillator();
            var gain = audioCtx.createGain();
            osc.connect(gain);
            gain.connect(audioCtx.destination);
            osc.type = 'sine';
            osc.frequency.value = 880;
            gain.gain.setValueAtTime(0.001, audioCtx.currentTime);
            gain.gain.linearRampToValueAtTime(0.25, audioCtx.currentTime + 0.1);
            gain.gain.linearRampToValueAtTime(0.001, audioCtx.currentTime + 0.6);
            osc.start();
            osc.stop(audioCtx.currentTime + 0.6);
        } catch (e) { /* 自动播放受限，忽略 */ }
    }

    function show(call) {
        currentId = call.consult_id;
        currentUrl = call.url;
        if (peerEl) { peerEl.textContent = call.peer || '对方'; }
        mask.hidden = false;
        ring();
    }

    function poll() {
        fetch(incomingUrl, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then(function (r) {
                if (!r.ok) { console.log('[call] incoming HTTP', r.status); }
                return r.json().catch(function () { return null; });
            })
            .then(function (data) {
                if (!data) return;
                var calls = (data && data.calls) || [];
                var active = calls.filter(function (c) { return !ignored(c.consult_id); });
                if (active.length) {
                    // 已在展示同一场呼叫则不重复打断
                    if (currentId !== active[0].consult_id) { show(active[0]); }
                } else {
                    hide();
                }
            })
            .catch(function () { })
            .finally(function () {
                timer = setTimeout(poll, document.hidden ? 8000 : 3000);
            });
    }

    if (answerBtn) {
        answerBtn.addEventListener('click', function () {
            if (currentUrl) { window.location.href = currentUrl; }
        });
    }
    if (ignoreBtn) {
        ignoreBtn.addEventListener('click', function () {
            if (currentId) { markIgnored(currentId); }
            hide();
        });
    }
    mask.addEventListener('click', function (e) {
        if (e.target === mask) { hide(); }
    });

    // 切回前台立即拉一次，避免后台节流漏掉来电
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { poll(); }
    });

    timer = setTimeout(poll, 1200);
})();
