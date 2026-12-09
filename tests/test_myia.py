"""Tests unitaires de myIA (ne nécessitent ni GUI ni serveur Ollama)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from myia.config import DEFAULT_MODEL, Settings
from myia.data_stats import StatsError, analyze_tabular_files
from myia.file_loader import FileLoadError, read_file, truncate_middle
from myia.history import Conversation, ConversationStore, title_from_text
from myia.ollama_client import (
    discover_local_models,
    manifest_model_name,
    model_available,
    parse_netstat_listeners,
)

try:
    import numpy  # noqa: F401
    import pandas  # noqa: F401

    _HAS_STATS = True
except ImportError:  # pragma: no cover - dépend de l'environnement
    _HAS_STATS = False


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


class LocalModelDiscoveryTests(unittest.TestCase):
    def test_manifest_model_name(self) -> None:
        self.assertEqual(
            manifest_model_name("registry.ollama.ai/library/qwen3.8/27b"),
            "qwen3.8:27b",
        )
        self.assertEqual(
            manifest_model_name("registry.ollama.ai\\library\\llama3.2\\latest"),
            "llama3.2:latest",
        )
        self.assertEqual(
            manifest_model_name("example.com/team/model/v2"),
            "team/model:v2",
        )
        self.assertIsNone(manifest_model_name("registry.ollama.ai/library/onlyname"))
        self.assertIsNone(manifest_model_name(""))

    def test_discovers_models_without_server(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = (
                root
                / "manifests"
                / "registry.ollama.ai"
                / "library"
                / "qwen2.5"
                / "7b"
            )
            manifest.parent.mkdir(parents=True)
            manifest.write_text(
                json.dumps(
                    {
                        "layers": [{"size": 100}, {"size": 200}],
                        "config": {"size": 50},
                    }
                ),
                encoding="utf-8",
            )
            with patch("myia.ollama_client._models_roots", return_value=[root]):
                models = discover_local_models()
            found = {model.name: model for model in models}
            self.assertIn("qwen2.5:7b", found)
            self.assertEqual(found["qwen2.5:7b"].size, 350)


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

    def test_theme_and_startup_policy_are_validated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                '{"theme": "neon", "startup_policy": "explode"}', encoding="utf-8"
            )
            loaded = Settings.load(path)
            self.assertEqual(loaded.theme, "light")
            self.assertEqual(loaded.startup_policy, "ask")

    def test_utf8_bom_config_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                '{"model": "qwen2.5:7b", "theme": "dark"}',
                encoding="utf-8-sig",
            )
            loaded = Settings.load(path)
            self.assertEqual(loaded.model, "qwen2.5:7b")
            self.assertEqual(loaded.theme, "dark")

    def test_dark_theme_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            Settings(theme="dark", startup_policy="use").save(path)
            loaded = Settings.load(path)
            self.assertEqual(loaded.theme, "dark")
            self.assertEqual(loaded.startup_policy, "use")


class ConversationStoreTests(unittest.TestCase):
    def test_roundtrip_list_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ConversationStore(Path(tmp) / "conversations")
            conversation = Conversation.new("qwen2.5:7b")
            conversation.title = title_from_text("Explique ce fichier CSV")
            conversation.messages = [
                {"role": "user", "content": "Explique ce fichier CSV", "time": "10:00"},
                {
                    "role": "assistant",
                    "content": "Il contient trois colonnes.",
                    "time": "10:01",
                    "elapsed": 1.5,
                },
            ]
            conversation.files = [
                {
                    "path": "C:/tmp/data.csv",
                    "name": "data.csv",
                    "size": 42,
                    "kind": "CSV",
                    "text": "a,b\n1,2",
                    "truncated": False,
                    "note": "",
                }
            ]
            store.save(conversation)

            items = store.list()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].id, conversation.id)
            self.assertEqual(items[0].message_count, 2)
            self.assertEqual(items[0].title, "Explique ce fichier CSV")

            loaded = store.load(conversation.id)
            self.assertEqual(len(loaded.messages), 2)
            self.assertEqual(loaded.messages[1]["elapsed"], 1.5)
            self.assertEqual(loaded.files[0]["name"], "data.csv")

            store.delete(conversation.id)
            self.assertEqual(store.list(), [])

    def test_corrupt_file_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ConversationStore(Path(tmp) / "conversations")
            (store.directory / "0123456789abcdef0123456789abcdef.json").write_text(
                "pas du json", encoding="utf-8"
            )
            self.assertEqual(store.list(), [])

    def test_title_from_text(self) -> None:
        self.assertEqual(title_from_text("  Bonjour   tout le monde  "), "Bonjour tout le monde")
        self.assertEqual(title_from_text(""), "Nouvelle conversation")
        self.assertTrue(title_from_text("A" * 200).endswith("…"))


class NetstatParsingTests(unittest.TestCase):
    def test_finds_only_listeners_on_requested_port(self) -> None:
        sample = """
  TCP    127.0.0.1:11434        0.0.0.0:0              LISTENING       15876
  TCP    127.0.0.1:11434        127.0.0.1:54321        ESTABLISHED     15876
  TCP    [::1]:11434            [::]:0                 LISTENING       15876
  TCP    127.0.0.1:11435        0.0.0.0:0              LISTENING       4242
"""
        self.assertEqual(parse_netstat_listeners(sample, 11434), [15876])
        self.assertEqual(parse_netstat_listeners(sample, 11435), [4242])
        self.assertEqual(parse_netstat_listeners("", 11434), [])

    def test_ignores_garbage(self) -> None:
        sample = "  TCP    pas:un:port    0.0.0.0:0    LISTENING    x\n"
        self.assertEqual(parse_netstat_listeners(sample, 11434), [])


@unittest.skipUnless(_HAS_STATS, "pandas et numpy ne sont pas installés")
class DataStatsTests(unittest.TestCase):
    def test_summarises_semicolon_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ventes.csv"
            path.write_text(
                "region;ventes;prix\nNord;10;2,5\nSud;;3,5\nEst;30;4,0\n",
                encoding="utf-8",
            )
            report = analyze_tabular_files([path])
            self.assertEqual(report.file_count, 1)
            self.assertIn("ventes.csv", report.text)
            self.assertIn("Lignes : 3", report.text)
            self.assertIn("Colonnes numériques (2)", report.text)
            self.assertIn("moyenne=20", report.text)
            self.assertIn("region", report.text)
            self.assertIn("principales", report.text)

    def test_rejects_empty_selection(self) -> None:
        with self.assertRaises(StatsError):
            analyze_tabular_files([])

    def test_analyses_excel_sheet(self) -> None:
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clients.xlsx"
            pd.DataFrame({"age": [20, 30, 40], "ville": ["Lille", "Lyon", "Lille"]}).to_excel(
                path, index=False, sheet_name="Clients"
            )
            report = analyze_tabular_files([path])
            self.assertEqual(report.file_count, 1)
            self.assertEqual(report.sheet_count, 1)
            self.assertIn("feuille « Clients »", report.text)
            self.assertIn("age", report.text)
            self.assertIn("ville", report.text)


if __name__ == "__main__":
    unittest.main()
