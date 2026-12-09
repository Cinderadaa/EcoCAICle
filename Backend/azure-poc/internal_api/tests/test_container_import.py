import os
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "internal_api" / "Dockerfile"
DOCKERIGNORE = ROOT / "internal_api" / ".dockerignore"


class ContainerImportTests(unittest.TestCase):
    def test_package_import_works_without_pythonpath_and_module_is_in_image_copy_list(self):
        environment = os.environ.copy()
        environment.pop("PYTHONPATH", None)
        result = subprocess.run(
            [sys.executable, "-c", "import internal_api.app; from internal_api.azure_tags import validate_classification_response"],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        copy_line = next(
            line for line in dockerfile.splitlines()
            if line.startswith("COPY app.py azure_tags.py")
        )
        self.assertIn("azure_tags.py", copy_line)
        self.assertNotIn("azure_tag_mapping.py", copy_line)
        self.assertNotIn("azure_objects.py", copy_line)
        dockerignore = DOCKERIGNORE.read_text(encoding="utf-8")
        self.assertNotIn("azure_tags.py", dockerignore)


if __name__ == "__main__":
    unittest.main()
