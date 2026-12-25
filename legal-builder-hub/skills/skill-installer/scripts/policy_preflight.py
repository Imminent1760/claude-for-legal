#!/usr/bin/env python3
"""Validate trusted administrator policy bytes. No acquisition or adoption authorization."""
import argparse
import hashlib
import json
import os
import stat
import unicodedata

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from yaml.tokens import AliasToken, AnchorToken, DirectiveToken, TagToken

MAX_BYTES = 65536
KEYS = {'mode', 'registries', 'publishers', 'connectors', 'licenses'}
STRING = 'tag:yaml.org,2002:str'


def string(node):
    if not isinstance(node, ScalarNode) or node.tag != STRING:
        raise ValueError('expected string')
    value = node.value
    if not value or value != value.strip() or any(unicodedata.category(c) in {'Cc', 'Cf', 'Cs'} for c in value):
        raise ValueError('invalid string')
    return value


def validate(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('policy size limit')
    text = raw.decode('utf-8')
    for token in yaml.scan(text, Loader=yaml.SafeLoader):
        if isinstance(token, (AliasToken, AnchorToken, DirectiveToken, TagToken)):
            raise ValueError('unsupported YAML feature')
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if not isinstance(root, MappingNode) or root.tag != 'tag:yaml.org,2002:map':
        raise ValueError('expected mapping')
    result = {}
    for key, value in root.value:
        name = string(key)
        if name not in KEYS or name in result:
            raise ValueError('unknown or duplicate key')
        if name == 'mode':
            result[name] = string(value)
            if result[name] not in {'restrictive', 'permissive'}:
                raise ValueError('unknown mode')
        else:
            if not isinstance(value, SequenceNode) or value.tag != 'tag:yaml.org,2002:seq':
                raise ValueError('expected list')
            entries = [string(item) for item in value.value]
            if len(entries) != len(set(entries)):
                raise ValueError('duplicate list entry')
            result[name] = entries
    if set(result) != KEYS:
        raise ValueError('missing key')
    return {'status': 'VALID_POLICY_SHAPE', 'sha256': hashlib.sha256(raw).hexdigest(),
            'size_bytes': len(raw), 'policy': result, 'adoption_authorized': False}


def read_policy(path, max_bytes=MAX_BYTES):
    if not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_NONBLOCK'):
        raise ValueError('safe file access unavailable')
    before = os.lstat(path)
    if not stat.S_ISREG(before.st_mode) or before.st_size > max_bytes:
        raise ValueError('not a bounded regular policy file')
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if identity(os.fstat(fd)) != identity(before):
            raise ValueError('policy changed during open')
        raw = stream.read(max_bytes + 1)
        if len(raw) != before.st_size or identity(os.fstat(fd)) != identity(before):
            raise ValueError('policy changed during read')
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('policy')
    parser.add_argument('--expect-sha256')
    args = parser.parse_args()
    try:
        result = validate(read_policy(args.policy))
        if args.expect_sha256 is not None and result['sha256'] != args.expect_sha256:
            raise ValueError('policy identity changed')
    except (OSError, ValueError, yaml.YAMLError, RecursionError):
        # YAML exceptions may contain policy values. Do not echo them into logs.
        print(json.dumps({'status': 'BLOCKED', 'reason': 'policy missing, invalid, changed or unreadable', 'adoption_authorized': False}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
