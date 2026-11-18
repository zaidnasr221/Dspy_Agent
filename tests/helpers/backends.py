"""A local fake CLI standing in for OpenCode / Claude Code in backend tests."""

import sys
from facade_dspy.core.storage import dump
from helpers.pipeline import page_result


def fake_cli(tmp_path, backend='opencode', mode='ok'):
    script = tmp_path / (backend + '_' + mode + '.py')
    fixture = tmp_path / 'fixture.json'
    dump(fixture, page_result(1))
    code = r'''
import json,sys,pathlib,os,socket
socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(AssertionError('Network forbidden'))
BACKEND=__BACKEND__;MODE=__MODE__
if '--version' in sys.argv:
 print('1.19.0' if BACKEND=='opencode' else '2.1.318 (fake Claude Code)');sys.exit(0)
prompt=sys.stdin.read();folder=pathlib.Path.cwd()
if BACKEND=='opencode':
 assert 'run' in sys.argv and '--pure' in sys.argv and '--format' in sys.argv
 config=json.loads(os.environ['OPENCODE_CONFIG_CONTENT'])
 assert config['enabled_providers']==['openai']
 assert config['model']==config['small_model']==sys.argv[sys.argv.index('--model')+1]
 assert config['permission']['*']=='deny' and isinstance(config['permission']['read'],dict)
 assert config['provider']['openai']['options']['apiKey']=='{env:OPENAI_API_KEY}'
 assert config['share']=='disabled' and config['autoupdate'] is False
 assert os.environ['OPENAI_API_KEY']=='offline-openai-fixture-not-a-real-key'
 assert 'ANTHROPIC_API_KEY' not in os.environ
 for k in ['XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_CACHE_HOME','XDG_STATE_HOME']:
  assert pathlib.Path(os.environ[k]).is_dir()
manifest=json.loads(next(l.split(': ',1)[1] for l in prompt.splitlines() if l.startswith('TOOL_INPUT_MANIFEST: ')))
if MODE=='error' or MODE=='error_review' and (folder/'proposal.json').is_file():
 print(json.dumps({'type':'error','error':{'name':'APIError','data':{'statusCode':401,'message':'Invalid key '+os.environ['OPENAI_API_KEY']}}}));sys.exit(1)
if MODE=='stderr_error':
 print('HTTP 401 Unauthorized: Incorrect API key provided: '+os.environ['OPENAI_API_KEY'],file=sys.stderr);sys.exit(1)
if MODE in ('billing','rate_limit','billing_partial') or (
 MODE=='billing_review' and (folder/'proposal.json').is_file()
) or (MODE=='billing_identity' and folder.name=='identity_inputs') or (
 MODE=='billing_extraction' and (folder/'scope.json').is_file() and not (folder/'proposal.json').exists()
):
 if MODE=='billing_partial':
  print(json.dumps({'type':'step_start','part':{'id':'started'}}))
 message='Rate limit exceeded' if MODE=='rate_limit' else 'You have no credits remaining. Add credits.'
 print(json.dumps({'type':'error','error':{'name':'APIError','data':{
  'statusCode':429,'isRetryable':True,'message':message}}}));sys.exit(1)
if BACKEND=='opencode':print(json.dumps({'type':'step_start','part':{'id':'start','messageID':'m'}}))
if MODE=='crash':sys.exit(1)   # the CLI dies part-way: no reply, no finish, no result
for i,item in enumerate(manifest.get('required_reads',manifest['required_image_reads'])):
 p=pathlib.Path(item['file_path']);p.read_bytes()
 if MODE=='missing_read':continue
 actual=str(folder.parent/p.name) if MODE=='wrong_path' else str(p)
 if BACKEND=='opencode':
  print(json.dumps({'type':'tool_use','part':{'id':'read'+str(i),'messageID':'m','tool':'read','state':{'status':'completed','input':{'filePath':actual},'output':'Image read successfully'}}}))
 else:
  print(json.dumps({'type':'assistant','message':{'content':[{'type':'tool_use','id':str(i),'name':'Read','input':{'file_path':actual}}]}}))
  print(json.dumps({'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':str(i),'is_error':False,'content':'fixture'}]}}))
if (folder/'scope.json').exists():
 unit=json.loads((folder/'scope.json').read_text())
 if (folder/'relations.json').exists():output={'unit_id':unit['unit_id'],'verdicts':[{'claim_id':c['claim_id'],'source':c['source'],'predicate':c['predicate'],'target':c['target'],'verdict':'supported','reason':'Offline fixture','bbox':c['bbox']} for c in json.loads((folder/'relations.json').read_text())]}
 elif (folder/'proposal.json').exists():output={'unit_id':unit['unit_id'],'findings':[],'scope':'Offline fixture, not engineering review'}
 else:
  value=json.loads(pathlib.Path(__FIXTURE__).read_text());value['pdf_page']=unit['pdf_page']
  output={'unit_id':unit['unit_id'],'source_text':[],'extraction':value}
elif 'manufacturer_brand' in prompt or folder.name=='identity_inputs':
 output={'manufacturer_brand':'Demo','legal_manufacturer':None,'system_id':'demo:facade','document_name':'Offline fixture','edition':'2026','copyright_notice':None,'evidence_pages':[1],'unresolved':[]}
else:output={'ok':True}
if MODE=='bad_schema':output={'ok':'not a boolean'}
text=json.dumps(output) if MODE!='malformed' else '{incomplete'
if BACKEND=='opencode':
 print(json.dumps({'type':'text','part':{'id':'text','messageID':'m','text':text}}))
 if MODE!='missing_finish':
  part={'id':'finish','messageID':'m','reason':'length' if MODE=='length' else 'stop','cost':0 if MODE=='zero_cost' else .01,'tokens':{'input':20,'output':5,'reasoning':0,'cache':{'read':0,'write':0}}}
  print(json.dumps({'type':'step_finish','part':part}))
  if MODE=='duplicate_finish':print(json.dumps({'type':'step_finish','part':part}))
  if MODE=='unfinished_tail':print(json.dumps({'type':'step_start','part':{'id':'later-start','messageID':'later'}}))
else:
 result={'type':'result','is_error':MODE=='is_error','total_cost_usd':.01,'usage':{'input_tokens':20,'output_tokens':5}}
 if MODE=='max_tokens':
  print(json.dumps({'type':'assistant','message':{'stop_reason':'max_tokens','content':[{'type':'text','text':'{"ok":'}]}}))
  result.update(is_error=True,stop_reason='max_tokens')
 elif MODE!='no_structured_output':result['structured_output']=output
 print(json.dumps(result))
 if result['is_error']:sys.exit(1)
'''
    script.write_text(
        code.replace('__BACKEND__', repr(backend))
        .replace('__MODE__', repr(mode))
        .replace('__FIXTURE__', repr(str(fixture))),
        encoding='utf-8',
    )
    return [sys.executable, str(script)]
