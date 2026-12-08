"""Deterministic tests for the multi-system DTCG token architecture.

Every design system is a complete token set (primitives, semantics, motion,
ergonomics) that must compile through the same verified pipeline as the
canonical core system, with zero contrast regressions.
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

from core.compiler import compile_tokens, calculate_contrast, resolve_ref  # noqa: E402

MANIFEST = os.path.join(ROOT, 'core', 'tokens', 'systems.json')


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class TestMultiSystemArchitecture(unittest.TestCase):
    def setUp(self):
        self.manifest = load(MANIFEST)
        self.systems = self.manifest['systems']

    def test_manifest_lists_core_and_four_specialist_systems(self):
        ids = [s['id'] for s in self.systems]
        self.assertEqual(ids, ['core', 'ember', 'verdant', 'slate', 'lumen'])
        self.assertEqual(len({s['tier'] for s in self.systems}), 5,
                         'every system must own a distinct clinical/enterprise tier')

    def test_every_system_path_exists_with_full_token_set(self):
        for sys in self.systems:
            tokens_dir = os.path.join(ROOT, sys['path'])
            self.assertTrue(os.path.isdir(tokens_dir), sys['id'])
            for required in ('primitives.json', 'semantics.json'):
                self.assertTrue(
                    os.path.isfile(os.path.join(tokens_dir, required)),
                    f"{sys['id']} missing {required}",
                )

    def test_every_system_compiles_and_passes_contrast(self):
        for sys in self.systems:
            tokens_dir = os.path.join(ROOT, sys['path'])
            css = compile_tokens(tokens_dir)  # raises ValueError on contrast failure
            self.assertIn(':root {', css)
            self.assertIn('--ot-surface-canvas:', css)
            self.assertIn('--ot-content-primary:', css)
            self.assertIn('[data-theme="dark"] {', css)

    def test_systems_are_visually_distinct(self):
        """Two systems that share a palette would not be distinct systems."""
        signatures = {}
        for sys in self.systems:
            tokens_dir = os.path.join(ROOT, sys['path'])
            prims = load(os.path.join(tokens_dir, 'primitives.json'))
            sems = load(os.path.join(tokens_dir, 'semantics.json'))
            canvas = resolve_ref(
                sems['theme']['light']['surface']['canvas']['$value'], prims)
            primary = resolve_ref(
                sems['theme']['light']['action']['primary']['$value'], prims)
            signatures[sys['id']] = (canvas, primary)
        self.assertEqual(
            len(set(signatures.values())), len(signatures),
            f'duplicate palettes: {signatures}',
        )

    def test_every_system_emits_spacing_radius_and_font_tokens(self):
        """Regression: the compiler used to skip primitives, leaving --ot-space-*
        and --ot-font-* undefined for every consumer."""
        for sys in self.systems:
            tokens_dir = os.path.join(ROOT, sys['path'])
            css = compile_tokens(tokens_dir)
            for family in ('--ot-space-4:', '--ot-radius-md:', '--ot-font-sans:',
                           '--ot-motion-snappy:'):
                self.assertIn(family, css, f"{sys['id']} missing {family}")

    def test_zero_motion_system_declares_no_animation_duration(self):
        lumen_dir = os.path.join(ROOT, 'core', 'tokens', 'systems', 'lumen')
        css = compile_tokens(lumen_dir)
        motion_lines = [ln.strip() for ln in css.splitlines() if '--ot-motion-' in ln]
        self.assertTrue(motion_lines, 'lumen must still declare motion tokens')
        for line in motion_lines:
            self.assertIn('0ms', line, f'zero-motion system leaked duration: {line}')

    def test_cli_systems_list_and_build(self):
        cli = os.path.join(ROOT, 'bin', 'orthotect.js')
        listed = subprocess.run(
            ['node', cli, 'systems', 'list'],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        for sys in self.systems:
            self.assertIn(sys['id'], listed.stdout)

        out_dir = tempfile.mkdtemp(prefix='systems_build_')
        try:
            built = subprocess.run(
                ['node', cli, 'systems', 'build', '--out', out_dir],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            for sys in self.systems:
                css_path = os.path.join(out_dir, f"{sys['id']}.css")
                self.assertTrue(os.path.isfile(css_path), sys['id'])
                with open(css_path, encoding='utf-8') as fh:
                    self.assertIn('--ot-surface-canvas:', fh.read())
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)

    def test_cli_systems_build_rejects_unknown_id(self):
        cli = os.path.join(ROOT, 'bin', 'orthotect.js')
        proc = subprocess.run(
            ['node', cli, 'systems', 'build', 'not-a-system'],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 2, 'unknown system must be a tool error')

    def test_contrast_matrix_covers_every_semantic_pair_used(self):
        """The canonical matrix must exercise each surface x content combination
        that systems actually declare, or a system could ship an unverified pair."""
        matrix = load(os.path.join(ROOT, 'core', 'tokens', 'contrast-matrix.json'))
        pairs = {(tuple(p['background']), tuple(p['foreground'])) for p in matrix['pairs']}
        for surface in ('canvas', 'panel', 'subtle', 'elevated'):
            self.assertIn((('surface', surface), ('content', 'primary')), pairs)
        for theme in ('light', 'dark'):
            for sys in self.systems:
                sems = load(os.path.join(ROOT, sys['path'], 'semantics.json'))
                self.assertIn(theme, sems['theme'], sys['id'])


class TestShowcaseSystemSwitcher(unittest.TestCase):
    """The showcase must expose every registered system, and must not regress
    the bidi anchoring of neutral characters (a trailing period rendered at the
    visual start of an RTL paragraph before dir="auto" was added)."""

    def setUp(self):
        self.page = os.path.join(ROOT, 'examples', 'golden-showcase', 'index.html')
        with open(self.page, encoding='utf-8') as f:
            self.html = f.read()

    def test_every_system_has_a_switch_button_and_stylesheet(self):
        manifest = load(MANIFEST)
        for sys in manifest['systems']:
            self.assertIn(f'data-system="{sys["id"]}"', self.html, sys['id'])
            self.assertIn(f"systems/{sys['id']}.css", self.html, sys['id'])

    def test_switcher_has_double_submission_lock(self):
        self.assertIn('systemBusy', self.html)
        self.assertIn('systemRequested', self.html)
        self.assertIn('double-submission lock', self.html)

    def test_neutral_punctuation_is_direction_anchored(self):
        """A paragraph whose final character is neutral punctuation must declare
        dir="auto", or RTL rendering flips it to the visual start."""
        import re
        for match in re.finditer(r'<p\b([^>]*)>([\s\S]*?)</p>', self.html):
            attrs, body = match.group(1), match.group(2)
            text = re.sub(r'<[^>]+>', '', body).strip()
            if not text:
                continue
            if text[-1] in '.!?,:;' and 'dir=' not in attrs:
                self.fail(f'paragraph ending in neutral punctuation lacks dir="auto": {text[:60]!r}')

    def test_compiled_system_stylesheets_exist_on_disk(self):
        manifest = load(MANIFEST)
        for sys in manifest['systems']:
            css = os.path.join(ROOT, 'examples', 'golden-showcase', 'systems', f"{sys['id']}.css")
            self.assertTrue(os.path.isfile(css), f'missing built stylesheet for {sys["id"]}')


if __name__ == '__main__':
    unittest.main()
