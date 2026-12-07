import json
import re

PREFIX = 'mcp__music_assistant__radio_'
TARGET = r'(mac(?:u)?|мак(?:е)?|android(?:zie)?|андроид(?:е)?|телефон(?:е)?(?: android| андроид)?)'
ON_DEVICE = re.compile(rf' (?:на|on|na) {TARGET}$', re.IGNORECASE)
PLAY = re.compile(r'^(?:включи|запусти|поставь|play|włącz|uruchom) (?:(?:радио|radio) (.+)|(paradise|парадайз|парадайс))$', re.IGNORECASE)
PAUSE = re.compile(r'^(?:поставь радио(?: .+)? на паузу|приостанови радио|pause (?:the )?radio|wstrzymaj radio)$', re.IGNORECASE)


def parse_radio_command(text):
    clean = ' '.join(text.split()).strip(' ,.!?')
    clean = re.sub(r'^(?:джарвис|jarvis)[ ,]+', '', clean, flags=re.IGNORECASE)
    target = ON_DEVICE.search(clean)
    device = None
    if target:
        device = 'mac' if target.group(1).casefold().startswith(('mac', 'мак')) else 'android'
        clean = clean[:target.start()]
    if PAUSE.fullmatch(clean):
        return ('pause', device, None)
    play = PLAY.fullmatch(clean)
    if play:
        return ('play', device, play.group(1) or play.group(2))
    return None


async def run_radio_command(hub, command, *, brain, session_id, run_mode):
    verb, device, station = command
    if verb == 'play' and not device:
        return 'Где включить радио: на Mac или Android?'
    args = {'device': device} if device else {}
    if verb == 'play':
        args['station'] = station
    value = await hub.call_tool(name=PREFIX+verb, args=args, brain=brain,
                                session_id=session_id, run_mode=run_mode, source='voice', for_model=False)
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return value[:300] if isinstance(value,str) and not value.startswith('ERROR:') else 'Jarvis не смог выполнить команду радио.'
    return str(parsed.get('message') or 'Music Assistant не подтвердил команду.') if isinstance(parsed,dict) else 'Music Assistant не подтвердил команду.'


def gemini_radio_declarations():
    device = {'type': 'STRING', 'enum': ['mac', 'android']}
    return [
        {'name': PREFIX+'play',
         'description': 'Use only when the current user asks to play a radio station. Pass the requested station name (not a URL) and explicit device. Ask for missing station/device. If the tool requests clarification, ask the user. Never substitute a station or device. Report only the tool result.',
         'parameters': {'type': 'OBJECT', 'properties': {'device': device, 'station': {'type': 'STRING'}},
                        'required': ['device', 'station']}},
        {'name': PREFIX+'pause',
         'description': 'Use only when the current user explicitly asks to pause radio. Pass a device only if specified. Report only the tool result.',
         'parameters': {'type': 'OBJECT', 'properties': {'device': device}}},
    ]
