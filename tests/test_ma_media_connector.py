"""Contract checks for the existing Music Assistant 2.10.15 media connector."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock


PATH = Path(__file__).resolve().parents[1] / 'deploy/connectors/music-assistant/mcp.py'
PROVIDERS = [
    dict(type='music', domain='apple_music', instance_id='apple_music--A', available=True),
    dict(type='music', domain='ytmusic', instance_id='ytmusic--Y', available=True),
    dict(type='music', domain='ytmusic', instance_id='ytmusic--B', available=False),
]
PLAYER = dict(player_id='browser:abc', display_name='Jarvis Mac', type='player', available=True)


def track(provider, domain, ident, **extra):
    item = dict(media_type='track', name='Get Lucky', artists=[{'name': 'Daft Punk'}],
                provider_mappings=[dict(provider_instance=provider, provider_domain=domain,
                                        item_id=ident, available=True)])
    item.update(extra)
    return item


class MusicAssistantMediaTests(unittest.TestCase):
    def setUp(self):
        module = runpy.run_path(str(PATH))
        self.call = module['dispatch']
        self.rpc = module['rpc']
        self.error = module['PlaybackError']
        self.t = track('ytmusic--Y', 'ytmusic', 'xyz')
        self.a = track('apple_music--A', 'apple_music', '123')
        self.calls = Mock(side_effect=self.fake_api)
        self.call.__globals__['api'] = self.calls

    def fake_api(self, command, **args):
        if command == 'providers':
            self.assertEqual(args, {'provider_type': 'music'})
            return PROVIDERS
        if command == 'players/all':
            self.assertEqual(args, {'return_unavailable': False})
            return [PLAYER, dict(PLAYER, player_id='grouped', group_members=['other']), None]
        if command == 'music/search':
            return {'tracks': [self.t, self.a, self.a, {'uri': 'https://evil.invalid/'}]}
        if command == 'music/item':
            return self.a if args.get('item_id') == '123' else self.t
        if command.startswith(('player_queues/', 'players/cmd/')):
            return None
        self.fail(f'Unexpected API command: {command}')

    def test_live_data_controls_connection_status(self):
        status = self.call('media_status', {})
        self.assertTrue(status['connected'])
        self.assertTrue(status['providers']['apple_music']['connected'])
        self.assertEqual(status['player_count'], 1)
        self.calls.side_effect = self.error('no token', code='not_configured')
        status = self.call('media_status', {})
        self.assertFalse(status['connected'])
        self.assertFalse(status['providers']['apple_music']['connected'])
        self.assertEqual(status['status'], 'not_configured')

    def test_search_scopes_and_deduplicates(self):
        result = self.call('media_search', {'service': 'apple_music', 'query': 'Get Lucky'})
        self.assertEqual(result['tracks'],
                         [dict(id='apple_music--A://track/123', title='Get Lucky', artist='Daft Punk')])
        self.calls.assert_any_call('music/search', search_query='Get Lucky',
                                   media_types=['track'], limit=10, providers=['library', 'apple_music--A'])
        result = self.call('media_search', {'service': 'youtube_music', 'query': 'Get Lucky'})
        self.assertEqual([item['id'] for item in result['tracks']], ['ytmusic--Y://track/xyz'])
        result = self.call('media_search', {'service': 'music_assistant', 'query': 'Get Lucky'})
        self.assertEqual(len(result['tracks']), 2)
        self.calls.assert_called_with('music/search', search_query='Get Lucky', media_types=['track'], limit=10)

    def test_track_revalidated_and_exact_player_targeted(self):
        params = dict(service='apple_music', track_id='apple_music--A://track/123', device_id='browser:abc')
        result = self.call('media_play', params)
        self.assertTrue(result['accepted'])
        self.calls.assert_any_call('music/item', media_type='track', item_id='123',
                                   provider_instance_id_or_domain='apple_music--A', allow_update_metadata=False)
        self.calls.assert_called_with('player_queues/play_media', queue_id='browser:abc',
                                      media='apple_music--A://track/123', option='replace')

    def test_mismatches_and_urls_never_play(self):
        base = dict(service='apple_music', track_id='apple_music--A://track/123', device_id='browser:abc')
        for override in [
            dict(track_id='ytmusic--Y://track/xyz'), dict(track_id='apple_music--A://track/xyz'),
            dict(track_id='http://evil.invalid/local'), dict(track_id='apple_music--A://track/..'),
            dict(device_id='grouped'), dict(device_id='missing'),
        ]:
            with self.subTest(override=override), self.assertRaises(self.error):
                self.call('media_play', base | override)
        with self.assertRaises(self.error):
            self.call('media_search', {'service': 'apple_music', 'query': 'https://evil.invalid/'})
        with self.assertRaises(self.error):
            self.call('media_search', {'service': 'youtube', 'query': 'Get Lucky'})
        self.assertFalse(any(call.args[0] == 'player_queues/play_media' for call in self.calls.call_args_list))

    def test_transport_checks_player_and_strict_volume(self):
        result = self.call('media_control', dict(action='pause', device_id='browser:abc'))
        self.assertTrue(result['accepted'])
        self.calls.assert_called_with('player_queues/pause', queue_id='browser:abc')
        self.call('media_control', dict(action='volume', device_id='browser:abc', volume_percent=42))
        self.calls.assert_called_with('players/cmd/volume_set', player_id='browser:abc', volume_level=42)
        for value in (True, 101, -1, 5.5):
            with self.subTest(volume=value), self.assertRaises(self.error):
                self.call('media_control', dict(action='volume', device_id='browser:abc', volume_percent=value))

    def test_rpc_exposes_fixed_schemas_without_changing_radio(self):
        tools = self.rpc({'method': 'tools/list'})['tools']
        by_name = {tool['name']: tool['inputSchema'] for tool in tools}
        self.assertEqual(by_name['radio_play']['required'], ['device', 'station'])
        self.assertEqual(by_name['media_play']['required'], ['service', 'track_id', 'device_id'])
        self.assertFalse(by_name['media_search']['additionalProperties'])
        result = self.rpc({'method': 'tools/call', 'params': {'name': 'media_devices', 'arguments': {'url': 'test'}}})
        self.assertTrue(result['isError'])


if __name__ == '__main__':
    unittest.main()
