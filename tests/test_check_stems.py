"""Run with: python -m unittest discover -s tests -p test_check_stems.py -v."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from scripts import check_stems


class CheckStemsTests(unittest.TestCase):
    # Generate tiny WAV fixtures outside the repository and remove them afterward.
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.song = self.root / "test_song"
        self.song.mkdir()

    def write_stems(self, rates=None, frames=None):
        rates = rates or {}
        frames = frames or {}
        for name in check_stems.STEM_NAMES:
            with wave.open(str(self.song / name), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(rates.get(name, 8000))
                audio.writeframes(b"\x00\x00" * frames.get(name, 800))

    # Capture output and inspect the same exit code used by the command line.
    def run_checker(self, root=None):
        output = StringIO()
        with patch.object(check_stems, "STEMS_ROOT", root or self.root):
            with redirect_stdout(output):
                exit_code = check_stems.main()
        return exit_code, output.getvalue().splitlines()

    def test_matching_stems(self):
        self.write_stems()
        code, lines = self.run_checker()
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["test_song | 8000 Hz | 0.100 s | OK"])

    def test_missing_stem(self):
        self.write_stems()
        (self.song / "vocals.wav").unlink()
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("missing vocals.wav", lines[0])

    def test_sample_rate_mismatch(self):
        self.write_stems(rates={"bass.wav": 16000})
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertIn("sample rate mismatch", lines[0])
        self.assertIn("bass.wav=16000 Hz", lines[0])
        self.assertNotIn("frame count mismatch", lines[0])

    def test_frame_count_mismatch(self):
        self.write_stems(frames={"other.wav": 400})
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertIn("frame count mismatch", lines[0])
        self.assertIn("other.wav=400", lines[0])
        self.assertNotIn("sample rate mismatch", lines[0])

    def test_unreadable_stem(self):
        self.write_stems()
        (self.song / "drums.wav").write_text("not a WAV file")
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("cannot read drums.wav", lines[0])

    def test_no_readable_stems(self):
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertIn("N/A | N/A", lines[0])
        for name in check_stems.STEM_NAMES:
            self.assertIn(f"missing {name}", lines[0])

    def test_all_songs_checked_after_failure(self):
        self.write_stems()
        (self.root / "a_missing_stems").mkdir()
        (self.root / "notes.txt").write_text("Ignore files in the input directory.")
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("a_missing_stems |"))
        self.assertTrue(lines[1].endswith("| OK"))

    def test_missing_input_directory(self):
        code, lines = self.run_checker(self.root / "missing")
        self.assertEqual(code, 1)
        self.assertIn("ERROR: cannot list", lines[0])

    def test_empty_input_directory(self):
        self.song.rmdir()
        code, lines = self.run_checker()
        self.assertEqual(code, 1)
        self.assertIn("ERROR: no song folders", lines[0])


if __name__ == "__main__":
    unittest.main()
