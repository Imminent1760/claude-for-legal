#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Offline validation of worker JSON against a trusted schema or manifest.

Usage: validate.py <output.json> <schema.json|schema.yaml> [--grid-scope scope.json]
This is not a deployed worker-consumption boundary. The optional trusted scope
has doc_id and column_ids, and checks complete, nonduplicated grid coverage.
It does not authenticate source evidence or prove a quotation supports a value.
"""
import argparse
import json
import math
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate key')
        obj[key] = value
    return obj


def finite_number(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError('nonfinite number')
    return number


def reject_constant(_):
    raise ValueError('nonfinite number')


def load(path, limit, *, allow_yaml=False):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('input exceeds limit')
    if allow_yaml and Path(path).suffix in ('.yaml', '.yml'):
        import yaml
        return yaml.safe_load(raw.decode('utf-8'))
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                      parse_float=finite_number, parse_constant=reject_constant)


def check_grid_scope(instance, scope):
    if type(scope) is not dict or set(scope) != {'doc_id', 'column_ids'}:
        raise ValueError('invalid expected scope')
    ids = scope['column_ids']
    if (type(scope['doc_id']) is not str or not scope['doc_id'] or
            type(ids) is not list or not 1 <= len(ids) <= 200 or
            any(type(i) is not str or not i for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError('invalid expected scope')
    if type(instance) is not dict or instance.get('doc_id') != scope['doc_id'] or type(instance.get('cells')) is not list:
        raise ValueError('document scope mismatch')
    actual = [cell['column_id'] for cell in instance['cells']]
    if len(actual) != len(ids) or set(actual) != set(ids):
        raise ValueError('column scope mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output'); parser.add_argument('schema')
    parser.add_argument('--grid-scope')
    args = parser.parse_args()
    try:
        instance = load(args.output, 16 * 1024 * 1024)
        schema = load(args.schema, 1024 * 1024, allow_yaml=True)
        if isinstance(schema, dict) and 'output_schema' in schema:
            if schema.get('name') == 'diligence-extractor' and not args.grid_scope:
                raise ValueError('trusted expected grid scope required')
            schema = schema['output_schema']
        Draft202012Validator.check_schema(schema)
        # No network retrieval of schema references. Only the trusted local schema.
        Draft202012Validator(schema, format_checker=FormatChecker(), registry=Registry()).validate(instance)
        if args.grid_scope:
            check_grid_scope(instance, load(args.grid_scope, 65536))
    except Exception:
        # Validation/parse errors can contain confidential rejected values and keys.
        print('INVALID_OR_UNVERIFIABLE: worker output, trusted schema or expected scope', file=sys.stderr)
        return 1
    print('OK (offline validation only)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
