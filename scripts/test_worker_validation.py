"""Synthetic regression checks; never contacts a managed-agent service."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry
from validate import check_grid_scope

ROOT = Path(__file__).resolve().parents[1]
EXTRACTOR = ROOT / 'managed-agent-cookbooks/diligence-grid/subagents/extractor.yaml'
SCHEMA = yaml.safe_load(EXTRACTOR.read_text())['output_schema']
VALID = {'doc_id':'synthetic', 'cells':[{'column_id':'term','state':'answered','value':'one year','quote':'Term is one year.', 'location':'p. 1'}]}
SCOPE = {'doc_id':'synthetic','column_ids':['term']}


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker(), registry=Registry())
    def test_all_worker_schemas(self):
        count=0
        for p in ROOT.glob('managed-agent-cookbooks/*/subagents/*.yaml'):
            data=yaml.safe_load(p.read_text())
            if 'output_schema' in data:
                with self.subTest(path=str(p.relative_to(ROOT))):
                    Draft202012Validator.check_schema(data['output_schema']);count+=1
        self.assertEqual(count,11)
    def test_answer(self):
        self.validator.validate(VALID);check_grid_scope(VALID,SCOPE)
    def test_missing_answer_parts(self):
        for key in ('value','quote','location'):
            data=copy.deepcopy(VALID);del data['cells'][0][key]
            with self.subTest(key=key),self.assertRaises(ValidationError):self.validator.validate(data)
    def test_invalid_scalar(self):
        for value in (None,True,{},[], '', '   '):
            data=copy.deepcopy(VALID);data['cells'][0]['value']=value
            with self.subTest(value=value),self.assertRaises(ValidationError):self.validator.validate(data)
    def test_invalid_quote_location(self):
        for key in ('quote','location'):
            data=copy.deepcopy(VALID);data['cells'][0][key]=' \n'
            with self.subTest(key=key),self.assertRaises(ValidationError):self.validator.validate(data)
    def test_structured(self):
        for value in ({'date':'2028-02-29'},{'currency':{'amount':0,'code':'USD'}},{'duration':{'n':1,'unit':'year'}}):
            data=copy.deepcopy(VALID);del data['cells'][0]['value'];data['cells'][0]['value_structured']=value;self.validator.validate(data)
        for value in ({},{'date':'2026-02-29'},{'date':'2026-01-01','duration':{'n':1,'unit':'day'}},{'currency':{'amount':1}},{'duration':{'unit':'day'}}):
            data=copy.deepcopy(VALID);del data['cells'][0]['value'];data['cells'][0]['value_structured']=value
            with self.subTest(value=value),self.assertRaises(ValidationError):self.validator.validate(data)
        data=copy.deepcopy(VALID);data['cells'][0]['value_structured']={'date':'2026-01-01'}
        with self.assertRaises(ValidationError):self.validator.validate(data)
    def test_nonanswers(self):
        for state in ('not_present','unclear','needs_review'):
            data={'doc_id':'synthetic','cells':[{'column_id':'term','state':state,'note':'Review reason'}]}
            self.validator.validate(data)
            data['cells'][0]['value']='unsupported'
            with self.assertRaises(ValidationError):self.validator.validate(data)
            del data['cells'][0]['value'];del data['cells'][0]['note']
            with self.assertRaises(ValidationError):self.validator.validate(data)
    def test_scope(self):
        for scope in ({'doc_id':'other','column_ids':['term']},{'doc_id':'synthetic','column_ids':['term','missing']},{'doc_id':'synthetic','column_ids':['term','term']}):
            with self.subTest(scope=scope),self.assertRaises(ValueError):check_grid_scope(VALID,scope)
        data=copy.deepcopy(VALID);data['cells']*=2
        with self.assertRaises(ValueError):check_grid_scope(data,SCOPE)
    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'output.json';s=Path(d)/'scope.json';s.write_text(json.dumps(SCOPE))
            args=[sys.executable,str(ROOT/'scripts/validate.py'),str(p),str(EXTRACTOR),'--grid-scope',str(s)]
            p.write_text(json.dumps(VALID));r=subprocess.run(args,capture_output=True);self.assertEqual(r.returncode,0,r.stderr)
            r=subprocess.run(args[:-2],capture_output=True);self.assertNotEqual(r.returncode,0)
            for raw in ('{"doc_id":"synthetic","doc_id":"secret-marker","cells":[]}', '{"doc_id":"synthetic","cells":[{"column_id":"term","state":"answered","value":NaN}]}', '{"secret-marker": "confidential"}', '{"doc_id":"synthetic","cells":[{"column_id":"term","state":"answered","value":1e999,"quote":"x","location":"p"}]}'):
                p.write_text(raw);r=subprocess.run(args,capture_output=True);self.assertNotEqual(r.returncode,0);self.assertNotIn(b'secret-marker',r.stderr+r.stdout);self.assertNotIn(b'confidential',r.stderr+r.stdout)
    def test_live_deploy_block(self):
        script=ROOT/'scripts/deploy-managed-agent.sh'
        # Gate exits before reading credentials, resolving manifests or invoking curl.
        for extra in ([],['--unknown'],['--dry-run','extra']):
            env={'PATH':os.environ['PATH'],'ANTHROPIC_API_KEY':'synthetic-never-send'}
            r=subprocess.run(['bash',str(script),'diligence-grid',*extra],env=env,capture_output=True)
            self.assertEqual(r.returncode,2);self.assertIn(b'BLOCKED',r.stderr);self.assertNotIn(b'synthetic-never-send',r.stderr+r.stdout)


if __name__=='__main__':unittest.main(verbosity=2)
