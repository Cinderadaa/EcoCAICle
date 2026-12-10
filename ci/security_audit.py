#!/usr/bin/env python3
"""Scan source files and reachable Git blobs for high-confidence secret signatures.
This is not a substitute for organization-approved secret/dependency/image scanners.
Never print matching values; ignored environment files are not opened.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

patterns = [re.compile(p) for p in (
    rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    rb'glpat-[A-Za-z0-9_-]{20,}', rb'gh[pousr]_[A-Za-z0-9]{36,}',
    rb'AKIA[0-9A-Z]{16}',
)]

def has_finding(data: bytes) -> bool:
    return any(pattern.search(data) for pattern in patterns)

# Git's ignore rules exclude local virtualenvs, node_modules, build output and
# the root .env. Explicitly skip environment filenames even if force-added.
paths = subprocess.check_output(
    ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z']
).split(b'\0')
scanned_files = 0
findings = []
for raw_path in paths:
    if not raw_path:
        continue
    path = Path(os.fsdecode(raw_path))
    if path.name == '.env' or path.name.startswith('.env.') or path.is_symlink():
        continue
    try:
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        data = path.read_bytes()
    except OSError:
        continue
    scanned_files += 1
    if has_finding(data):
        findings.append(('working-tree', path.as_posix()))

objects = subprocess.check_output(['git', 'rev-list', '--objects', '--all']).splitlines()
scanned_blobs = 0
for line in objects:
    oid = line.split(b' ', 1)[0].decode()
    kind = subprocess.check_output(['git', 'cat-file', '-t', oid]).strip()
    if kind != b'blob':
        continue
    size = int(subprocess.check_output(['git', 'cat-file', '-s', oid]))
    if size > 2_000_000:
        continue
    data = subprocess.check_output(['git', 'cat-file', 'blob', oid])
    scanned_blobs += 1
    if has_finding(data):
        findings.append(('history', oid))

print(f'Scanned {scanned_files} working-tree files and {scanned_blobs} reachable blobs; high-confidence findings: {len(findings)}')
for scope, reference in findings:
    print(f'REVIEW {scope} {reference}')
sys.exit(bool(findings))
