import json
import re

PREFIX = 'mcp__music_assistant__radio_'
TARGET = r'(mac|мак(?:е)?|android|андроид(?:е)?|телефон(?:е)?(?: android| андроид)?)'
PLAY = re.compile(rf'^(?:включи|запусти|поставь|play|włącz) (?:радио |radio )?(?:paradise|парадайз|парадайс)(?: (?:на|on) {TARGET})?$')
PAUSE = re.compile(rf'^(?:поставь (?:радио|радио paradise) на паузу|приостанови радио|pause (?:the )?radio|wstrzymaj radio)(?: (?:на|on) {TARGET})?$')

def parse_radio_command(text):
    clean = re.sub(r'^[\s,.!?]+|[\s,.!?]+$', '', ' '.join(text.casefold().split()))
    if clean.startswith(('джарвис ', 'джарвис,')):
        clean = clean[7:].lstrip(', ')
    for verb, pattern in (('play', PLAY), ('pause', PAUSE)):
        m = pattern.fullmatch(clean)
        if m:
            target = m.group(1)
            return (verb, 'mac' if target and target.startswith(('mac','мак')) else 'android' if target else None)
    return None

async def run_radio_command(hub, command, *, brain, session_id, run_mode):
    verb, device = command
    if verb == 'play' and not device:
        return 'Где включить Radio Paradise: на Mac или Android?'
    value = await hub.call_tool(name=PREFIX+verb, args={'device':device} if device else {}, brain=brain,
                                session_id=session_id, run_mode=run_mode, source='voice', for_model=False)
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return value[:300] if isinstance(value,str) and not value.startswith('ERROR:') else 'Jarvis не смог выполнить команду радио.'
    return str(parsed.get('message') or 'Music Assistant не подтвердил команду.') if isinstance(parsed,dict) else 'Music Assistant не подтвердил команду.'


def gemini_radio_declarations():
    return [{'name': PREFIX+verb, 'description': desc, 'parameters': {'type':'OBJECT', 'properties': {'device': {'type':'STRING', 'enum':['mac','android']}}, 'required': ['device'] if verb=='play' else []}} for verb,desc in (
        ('play', 'Use only when the current user explicitly requests playing Radio Paradise on Mac or Android. Ask if no device is explicit. Never infer Android or Mac from the conversation client. Report only the tool result.'),
        ('pause', 'Use only when the current user explicitly asks to pause radio. If the user names a device, pass it; otherwise omit device. Report only the tool result.'),
    )]
