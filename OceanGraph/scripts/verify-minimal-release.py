#!/usr/bin/env python3
"""Verify the local distribution without test datasets, credentials or model calls."""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', action='store_true', help='Test the installed wheel rather than src/.')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    family = root if (root / "agent-skills/catalog.json").is_file() else root.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith('OCEANGRAPH_')}
    # Proxies are preserved. All work below is offline or direct localhost HTTP.
    if args.installed:
        env.pop('PYTHONPATH', None)
        executable = Path(sysconfig.get_path('scripts')) / ('oceangraph.exe' if os.name == 'nt' else 'oceangraph')
        command = [str(executable)]
    else:
        env['PYTHONPATH'] = str(root / 'oceangraph/src')
        sys.path.insert(0, env['PYTHONPATH'])
        command = [sys.executable, str(root / 'run_oceangraph.py')]
    import requests
    from oceangraph.config import load_config
    from oceangraph.web import create_server
    from oceangraph import __file__ as package_file
    # The in-process HTTP server may never call requests against an external service.
    original_request = requests.Session.request
    def deny_network(*a, **k):
        raise AssertionError('External API/model requests are forbidden during this self-check.')
    requests.Session.request = deny_network
    checks = []
    try:
        with tempfile.TemporaryDirectory(prefix='oceangraph-release-check-') as temporary:
            tmp = Path(temporary)
            def run(arguments, *, structured=True):
                result = subprocess.run(command + arguments, env=env, cwd=tmp, capture_output=True, text=True, timeout=30)
                if result.returncode != 0:
                    raise RuntimeError('Local command failed: ' + ' '.join(arguments) + '\n' + result.stderr)
                return json.loads(result.stdout) if structured else result.stdout
            assert 'session' in run(['--help'], structured=False)
            assert 'ocean-claim-verifier' in run(['skill', 'list'], structured=False)
            common = ['--offline', '--workspaces-dir', str(tmp / 'cli-workspaces'), '--runs-dir', str(tmp / 'cli-runs')]
            plan = run(common + ['ask', 'Claim: Marine heatwaves will cause all corals to die.', '--plan-only', '--json'])
            assert plan['decision'] == 'execute' and plan['primary_skill_id'] == 'ocean-claim-verifier'
            checks += ['CLI entry point', 'Skill registry', 'offline planning without example data']
            # Both agent launchers can prepare standalone Skills without a token,
            # model, shell exports or changes to this distribution directory.
            codex_root = tmp / 'codex-checkout'
            shutil.copytree(family / 'agent-skills', codex_root / 'agent-skills')
            (codex_root / 'scripts').mkdir()
            shutil.copyfile(root / 'scripts/connect-codex.py', codex_root / 'scripts/connect-codex.py')
            shutil.copyfile(root / 'scripts/connect-claude.py', codex_root / 'scripts/connect-claude.py')
            shutil.copyfile(family / 'scripts/install-skills.py', codex_root / 'scripts/install-skills.py')
            codex_env = dict(env, OCEANGRAPH_NETWORK_POLICY='offline', PIP_NO_INDEX='1')
            for agent, directory in (('codex', '.agents'), ('claude', '.claude')):
                setup = subprocess.run([sys.executable, str(codex_root / f'scripts/connect-{agent}.py'),
                                        '--setup-only', '--python', sys.executable],
                                       cwd=tmp, env=codex_env, capture_output=True, text=True, timeout=30)
                assert setup.returncode == 0, setup.stderr
                skill = codex_root / directory / 'skills/oceangraph-research'
                assert (skill / 'SKILL.md').is_file() and (skill / 'references/commands.md').is_file()
                assert (skill / 'references/retrieval.md').is_file()
                assert (codex_root / directory / 'skills/oceangraph/SKILL.md').is_file()
                assert (codex_root / directory / 'skills/oceangraph-forecast/scripts/visualizer.py').is_file()
                assert len(list((codex_root / directory / 'skills').glob('*/SKILL.md'))) == 6
                checks += [f'one-command {agent} setup without model calls']
            # Empty Resource export exercises persistence without retrieving or inventing evidence.
            first = run(common + ['session', 'release-check', 'Export resource', '--json'])
            assert first['result']['workflow_id'] == 'ocean-resource-export'
            assert first['result']['budget'] == {'api_requests_used': 0, 'model_calls_used': 0}
            second = run(common + ['session', 'release-check', 'What is the current conclusion?', '--json'])
            assert second['session']['workspace_id'] == first['session']['workspace_id']
            assert second['session']['turn_count'] == 2
            assert second['result']['summary']['conversation']['mode'] == 'history'
            deleted = run(common + ['session', 'release-check', '--delete', '--yes', '--json'])
            assert deleted['deleted'] and deleted['research_files_kept']
            assert (tmp / 'cli-workspaces' / deleted['workspace_id'] / 'workspace.json').is_file()
            checks += ['zero-call Resource export', 'Session resume and history', 'CLI deletion preserves Workspace']
            config = load_config(env={}, offline=True, runs_dir=str(tmp / 'web-runs'), workspaces_dir=str(tmp / 'web-workspaces'))
            server = create_server(config, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def http_request(path, payload=None):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
                try:
                    connection.request('GET' if payload is None else 'POST', path,
                                       body=None if payload is None else json.dumps(payload),
                                       headers={} if payload is None else {'Content-Type': 'application/json'})
                    response = connection.getresponse()
                    body = response.read()
                    assert response.status < 400, (path, response.status)
                    return json.loads(body) if response.getheader('Content-Type', '').startswith('application/json') else body
                finally:
                    connection.close()
            try:
                assert b'Session Chat' in http_request('/chat') and b'Research Workbench' in http_request('/')
                assert b'/api/session-jobs' in http_request('/chat.js')
                http_request('/api/sessions', {'name': 'web-release-check'})
                job = http_request('/api/session-jobs', {'name': 'web-release-check', 'request': 'Export resource', 'confirmed': True})
                deadline = time.monotonic() + 20
                while True:
                    result = http_request('/api/jobs/' + job['job_id'])
                    if result['status'] in {'completed', 'failed'}:
                        break
                    assert time.monotonic() < deadline, 'Local job timed out'
                    time.sleep(.03)
                assert result['status'] == 'completed' and result['result']['ok']
                detail = http_request('/api/session?name=web-release-check')
                assert len(detail['turns']) == 1
                assert detail['turns'][0]['budget'] == {'api_requests_used': 0, 'model_calls_used': 0}
                assert b'lang="en"' in http_request(detail['journal_url'])
                removed = http_request('/api/session-delete', {'name': 'web-release-check', 'confirmed': True})
                assert removed['research_files_kept'] and http_request('/api/sessions')['sessions'] == []
                assert http_request('/api/workspaces/' + removed['workspace_id'])['workspace']['workspace_id'] == removed['workspace_id']
                checks += ['packaged Web assets', 'browser Session HTTP job', 'English HTML journal', 'Web deletion preserves Workspace']
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
    finally:
        requests.Session.request = original_request
    print(json.dumps({'status': 'passed', 'mode': 'installed wheel' if args.installed else 'source',
                      'package_file': package_file, 'checks': checks,
                      'api_calls': 0, 'model_calls': 0, 'datasets': 'none; empty Resource only'}, indent=2))


if __name__ == '__main__':
    main()
