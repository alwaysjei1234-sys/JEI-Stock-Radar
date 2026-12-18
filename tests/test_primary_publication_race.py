"""Execute the real workflow shell against local Git remotes; never market APIs."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = Path('.github/workflows/update-system.yml')


class PrimaryPublicationRaceTests(unittest.TestCase):
    def run_case(self, conflict=False, reject_validation=False, reject_freshness=False, queued=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote, worker, other = (root / n for n in ('remote.git', 'worker', 'other'))
            real_git = shutil.which('git')
            def git(*args, cwd=None):
                return subprocess.run([real_git, *args], cwd=cwd, check=True,
                                      capture_output=True, text=True).stdout
            git('init', '--bare', str(remote))
            git('init', '-b', 'main', str(worker))
            git('config', 'user.name', 'Fixture', cwd=worker)
            git('config', 'user.email', 'fixture@example.invalid', cwd=worker)
            (worker / 'remote').mkdir()
            for name in ('system.json', 'history.json', 'daily_prices.json', 'pick_validation.json', 'news_intelligence.json'):
                (worker / 'remote' / name).write_text('baseline\n')
            git('add', '.', cwd=worker)
            git('commit', '-m', 'baseline', cwd=worker)
            event_sha = git('rev-parse', 'HEAD', cwd=worker).strip()
            git('remote', 'add', 'origin', str(remote), cwd=worker)
            git('push', '--set-upstream', 'origin', 'HEAD:main', cwd=worker)
            git('clone', '-b', 'main', str(remote), str(other))
            git('config', 'user.name', 'Other writer', cwd=other)
            git('config', 'user.email', 'other@example.invalid', cwd=other)
            target = other / ('remote/system.json' if conflict or queued else 'unrelated.txt')
            target.write_text('concurrent main change\n')
            git('add', '.', cwd=other)
            git('commit', '-m', 'concurrent main change', cwd=other)
            if queued:
                # The scheduled event predates a completed recovery. Checkout
                # happens only after the pending writer acquires its lock.
                git('push', 'origin', 'HEAD:main', cwd=other)
                (root / 'race').touch()
                source = WORKFLOW.read_text()
                checkout = source.split('      - name: Checkout\n', 1)[1].split('      - name:', 1)[0]
                ref = re.search(r'(?m)^          ref: (.+)$', checkout)
                self.assertIn(ref.group(1) if ref else None, (None, 'main'))
                git('fetch', 'origin', 'main', cwd=worker)
                git('checkout', '-B', 'main', 'origin/main' if ref else event_sha, cwd=worker)
            binary = root / 'bin'
            binary.mkdir()
            git_wrapper = binary / 'git'
            git_wrapper.write_text('''#!/bin/bash
set -e
if [ "$1" = push ] && [ ! -f "$RACE_MARKER" ]; then
  "$REAL_GIT" -C "$OTHER" push origin HEAD:main
  touch "$RACE_MARKER"
fi
exec "$REAL_GIT" "$@"
''')
            python_wrapper = binary / 'python'
            python_wrapper.write_text('''#!/bin/bash
set -e
if [ "$1" = scripts/update_system.py ]; then
  echo build >> "$BUILD_LOG"
  for file in system.json history.json daily_prices.json pick_validation.json news_intelligence.json; do
    echo verified-close-candidate > "remote/$file"
  done
elif [ "${2:-}" = scripts.validate_market_session ]; then
  echo validate >> "$VALIDATION_LOG"
  if [ "${REJECT_REVALIDATION:-}" = 1 ] && [ "$(wc -l < "$VALIDATION_LOG")" -gt 1 ]; then exit 1; fi
elif [ "${2:-}" = scripts.market_feed_watchdog ]; then
  echo freshness >> "$FRESHNESS_LOG"
  if [ "${REJECT_FRESHNESS:-}" = 1 ] && [ "$(wc -l < "$FRESHNESS_LOG")" -gt 1 ]; then exit 1; fi
fi
''')
            git_wrapper.chmod(0o755)
            python_wrapper.chmod(0o755)
            source = WORKFLOW.read_text()
            block = source.split('      - name: Publish JEI market files\n', 1)[1]
            block = block.split('        run: |\n', 1)[1].split('\n      - name:', 1)[0]
            script = 'python scripts/update_system.py\n' + textwrap.dedent(block)
            env = {**os.environ, 'PATH': str(binary) + os.pathsep + os.environ['PATH'],
                   'REAL_GIT': real_git, 'OTHER': str(other), 'RACE_MARKER': str(root / 'race'),
                   'BUILD_LOG': str(root / 'builds'), 'VALIDATION_LOG': str(root / 'validations'),
                   'RUNNER_TEMP': str(root), 'REJECT_REVALIDATION': str(int(reject_validation)),
                   'FRESHNESS_LOG':str(root / 'freshness'), 'REJECT_FRESHNESS':str(int(reject_freshness)),
                   'GIT_TERMINAL_PROMPT': '0'}
            result = subprocess.run(['bash', '-c', script], cwd=worker, env=env,
                                    text=True, capture_output=True, timeout=20)
            published = git('--git-dir', str(remote), 'show', 'main:remote/system.json')
            self.assertTrue((root / 'race').exists(), 'Validation rejection must occur after the actual main race')
            if conflict or reject_validation or reject_freshness:
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(published, 'concurrent main change\n' if conflict else 'baseline\n')
                self.assertEqual((worker / 'remote/system.json').read_text(), 'verified-close-candidate\n')
                self.assertFalse((worker / '.git/rebase-merge').exists())
            else:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(published, 'verified-close-candidate\n')
                if not queued:
                    self.assertEqual(git('--git-dir', str(remote), 'show', 'main:unrelated.txt'), 'concurrent main change\n')
            self.assertEqual((root / 'builds').read_text().splitlines(), ['build'],
                             'A main publication race must not discard the candidate and refetch official APIs')

    def test_queued_schedule_checks_out_completed_recovery_before_building(self):
        self.run_case(queued=True)

    def test_rebased_candidate_must_still_be_fresh(self):
        self.run_case(reject_freshness=True)

    def test_unrelated_main_push_preserves_candidate_without_refetch(self):
        self.run_case()

    def test_same_file_conflict_stops_and_preserves_candidate(self):
        self.run_case(conflict=True)

    def test_rebased_candidate_must_pass_latest_validation(self):
        self.run_case(reject_validation=True)


if __name__ == '__main__':
    unittest.main()
