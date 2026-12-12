"""Failure cases independent of NDK and generated SDK artifacts."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from check import PUBLIC, verify_exports, verify_inputs


class ExportTests(unittest.TestCase):
    exports = PUBLIC | {"JNI_OnLoad"}

    def test_public_api_outside_cli_is_required(self):
        with self.assertRaisesRegex(ValueError, "av_blowfish_alloc"):
            verify_exports(self.exports - {"av_blowfish_alloc"}, True, True)

    def test_private_symbol_in_compact(self):
        verify_exports(self.exports, True, True)
        leaked = self.exports | {"ffmpeg_android_cli_cancel"}
        verify_exports(leaked, False, True)
        with self.assertRaisesRegex(ValueError, "ffmpeg_android_cli_cancel"):
            verify_exports(leaked, True, True)

    def test_current_jni_required_by_default(self):
        with self.assertRaisesRegex(ValueError, "FFmpeg_makeNonBlocking"):
            verify_exports(self.exports, False, False)


class InputTests(unittest.TestCase):
    def test_stale_install_or_modified_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp)
            core = install / "libffmpeg.so"
            core.write_bytes(b"core")
            info = dict(abi="x86", compactJni=False, sizeBytes=4, cacheKey="key",
                        sha256=hashlib.sha256(b"core").hexdigest())
            header = install / "include/ffmpeg.h"
            header.parent.mkdir()
            header.write_bytes(b"h")
            inputs = install / ".inputs"
            inputs.write_text("key")
            digest = hashlib.sha256(b"h").hexdigest()
            (install / ".checksums").write_text(f"{digest}  {header}\n")
            verify_inputs(info, "x86", core, install)
            inputs.write_text("other")
            with self.assertRaisesRegex(ValueError, "cache keys"):
                verify_inputs(info, "x86", core, install)
            inputs.write_text("key")
            header.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "header checksums"):
                verify_inputs(info, "x86", core, install)
            core.write_bytes(b"bad!")
            with self.assertRaisesRegex(ValueError, "core does not match"):
                verify_inputs(info, "x86", core, install)
