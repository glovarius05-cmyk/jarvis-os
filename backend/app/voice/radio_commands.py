import json
import re

PREFIX = 'mcp__music_assistant__radio_'
RADIO_LIST_TOOL = PREFIX + 'list'
SHOW = re.compile(
    r'^(?:(?:включи|запусти|поставь) радио|(?:покажи |разверни )?(?:список радиостанций|радиостанции|каталог радио)'
    r'|play (?:the )?radio|show (?:the )?(?:radio stations|radio list)'
    r'|(?:włącz|uruchom) radio|pokaż (?:stacje radiowe|listę stacji))$',
    re.IGNORECASE,
)
TARGET = r'(mac(?:book)?(?:u)?|мак(?:бук)?(?:е)?|android(?:zie)?|андроид(?:е)?|телефон(?:е)?(?: android| андроид)?)'
ON_DEVICE = re.compile(rf' (?:на|on|na) (?:(?:мо[её]м|my|moim) )?{TARGET}$', re.IGNORECASE)
PLAY = re.compile(r'^(?:включи|запусти|поставь|play|włącz|uruchom)(?:,? (?:мне|пожалуйста),?)* (?:(?:радио|radio) (.+)|(paradise|парадайз|парадайс))$', re.IGNORECASE)
PAUSE = re.compile(r'^(?:поставь радио(?: .+)? на паузу|приостанови радио|pause (?:the )?radio|wstrzymaj radio)$', re.IGNORECASE)


def parse_radio_command(text):
    clean = ' '.join(text.split()).strip(' ,.!?«»`’“”' + chr(34))
    clean = re.sub(r'^(?:джарвис|jarvis)[ ,]+', '', clean, flags=re.IGNORECASE)
    target = ON_DEVICE.search(clean)
    device = None
    if target:
        device = 'mac' if target.group(1).casefold().startswith(('mac', 'мак')) else 'android'
        clean = clean[:target.start()]
    if SHOW.fullmatch(clean):
        return ('list', None, None)
    if PAUSE.fullmatch(clean):
        return ('pause', device, None)
    play = PLAY.fullmatch(clean)
    if play:
        return ('play', device, play.group(1) or play.group(2))
    return None


def read_radio_catalog(value):
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('stations'), list):
        return None
    names = [' '.join(name.split())[:120] for name in data['stations'][:30] if isinstance(name, str) and name.strip()]
    total = data.get('total')
    return {'stations': names, 'total': max(total, len(names)) if type(total) is int else len(names)}


_CATALOG_COPY = {
    'ru': ('Станции в Music Assistant', 'В библиотеке Music Assistant пока нет радиостанций.',
           'Выбери станцию по названию. Например: «Включи радио {station} на Mac».',
           'Показано {shown} из {total}.', 'Не удалось получить каталог Music Assistant. Проверь подключение.'),
    'en': ('Stations in Music Assistant', 'The Music Assistant library has no radio stations yet.',
           'Choose a station by name. For example: “Play radio {station} on Mac.”',
           'Showing {shown} of {total}.', 'Could not load the Music Assistant catalog. Check the connection.'),
    'pl': ('Stacje w Music Assistant', 'W bibliotece Music Assistant nie ma jeszcze stacji radiowych.',
           'Wybierz stację według nazwy. Na przykład: „Włącz radio {station} na Macu”.',
           'Wyświetlono {shown} z {total}.', 'Nie udało się pobrać katalogu Music Assistant. Sprawdź połączenie.'),
}


def render_radio_catalog(catalog, language):
    title, empty, choose, more, error = _CATALOG_COPY.get(language, _CATALOG_COPY['ru'])
    if catalog is None:
        return error
    stations = catalog['stations']
    if not stations:
        return empty
    # Escape station labels so provider data cannot become Markdown links or formatting.
    escaped = [re.sub(r'([\\`*_\[\]<>])', lambda m: chr(92) + m.group(), name) for name in stations]
    parts = [title + ':', '\n'.join('- ' + name for name in escaped)]
    if catalog['total'] > len(stations):
        parts.append(more.format(shown=len(stations), total=catalog['total']))
    parts.append(choose.format(station=escaped[0]))
    return '\n\n'.join(parts)


async def run_radio_command(hub, command, *, brain, session_id, run_mode, language='', source='voice'):
    verb, device, station = command
    if verb == 'play' and not device:
        return 'Где включить радио: на Mac или Android?'
    args = {'device': device} if device and verb != 'list' else {}
    if verb == 'play':
        args['station'] = station
    if hub is None:
        return render_radio_catalog(None, language)
    value = await hub.call_tool(name=PREFIX+verb, args=args, brain=brain,
                                session_id=session_id, run_mode=run_mode, source=source, for_model=False)
    if verb == 'list':
        return render_radio_catalog(read_radio_catalog(value), language)
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return value[:300] if isinstance(value,str) and not value.startswith('ERROR:') else 'Jarvis не смог выполнить команду радио.'
    return str(parsed.get('message') or 'Music Assistant не подтвердил команду.') if isinstance(parsed,dict) else 'Music Assistant не подтвердил команду.'


def gemini_radio_declarations():
    device = {'type': 'STRING', 'enum': ['mac', 'android']}
    return [
        {'name': RADIO_LIST_TOOL,
         'description': 'List actual Music Assistant library stations without playing anything. Always use when the user says “Включи радио”, “Play radio”, or “Włącz radio” without a station name, or asks for a list. Summarize the result in the selected language and ask them to choose. Never play or guess a station just because they asked to open this list.',
         'parameters': {'type': 'OBJECT', 'properties': {}}},
        {'name': PREFIX+'play',
         'description': 'Use only when the current user asks to play a radio station. Pass the requested station name (not a URL) and explicit device. For a missing station use the radio_list tool instead of guessing. Ask for a missing device. If the tool requests clarification, ask the user. Never substitute a station or device. Report only the tool result.',
         'parameters': {'type': 'OBJECT', 'properties': {'device': device, 'station': {'type': 'STRING'}},
                        'required': ['device', 'station']}},
        {'name': PREFIX+'pause',
         'description': 'Use only when the current user explicitly asks to pause radio. Pass a device only if specified. Report only the tool result.',
         'parameters': {'type': 'OBJECT', 'properties': {'device': device}}},
    ]
