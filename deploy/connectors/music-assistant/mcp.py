import json, sys, uuid, re, unicodedata
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

TOKEN = Path('/etc/jarvis/music-assistant.token')
CATALOG_LIMIT = 30
STATION = 'Radio Paradise Main Mix (EU) 320k AAC'
TOOLS = [
    ('radio_list', 'List saved radio stations in Music Assistant without playing anything. Use for “Включи радио” / “Play radio” with no station name, or requests to show available radio stations.'),
    ('radio_devices', 'List available Music Assistant devices for radio on Mac and Android.'),
    ('radio_play', 'Play the explicitly requested radio station by name via Music Assistant. Pass the station name and requested device, never substitute either. If ambiguous ask the user to pick a station.'),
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
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=5 if command == "music/search" else 2.5) as conn:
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

def name_key(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(re.findall(r'[^\W_]+', normalized))


def station_name(value):
    if not isinstance(value, str):
        raise PlaybackError('Назови радиостанцию, которую хочешь включить.')
    value = ' '.join(value.split())
    if not value or len(value) > 120 or '://' in value or not name_key(value):
        raise PlaybackError('Укажи название радиостанции, а не ссылку (до 120 символов).')
    return value


def station_options(items, uri_pattern):
    if not isinstance(items, list):
        raise PlaybackError('Music Assistant вернул неожиданный список станций.')
    return [item for item in items if isinstance(item, dict)
            and item.get('available') is not False
            and isinstance(item.get('name'), str) and name_key(item['name'])
            and re.fullmatch(uri_pattern, str(item.get('uri', '')))]


def choose_station(candidates):
    # The catalogue can contain several streams under exactly the same station name.
    unique = {}
    for item in candidates:
        unique.setdefault(name_key(item['name']), item)
    if len(unique) == 1:
        return next(iter(unique.values()))
    if unique:
        names = ', '.join(item['name'].strip()[:100] for item in list(unique.values())[:4])
        raise PlaybackError(f'Уточни название станции. Нашёл: {names}.')
    return None


def library_stations():
    return station_options(api('music/radios/library_items', limit=500), r'library://radio/[0-9]+')


def catalog():
    names = {}
    for item in library_stations():
        label = ' '.join(item['name'].split())[:120]
        names.setdefault(name_key(label), label)
    ordered = sorted(names.values(), key=name_key)
    return {'stations': ordered[:CATALOG_LIMIT], 'total': len(ordered)}


def resolve_station(value):
    query = station_name(value)
    key = name_key(query)
    if key in {'paradise', 'radio paradise', 'парадайз', 'парадайс', 'радио парадайз', 'радио парадайс'}:
        query, key = STATION, name_key(STATION)
    library = library_stations()
    for items in (library, None):
        if items is None:
            result = api('music/search', search_query=query, media_types=['radio'], limit=8)
            if not isinstance(result, dict):
                raise PlaybackError('Music Assistant вернул неожиданный результат поиска.')
            items = station_options(result.get('radio', []), r'radiobrowser://radio/[0-9a-fA-F-]{36}')
        exact = [item for item in items if name_key(item['name']) == key]
        if exact:
            return choose_station(exact)
        # Prefer an exact catalogue match before considering an approximate local match.
        if items is library:
            continue
        prefixes = [item for item in library + items if name_key(item['name']).startswith(key + ' ')]
        match = choose_station(prefixes)
        if match:
            return match
    raise PlaybackError(f'Не нашёл станцию «{value}» в библиотеке и Radio Browser.')


def dispatch(tool, args):
    device = args.get('device')
    allowed = {'device', 'station'} if tool == 'radio_play' else {'device'} if tool == 'radio_pause' else set()
    if set(args) - allowed or device not in ('mac', 'android', None):
        raise PlaybackError('Недопустимые параметры. Доступные устройства: Mac и Android.')
    if tool == 'radio_list':
        return catalog()
    if tool == 'radio_play':
        name = station_name(args.get('station'))
        if not device:
            raise PlaybackError('Где включить радио: на Mac или Android?')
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
    station = resolve_station(name)
    api('player_queues/play_media', queue_id=p['player_id'], media=station['uri'], option='replace')
    return {'message': f"Отправлена команда включить {station['name'].strip()} на {device_label(device)}."}


def rpc(req):
    method = req.get('method')
    if method == 'initialize':
        return {'serverInfo': {'name': 'jarvis-music-assistant', 'version': '1.0'}, 'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}}
    if method == 'tools/list':
        tools = []
        for name, desc in TOOLS:
            fields = {} if name in {'radio_devices', 'radio_list'} else {'device': {'enum': ['mac', 'android'], 'type': 'string'}}
            required = []
            if name == 'radio_play':
                fields['station'] = {'type': 'string', 'maxLength': 120, 'description': 'Radio station name, not a URL.'}
                required = ['device', 'station']
            tools.append(dict(name=name, description=desc, inputSchema={
                'type': 'object', 'properties': fields, 'required': required, 'additionalProperties': False,
            }))
        return {'tools': tools}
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
