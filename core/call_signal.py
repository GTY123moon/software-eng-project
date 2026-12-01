"""音视频通话信令（HTTP 轮询版）。

课设单机部署下不引入 WebSocket / Redis，按问诊会话隔离，把 SDP Offer/Answer、
ICE 候选与呼叫状态落到本地 JSON 文件；医患两端前端轮询本模块提供的房间数据
完成信令交换。媒体流仍走浏览器 WebRTC P2P，这里只传递信令描述，不传音视频。

- 房间文件：``MEDIA_ROOT/_signals/room_<consult_id>.json``
- 房间为临时态：进程重启或文件清理后自动失效，不做持久化；
- 角色仅 ``patient`` / ``doctor``，由后端视图按登录身份写入，前端不可伪造。
"""

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings

# 房间空闲超过该秒数视为失效，避免旧信令残留影响下一次呼叫
ROOM_TTL = 10 * 60


def _room_dir() -> Path:
    path = Path(settings.MEDIA_ROOT) / '_signals'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _room_path(consult_id) -> Path:
    return _room_dir() / ('room_%s.json' % consult_id)


@contextmanager
def _room_lock(consult_id):
    """跨线程/跨进程串行化同一房间的“读-改-写”。

    Gunicorn 多 worker 与本地开发线程都可能并发上报 Answer/ICE；没有锁时
    后写入的旧快照会覆盖前一条信令，表现为医生端一直等待 Answer。
    锁文件与房间文件分离，poll 仍可无锁读取原子替换后的完整 JSON。
    """
    lock_path = _room_dir() / ('room_%s.lock' % consult_id)
    handle = open(lock_path, 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b'0')
                handle.flush()
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if os.name == 'nt':
            import msvcrt
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _load(consult_id) -> dict | None:
    path = _room_path(consult_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError):
        return None
    # 超时房间作废
    if time.time() - float(data.get('updated', 0)) > ROOM_TTL:
        return None
    return data


def _save(consult_id, data: dict) -> None:
    data['updated'] = time.time()
    path = _room_path(consult_id)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)


def _empty_room(mode: str, initiator: str, status: str = 'ringing') -> dict:
    return {
        'mode': mode,
        'status': status,
        'initiator': initiator,
        'offer': None,
        'answer': None,
        'ice': {'patient': [], 'doctor': []},
    }


def post(consult_id, role: str, payload: dict) -> None:
    """写入一条信令消息；同一房间的读改写整体加锁。"""
    with _room_lock(consult_id):
        _post_unlocked(consult_id, role, payload)


def _post_unlocked(consult_id, role: str, payload: dict) -> None:
    """写入一条信令消息。

    payload.type 取值：``call`` / ``offer`` / ``answer`` / ``ice`` / ``hangup``。

    房间以 ``call`` 作为新呼叫的唯一重置点；``offer`` 重传只补齐 offer，
    不再清空已有的 answer / ICE，避免两次 POST 之间的竞态把对端信令抹掉。
    """
    msg_type = payload.get('type')
    room = _load(consult_id)

    if msg_type == 'call':
        # 主叫发起：全新房间，清空上一通残留
        room = _empty_room(payload.get('mode') or 'video', role)
        _save(consult_id, room)
        return

    if msg_type == 'offer':
        if room is None or room.get('status') == 'ended':
            room = _empty_room(payload.get('mode') or 'video', role)
        # 保留已有 answer / ice，仅写入/刷新本端 offer
        room['offer'] = {'sdp': payload.get('sdp'), 'from': role}
        if room.get('status') == 'ended':
            room['status'] = 'ringing'
        _save(consult_id, room)
        return

    if room is None:
        room = _empty_room('video', role)

    if msg_type == 'answer':
        room['answer'] = {'sdp': payload.get('sdp'), 'from': role}
        room['status'] = 'connected'
    elif msg_type == 'ice':
        candidate = payload.get('candidate')
        if candidate:
            queue = room.setdefault('ice', {}).setdefault(role, [])
            if candidate not in queue:
                queue.append(candidate)
    elif msg_type == 'hangup':
        room['status'] = 'ended'
    _save(consult_id, room)


def list_rooms() -> list:
    """遍历所有有效房间，返回 [(consult_id, room_dict)]。

    仅供全局“待接呼叫”通知接口使用：前端在非聊天页也能查到呼叫自己的会话。
    """
    rooms = []
    for path in _room_dir().glob('room_*.json'):
        try:
            consult_id = int(path.stem.split('_', 1)[1])
        except (ValueError, IndexError):
            continue
        room = _load(consult_id)
        if room is not None:
            rooms.append((consult_id, room))
    return rooms


def poll(consult_id, role: str) -> dict:
    """返回该角色可见的房间信令：对端的 offer/answer/ICE，以及房间状态。"""
    room = _load(consult_id)
    if room is None:
        return {'status': 'idle', 'mode': 'video', 'offer': None, 'answer': None, 'ice': []}

    other = 'doctor' if role == 'patient' else 'patient'
    offer = room.get('offer')
    answer = room.get('answer')
    return {
        'status': room.get('status', 'idle'),
        'mode': room.get('mode', 'video'),
        'initiator': room.get('initiator'),
        'offer': offer if offer and offer.get('from') != role else None,
        'answer': answer if answer and answer.get('from') != role else None,
        'ice': room.get('ice', {}).get(other, []),
    }
