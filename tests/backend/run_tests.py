#!/usr/bin/env python3
"""Isolated unittest selection/reporting; no live networking, dotenv or shared data."""
import argparse
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Database, route, pipeline and filesystem component tests are integration tests.
INTEGRATION_MODULES = {
    'test_back_office', 'test_database', 'test_historical_poc',
    'test_scan_database', 'test_provider_integration', 'test_proxy_access',
    'test_azure_predict_flow', 'test_container_import',
}


def deny_network(*args, **kwargs):
    raise AssertionError('Live network access is prohibited in backend tests')


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def category(test):
    module, cls, _ = test.id().rsplit('.', 2)
    if '.integration.' in module or module.split('.')[-1] in INTEGRATION_MODULES or cls == 'CorporateOAuthIntegrationTest':
        return 'integration'
    return 'unit'


class ReportResult(unittest.TextTestResult):
    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        self.durations[test.id()] = time.monotonic() - self.started
        super().stopTest(test)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.durations = {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=['unit', 'integration', 'all'], default='all')
    parser.add_argument('--report-dir', type=Path, default=ROOT / 'test-artifacts/backend')
    parser.add_argument('--list', action='store_true', help='List classified tests without running them')
    args = parser.parse_args()
    os.chdir(ROOT)
    source = ROOT / 'Backend'
    sys.path.insert(0, str(source))
    sys.path.insert(0, str(ROOT / 'ci'))
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix='ecoaicle-tests-') as data:
        # Drop inherited provider/auth credentials and file-based secret references.
        for key in list(os.environ):
            if key.startswith(('QWEN_', 'AZURE_', 'OLLAMA_', 'ECOAICLE_', 'ECOCAICLE_')):
                del os.environ[key]
        os.environ.update(PYTHON_DOTENV_DISABLED='1', ECOAICLE_ENVIRONMENT='test',
                          ECOAICLE_DATABASE_PATH=data + '/metadata.sqlite3',
                          ECOAICLE_STORAGE_ROOT=data + '/storage',
                          QWEN_API_URL='http://127.0.0.1:9/v1', QWEN_API_KEY='',
                          AZURE_OPENAI_API_KEY='', ECOAICLE_AZURE_INFERENCE_APPROVED='0')
        import dotenv
        dotenv.load_dotenv = lambda *a, **k: False
        socket.socket.connect = deny_network
        socket.socket.connect_ex = deny_network
        socket.create_connection = deny_network
        directory = ROOT / 'tests/backend'
        tests = [test for test in flatten(unittest.defaultTestLoader.discover(str(directory), top_level_dir=str(ROOT)))
                 if args.suite == 'all' or category(test) == args.suite]
        if args.list:
            for test in tests:
                print(category(test), test.id())
            return 0
        if not tests:
            parser.error('No tests selected')
        # Keep IDs before unittest releases completed test objects.
        ids = [(test.id(), category(test)) for test in tests]
        result = unittest.TextTestRunner(verbosity=2, resultclass=ReportResult).run(unittest.TestSuite(tests))
        failures = {t.id(): text for t, text in result.failures}
        errors = {t.id(): text for t, text in result.errors}
        skipped = {t.id(): text for t, text in result.skipped}
        summary = dict(target='backend', suite=args.suite, total=result.testsRun,
                       passed=result.testsRun - len(failures) - len(errors) - len(skipped),
                       failed=len(failures), errors=len(errors), skipped=len(skipped),
                       expected_failures=len(result.expectedFailures),
                       unexpected_successes=len(result.unexpectedSuccesses))
        args.report_dir.mkdir(parents=True, exist_ok=True)
        name = 'backend-' + args.suite
        (args.report_dir / (name + '.json')).write_text(json.dumps(summary, indent=2) + '\n')
        xml = ET.Element('testsuite', name=name, tests=str(result.testsRun),
                         failures=str(len(failures)), errors=str(len(errors)), skipped=str(len(skipped)))
        for id_, kind in ids:
            case = ET.SubElement(xml, 'testcase', classname=id_.rsplit('.', 1)[0],
                                 name=id_.rsplit('.', 1)[1], time=str(result.durations.get(id_, 0)))
            ET.SubElement(ET.SubElement(case, 'properties'), 'property', name='suite', value=kind)
            for tag, entries in [('failure', failures), ('error', errors), ('skipped', skipped)]:
                if id_ in entries:
                    ET.SubElement(case, tag).text = entries[id_]
        ET.ElementTree(xml).write(args.report_dir / (name + '.xml'), encoding='utf-8', xml_declaration=True)
        print(json.dumps(summary))
        return int(not result.wasSuccessful())


if __name__ == '__main__':
    raise SystemExit(main())
