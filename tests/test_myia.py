"""Tests unitaires de myIA (ne nécessitent ni GUI ni serveur Ollama)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from myia.config import DEFAULT_MODEL, Settings
from myia.file_loader import FileLoadError, read_file, truncate_middle
from myia.ollama_client import model_available


class FileLoaderTests(unittest.TestCase):
    def test_reads_utf8_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.txt"
            path.write_text("Bonjour à tous", encoding="utf-8")
            loaded = read_file(path)
            self.assertEqual(loaded.text, "Bonjour à tous")
            self.assertEqual(loaded.kind, "Texte")
            self.assertFalse(loaded.truncated)

    def test_decodes_cp1252(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.txt"
            path.write_bytes("Résumé".encode("cp1252"))
            self.assertEqual(read_file(path).text, "Résumé")

    def test_rejects_unsupported_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.bin"
            path.write_bytes(b"\x00\x01")
            with self.assertRaises(FileLoadError):
                read_file(path)

    def test_truncation_keeps_head_and_tail(self) -> None:
        text = "A" * 200 + "MILIEU" + "B" * 200
        result, truncated = truncate_middle(text, 120)
        self.assertTrue(truncated)
        self.assertTrue(result.startswith("A"))
        self.assertTrue(result.endswith("B"))
        self.assertIn("omis", result)

    def test_json_is_pretty_printed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text('{"a":1,"b":[2,3]}', encoding="utf-8")
            loaded = read_file(path)
            self.assertEqual(loaded.kind, "JSON")
            self.assertIn("\n", loaded.text)
            self.assertIn('"b"', loaded.text)


class ModelAvailabilityTests(unittest.TestCase):
    def test_exact_match(self) -> None:
        self.assertTrue(model_available(["qwen2.5:7b"], "qwen2.5:7b"))

    def test_latest_alias(self) -> None:
        self.assertTrue(model_available(["qwen2.5:latest"], "qwen2.5"))

    def test_rejects_other_tag(self) -> None:
        self.assertFalse(model_available(["qwen2.5:7b"], "qwen2.5:14b"))

    def test_no_tag_needs_latest(self) -> None:
        self.assertFalse(model_available(["qwen2.5:7b"], "qwen2.5"))


class SettingsTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            Settings(model="qwen2.5:7b", temperature=1.5).save(path)
            loaded = Settings.load(path)
            self.assertEqual(loaded.model, "qwen2.5:7b")
            self.assertAlmostEqual(loaded.temperature, 1.5)

    def test_invalid_json_falls_back_to_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("pas du json", encoding="utf-8")
            self.assertEqual(Settings.load(path).model, DEFAULT_MODEL)

    def test_values_are_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                '{"temperature": 9, "num_ctx": 10, "model": ""}', encoding="utf-8"
            )
            loaded = Settings.load(path)
            self.assertLessEqual(loaded.temperature, 2.0)
            self.assertGreaterEqual(loaded.num_ctx, 2048)
            self.assertEqual(loaded.model, DEFAULT_MODEL)


if __name__ == "__main__":
    unittest.main()
