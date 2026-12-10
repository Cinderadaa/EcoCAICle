#!/usr/bin/env python3
"""Release contract: validate without contacting AI or accepting arbitrary images."""
import argparse
import datetime
import json
import os
import re
import subprocess
from pathlib import Path

REPOSITORY = os.environ.get('ECOAICLE_RELEASE_REPOSITORY', '').rstrip('/')
REGISTRY = os.environ.get('ECOAICLE_RELEASE_REGISTRY', '').rstrip('/')


def validate(m, published=False):
    assert m['schema'] == 1, 'Unsupported release schema'
    assert datetime.datetime.fromisoformat(m['timestamp']).tzinfo is not None, 'Timestamp must have timezone'
    assert set(m['images']) == {'frontend', 'backend'}, 'Invalid image set'
    assert REPOSITORY and m['repository'] == REPOSITORY, 'Set and match the owner-approved source repository'
    assert re.fullmatch(r'[A-Za-z0-9._/-]{1,200}', m['branch']) and '..' not in m['branch'], 'Invalid source branch'
    if published:
        approved_branch = os.environ.get('ECOAICLE_RELEASE_BRANCH', '')
        assert approved_branch and m['branch'] == approved_branch, 'Release must come from the owner-approved protected branch'
    assert re.fullmatch(r'[0-9a-f]{40}', m['commit']), 'Invalid commit'
    assert re.fullmatch(r'[1-9][0-9]*', str(m['build'])), 'Invalid build number'
    tag = f"b{m['build']}-{m['commit']}"
    assert m['version'] == tag, 'Mismatched version'
    assert m['tests'] == 'passed', 'Tests not passed'
    if published:
        assert all(m['testSuites'].get(k) == 'passed' for k in ('backend', 'frontend', 'productionBuild', 'playwright', 'isolatedContainers')), 'Required release verification incomplete'
    assert REGISTRY, 'Set the owner-approved immutable image repository'
    for service in ('frontend', 'backend'):
        assert m['images'][service]['tag'] == f'{REGISTRY}/eco3.{service}:{tag}', 'Invalid/V2 image'
        digest = m['images'][service].get('digest')
        assert (digest is None and not published) or re.fullmatch(r'sha256:[0-9a-f]{64}', digest or ''), 'Missing/invalid digest'
    return m


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['create', 'validate', 'digests'])
    p.add_argument('--file', default='release.json')
    p.add_argument('--published', action='store_true')
    args = p.parse_args()
    if args.action == 'create':
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
        build = os.environ['BUILD_NUMBER']
        if not REPOSITORY or not REGISTRY or not os.environ.get('SOURCE_BRANCH'):
            raise SystemExit('Owner-approved release repository, image repository, and source branch are required')
        tag = f'b{build}-{sha}'
        m = dict(schema=1, repository=REPOSITORY, branch=os.environ['SOURCE_BRANCH'], commit=sha,
                 build=build, version=tag, tests='passed',
                 testSuites=dict(backend='passed', frontend='passed', productionBuild='passed',
                                playwright='passed' if os.environ.get('RUN_PLAYWRIGHT', '').lower() == 'true' else 'not_run',
                                isolatedContainers='pending'),
                 timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 images={s: dict(tag=f'{REGISTRY}/eco3.{s}:{tag}', digest=None) for s in ('frontend', 'backend')})
    else:
        m = json.loads(Path(args.file).read_text())
    if args.action == 'digests':
        for item in m['images'].values():
            info = json.loads(subprocess.check_output(['docker', 'image', 'inspect', item['tag']], text=True))[0]
            repo = item['tag'].split(':')[0]
            item['digest'] = next(d.split('@')[1] for d in info['RepoDigests'] if d.startswith(repo + '@'))
    validate(m, args.published or args.action == 'digests')
    if args.action != 'validate':
        Path(args.file).write_text(json.dumps(m, indent=2) + '\n')


if __name__ == '__main__':
    main()
