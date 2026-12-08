import json, sys, uuid, re, unicodedata
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

TOKEN = Path('/etc/jarvis/music-assistant.token')
# Modern installs can supply a decrypted, runtime-only systemd credential.
# Existing paired servers keep working on the root-only legacy file.
SYSTEMD_TOKEN = Path('/run/credentials/jarvis.service/music-assistant.token')
CATALOG_LIMIT = 30
STATION = 'Radio Paradise Main Mix (EU) 320k AAC'
MUSIC_SERVICES = {
    'youtube_music': ('ytmusic', 'https://www.music-assistant.io/music-providers/youtube-music/'),
    'apple_music': ('apple_music', 'https://www.music-assistant.io/music-providers/apple-music/'),
}
MEDIA_SERVICES = ['music_assistant', *MUSIC_SERVICES]
DEVICE_ID = re.compile(r'[A-Za-z0-9_.:@-]{1,150}')
PROVIDER_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')
TRACK_ITEM = re.compile(r'[A-Za-z0-9_.~-]{1,150}')
TRACK_URI = re.compile(fr'({PROVIDER_ID.pattern})://track/({TRACK_ITEM.pattern})')
CONTROL_COMMANDS = {
    'pause': 'player_queues/pause', 'resume': 'player_queues/resume',
    'next': 'player_queues/next', 'previous': 'player_queues/previous',
}
TOOLS = [
    ('media_status', 'Check the existing Music Assistant server and active Apple Music and YouTube Music providers. No playback.'),
    ('media_devices', 'List currently available, standalone Music Assistant players for exact device selection.'),
    ('media_search', 'Search for tracks on the specified Music Assistant provider. Never use this for ordinary YouTube.'),
    ('media_play', 'Play a selected Music Assistant track ID on the explicitly chosen device. IDs must come from the search and device list. Never substitute the device or provider.'),
    ('media_control', 'Control the explicitly selected, standalone Music Assistant player.'),
    ('radio_list', 'List saved radio stations in Music Assistant without playing anything. Use for “Включи радио” / “Play radio” with no station name, or requests to show available radio stations.'),
    ('radio_devices', 'List available Music Assistant devices for radio on Mac and Android.'),
    ('radio_play', 'Play the explicitly requested radio station by name via Music Assistant. Pass the station name and requested device, never substitute either. If ambiguous ask the user to pick a station.'),
    ('radio_pause', 'Pause radio on Mac or Android; without an explicit device, pause only if exactly one connected device is currently playing radio.'),
]

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class PlaybackError(Exception):
    def __init__(self, message, *, code='unavailable'):
        super().__init__(message)
        self.code = code

