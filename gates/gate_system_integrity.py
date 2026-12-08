#!/usr/bin/env python3
"""
Orthotect Gate: Multi-System Token Architecture Integrity
Verifies that every design system registered in core/tokens/systems.json is a
complete, distinct, compiling token set:

  1. Manifest entry resolves to a real directory with primitives + semantics.
  2. The system compiles through the canonical compiler, which enforces the
     WCAG 2.2 contrast matrix (a contrast failure is a violation, not a crash).
  3. No two systems ship an identical light-theme palette.
  4. Every system emits the full token surface consumers depend on
     (spacing, radius, font, motion) rather than only semantic colours.
  5. Zero-motion systems declare no non-zero duration.

Exit codes (see core/exit_codes.py):
  0 = every registered system verified.
  1 = a system violates the architecture contract.
  2 = the gate could not run (missing manifest/compiler, unreadable files).
"""
import json
import re
import os
import sys

try:
    from core.exit_codes import EXIT_PASS, EXIT_VIOLATION, EXIT_TOOL_ERROR
except ImportError:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
    from core.exit_codes import EXIT_PASS, EXIT_VIOLATION, EXIT_TOOL_ERROR

try:
    from core.cli_args import positionals as cli_positionals
except ImportError:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
    from core.cli_args import positionals as cli_positionals

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

REQUIRED_FILES = ('primitives.json', 'semantics.json')
REQUIRED_CSS_FAMILIES = ('--ot-surface-canvas:', '--ot-content-primary:',
                         '--ot-space-4:', '--ot-radius-md:', '--ot-font-sans:',
                         '--ot-motion-snappy:')


def resolve_ref(value, primitives, visited=None):
    """Resolve a DTCG {reference} against the primitives tree."""
    if not isinstance(value, str) or not (value.startswith('{') and value.endswith('}')):
        return value
    if visited is None:
        visited = set()
    if value in visited:
        raise ValueError(f'circular reference {value}')
    visited.add(value)
    node = primitives
    for part in value[1:-1].split('.'):
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f'unresolved reference {value}')
        node = node[part]
    inner = node.get('$value', node) if isinstance(node, dict) else node
    return resolve_ref(inner, primitives, visited)


def palette_signature(tokens_dir):
    with open(os.path.join(tokens_dir, 'primitives.json'), encoding='utf-8') as f:
        prims = json.load(f)
    with open(os.path.join(tokens_dir, 'semantics.json'), encoding='utf-8') as f:
        sems = json.load(f)
    light = sems['theme']['light']
    return (
        resolve_ref(light['surface']['canvas']['$value'], prims),
        resolve_ref(light['action']['primary']['$value'], prims),
        resolve_ref(light['content']['primary']['$value'], prims),
    )


def main():
    args = sys.argv[1:]
    positional = cli_positionals(args)
    manifest_path = positional[0] if positional else os.path.join(ROOT, 'core', 'tokens', 'systems.json')

    if not os.path.isfile(manifest_path):
        print(f'❌ [REJECT] No design-system manifest at {manifest_path}')
        print("   Create core/tokens/systems.json listing every system's token directory.")
        sys.exit(EXIT_TOOL_ERROR)

    try:
        with open(manifest_path, encoding='utf-8') as f:
            manifest = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f'❌ [REJECT] Unreadable manifest {manifest_path}: {exc}')
        sys.exit(EXIT_TOOL_ERROR)

    systems = manifest.get('systems')
    if not isinstance(systems, list) or not systems:
        print('❌ [REJECT] Manifest declares no systems.')
        sys.exit(EXIT_VIOLATION)

    try:
        from core.compiler import compile_tokens
    except ImportError:
        sys.path.insert(0, ROOT)
        try:
            from core.compiler import compile_tokens
        except ImportError as exc:
            print(f'❌ [REJECT] Cannot import the canonical compiler: {exc}')
            sys.exit(EXIT_TOOL_ERROR)

    print('═══════════════════════════════════════════════════════════════')
    print('  ORTHOTECT GATE: Multi-System Token Architecture Integrity')
    print('═══════════════════════════════════════════════════════════════')

    violations = []
    signatures = {}
    seen_ids = set()

    for system in systems:
        sid = system.get('id')
        rel = system.get('path')
        if not sid or not rel:
            violations.append(f'Manifest entry missing id/path: {system}')
            continue
        if sid in seen_ids:
            violations.append(f'Duplicate system id: {sid}')
        seen_ids.add(sid)

        tokens_dir = os.path.join(ROOT, rel)
        if not os.path.isdir(tokens_dir):
            violations.append(f'{sid}: token directory missing ({rel})')
            continue
        for required in REQUIRED_FILES:
            if not os.path.isfile(os.path.join(tokens_dir, required)):
                violations.append(f'{sid}: missing {required}')

        try:
            css = compile_tokens(tokens_dir)
        except ValueError as exc:
            # Contrast failure or malformed token source: the system's own defect.
            violations.append(f'{sid}: compile/contrast failure: {exc}')
            continue
        except (OSError, json.JSONDecodeError) as exc:
            print(f'❌ [REJECT] Cannot read {sid} tokens: {exc}')
            sys.exit(EXIT_TOOL_ERROR)

        for family in REQUIRED_CSS_FAMILIES:
            if family not in css:
                violations.append(f'{sid}: compiled CSS missing token family {family}')

        try:
            signatures[sid] = palette_signature(tokens_dir)
        except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
            violations.append(f'{sid}: unreadable palette signature ({exc})')
            continue

        meta_path = os.path.join(tokens_dir, 'system.json')
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, encoding='utf-8') as f:
                    meta = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                violations.append(f'{sid}: unreadable system.json ({exc})')
                continue
            motion = meta.get('motion') or {}
            if motion and all(str(v).startswith('0ms') for v in motion.values()):
                # The contract is about emitted durations, not the --ot-motion-
                # prefix: an ergonomic policy token such as
                # --ot-motion-policy-reduced-motion-only shares the prefix while
                # carrying a boolean, so matching on the prefix alone produces a
                # false violation.
                duration = re.compile(r'\b\d*\.?\d+m?s\b')
                timed = [ln for ln in css.splitlines()
                         if '--ot-motion-' in ln and duration.search(ln)]
                bad = [ln for ln in timed if '0ms' not in ln]
                if bad:
                    violations.append(
                        f'{sid}: zero-motion system emits non-zero duration: {bad[0].strip()}')

    inverted = {}
    for sid, sig in signatures.items():
        inverted.setdefault(sig, []).append(sid)
    for sig, ids in inverted.items():
        if len(ids) > 1:
            violations.append(f'Systems share an identical light palette: {", ".join(ids)}')

    if violations:
        print(f'\n❌ [REJECT] Found {len(violations)} system integrity violation(s):')
        for v in violations:
            print(f'   - {v}')
        sys.exit(EXIT_VIOLATION)

    print(f'  ✅ {len(systems)} systems verified: complete, distinct, and contrast-clean.\n')
    sys.exit(EXIT_PASS)


if __name__ == '__main__':
    main()
