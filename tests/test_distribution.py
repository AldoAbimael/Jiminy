import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import paths
from core.audio_service import SpeechService
from core.identity import APP_NAME, BRAND_RESOURCES
from PIL import Image


class DistributionTests(unittest.TestCase):
    def test_jiminy_brand_resources_preserve_the_windows_sizes(self):
        self.assertEqual(APP_NAME, "Jiminy")
        self.assertEqual(BRAND_RESOURCES, paths.APP_ROOT / "core/resources/branding")
        with Image.open(BRAND_RESOURCES / "jiminy-icon.ico") as icon:
            self.assertEqual(icon.format, "ICO")
            self.assertEqual(icon.ico.sizes(), {(n, n) for n in (16, 24, 32, 48, 64, 128, 256)})
        with Image.open(BRAND_RESOURCES / "jiminy-128.png") as logo:
            self.assertEqual((logo.format, logo.size), ("PNG", (128, 128)))

    def test_root_separates_bundle_from_user_data(self):
        with tempfile.TemporaryDirectory(prefix="EnglishFlow prueba á ") as folder:
            with patch.dict(os.environ, {"LOCALAPPDATA": folder}):
                self.assertEqual(paths.data_directory(), paths.APP_ROOT / "data")
                with patch.object(sys, "frozen", True, create=True):
                    self.assertEqual(paths.data_directory(), Path(folder) / "EnglishFlow")
                    self.assertEqual(list(Path(folder).iterdir()), [])

    @unittest.skipUnless(sys.platform == "win32", "Publicación atómica de semillas en Windows")
    def test_seed_preserves_existing_file_and_does_not_leave_partial_copy(self):
        with tempfile.TemporaryDirectory(prefix="EnglishFlow prueba á ") as folder:
            root = Path(folder)
            seeds = root / "catalogs"
            seeds.mkdir()
            name = "vocabulary.json"
            (seeds / name).write_bytes(b'{"words":[]}')
            data = root / name
            with patch.object(paths, "SEED_ROOT", seeds):
                paths.install_seed(name, data)
                self.assertEqual(data.read_bytes(), b'{"words":[]}')
                data.write_bytes(b'{"user":true}')
                paths.install_seed(name, data)
                self.assertEqual(data.read_bytes(), b'{"user":true}')
                with self.assertRaises(FileNotFoundError):
                    paths.install_seed("missing.json", root / "missing.json")
            self.assertEqual(set(root.iterdir()), {seeds, data})

    def test_frozen_pronunciation_never_relaunches_bootloader(self):
        service = SpeechService()
        command = ["system-audio"]
        with (patch.object(sys, "frozen", True, create=True),
              patch("core.audio_service.native_command", return_value=command),
              patch.object(service, "_run", return_value=True) as run):
            self.assertTrue(service._speak("library", 155))
        run.assert_called_once_with(command, "library")

    def test_frozen_close_waits_for_termination_at_process_exit(self):
        service = SpeechService()
        with patch.object(sys, "frozen", True, create=True):
            worker = service.close()
        worker.join(2)
        self.assertFalse(worker.daemon)
        self.assertFalse(worker.is_alive())
