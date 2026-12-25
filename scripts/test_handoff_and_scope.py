"""Synthetic offline regressions for handoff previews and tool declarations."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml
import orchestrate

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('scope_lint', HERE / 'lint-tool-scope.py')
lint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lint)
MARKER = 'SYNTHETIC-CONFIDENTIAL-MARKER'


def event(intent='launch_review', params=None, **extra):
    if params is None:
        params = {'ticket_id': 'TEST-1'}
    return {'type': 'handoff_request', 'target_agent': 'launch-radar',
            'payload': {'intent': intent, 'params': params, **extra}}


class HandoffTests(unittest.TestCase):
    def inspect(self, obj):
        return orchestrate.inspect_handoff(json.dumps(obj), MARKER)

    def rejected(self, raw):
        result = orchestrate.inspect_handoff(raw, MARKER)
        self.assertEqual(result['status'], 'REJECTED')
        self.assertFalse(result['dispatch_authorized'])
        self.assertIsNone(result['preview'])
        self.assertNotIn(MARKER, json.dumps(result))

    def test_all_intents_preview_only(self):
        for intent, params in [('slack_send_message', {'channel': 'C123456789', 'report_path': './out/synthetic.md'}),
                               ('launch_review', {'ticket_id': 'TEST-1'}),
                               ('deal_debrief', {'matter_id': 'synthetic:1'}),
                               ('playbook_monitor', {}), ('playbook_monitor', {'clause': 'cap'})]:
            with self.subTest(intent=intent, params=params):
                obj = event(intent, params)
                result = self.inspect(obj)
                self.assertEqual(result['status'], 'VALID_SHAPE_ONLY')
                self.assertFalse(result['dispatch_authorized'])
                self.assertFalse(result['preview']['dispatch_authorized'])
                self.assertEqual(result['preview']['params'], params)
                self.assertEqual(result['preview']['intent'], intent)
                self.assertIn('steering_input', result['preview'])
                self.assertEqual(orchestrate.extract_handoff(json.dumps(obj)), result['preview'])

    def test_key_order(self):
        obj = event()
        reordered = {'payload': obj['payload'], 'target_agent': obj['target_agent'], 'type': obj['type']}
        self.assertEqual(self.inspect(reordered), self.inspect(obj))

    def test_fragment_and_ambiguous_text(self):
        raw = json.dumps(event())
        for text in (raw[:len(raw)//2], raw[len(raw)//2:], raw + raw, 'prefix ' + raw, raw + ' suffix', '```json\n'+raw+'\n```'):
            with self.subTest(text=text[:30]):
                self.rejected(text)
        self.assertEqual(orchestrate.inspect_handoff(raw)['status'], 'VALID_SHAPE_ONLY')

    def test_target_types(self):
        for target in ([], {}, True, None, 4, MARKER):
            with self.subTest(target=target):
                self.rejected(json.dumps({**event(), 'target_agent': target}))

    def test_duplicate_keys_and_scope(self):
        raw = json.dumps(event())
        for text in (raw.replace('"type": "handoff_request"', '"type": "other", "type": "handoff_request"'),
                     raw.replace('"ticket_id": "TEST-1"', '"ticket_id": "TEST-2", "ticket_id": "TEST-1"'),
                     json.dumps({**event(), 'extra': MARKER}), '[]', 'null', 'true'):
            with self.subTest(text=text[:30]):
                self.rejected(text)

    def test_rejected_values_not_exposed(self):
        for payload in ({'intent': MARKER, 'params': {}},
                        {'intent': 'launch_review', 'params': {'ticket_id': MARKER + ' secret'}},
                        {'intent': 'launch_review', 'params': {'ticket_id': 'TEST-1', MARKER: 'value'}},
                        {'intent': 'launch_review', 'params': [], 'event': MARKER},
                        {'intent': 'launch_review', 'params': {'ticket_id': 'TEST-1'}, 'event': [MARKER]}):
            with self.subTest(payload_type=type(payload).__name__):
                self.rejected(json.dumps({**event(), 'payload': payload}))

    def test_typed_field_controls(self):
        for value in ('TEST-1\n', 'TEST-1\r', 'TEST-1\x00', 'TEST-1\u202e'):
            self.rejected(json.dumps(event(params={'ticket_id': value})))

    def test_bounds(self):
        for raw in (None, [], 'x' * (orchestrate.MAX_EVENT_CHARS + 1), '[' * 1500 + ']' * 1500,
                    json.dumps(event(event='x'*2001)), json.dumps(event(params={'ticket_id':'TEST-1','note':'x'*501})),
                    json.dumps(event(params={'ticket_id': float('nan')}))):
            self.rejected(raw)

    def test_nested_invalid_payload(self):
        # A malformed but bounded JSON object must not expose a rejected value.
        for depth in (30, 200, 800):
            raw = ('{"type":"handoff_request","target_agent":"launch-radar",'
                   '"payload":{"intent":"launch_review","params":{"ticket_id":'
                   + '[' * depth + '"' + MARKER + '"' + ']' * depth + '}}}')
            self.rejected(raw)

    def test_untrusted_source_label(self):
        result = self.inspect(event(event='synthetic event context'))
        self.assertIn('source="unknown"', result['preview']['steering_input'])
        self.assertNotIn(MARKER, result['preview']['steering_input'])
        self.assertFalse(result['dispatch_authorized'])

    def test_live_run_blocked(self):
        with self.assertRaisesRegex(RuntimeError, 'BLOCKED'):
            orchestrate.run(MARKER, {'launch-radar': MARKER})
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, '-B', str(HERE/'orchestrate.py')], cwd=tmp,
                                    env={'PATH': os.environ['PATH'], 'SOURCE_SESSION_ID': MARKER, 'ANTHROPIC_API_KEY': MARKER}, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'BLOCKED', result.stderr)
            self.assertNotIn(MARKER.encode(), result.stdout + result.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])


class ScopeTests(unittest.TestCase):
    role = 'diligence-grid/subagents/doc-reader.yaml'
    feed = 'reg-monitor/subagents/feed-reader.yaml'
    parent = 'diligence-grid/agent.yaml'

    def source(self, role=None):
        return yaml.safe_load((lint.COOKBOOKS_DIR / (role or self.role)).read_text())

    def check(self, doc, role=None, raw=False):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'manifest.yaml'
            p.write_text(doc if raw else yaml.safe_dump(doc))
            return lint._lint_one(p, role or self.role)

    def test_all_declared_roles(self):
        self.assertEqual(len(lint.ROLES), 21)
        for role in lint.ROLES:
            with self.subTest(role=role):
                self.assertEqual(lint._lint_one(lint.COOKBOOKS_DIR / role), [])

    def test_reader_mcp_default_and_explicit_grant(self):
        for role in lint.MCP_READERS:
            doc = self.source(role)
            for i, tool in enumerate(doc['tools']):
                if tool['type'] != 'mcp_toolset': continue
                for delta in ({'default_config': {'enabled': True}}, {'configs': [{'name': 'unverified_read', 'enabled': True}]}):
                    modified = copy.deepcopy(doc)
                    modified['tools'][i].update(delta)
                    with self.subTest(role=role, delta=delta):
                        self.assertTrue(self.check(modified, role))

    def test_known_and_unknown_writes(self):
        for role in (self.role, self.parent):
            for name in ('write', 'edit', 'slack_send_message', 'unknown_read', 'bash'):
                doc = self.source(role)
                doc['tools'][0]['configs'].append({'name': name, 'enabled': True})
                with self.subTest(role=role, name=name):
                    self.assertTrue(self.check(doc, role))

    def test_wrong_role(self):
        doc = self.source('diligence-grid/subagents/grid-writer.yaml')
        self.assertTrue(self.check(doc))
        self.assertTrue(self.check(doc, 'unknown/agent.yaml'))

    def test_invalid_default_types_and_missing(self):
        for value in ({'enabled': 'false'}, {'enabled': 0}, {'enabled': None}, {}, None):
            doc = self.source(); doc['tools'][0]['default_config'] = value
            self.assertTrue(self.check(doc))
        doc = self.source(); del doc['tools'][0]['default_config']
        self.assertTrue(self.check(doc))

    def test_duplicate_and_unknown_sets(self):
        for addition in ({'type': 'unknown', 'default_config': {'enabled':False}}, self.source()['tools'][0],
                         self.source()['tools'][1], None):
            doc = self.source(); doc['tools'].append(addition)
            self.assertTrue(self.check(doc))
        doc = self.source(); doc['tools'][0]['configs'].append(doc['tools'][0]['configs'][0])
        self.assertTrue(self.check(doc))

    def test_feed_scope(self):
        for key, value in [('block_private_networks', False), ('block_private_networks', 1), ('max_redirects', 3), ('max_redirects', 2.0), ('allowed_hosts', ['example.invalid'])]:
            doc = self.source(self.feed); doc['tools'][0]['configs'][-1]['config'][key] = value
            with self.subTest(key=key, value=value):
                self.assertTrue(self.check(doc, self.feed))

    def test_unapproved_endpoint(self):
        for role in (self.role, self.parent):
            doc = self.source(role); doc['mcp_servers'][0]['url'] = 'https://example.invalid'
            self.assertTrue(self.check(doc, role))
            doc = self.source(role); doc['mcp_servers'].append({'type':'url','name':'unknown','url':'${UNKNOWN_MCP_URL}'})
            self.assertTrue(self.check(doc, role))

    def test_malformed_manifests(self):
        for text in ('', '# only comment', 'tools: null', 'tools: {}', 'tools: []\ntools: []', 'tools: &x []\nother: *x', 'tools: !!seq []', '---\ntools: []\n---\ntools: []', '#'*262145):
            with self.subTest(text=text[:30]):
                self.assertTrue(self.check(text, raw=True))


if __name__ == '__main__':
    unittest.main(verbosity=2)
