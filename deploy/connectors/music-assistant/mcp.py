import json, sys, uuid, re
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

TOKEN = Path('/etc/jarvis/music-assistant.token')
STATION = 'Radio Paradise Main Mix (EU) 320k AAC'
TOOLS = [
    ('radio_devices', 'List available Music Assistant devices for radio on Mac and Android.'),
    ('radio_play', 'Play the saved Radio Paradise station via Music Assistant. Ask which device if not specified. Never substitute another device.'),
    ('radio_pause', 'Pause radio on Mac or Android; without an explicit device, pause only if exactly one connected device is currently playing radio.'),
]

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class PlaybackError(Exception):
    pass

def api(command, **args):
    try:
        token = TOKEN.read_text().strip()
    except OSError:
        token = ''
    if not token:
        raise PlaybackError('Music Assistant не подключён: нужен отдельный токен API.')
    payload = dict(message_id=uuid.uuid4().hex, command=command, args=args)
    req = Request('http://127.0.0.1:8095/api', data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=3) as conn:
            result = json.load(conn)
    except HTTPError as e:
        if e.code in (401, 403):
            raise PlaybackError('Music Assistant отклонил токен или права.') from None
        raise PlaybackError(f'Music Assistant отклонил команду ({e.code}).') from None
    except (URLError, OSError, ValueError):
        raise PlaybackError('Music Assistant не отвечает корректно.') from None
    if command in {'players/all','player_queues/all','music/radios/library_items'} and not isinstance(result,list):
        raise PlaybackError('Music Assistant вернул неожиданный список.')
    return result

def player_alias(p):
    name = str(p.get('display_name') or p.get('name') or '').strip().casefold()
    if name in ('android', 'jarvis android') or (name.startswith('pwa (') and ' on android)' in name):
        return 'android'
    if name in ('mac', 'jarvis mac') or (name.startswith('pwa (') and ' on mac)' in name):
        return 'mac'
    return None

def local_devices():
    return [p for p in api('players/all') if p.get('available') is True and p.get('enabled', True) and p.get('player_id') and player_alias(p)]

def device_label(target):
    return 'Mac' if target == 'mac' else 'Android'

def is_playing_radio(q):
    item = (q.get('current_item') or {}).get('media_item') or {}
    return q.get('state') == 'playing' and (item.get('media_type') == 'radio' or '/radio/' in str(item.get('uri') or ''))

def dispatch(tool, args):
    device = args.get('device')
    if set(args) - {'device'} or device not in ('mac', 'android', None):
        raise PlaybackError('Допустимые устройства: Mac и Android.')
    if tool == 'radio_play' and not device:
        raise PlaybackError('Где включить Radio Paradise: на Mac или Android?')
    players = local_devices()
    if tool == 'radio_devices':
        return {'devices': sorted({device_label(player_alias(p)) for p in players})}
    if device:
        players = [p for p in players if player_alias(p) == device]
        if not players:
            raise PlaybackError(f'Плеер {device_label(device)} не подключён к Music Assistant.')
        if len(players) != 1:
            raise PlaybackError(f'Подключено несколько плееров {device_label(device)}. Оставь один или переименуй нужный.')
    if tool == 'radio_pause':
        queues = [q for q in api('player_queues/all') if is_playing_radio(q)]
        candidates = [(p, q) for p in players for q in queues if q.get('queue_id') == p['player_id'] and not p.get('synced_to')]
        if not candidates:
            raise PlaybackError('На выбранном устройстве сейчас не играет радио.' if device else 'На подключённых Mac и Android сейчас не играет радио.')
        if len(candidates) != 1:
            raise PlaybackError('Радио играет на нескольких устройствах. Скажи, где поставить на паузу: Mac или Android.')
        p, q = candidates[0]
        api('player_queues/pause', queue_id=q['queue_id'])
        return {'message': f'Отправлена команда паузы на {device_label(player_alias(p))}.'}
    p = players[0]
    if p.get('synced_to') or p.get('group_members') or p.get('group_childs'):
        raise PlaybackError('Сначала отключи плеер от группы, чтобы не включить радио на других устройствах.')
    stations = [x for x in api('music/radios/library_items', limit=500) if str(x.get('name', '')).casefold() == STATION.casefold() and str(x.get('uri', '')).startswith('library://radio/')]
    if len(stations) != 1:
        raise PlaybackError('Не удалось однозначно найти Radio Paradise Main Mix в библиотеке Music Assistant.')
    api('player_queues/play_media', queue_id=p['player_id'], media=stations[0]['uri'], option='replace')
    return {'message': f'Отправлена команда включить Radio Paradise на {device_label(device)}.'}

def rpc(req):
    method = req.get('method')
    if method == 'initialize':
        return {'serverInfo': {'name': 'jarvis-music-assistant', 'version': '1.0'}, 'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}}
    if method == 'tools/list':
        return {'tools': [dict(name=name, description=desc, inputSchema={'type': 'object', 'properties': {} if name == 'radio_devices' else {'device': {'enum': ['mac', 'android'], 'type': 'string'}}, 'required': ['device'] if name == 'radio_play' else [], 'additionalProperties': False}) for name, desc in TOOLS]}
    if method == 'tools/call':
        p = req.get('params') or {}
        try:
            if p.get('name') not in {t[0] for t in TOOLS} or not isinstance(p.get('arguments', {}), dict):
                raise PlaybackError('Неизвестная команда радио.')
            result = dispatch(p['name'], p.get('arguments', {}))
            return {'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}]}
        except PlaybackError as e:
            return {'isError': True, 'content': [{'type': 'text', 'text': str(e)}]}
        except Exception:
            return {'isError': True, 'content': [{'type': 'text', 'text': 'Music Assistant вернул неожиданный ответ.'}]}
    return {}

if __name__ == '__main__':
    for line in sys.stdin:
        try:
            req = json.loads(line)
            if 'id' in req:
                print(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':rpc(req)}, ensure_ascii=False), flush=True)
        except (TypeError, ValueError):
            continue
