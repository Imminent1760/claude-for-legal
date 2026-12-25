#!/usr/bin/env python3
"""Check a trusted GitHub source record and exact normalized candidate snapshot.
No network calls, extraction, candidate execution or adoption authorization.
"""
import argparse
import hashlib
import io
import json
import re
import unicodedata
import zipfile
import zlib

import yaml
from policy_preflight import read_policy, validate

MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBER = 16 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024
MAX_FILES = 500
URL = re.compile(r'https://github\.com/([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)/([A-Za-z0-9_.-]+)')
SHA256 = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')


def digest(raw):
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'size_bytes': len(raw)}


def sha_matches(raw, expected):
    return type(expected) is str and SHA256.fullmatch(expected) and digest(raw)['sha256'] == expected


def exact_keys(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError('unexpected record shape')


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate manifest key')
        obj[key] = value
    return obj


def owner(url):
    match = URL.fullmatch(url) if type(url) is str else None
    if not match or match[2] in {'.', '..'} or match[2].endswith('.git'):
        raise ValueError('unsupported or ambiguous GitHub source')
    return match[1]


def source_check(policy, source):
    exact_keys(source, {'registry', 'repository', 'publisher', 'commit'})
    registry_owner = owner(source['registry'])
    repo_owner = owner(source['repository'])
    if source['publisher'] != repo_owner or type(source['commit']) is not str or not COMMIT.fullmatch(source['commit']) or source['commit'] == '0' * 40:
        raise ValueError('source identity inconsistent or unpinned')
    off_list = []
    if source['registry'] not in policy['registries']:
        off_list.append('registry')
    if registry_owner not in policy['publishers']:
        off_list.append('registry_publisher')
    if repo_owner not in policy['publishers']:
        off_list.append('candidate_publisher')
    if off_list:
        status = 'OFF_LIST_REVIEW_REQUIRED' if policy['mode'] == 'permissive' else 'BLOCKED_SOURCE'
    else:
        status = 'SOURCE_MEMBERSHIP_MATCH'
    return {'status': status, 'off_list': off_list, 'source': source,
            'source_authenticity_verified': False, 'adoption_authorized': False}


def safe_path(name):
    if type(name) is not str or not name or len(name) > 1024 or '\\' in name or ':' in name or unicodedata.normalize('NFKC', name) != name:
        raise ValueError('ambiguous member path')
    parts = name.split('/')
    if any(not p or p in {'.', '..'} or p != p.strip() or p.endswith('.') or any(unicodedata.category(c) in {'Cc','Cf','Cs'} for c in p) for p in parts):
        raise ValueError('unsafe member path')
    return name


def expected_members(entries):
    if type(entries) is not list or not 1 <= len(entries) <= MAX_FILES:
        raise ValueError('invalid member count')
    files = {}; dirs = {}; folded = set(); total = 0
    for entry in entries:
        exact_keys(entry, {'path','sha256','size_bytes','mode'})
        name = safe_path(entry['path']); key = name.casefold()
        if key in folded or key in dirs:
            raise ValueError('duplicate or colliding member')
        for i in range(1, len(name.split('/'))):
            parent = '/'.join(name.split('/')[:i]); folded_parent = parent.casefold()
            if folded_parent in folded or (folded_parent in dirs and dirs[folded_parent] != parent):
                raise ValueError('conflicting parent path')
            dirs[folded_parent] = parent
        if type(entry['size_bytes']) is not int or not 0 <= entry['size_bytes'] <= MAX_MEMBER or type(entry['sha256']) is not str or not SHA256.fullmatch(entry['sha256']) or entry['mode'] not in {'100644','100755'}:
            raise ValueError('invalid member identity')
        total += entry['size_bytes']
        if total > MAX_ARCHIVE:
            raise ValueError('member byte limit')
        files[name] = entry; folded.add(key)
    if 'SKILL.md' not in files:
        raise ValueError('missing skill entrypoint')
    return files


def snapshot_check(policy, source, manifest_raw, expected_sha256, archive_raw):
    result = source_check(policy, source)
    if result['status'] == 'BLOCKED_SOURCE':
        return result
    if len(manifest_raw) > MAX_MANIFEST or not sha_matches(manifest_raw, expected_sha256):
        raise ValueError('trusted manifest identity mismatch')
    manifest = json.loads(manifest_raw.decode('utf-8'), object_pairs_hook=unique_object)
    exact_keys(manifest, {'schema','source','archive','members'})
    if type(manifest['schema']) is not int or manifest['schema'] != 1 or manifest['source'] != source:
        raise ValueError('manifest scope mismatch')
    exact_keys(manifest['archive'], {'sha256','size_bytes'})
    if type(manifest['archive']['size_bytes']) is not int or type(manifest['archive']['sha256']) is not str or len(archive_raw) > MAX_ARCHIVE or manifest['archive'] != digest(archive_raw):
        raise ValueError('archive identity mismatch')
    files = expected_members(manifest['members'])
    # Parse only the exact archive pinned by the independently trusted manifest.
    # A normalized snapshot is not a general ZIP scanner; layout review remains separate.
    with zipfile.ZipFile(io.BytesIO(archive_raw)) as archive:
        infos = archive.infolist()
        if len(infos) != len(files) or len({x.filename for x in infos}) != len(files) or set(x.filename for x in infos) != set(files):
            raise ValueError('member inventory mismatch')
        for info in infos:
            name = safe_path(info.orig_filename); entry = files.get(name)
            if entry is None or info.filename != name or info.is_dir() or info.create_system != 3 or (info.external_attr >> 16) != int(entry['mode'],8) or info.external_attr & 0x10 or info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or info.file_size != entry['size_bytes']:
                raise ValueError('member metadata mismatch')
            with archive.open(info) as stream:
                raw = stream.read(entry['size_bytes'] + 1)
            if digest(raw) != {'sha256':entry['sha256'],'size_bytes':entry['size_bytes']}:
                raise ValueError('member byte mismatch')
    result['snapshot'] = {'status':'EXACT_SNAPSHOT_MATCH', 'manifest':digest(manifest_raw), 'archive':digest(archive_raw), 'member_count':len(files)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('policy'); parser.add_argument('--expect-policy-sha256',required=True)
    for name in ('registry','repository','publisher','commit'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--manifest'); parser.add_argument('--expect-manifest-sha256'); parser.add_argument('--archive')
    args = parser.parse_args()
    try:
        raw = read_policy(args.policy)
        if not sha_matches(raw,args.expect_policy_sha256):
            raise ValueError('policy changed')
        policy = validate(raw)['policy']
        source = {name:getattr(args,name) for name in ('registry','repository','publisher','commit')}
        result = source_check(policy, source)
        snapshot_args = (args.manifest,args.expect_manifest_sha256,args.archive)
        if any(snapshot_args) and not all(snapshot_args):
            raise ValueError('incomplete snapshot inputs')
        if all(snapshot_args) and result['status'] != 'BLOCKED_SOURCE':
            manifest_raw = read_policy(args.manifest,MAX_MANIFEST)
            if not sha_matches(manifest_raw,args.expect_manifest_sha256):
                raise ValueError('manifest changed')
            result = snapshot_check(policy, source, manifest_raw, args.expect_manifest_sha256, read_policy(args.archive,MAX_ARCHIVE))
        result['policy_sha256'] = args.expect_policy_sha256
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,zipfile.BadZipFile, zlib.error, yaml.YAMLError, RecursionError):
        print(json.dumps({'status':'BLOCKED','adoption_authorized':False,'reason':'invalid, incomplete, inaccessible or changed evidence'}));return 2
    print(json.dumps(result,sort_keys=True))
    return {'SOURCE_MEMBERSHIP_MATCH':0,'OFF_LIST_REVIEW_REQUIRED':3,'BLOCKED_SOURCE':2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
