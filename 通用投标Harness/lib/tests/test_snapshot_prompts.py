import json
import tempfile
import unittest
from pathlib import Path

import snapshot_prompts as snapshot


class SnapshotPromptsTests(unittest.TestCase):
    def test_build_snapshot_hashes_manifest_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "roles").mkdir()
            role = root / "roles" / "2_writer.md"
            role.write_text("writer prompt", encoding="utf-8")
            manifest = root / "prompts" / "manifest.json"
            manifest.parent.mkdir()
            manifest.write_text(
                json.dumps(
                    {
                        "version": "2026.06.23",
                        "files": [{"path": "roles/2_writer.md", "purpose": "writer"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            data = snapshot.build_snapshot(root, manifest)

        self.assertEqual(data["version"], "2026.06.23")
        self.assertEqual(data["files"][0]["path"], "roles/2_writer.md")
        self.assertEqual(len(data["files"][0]["sha256"]), 64)

    def test_write_snapshot_creates_project_prompt_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            project = root / "project"
            project.mkdir()
            (root / "roles").mkdir()
            (root / "roles" / "2_writer.md").write_text("writer prompt", encoding="utf-8")
            manifest = root / "prompts" / "manifest.json"
            manifest.parent.mkdir()
            manifest.write_text(
                json.dumps(
                    {
                        "version": "2026.06.23",
                        "files": [{"path": "roles/2_writer.md", "purpose": "writer"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            out = snapshot.write_snapshot(project, root, manifest)

            saved = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(out, project / "config" / "prompt_snapshot" / "manifest.json")
        self.assertEqual(saved["files"][0]["path"], "roles/2_writer.md")


if __name__ == "__main__":
    unittest.main()
