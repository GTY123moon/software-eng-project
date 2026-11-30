/*
 * 音视频问诊（WebRTC + HTTP 轮询信令）
 *
 * 课设单机部署不引入 WebSocket / Redis：SDP Offer/Answer 与 ICE Candidate 经
 * 后端信令接口（按问诊会话隔离）轮询交换，媒体流仍走浏览器 WebRTC P2P。
 *
 * 视频问诊：本地/远端收发摄像头 + 麦克风（画中画）。
 *
 * 弹窗容器需通过 data 属性提供：
 *  - data-signal-url：信令接口地址（GET 轮询 / POST 上报）；
 *  - data-me：当前登录角色，patient 或 doctor（后端据此固定身份，前端不可伪造）；
 *  - data-peer：对端显示名（用于弹窗标题）。
 */

(function () {
    'use strict';

    var mask = document.getElementById('videoMask');
    if (!mask) return;

    var panels = document.getElementById('videoPanels');
    var localVideo = document.getElementById('localVideo');
    var remoteVideo = document.getElementById('remoteVideo');
    var statusEl = document.getElementById('videoStatus');
    var openVideoBtn = document.getElementById('openVideo');
    var closeBtn = document.getElementById('closeVideo');
    var startBtn = document.getElementById('startVideo');
    var hangupBtn = document.getElementById('hangupVideo');
    var titleEl = mask.querySelector('.video-modal-head span');

    var signalUrl = mask.getAttribute('data-signal-url');
    var me = mask.getAttribute('data-me');
    var peerLabel = mask.getAttribute('data-peer') || '';
    if (!signalUrl || !me) return;

    var RING_TIMEOUT = 30000; // 主叫等待接通超时：30 秒
    // STUN 发现反射地址；TURN 在对称 NAT 下中继媒体兜底（课设演示长期凭据）。
    var RTC_CONFIG = {
        iceServers: [
            { urls: 'stun:stun.miwifi.com:3478' },
            { urls: 'stun:stun.chat.bilibili.com:3478' },
            { urls: 'stun:stun.qq.com:3478' },
            {
                urls: 'turn:47.93.133.228:3478',
                username: 'medical',
                credential: 'Sqw5f37OPg8cDMs9T0Rdc7iJ'
            }
        ]
    };

    var localStream = null;
    var peerConn = null;
    var state = 'idle'; // idle | incoming | calling | connecting | connected
    var incomingOffer = null;
    var ringTimer = null;
    var pollTimer = null;
    var pendingIce = [];   // 远端 ICE：pc 未就绪时先缓存
    var addedIce = {};     // 已添加过的远端 ICE 去重表（避免游标错位漏候选）

    function csrfToken() {
        var m = document.cookie.match(/csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : '';
    }

    // 调试日志：复测时在两端 Console 按 [call] 前缀定位信令/打洞断点
    function dbg(msg) {
        if (window.console && console.log) { console.log('[call]', me, msg); }
    }

    function setStatus(text) {
        if (statusEl) {
            statusEl.textContent = text;
            statusEl.classList.remove('hidden');
        }
    }

    function clearRingTimer() {
        if (ringTimer) { clearInterval(ringTimer); ringTimer = null; }
    }

    function startRingTimer(label) {
        var remain = Math.round(RING_TIMEOUT / 1000);
        setStatus(label + '… ' + remain + 's');
        ringTimer = setInterval(function () {
            remain -= 1;
            if (remain <= 0) { hangup('timeout'); return; }
            setStatus(label + '… ' + remain + 's');
        }, 1000);
    }

    // 挑选优先使用的真实摄像头：内置/USB 优先，虚拟/协同/投屏类摄像头降权；选不出明确偏好则不指定设备。
    async function pickVideoDevice() {
        try {
            if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return null;
            var devices = await navigator.mediaDevices.enumerateDevices();
            var cams = devices.filter(function (d) { return d.kind === 'videoinput' && d.deviceId; });
            if (cams.length <= 1) return null;
            var preferred = /integrated|内置|realtek|usb|hd camera|webcam|笔记本/i;
            var virtual = /smart connect|ready\s*for|motorola|virtual|obs|manycam|splitcam|droidcam|scrcpy|投屏|协同/i;
            var best = null, bestScore = 0;
            cams.forEach(function (cam) {
                var label = cam.label || '';
                var score = 0;
                if (preferred.test(label)) score += 2;
                if (virtual.test(label)) score -= 2;
                if (score > bestScore) { bestScore = score; best = cam.deviceId; }
            });
            return best;
        } catch (e) { return null; }
    }

    async function mediaConstraints() {
        var deviceId = await pickVideoDevice();
        var video = deviceId
            ? { deviceId: { ideal: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }
            : true;
        return { video: video, audio: true };
    }

    // 媒体采集：优先标准 mediaDevices，回退旧前缀；都不可用（非安全上下文）时标记 insecure。
    function requestMedia(constraints) {
        if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
            return navigator.mediaDevices.getUserMedia(constraints);
        }
        var legacy = navigator.getUserMedia || navigator.webkitGetUserMedia || navigator.mozGetUserMedia;
        if (legacy) {
            return new Promise(function (resolve, reject) {
                legacy.call(navigator, constraints, resolve, reject);
            });
        }
        var err = new Error('当前环境禁止调用摄像头/麦克风（非安全上下文）');
        err.insecure = true;
        return Promise.reject(err);
    }

    function mediaErrorMessage(err) {
        if (err && err.insecure) {
            return '当前页面不是 HTTPS、也不是本机 localhost，浏览器禁止开启摄像头/麦克风。\n\n'
                + '实测办法：在本机用 http://127.0.0.1:8000 访问（localhost 属于安全上下文）；'
                + '若必须远程公网访问，需为服务器配置 HTTPS 证书后再试。';
        }
        return '无法开启摄像头/麦克风：' + (err && err.message ? err.message : '未知错误');
    }

    // 按当前通话状态统一刷新按钮文案/显隐，避免“通话中还挂着发起呼叫”之类的脱节
    function refreshUi() {
        if (titleEl) titleEl.textContent = '视频问诊 · ' + peerLabel;
        var busy = state === 'calling' || state === 'connecting'
            || state === 'ringing' || state === 'connected';
        if (startBtn) {
            if (state === 'incoming') {
                startBtn.textContent = '接听';
                startBtn.disabled = false;
                startBtn.style.display = '';
            } else if (busy) {
                startBtn.style.display = 'none';
            } else {
                startBtn.textContent = '发起呼叫';
                startBtn.disabled = false;
                startBtn.style.display = '';
            }
        }
        if (hangupBtn) { hangupBtn.style.display = busy ? '' : 'none'; }
    }

    function stopLocalStream() {
        if (localStream) {
            localStream.getTracks().forEach(function (t) { t.stop(); });
            localStream = null;
        }
        if (localVideo) localVideo.srcObject = null;
        if (remoteVideo) remoteVideo.srcObject = null;
        if (panels) panels.classList.remove('has-local');
    }

    // 挂载本地预览流：先显示小窗，再绑定 srcObject、显式 play（不依赖 autoplay），并记录视频轨状态便于排查。
    function attachLocalStream() {
        if (!localStream) return;
        // 先把小窗切到可见，避免隐藏状态下 play 被浏览器挂起在暂停态
        if (panels) panels.classList.add('has-local');
        if (localVideo) {
            localVideo.srcObject = localStream;
            localVideo.muted = true;
            var kickPlay = function () {
                var p = localVideo.play();
                if (p && p.catch) {
                    p.catch(function (err) { dbg('本地预览 play 被拦截：' + (err && err.message ? err.message : err)); });
                }
            };
            kickPlay();
            // 首帧数据就绪后补播一次，防止元素停在暂停态不渲染
            localVideo.addEventListener('loadeddata', function onLoaded() {
                localVideo.removeEventListener('loadeddata', onLoaded);
                kickPlay();
            });
            // 兜底：短暂延迟后若仍暂停，再补播一次
            setTimeout(function () {
                if (localVideo && localVideo.paused) kickPlay();
            }, 400);
        }
        var videoTrack = localStream.getVideoTracks()[0];
        if (videoTrack) {
            dbg('本地视频轨：' + videoTrack.label + ' state=' + videoTrack.readyState);
            videoTrack.onended = function () { dbg('本地视频轨已 ended'); };
            videoTrack.onunmute = function () { dbg('本地视频轨 unmute（开始出帧）'); };
            videoTrack.onmute = function () { dbg('本地视频轨 mute（暂停出帧）'); };
        } else {
            dbg('警告：本地流未包含视频轨');
        }
    }

    // 来电振铃：WebAudio 短振铃，受自动播放策略限制，失败则静默
    function ringTone() {
        try {
            var Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) return;
            var ctx = new Ctx();
            if (ctx.state === 'suspended') { ctx.resume(); }
            var osc = ctx.createOscillator();
            var gain = ctx.createGain();
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.type = 'sine';
            osc.frequency.value = 880;
            gain.gain.setValueAtTime(0.001, ctx.currentTime);
            gain.gain.linearRampToValueAtTime(0.25, ctx.currentTime + 0.1);
            gain.gain.linearRampToValueAtTime(0.001, ctx.currentTime + 0.6);
            osc.start();
            osc.stop(ctx.currentTime + 0.6);
        } catch (e) { /* 自动播放受限，忽略 */ }
    }

    function postSignal(payload) {
        return fetch(signalUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify(payload)
        }).then(function (r) {
            if (!r.ok) { dbg('signal HTTP ' + r.status + ' 上报 ' + payload.type); }
            return r;
        }).catch(function (err) {
            dbg('signal 上报失败 ' + payload.type + '：' + (err && err.message ? err.message : err));
        });
    }

    function createPeerConnection() {
        var pc = new RTCPeerConnection(RTC_CONFIG);

        pc.onicecandidate = function (event) {
            if (event.candidate) {
                postSignal({ type: 'ice', candidate: event.candidate.toJSON() });
            }
        };

        pc.ontrack = function (event) {
            if (remoteVideo) {
                remoteVideo.srcObject = event.streams[0];
                var p = remoteVideo.play();
                if (p && p.catch) p.catch(function () {});
                // 等远端真正出帧再报“通话中”，避免黑屏却显示已接通
                var markConnected = function () {
                    if (state !== 'connected') {
                        state = 'connected';
                        clearRingTimer();
                        setStatus('通话中');
                        refreshUi();
                    }
                };
                remoteVideo.onplaying = markConnected;
                setTimeout(markConnected, 1500); // 兜底：首帧事件未触发时按接通展示
            }
            if (state === 'calling' || state === 'incoming' || state === 'ringing') {
                state = 'connecting';
                refreshUi();
            }
        };

        pc.oniceconnectionstatechange = function () {
            if (!pc) return;
            dbg('ICE 状态：' + pc.iceConnectionState);
            if (pc.iceConnectionState === 'failed') {
                setStatus('打洞失败：跨网络可能需要 TURN 中继');
            } else if (pc.iceConnectionState === 'disconnected') {
                setStatus('连接已断开');
            }
        };
        return pc;
    }

    function addRemoteIce(candidates) {
        candidates.forEach(function (c) {
            var key = c ? JSON.stringify(c) : '';
            if (!key || addedIce[key]) return;   // 去重，避免重复添加导致候选错位
            addedIce[key] = true;
            if (!peerConn) { pendingIce.push(c); return; }
            peerConn.addIceCandidate(new RTCIceCandidate(c)).catch(function () {});
        });
    }

    function resetCall() {
        stopLocalStream();
        if (peerConn) { peerConn.close(); peerConn = null; }
        clearRingTimer();
        state = 'idle';
        incomingOffer = null;
        pendingIce = [];
        addedIce = {};
        refreshUi();
    }

    function openModal() {
        resetCall();
        refreshUi();
        setStatus('等待发起呼叫');
        mask.hidden = false;
    }

    // 主叫：建立房间 → 本地采集 → 发 Offer
    async function startCall() {
        if (state !== 'idle') return;
        try {
            localStream = await requestMedia(await mediaConstraints());
            attachLocalStream();

            peerConn = createPeerConnection();
            localStream.getTracks().forEach(function (track) {
                peerConn.addTrack(track, localStream);
            });

            await postSignal({ type: 'call' });
            var offer = await peerConn.createOffer();
            await peerConn.setLocalDescription(offer);
            await postSignal({ type: 'offer', sdp: offer.sdp });
            dbg('Offer 已上报，等待 Answer');
            state = 'calling';
            refreshUi();
            startRingTimer('呼叫中');
        } catch (err) {
            console.error('[call] 发起呼叫失败：', err);
            alert(mediaErrorMessage(err));
            resetCall();
        }
    }

    // 被叫：接受来电 → 回 Answer
    async function acceptCall(data) {
        var offer = data.offer;
        if (!offer) return;
        state = 'ringing';
        refreshUi();
        setStatus('接听中…');
        try {
            localStream = await requestMedia(await mediaConstraints());
            attachLocalStream();

            peerConn = createPeerConnection();
            localStream.getTracks().forEach(function (track) {
                peerConn.addTrack(track, localStream);
            });

            await peerConn.setRemoteDescription({ type: 'offer', sdp: offer.sdp });
            var cached = pendingIce; pendingIce = [];
            cached.forEach(function (c) {
                peerConn.addIceCandidate(new RTCIceCandidate(c)).catch(function () {});
            });

            var answer = await peerConn.createAnswer();
            await peerConn.setLocalDescription(answer);
            await postSignal({ type: 'answer', sdp: answer.sdp });
            dbg('Answer 已上报');
            refreshUi();
        } catch (err) {
            console.error('[call] 接听失败：', err);
            // 接听失败主动上报挂断，让主叫尽快复位，不必干等超时
            try { postSignal({ type: 'hangup' }); } catch (e) { /* 忽略 */ }
            resetCall();
            setStatus(mediaErrorMessage(err));
        }
    }

    function onIncoming(data) {
        incomingOffer = data;
        state = 'incoming';
        refreshUi();
        setStatus('对方呼叫中…');
        mask.hidden = false;
        if (startBtn) startBtn.disabled = false;
        ringTone();
    }

    function pollRoom() {
        fetch(signalUrl, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then(function (r) {
                if (!r.ok) { dbg('信号接口 HTTP ' + r.status); }
                return r.json().catch(function () { return null; });
            })
            .then(function (data) {
                if (!data) return;
                if (data.error) { dbg('信号接口错误：' + data.error); return; }

                if (data.status === 'ended') {
                    // 已有通话：视为对端挂断；空闲态也清理残留的来电/ICE 状态
                    if (state !== 'idle') { hangup('remote'); }
                    else { resetCall(); }
                    return;
                }

                // 后端已接通：本地若还在呼叫/连接中，对齐到连接态
                if (data.status === 'connected' && (state === 'calling' || state === 'connecting')) {
                    state = 'connecting';
                    clearRingTimer();
                    setStatus('连接中…');
                }

                // 空闲房间（无 offer/answer）：清掉旧 ICE 缓存与去重表，防止上一通残留误触发
                if (state === 'idle' && !data.offer && !data.answer) {
                    pendingIce = [];
                    addedIce = {};
                }

                // 被叫：对端 Offer 存在、尚无 Answer、本地空闲 → 来电。
                // 必须在 idle 才触发：接听/呼叫/连接进行中再次读到旧 offer 不能打断当前通话。
                if (data.offer && !data.answer && state === 'idle') {
                    dbg('收到对端 Offer');
                    onIncoming(data);
                }
                // 主叫：收到 Answer。以远端描述是否已是 answer 做幂等判断，
                // 不依赖 signalingState，避免时序错位时漏掉 answer 导致一直“呼叫中”。
                if (data.answer && peerConn) {
                    var pc = peerConn;
                    var already = pc.remoteDescription && pc.remoteDescription.type === 'answer';
                    if (!already) {
                        dbg('收到对端 Answer，建立远端描述');
                        pc.setRemoteDescription(
                            { type: 'answer', sdp: data.answer.sdp })
                            .then(function () {
                                if (state === 'calling') {
                                    state = 'connecting';
                                    clearRingTimer();
                                    setStatus('连接中…');
                                }
                            })
                            .catch(function (err) { console.error('[call] 设置远端 Answer 失败：', err); });
                    }
                }
                // ICE 交换：按候选内容去重增量添加
                if (Array.isArray(data.ice) && data.ice.length) {
                    addRemoteIce(data.ice);
                }
            })
            .catch(function (err) { dbg('信令轮询异常：' + (err && err.message ? err.message : err)); })
            // 无论成功/异常都重排轮询，避免信令轮询静默停摆
            .finally(function () { schedule(state === 'connected' ? 3000 : 1500); });
    }

    function schedule(delay) {
        pollTimer = setTimeout(pollRoom, delay);
    }

    // reason: timeout 主叫超时；remote 对端挂断；其余为本地主动挂断
    function hangup(reason) {
        postSignal({ type: 'hangup' });
        resetCall();
        setStatus('等待发起呼叫');
        mask.hidden = true;
        if (reason === 'timeout') {
            alert('呼叫超时，对方未接通，已自动挂断。');
        } else if (reason === 'remote') {
            alert('对方已挂断。');
        }
    }

    if (openVideoBtn) openVideoBtn.addEventListener('click', function () { openModal(); });
    if (closeBtn) closeBtn.addEventListener('click', function () { hangup(); });
    if (hangupBtn) hangupBtn.addEventListener('click', function () { hangup(); });
    if (startBtn) startBtn.addEventListener('click', function () {
        if (incomingOffer) { acceptCall(incomingOffer); } else { startCall(); }
    });
    mask.addEventListener('click', function (event) {
        if (event.target === mask) hangup();
    });

    // 离开/刷新/关窗前上报挂断，避免房间残留导致对端误挂
    function leaveHangup() {
        if (state === 'idle') return;
        fetch(signalUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify({ type: 'hangup' }),
            keepalive: true
        }).catch(function () { });
    }
    window.addEventListener('pagehide', leaveHangup);
    window.addEventListener('beforeunload', leaveHangup);

    // 切回前台立即拉一次信令，避免后台节流漏掉来电/挂断
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { pollRoom(); }
    });

    refreshUi();

    // 常驻轮询：弹窗关闭也监听来电，被叫可自动收到呼叫提示
    schedule(1200);
})();
