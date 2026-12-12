import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
from consumer import publication_files


class ConsumerInputs(unittest.TestCase):
    def test_version_scoped_files(self):
        self.addCleanup(os.chdir, os.getcwd())
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        os.chdir(work.name)
        settings = Path('tools/release/version.gradle')
        settings.parent.mkdir(parents=True)
        for version in ['0.1.0-local', '1.0.0']:
            settings.write_text(f'providers.gradleProperty("ffmpegSdkVersion").getOrElse("{version}")')
            paths = list(publication_files())
            self.assertEqual(len(paths), 6)
            for path in paths:
                self.assertIn(f'/{version}/', path)
                self.assertIn(Path(path).suffix, ('.aar', '.module', '.pom'))
                self.assertNotIn('maven-metadata', path)
        settings.write_text('')
        with self.assertRaises(ValueError):
            list(publication_files())
