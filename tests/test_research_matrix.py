"""Structural checks for the V-001 research matrix (docs only; not compiler behaviour).

These tests check that docs/RESEARCH_MATRIX.md keeps the elements the V-001
acceptance criteria require: per-system coverage, evidence labels, candidate
gaps, falsifiable research questions and resolvable citations. They cannot
check that the cited claims are true; that is what human review is for.
"""
from pathlib import Path
import os
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / 'docs' / 'RESEARCH_MATRIX.md'
PROBES = ROOT / 'experiments' / 'probes' / 'V-001'

SYSTEMS = ['LLVM', 'MLIR', 'Rust', 'Halide', 'Futhark', 'Mojo']
LABELS = ['[C]', '[L]', '[K]', '[H]', '[?]']


def _text():
    return MATRIX.read_text(encoding='utf-8')


def _split_references(text):
    head, sep, refs = text.partition('\n## References')
    return head, refs if sep else ''


class ResearchMatrixTests(unittest.TestCase):
    def test_matrix_exists(self):
        self.assertTrue(MATRIX.is_file(), MATRIX)

    def test_required_sections_present(self):
        text = _text()
        for heading in ['## 2. Summary matrix', '## 3. Per-system notes',
                        '## 4. Candidate gaps', '## 5. Proposed falsifiable research questions',
                        '## Limitations of this review', '## References']:
            with self.subTest(heading=heading):
                self.assertIn(heading, text)

    def test_every_backlog_system_has_a_section(self):
        text = _text()
        for system in SYSTEMS:
            with self.subTest(system=system):
                self.assertRegex(text, rf'### 3\.\d+ {re.escape(system)}\b')

    def test_evidence_label_legend_defined_and_used(self):
        head, _ = _split_references(_text())
        legend, _, body = head.partition('## 1.')
        for label in LABELS:
            with self.subTest(label=label):
                self.assertIn(f'**{label}**', legend, 'label missing from legend')
                self.assertIn(label, body, 'label defined but never used')

    def test_two_to_three_research_questions_with_falsification(self):
        text = _text()
        rqs = re.findall(r'^### (RQ\d+)\b', text, flags=re.M)
        self.assertGreaterEqual(len(rqs), 2)
        self.assertLessEqual(len(rqs), 3)
        sections = re.split(r'^### RQ\d+\b', text, flags=re.M)[1:]
        for rq, section in zip(rqs, sections):
            with self.subTest(rq=rq):
                self.assertIn('*Falsified if:*', section.split('\n## ')[0])

    def test_citations_resolve_and_references_are_used(self):
        head, refs = _split_references(_text())
        cited = set(re.findall(r'\bR(\d+)\b', head))
        defined = set(re.findall(r'^- \*\*\[R(\d+)\]\*\*', refs, flags=re.M))
        self.assertTrue(defined, 'no references defined')
        self.assertEqual(cited - defined, set(), 'cited but not defined')
        self.assertEqual(defined - cited, set(), 'defined but never cited')

    def test_references_have_urls(self):
        _, refs = _split_references(_text())
        for line in refs.splitlines():
            if line.startswith('- **[R'):
                with self.subTest(ref=line[:12]):
                    self.assertRegex(line, r'<https?://[^>]+>')

    def test_no_benchmark_claims(self):
        self.assertIn('makes **no performance claim**', _text())

    def test_mojo_release_claims_cite_modular_primary_sources(self):
        """Owner review 2026-11-30: Mojo 1.0 and open-source claims must cite Modular directly."""
        head, refs = _split_references(_text())
        modular_refs = {
            num for num, url in re.findall(r'^- \*\*\[R(\d+)\]\*\*.*<(https?://[^>]+)>', refs, flags=re.M)
            if re.match(r'https?://(www\.)?modular\.com/', url)
        }
        self.assertTrue(modular_refs, 'no modular.com reference defined')
        mojo = head.split('### 3.6 Mojo', 1)[1].split('\n### ', 1)[0]
        for claim in ['reaches 1.0', 'compiler and all tooling are fully open source']:
            with self.subTest(claim=claim):
                line = next((l for l in mojo.splitlines() if claim in l), None)
                self.assertIsNotNone(line, f'claim {claim!r} missing from section 3.6')
                self.assertTrue(set(re.findall(r'\bR(\d+)\b', line)) & modular_refs,
                                f'claim {claim!r} does not cite a modular.com source')
                self.assertIn('[C]', line)

    def test_rq1_thresholds_are_marked_proposed_and_unmeasured(self):
        text = _text()
        self.assertIn('**No measurements have been taken against any threshold here.**', text)
        rq1 = text.split('### RQ1', 1)[1].split('\n### ', 1)[0]
        self.assertIn('proposed decision threshold, not a measured result', rq1)
        self.assertIn('**every** kernel', rq1)


class ProbeScriptTests(unittest.TestCase):
    def test_probe_files_present(self):
        for name in ['run_probes.sh', 'README.md', 'two_loops.c',
                     'local_temporary.c', 'local_temporary.rs', 'noalias.rs']:
            with self.subTest(name=name):
                self.assertTrue((PROBES / name).is_file(), name)

    def test_probe_script_is_executable(self):
        self.assertTrue(os.access(PROBES / 'run_probes.sh', os.X_OK))


if __name__ == '__main__':
    unittest.main()
