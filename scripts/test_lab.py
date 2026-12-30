"""Exercise the real CLI and optional PostgreSQL lab. Standard library only."""
import argparse, hashlib, json, os, pathlib, shutil, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
plans = Path('examples/ledger')
parser = argparse.ArgumentParser()
parser.add_argument('--binary', type=Path, default=Path('target/debug/pgchangeproof'))
parser.add_argument('--record', type=Path, help='new destination for successful lab evidence')
parser.add_argument('--offline', action='store_true', help='use bundled evidence, skip live databases')
parser.add_argument('--pg',choices=['16','17','18'],default='17')
parser.add_argument('--docker-image',help='Full local worker image ID for the requested --pg major')
args = parser.parse_args()
if args.pg == "18" and args.offline: parser.error("Historical M1 fixtures cover 16 and 17. For 18 use matrix_110.py")
if args.offline and args.docker_image: parser.error('Select exactly one execution mode')
if not __debug__: raise RuntimeError('Tests require Python assertions')
mode = ['docker','--image',args.docker_image,'--pg',args.pg] if args.docker_image else ['run']
exe = args.binary.resolve()
cases = {'safe':0,'incomplete':1,'invalid':1,'drift':1,'blocked':1}
def call(expected,*argv):
    proc = subprocess.run([exe,*argv],capture_output=True,text=True,timeout=480)
    assert proc.returncode == expected, (argv,proc.returncode,proc.stdout,proc.stderr)
    return proc.stdout
def read(path):
    return json.loads(path.read_text())
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory() as scratch:
    tmp = Path(scratch)
    root = Path('evidence16' if args.pg=='16' else 'evidence') if args.offline else tmp/'runs'
    pins = read(root/'pins.json') if args.offline else {}
    for name,code in cases.items():
        plan = plans/(name+'.json')
        call(0,'check','--plan',plan)
        folder = root/name
        if not args.offline:
            run = json.loads(call(code,*mode,'--plan',plan,'--out',folder))
            pins[name] = run['manifest_sha256']
        result = json.loads(call(0,'verify','--bundle',folder,'--sha256',pins[name]))
        assert result['recorded_verdict'] == ('fail' if code else 'pass')
        report = read(folder/'report.json')
        checks = {x['rule']:x['status'] for x in report['checks']}
        obs = read(folder/'observations.json')
        assert checks['fresh_restore']=='pass'
        if args.docker_image or args.offline:
            rt=obs['runtime']
            if args.docker_image: assert rt["image_id"] == args.docker_image
            assert rt["network"] == "none" and rt["tmp_mib"] == 512 and rt["deadline_s"] == 300
            assert rt['read_only'] and rt['cleanup_confirmed']
            assert rt['cgroup_cpu']=='200000 100000'
            assert rt['cgroup_memory']==1073741824 and rt['cgroup_pids']==96
            assert obs['postgres'].split('.')[0]==args.pg
        if args.docker_image:
            ps = subprocess.run(['docker','--host','unix:///var/run/docker.sock','ps','-aq','--filter','label=org.pgchangeproof.run='+rt['run_id']],check=True,capture_output=True)
            assert not ps.stdout.strip()
        if name=='drift':
            assert obs['delta']['changed']==2 and checks['protected_rows']=='fail'
            assert checks['contract.conserved']=='pass' and checks['contract.linked']=='pass'
        if name=='incomplete':
            assert checks['migration']=='pass' and checks['contract.memo_required']=='fail'
        if name=='invalid':
            assert obs['migration_sqlstate']=='23502' and checks['contract_coverage']=='inconclusive'
        if name=='blocked':
            assert obs['locks']['max_wait_us']>100000 and checks['reader_wait']=='fail'
        for path in folder.iterdir():
            data=path.read_bytes()
            assert not any(marker in data for marker in [b'postgres://',b'127.0.0.1',b'SELECT ',b'imported',b'PASSWORD',b'pg_sleep'])
        print(name, report['verdict'], 'verified', flush=True)
    for name,policy,expected in [('safe','more-samples',3),('blocked','tolerant',0),('drift','tolerant',1)]:
        call(expected,'judge','--bundle',root/name,'--policy',plans/(policy+'.json'),'--sha256',pins[name])
        assert digest(root/name/'manifest.json')==pins[name]
    bundle=tmp/'tampered'
    shutil.copytree(root/'safe',bundle)
    call(3,'verify','--bundle',bundle,'--sha256','0'*64)
    call(2,*mode,'--plan',plans/'safe.json','--out',bundle)
    extra=bundle/'extra'
    extra.touch()
    call(3,'verify','--bundle',bundle)
    extra.unlink()
    (bundle/'summary.md').write_text('forged')
    call(3,'verify','--bundle',bundle)
    manifest=read(bundle/'manifest.json')
    manifest['files']['summary.md']=digest(bundle/'summary.md')
    (bundle/'manifest.json').write_text(json.dumps(manifest,indent=2))
    call(3,'verify','--bundle',bundle)
    bad=tmp/'bad.json'
    for key,val in [('fixture','../unsafe.sql'),('keys',0),('dsn','reject'),('samples',1)]:
        spec=read(plans/'safe.json')
        spec[key]=val
        bad.write_text(json.dumps(spec))
        call(2,'check','--plan',bad)
    if args.record and not args.offline:
        (root/'pins.json').write_text(json.dumps(pins,indent=2)+'\n')
        shutil.copytree(root,args.record)
    print('Offline policy, integrity, input and output checks passed')
