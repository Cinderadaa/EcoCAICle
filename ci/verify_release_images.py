#!/usr/bin/env python3
import json
import subprocess
import sys
from pathlib import Path
from release import validate

m = validate(json.loads(Path(sys.argv[1]).read_text()), published=True)
for service, item in m['images'].items():
    ref = item['tag'].split(':')[0] + '@' + item['digest']
    subprocess.run(['docker', 'pull', ref], check=True)
    info = json.loads(subprocess.check_output(['docker', 'image', 'inspect', ref], text=True))[0]
    labels = info['Config'].get('Labels', {})
    assert labels.get('org.opencontainers.image.revision') == m['commit'], 'Image commit mismatch'
    assert labels.get('org.opencontainers.image.version') == m['version'], 'Image version mismatch'
print('Harbor digest existence and matching release labels verified')
