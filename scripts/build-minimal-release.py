#!/usr/bin/env python3
"""Export a publication candidate from an explicit allowlist; never upload it."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    'README.md', 'README_zh.md', 'LICENSE', '.env.example', '.gitignore', 'run_oceangraph.py',
    'oceangraph/pyproject.toml', 'oceangraph/README.md', 'oceangraph/LICENSE',
    'docs/HANDOFF.md', 'docs/assets/codex-session.gif', 'docs/assets/claude-deepseek-replay.gif',
    'docs/assets/oceangraph-statistics.png',
    'scripts/oceangraph-local', 'scripts/connect-codex.py', 'scripts/connect-claude.py', 'scripts/build-minimal-release.py', 'scripts/verify-minimal-release.py',
)
RUNTIME_DATA = (
    'catalog', 'claim-extraction', 'claim-verification', 'hypothesis-generation',
    'hypothesis-grounding', 'orchestration', 'routing', 'session-presentation', 'skills', 'workflow',
)
EXCLUSIONS = (
    '.git', 'real environment files and credentials', 'tests and fixtures', 'runs and workspaces',
    'recording transcripts and raw answers', 'synthetic benchmark data',
    'offline demonstration responses', 'synthetic NetCDF grids and profiles',
    'virtual environments', 'build products and caches',
)
TOKEN_PATTERNS = (
    re.compile(rb'og_live_[A-Za-z0-9]{16,}'),
    re.compile(rb'gh[pousr]_[A-Za-z0-9]{24,}'),
    re.compile(rb'github_pat_[A-Za-z0-9_]{30,}'),
    re.compile(rb'sk-[A-Za-z0-9_-]{20,}'),
    re.compile(rb'(?<![A-Za-z0-9])[a-f0-9]{32}\.[A-Za-z0-9]{16,}'),
    re.compile(rb'-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----'),
)
PRIVATE_PATHS = tuple({str(ROOT).encode(), str(Path.home()).encode()})


def selected_files():
    selected = set(FILES)
    for relative, patterns in (
        ('oceangraph/src/oceangraph', ('*.py',)),
        ('oceangraph/src/oceangraph/schema', ('*.json',)),
        ('oceangraph/src/oceangraph/web', ('*.html', '*.css', '*.js')),
        ('agent-skills', ('*.md', '*.yaml')),
    ):
        for pattern in patterns:
            selected.update(p.relative_to(ROOT).as_posix() for p in (ROOT / relative).rglob(pattern))
    data = ROOT / 'oceangraph/src/oceangraph/data'
    for directory in RUNTIME_DATA:
        selected.update(p.relative_to(ROOT).as_posix() for p in (data / directory).iterdir()
                        if p.is_file() and p.suffix in {'.json', '.txt'})
    return sorted(selected)


def local_secrets():
    """Compare against local environment-file values without printing or copying them."""
    values = set()
    for path in ROOT.glob('.env*'):
        if path.name == '.env.example' or not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            match = re.match(r'\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)', line)
            if not match or not re.search(r'KEY|TOKEN|SECRET|PASSWORD', match[1], re.I):
                continue
            try:
                parts = shlex.split(match[2], comments=True)
            except ValueError:
                continue
            if len(parts) == 1 and len(parts[0]) >= 12:
                values.add(parts[0].encode())
    return values


def check_content(relative, data, secrets):
    if any(pattern.search(data) for pattern in TOKEN_PATTERNS) or any(value in data for value in secrets):
        raise ValueError(f'Sensitive token detected in {relative}; value withheld. No archive created.')
    if any(prefix in data for prefix in PRIVATE_PATHS):
        raise ValueError(f'Private machine path detected in {relative}. No archive created.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory; must not exist.')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('Output already exists. Choose a new directory; existing packages are never overwritten.')
    paths, secrets = selected_files(), local_secrets()
    # Audit every candidate before copying anything to the publication directory.
    contents = {}
    for relative in paths:
        source = ROOT / relative
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
            raise ValueError(f'Expected an ordinary source file: {relative}')
        data = source.read_bytes()
        check_content(relative, data, secrets)
        contents[relative] = data
    stage = output / 'OceanGraph'
    stage.mkdir(parents=True)
    manifest = []
    for relative, data in contents.items():
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if relative == 'scripts/oceangraph-local' else 0o644)
        manifest.append({'path': relative, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    archive = output / 'OceanGraph-minimal.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for item in manifest:
            relative = item['path']
            info = zipfile.ZipInfo('OceanGraph/' + relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if relative == 'scripts/oceangraph-local' else 0o644
            info.external_attr = (0o100000 | mode) << 16
            bundle.writestr(info, contents[relative])
    (output / 'manifest.json').write_text(json.dumps({'files': manifest}, indent=2) + '\n')
    audit = {'status': 'passed', 'file_count': len(manifest), 'source_bytes': sum(i['bytes'] for i in manifest),
             'archive_bytes': archive.stat().st_size, 'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
             'excluded': list(EXCLUSIONS), 'sensitive_token_findings': 0, 'private_path_findings': 0,
             'local_secret_values_checked': len(secrets), 'media': ['docs/assets/codex-session.gif', 'docs/assets/claude-deepseek-replay.gif', 'docs/assets/oceangraph-statistics.png'],
             'configuration': 'Only .env.example; key fields are empty.', 'published': False}
    (output / 'audit.json').write_text(json.dumps(audit, indent=2) + '\n')
    print(json.dumps({'directory': str(stage), 'archive': str(archive), **audit}, indent=2))


if __name__ == '__main__':
    main()
