"""Only checks starter repository structure; not compiler behavior."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RepositoryStructureTests(unittest.TestCase):
    def test_required_documents_exist(self):
        required = [
            'CLAUDE.md', 'AUTOMATION_PROMPT.md', 'docs/CHARTER.md',
            'docs/STATUS.md', 'docs/BENCHMARK_PROTOCOL.md',
            'docs/decisions/0001-memory-aware-execution-planning.md',
            'tasks/BACKLOG.md',
        ]
        for path in required:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)

    def test_backlog_has_initial_task(self):
        self.assertIn('V-001', (ROOT / 'tasks/BACKLOG.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
