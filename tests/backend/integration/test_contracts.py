import copy
import os
import unittest
from pathlib import Path
import ci.release as release


class ReleaseContract(unittest.TestCase):
    def setUp(self):
        release.REPOSITORY = 'https://gitlab.example.invalid/group/ecoaicle.git'
        release.REGISTRY = 'registry.example.invalid/group'
        os.environ['ECOAICLE_RELEASE_BRANCH'] = 'main'
        self.m = dict(schema=1, timestamp='2026-12-09T00:00:00+00:00', repository=release.REPOSITORY, branch='main', commit='a' * 40,
                      build='12', version='b12-' + 'a' * 40, tests='passed',
                      testSuites={k: 'passed' for k in ('backend', 'frontend', 'productionBuild', 'playwright', 'isolatedContainers')},
                      images={s: dict(tag=f'{release.REGISTRY}/eco3.{s}:b12-' + 'a' * 40, digest='sha256:' + 'b' * 64)
                              for s in ('frontend', 'backend')})

    def test_valid_release(self):
        release.validate(self.m, published=True)

    def test_invalid_releases(self):
        for key, value in [('repository', 'https://github.com/unapproved/repo'), ('commit', 'HEAD'),
                           ('branch', 'other'), ('build', '0'), ('version', 'latest'), ('tests', 'failed')]:
            with self.subTest(key=key), self.assertRaises(AssertionError):
                m = copy.deepcopy(self.m); m[key] = value; release.validate(m, True)

    def test_missing_digest(self):
        self.m['images']['backend']['digest'] = None
        with self.assertRaises(AssertionError): release.validate(self.m, True)
        release.validate(self.m, False)

    def test_v2_image_rejected(self):
        self.m['images']['frontend']['tag'] = release.REGISTRY + '/eco2.frontend:latest'
        with self.assertRaises(AssertionError): release.validate(self.m, True)

    def test_deployment_uses_the_single_two_service_compose_contract(self):
        root = Path(__file__).resolve().parents[3]
        compose = (root / 'docker-compose.yml').read_text()
        deployment = (root / 'ci/deploy-v3.sh').read_text()
        jenkins = (root / 'Deploy-Jenkinsfile').read_text()
        self.assertEqual(compose.count('\n  backend:\n'), 1)
        self.assertEqual(compose.count('\n  frontend:\n'), 1)
        self.assertNotIn('backend-production', compose + deployment)
        self.assertNotIn('COMPOSE_PROFILES', deployment)
        self.assertIn('set(c["services"]) == {"backend", "frontend"}', deployment)
        self.assertIn('assert not b.get("ports")', deployment)
        self.assertIn('external', deployment)
        self.assertIn('ECOAICLE_ALLOW_SCHEMA_MIGRATIONS', deployment)
        self.assertIn(')=="0"', deployment)
        self.assertIn('mode=ro', deployment)
        self.assertIn('PRODUCTION_SCHEMA_V4_VERIFIED', jenkins)
        self.assertIn('V3_INFRASTRUCTURE_APPROVED', jenkins)
        self.assertIn('BACKEND_DIGEST', jenkins)
        self.assertIn('FRONTEND_DIGEST', jenkins)

    def test_publication_requires_browser_and_container_checks(self):
        for key in ('playwright', 'isolatedContainers'):
            m = copy.deepcopy(self.m); m['testSuites'][key] = 'not_run'
            with self.subTest(suite=key), self.assertRaises(AssertionError): release.validate(m, True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
