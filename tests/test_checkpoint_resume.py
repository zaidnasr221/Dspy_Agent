from hashlib import sha256
from pathlib import Path
from facade_dspy.core import checkpoint_compat
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
from test_agent import FakeBackend, pdf_file


def test_mixed_line_endings_are_equivalent_but_changed_code_is_not(tmp_path,monkeypatch):
    raw=b'first\r\nsecond\nthird\r\n'
    (tmp_path/'knowledge').mkdir()
    (tmp_path/'knowledge'/'rules.py').write_bytes(raw)
    from facade_dspy.core import code_refs
    monkeypatch.setattr(code_refs,'PACKAGE_ROOT',tmp_path)
    digest=lambda b:sha256(b).hexdigest()
    assert checkpoint_compat.compatible_code('code:rules.py',digest(raw.replace(b'\r\n',b'\n')),digest(raw))
    assert not checkpoint_compat.compatible_code('code:rules.py',digest(b'changed'),digest(raw))


def test_typed_adapter_is_checkpoint_input_and_resume_makes_no_calls(tmp_path):
    calls=[];pdf=pdf_file(tmp_path/'fixture.pdf',pages=2)
    def run():
        return FacadeExtractionAgent(out=tmp_path/'run',budget_usd=1,backend_factory=lambda *_:FakeBackend(calls))(pdf_url=pdf.as_uri())
    first=run();before=list(calls)
    queue=read(Path(first.output_directory)/'work/queue.json')
    import json
    specs=[json.loads(j['spec']) for j in queue['jobs'] if j['stage']=='region_extraction']
    assert all('code:dspy_steps.py' in spec['inputs'] for spec in specs)
    run();assert calls==before

def test_mock_requires_explicit_source_and_pages(tmp_path):
    import subprocess,sys,os
    env=dict(os.environ,FACADE_MOCK_OUT=str(tmp_path/'mock'))
    env.pop('FACADE_MOCK_PDF',None)
    result=subprocess.run([sys.executable,'evaluation/mock_alupco_pipeline.py','--help'],env=env,capture_output=True,text=True)
    assert result.returncode==0 and '--pdf' in result.stdout and '--pages' in result.stdout

def test_pre_adapter_checkpoints_resume_without_calls(tmp_path):
    import json
    from facade_dspy.core.queue import WorkQueue, digest
    from facade_dspy.core.storage import dump
    calls=[];pdf=pdf_file(tmp_path/'fixture.pdf',pages=2)
    def run():
        return FacadeExtractionAgent(out=tmp_path/'run',budget_usd=1,backend_factory=lambda *_:FakeBackend(calls))(pdf_url=pdf.as_uri())
    first=run();queue=WorkQueue(Path(first.output_directory)/'work')
    try:
        for row in queue.db.execute("SELECT id,spec FROM jobs WHERE stage='region_extraction'").fetchall():
            spec=json.loads(row['spec']);spec['inputs'].pop('code:dspy_steps.py')
            encoded=json.dumps(spec,sort_keys=True)
            queue.db.execute('UPDATE jobs SET spec=?,spec_hash=? WHERE id=?',(encoded,sha256(encoded.encode()).hexdigest(),row['id']))
            checkpoint=queue.db.execute('SELECT checkpoint FROM attempts WHERE job_id=? ORDER BY ordinal DESC LIMIT 1',(row['id'],)).fetchone()[0]
            receipt=read(queue.path(checkpoint));receipt['spec']=spec;dump(queue.path(checkpoint),receipt)
        for row in queue.db.execute("SELECT checkpoint FROM attempts WHERE status='completed'").fetchall():
            receipt=read(queue.path(row['checkpoint']))
            for dep in receipt.get('dependency_checkpoint_hashes',{}):
                latest=queue.db.execute("SELECT checkpoint FROM attempts WHERE job_id=? AND status='completed' ORDER BY ordinal DESC LIMIT 1",(dep,)).fetchone()[0]
                receipt['dependency_checkpoint_hashes'][dep]=digest(queue.path(latest))
            dump(queue.path(row['checkpoint']),receipt)
        queue.db.commit()
    finally:queue.db.close()
    before=list(calls);run();assert calls==before