def api(command, **args):
    try:
        source = SYSTEMD_TOKEN if SYSTEMD_TOKEN.is_file() else TOKEN
        token = source.read_text().strip()
    except OSError:
        token = ''
    if not token:
        raise PlaybackError('Music Assistant не подключён: нужен отдельный токен API.', code='not_configured')
    payload = dict(message_id=uuid.uuid4().hex, command=command, args=args)
    req = Request('http://127.0.0.1:8095/api', data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
    timeout = {'music/search': 7, 'music/item': 4, 'player_queues/play_media': 5}.get(command, 2.5)
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as conn:
            result = json.load(conn)
    except HTTPError as e:
        if e.code in (401, 403):
            raise PlaybackError('Music Assistant отклонил токен или права.', code='auth_error') from None
        raise PlaybackError(f'Music Assistant отклонил команду ({e.code}).') from None
    except (URLError, OSError, ValueError):
        raise PlaybackError('Music Assistant не отвечает корректно.') from None
    if command in {'providers', 'players/all','player_queues/all','music/radios/library_items'} and not isinstance(result,list):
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
    # Correct the known speech recognition error only for a saved KEXP.
    if key in {'kxp', 'k xp', 'кей экс пи', 'кей и экс пи', 'кей е экс пи', 'к эксп'}:
        exact = [item for item in library if name_key(item['name']) == key]
        if exact:
            return choose_station(exact)
        saved_kexp = [item for item in library if name_key(item['name']) == 'kexp']
        if saved_kexp:
            return choose_station(saved_kexp)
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


def public_label(value, max_length=160):
    if not isinstance(value, str):
        return ''
    clean = ''.join(ch for ch in value if unicodedata.category(ch) not in ('Cc', 'Cf', 'Cs'))
    return ' '.join(clean.split())[:max_length]


def standalone_players():
    rows = api('players/all', return_unavailable=False)
    return [
        row for row in rows if isinstance(row, dict) and row.get('available') is True
        and row.get('enabled', True) and DEVICE_ID.fullmatch(str(row.get('player_id', '')))
        and not (row.get('synced_to') or row.get('active_group') or row.get('group_members')
                 or row.get('group_childs') or row.get('type') in {'group', 'protocol'})
        and public_label(row.get('display_name') or row.get('name'))
    ]


def media_devices():
    return {'devices': [
        {'id': p['player_id'], 'name': public_label(p.get('display_name') or p.get('name')),
         'platform': player_alias(p)}
        for p in standalone_players()[:60]
    ]}


def music_instances():
    return {
        row['instance_id']: row['domain']
        for row in api('providers', provider_type='music')
        if isinstance(row, dict) and row.get('type') == 'music' and row.get('available') is True
        and isinstance(row.get('instance_id'), str) and PROVIDER_ID.fullmatch(row['instance_id'])
        and isinstance(row.get('domain'), str) and PROVIDER_ID.fullmatch(row['domain'])
    }


def media_status():
    # A loaded provider is reported separately from a reachable MA API. Listing
    # a provider is not proof that a particular track or subscription is playable.
    try:
        instances = music_instances()
    except PlaybackError as exc:
        return {
            'connected': False, 'status': exc.code,
            'providers': {service: {'connected': False, 'status': 'unverified', 'setup_url': url}
                          for service, (_, url) in MUSIC_SERVICES.items()},
        }
    sources = {
        service: {'connected': domain in instances.values(),
                  'status': 'available' if domain in instances.values() else 'not_available',
                  'setup_url': url}
        for service, (domain, url) in MUSIC_SERVICES.items()
    }
    try:
        players = len(media_devices()['devices'])
    except PlaybackError as exc:
        return {'connected': True, 'status': 'players_unverified', 'players_status': exc.code,
                'providers': sources}
    return {'connected': True, 'status': 'available', 'player_count': players, 'providers': sources}


def music_query(value):
    if not isinstance(value, str) or len(value) > 120 or any(
        unicodedata.category(ch) in ('Cc', 'Cf', 'Cs') for ch in value
    ):
        raise PlaybackError('Укажи название трека (до 120 символов).')
    value = ' '.join(value.split())
    if not value or not name_key(value) or '://' in value or re.match(r'^[a-zA-Z][\w.-]*:', value):
        raise PlaybackError('Укажи название трека, а не ссылку.')
    return value


def track_uris(item, instances, service):
    if not isinstance(item, dict) or item.get('media_type') != 'track' or item.get('available') is False:
        return []
    allowed = MUSIC_SERVICES.get(service, (None, None))[0]
    found = []
    if not allowed and isinstance(item.get('uri'), str):
        direct = TRACK_URI.fullmatch(item['uri'])
        if direct and direct[1] == 'library' and direct[2].isdigit():
            found.append(item['uri'])
    if not isinstance(item.get('provider_mappings'), list):
        return found
    for mapping in item['provider_mappings'][:100]:
        if not isinstance(mapping, dict) or mapping.get('available') is False:
            continue
        instance, domain, ident = (mapping.get(key) for key in ('provider_instance', 'provider_domain', 'item_id'))
        if (isinstance(instance, str) and (loaded_domain := instances.get(instance))
                and loaded_domain not in {'builtin'} and loaded_domain == domain and (not allowed or allowed == domain)
                and isinstance(ident, str) and TRACK_ITEM.fullmatch(ident)
                and ident not in {'.', '..'}):
            found.append(f'{instance}://track/{ident}')
    return found


def media_search(service, query):
    query = music_query(query)
    instances = music_instances()
    params = dict(search_query=query, media_types=['track'], limit=10)
    if service in MUSIC_SERVICES:
        domain = MUSIC_SERVICES[service][0]
        matching = [instance for instance, provider_domain in instances.items() if provider_domain == domain]
        if not matching:
            raise PlaybackError('Подключи этот источник в Music Assistant и проверь его состояние.')
        # Include the library, which may already contain exact matches that
        # Music Assistant deduplicates from the remote search. Filter mappings
        # back to this same provider before exposing any track selector.
        params['providers'] = ['library', *matching]
    result = api('music/search', **params)
    if not isinstance(result, dict) or not isinstance(result.get('tracks'), list):
        raise PlaybackError('Music Assistant вернул неожиданный результат поиска.')
    tracks, seen = [], set()
    for item in result['tracks'][:50]:
        uris = track_uris(item, instances, service)
        if not uris or uris[0] in seen or not (title := public_label(item.get('name'))):
            continue
        artists = item.get('artists')
        artists = artists[:6] if isinstance(artists, list) else []
        artist = public_label(', '.join(public_label(a.get('name')) for a in artists
                                        if isinstance(a, dict) and public_label(a.get('name'))), 200)
        seen.add(uris[0])
        tracks.append({'id': uris[0], 'title': title, 'artist': artist})
        if len(tracks) == 8:
            break
    return {'tracks': tracks}


def exact_media_player(device_id):
    if not isinstance(device_id, str) or not DEVICE_ID.fullmatch(device_id):
        raise PlaybackError('Выбери одно устройство из списка Music Assistant.')
    matches = [p for p in standalone_players() if p['player_id'] == device_id]
    if len(matches) != 1:
        raise PlaybackError('Устройство недоступно или входит в группу Music Assistant.')
    return matches[0]


def media_play(service, track_id, device_id):
    match = TRACK_URI.fullmatch(track_id) if isinstance(track_id, str) else None
    if not match or match[2] in {'.', '..'}:
        raise PlaybackError('Выбери конкретный трек из результатов поиска Music Assistant.')
    player = exact_media_player(device_id)
    instance, item_id = match.groups()
    instances = music_instances()
    domain = instances.get(instance)
    expected = MUSIC_SERVICES.get(service, (None, None))[0]
    if (expected and expected != domain) or not (
        (domain and domain != 'builtin') or (instance == 'library' and item_id.isdigit() and not expected)
    ):
        raise PlaybackError('Трек не принадлежит выбранному источнику Music Assistant.')
    item = api('music/item', media_type='track', item_id=item_id,
               provider_instance_id_or_domain=instance, allow_update_metadata=False)
    if track_id not in track_uris(item, instances, service):
        raise PlaybackError('Music Assistant не подтвердил доступность конкретной версии трека.')
    api('player_queues/play_media', queue_id=device_id, media=track_id, option='replace')
    return {'accepted': True, 'device_id': device_id,
            'device_name': public_label(player.get('display_name') or player.get('name'))}


def media_control(device_id, action, volume_percent=None):
    if not isinstance(action, str) or action not in {*CONTROL_COMMANDS, 'volume'}:
        raise PlaybackError('Неизвестная команда плеера.')
    if action == 'volume':
        if type(volume_percent) is not int or not 0 <= volume_percent <= 100:
            raise PlaybackError('Громкость должна быть целым числом от 0 до 100.')
    elif volume_percent is not None:
        raise PlaybackError('Громкость допустима только для команды volume.')
    player = exact_media_player(device_id)
    if action == 'volume':
        api('players/cmd/volume_set', player_id=device_id, volume_level=volume_percent)
    else:
        api(CONTROL_COMMANDS[action], queue_id=device_id)
    return {'accepted': True, 'device_id': device_id,
            'device_name': public_label(player.get('display_name') or player.get('name'))}


MEDIA_SCHEMAS = {
    'media_status': ({}, []),
    'media_devices': ({}, []),
    'media_search': ({'service': {'type': 'string', 'enum': MEDIA_SERVICES},
                      'query': {'type': 'string', 'minLength': 1, 'maxLength': 120}}, ['service', 'query']),
    'media_play': ({'service': {'type': 'string', 'enum': MEDIA_SERVICES},
                    'track_id': {'type': 'string', 'maxLength': 260},
                    'device_id': {'type': 'string', 'maxLength': 150}}, ['service', 'track_id', 'device_id']),
    'media_control': ({'device_id': {'type': 'string', 'maxLength': 150},
                       'action': {'type': 'string', 'enum': [*CONTROL_COMMANDS, 'volume']},
                       'volume_percent': {'type': 'integer', 'minimum': 0, 'maximum': 100}},
                      ['device_id', 'action']),
}


def dispatch_media(tool, args):
    fields, required = MEDIA_SCHEMAS[tool]
    if set(args) - fields.keys() or set(required) - args.keys():
        raise PlaybackError('Недопустимые параметры команды Music Assistant.')
    if 'service' in fields and args.get('service') not in MEDIA_SERVICES:
        raise PlaybackError('Выбери Music Assistant, YouTube Music или Apple Music.')
    return {'media_status': media_status, 'media_devices': media_devices, 'media_search': media_search,
            'media_play': media_play, 'media_control': media_control}[tool](**args)


def dispatch(tool, args):
    if tool in MEDIA_SCHEMAS:
        return dispatch_media(tool, args)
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
            if device == 'mac':
                raise PlaybackError('Music Assistant не видит плеер Mac. Открой Music Assistant (http://127.0.0.1:8095/) на Mac, оставь вкладку открытой и повтори команду. Если страница недоступна, восстанови SSH-туннель.')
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
            if name in MEDIA_SCHEMAS:
                fields, required = MEDIA_SCHEMAS[name]
            elif name == 'radio_play':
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
                raise PlaybackError('Неизвестная команда Music Assistant.')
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
