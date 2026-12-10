#!/usr/bin/env python3
"""No published ports, no AI egress, unique containers/network/volumes per run."""
import json
import subprocess
import time
import uuid
from pathlib import Path
from release import validate


def run(*args):
    return subprocess.check_output(list(args), text=True).strip()


def wait(name):
    for _ in range(90):
        state = json.loads(run('docker', 'inspect', name))[0]['State']
        if state.get('Health', {}).get('Status') == 'healthy':
            return
        if state['Status'] in ('exited', 'dead'):
            break
        time.sleep(2)
    raise RuntimeError('Container did not become healthy: ' + name)


m = validate(json.loads(Path('release.json').read_text()))
prefix = 'eco3-ci-' + uuid.uuid4().hex[:12]
backend, frontend = prefix + '-backend', prefix + '-frontend'
volumes = [prefix + '-data', prefix + '-sqlite']
try:
    run('docker', 'network', 'create', '--internal', '--label', 'eco3.ci=true', prefix)
    for volume in volumes:
        run('docker', 'volume', 'create', '--label', 'eco3.ci=true', volume)
    def start_backend():
        run('docker', 'run', '-d', '--name', backend, '--network', prefix, '--network-alias', 'backend',
            '-e', 'ECOAICLE_ENVIRONMENT=production', '-e', 'ECOAICLE_LOCAL_AUTH_ENABLED=0',
            '-e', 'ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=1',
            '-e', 'ECOAICLE_DATABASE_PATH=/var/lib/ecoaicle/sqlite/ecoaicle.sqlite3',
            '-e', 'ECOAICLE_STORAGE_ROOT=/var/lib/ecoaicle/phase4',
            '-e', 'QWEN_API_URL=http://127.0.0.1:9/v1', '-e', 'ECOAICLE_AZURE_INFERENCE_APPROVED=0',
            '-v', volumes[0] + ':/var/lib/ecoaicle', '-v', volumes[1] + ':/var/lib/ecoaicle/sqlite',
            m['images']['backend']['tag'])
        wait(backend)
    start_backend()
    run('docker', 'run', '-d', '--name', frontend, '--network', prefix,
        '-e', 'MODEL_BASE_URL=http://backend:8001', '-e', 'ECOAICLE_ENVIRONMENT=production',
        '-e', 'ECOAICLE_LOCAL_AUTH_ENABLED=0',
        m['images']['frontend']['tag'])
    wait(frontend)
    # Check inside the frontend container, with no access to existing applications.
    script = """(async()=>{
      for (const path of ['/', '/login']) {
        const r=await fetch('http://127.0.0.1:3002'+path); if(!r.ok) throw Error(path);
      }
      const page=await fetch('http://127.0.0.1:3002/back-office',{redirect:'manual'});
      if(![302,303,307,308,401,403].includes(page.status)) throw Error('unprotected Back Office');
      const proxy=await fetch('http://127.0.0.1:3002/api/auth/me');
      if(![401,403,503].includes(proxy.status)) throw Error('frontend API proxy');
      const health=await fetch('http://backend:8001/health'); if(!health.ok) throw Error('backend');
      for(const path of ['/auth/me','/admin/ai/configuration','/scan-history']) {
        const r=await fetch('http://backend:8001'+path);
        if(![401,403,503].includes(r.status)) throw Error('unprotected API');
      }
    })().catch(e=>{console.error(e.message);process.exit(1)})"""
    run('docker', 'exec', frontend, 'node', '-e', script)
    code = 'from internal_api import ai_configuration as c; c.save("litellm",c.current().model,61,c.current().version,"isolated-ci"); assert c.current().timeout_seconds==61'
    run('docker', 'exec', backend, 'python', '-c', code)
    for action in ('restart', 'recreate'):
        if action == 'restart':
            run('docker', 'restart', backend)
            wait(backend)
        else:
            run('docker', 'rm', '-f', backend)
            start_backend()
        run('docker', 'exec', backend, 'python', '-c',
            'from internal_api import ai_configuration as c; from internal_api.database import connect_database; assert c.current().timeout_seconds==61; d=connect_database(); assert d.execute("PRAGMA quick_check").fetchone()[0]=="ok"; assert d.execute("SELECT count(*) FROM configuration_audit").fetchone()[0]>=2')
    m.setdefault('testSuites', {})['isolatedContainers'] = 'passed'
    Path('release.json').write_text(json.dumps(m, indent=2) + '\n')
    print('PASS: isolated startup, routes, API protection, SQLite config/audit restart + recreation')
finally:
    for name in (frontend, backend):
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['docker', 'network', 'rm', prefix], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # These uniquely named volumes contain synthetic CI data only; remove only
    # the volumes created by this run so agents do not accumulate test state.
    for volume in volumes:
        subprocess.run(['docker', 'volume', 'rm', volume], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
