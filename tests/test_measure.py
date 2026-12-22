"""Tests for measure.py. Run with: python3 -m unittest discover tests"""
import contextlib
import datetime
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import measure

NOW = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
OPENED = '2026-12-01T09:00:00Z'
CARD = 'src/app/components/Card'
STYLED = "import styled from '@emotion/styled';\nconst A = styled.div`\n  color: red;\n`;\n"
SCSS = "import styles from './index.module.scss';\n"
PLAN = '''## Blocked components
| Component | Why |
| --- | --- |
| `Card` | Renders `Grid` from legacy |

## Deferred to the end
- **The AMP components** — `Amp/*` waits. `Other` is only an example.
'''


def quietly(run, *args):
    """Returns what a function returns and what it printed."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return run(*args), out.getvalue()


def not_found(*_):
    raise urllib.error.HTTPError('https://example.test', 404, 'Not Found', None, None)


class Counting(unittest.TestCase):
    def status(self, files, folder=CARD):
        return measure.classify(files)[folder]['status']

    def test_statuses(self):
        self.assertEqual(self.status({f'{CARD}/index.tsx': STYLED}), 'Emotion')
        self.assertEqual(self.status({f'{CARD}/index.tsx': SCSS}), 'Done')
        self.assertEqual(self.status({f'{CARD}/index.tsx': STYLED + SCSS}), 'Partly')

    def test_ways_of_using_emotion(self):
        for text in (
            '<div css={styles.a} />',
            "import { useTheme } from '@emotion/react';",
            "import Wrapper from './index.styles';",
        ):
            self.assertEqual(self.status({f'{CARD}/index.tsx': text}), 'Emotion', text)

    def test_unstyled_folders_do_not_count(self):
        self.assertEqual(measure.classify({f'{CARD}/index.tsx': 'export default 1;'}), {})

    def test_helper_folders_count_towards_their_component(self):
        found = measure.classify({f'{CARD}/index.tsx': SCSS, f'{CARD}/utils/title.tsx': STYLED})
        self.assertEqual({path: c['status'] for path, c in found.items()}, {CARD: 'Partly'})

    def test_other_areas_count_every_folder(self):
        found = measure.classify({'src/app/legacy/a/index.jsx': STYLED, 'src/app/legacy/a/b/c.jsx': STYLED})
        self.assertEqual({path: c['area'] for path, c in found.items()},
                         {'src/app/legacy/a': 'Legacy', 'src/app/legacy/a/b': 'Legacy'})

    def test_lines(self):
        found = measure.classify({f'{CARD}/index.tsx': STYLED, f'{CARD}/index.styles.ts': 'a\nb\n'})
        self.assertEqual(found[CARD]['style_lines'], 5)

    def test_ignored_files(self):
        for path in ('index.test.tsx', 'index.stories.tsx', '__mocks__/a.ts', 'fixtures/a.ts', 'a.d.ts', 'README.md'):
            self.assertFalse(measure.matters(f'{CARD}/{path}'), path)
        self.assertTrue(measure.matters(f'{CARD}/index.tsx'))

    def test_plan_notes(self):
        notes = measure.plan_notes(PLAN)
        self.assertEqual(measure.note_for('Card', notes), 'Blocked: renders Grid from legacy')
        self.assertEqual(measure.note_for('Amp/Image', notes), 'Deferred: AMP components')
        self.assertEqual(measure.note_for('Other', notes), '')
        self.assertIsNone(measure.plan_notes('## Something else'))

    def test_weeks_end_on_a_friday(self):
        for day, friday in (('2026-12-24', '2026-12-25'), ('2026-12-25', '2026-12-25'), ('2026-12-26', '2027-01-01')):
            self.assertEqual(str(measure.week_of(datetime.date.fromisoformat(day))), friday)


class Fetching(unittest.TestCase):
    def fetch(self, *answers):
        with mock.patch('urllib.request.urlopen', side_effect=answers) as opened, mock.patch('time.sleep'):
            try:
                return measure.fetch('https://example.test'), opened.call_count
            except urllib.error.HTTPError as error:
                return error.code, opened.call_count

    def error(self, code):
        return urllib.error.HTTPError('https://example.test', code, '', None, None)

    def test_tries_again_when_it_might_pass(self):
        self.assertEqual(self.fetch(self.error(502), TimeoutError(), io.BytesIO(b'ok')), (b'ok', 3))
        self.assertEqual(self.fetch(*[self.error(503)] * 3), (503, 3))

    def test_gives_up_at_once_when_it_will_not(self):
        self.assertEqual(self.fetch(self.error(404)), (404, 1))


class Reviews(unittest.TestCase):
    files = {f'{CARD}/index.tsx': STYLED}
    old = {CARD: [{'pull': 1, 'effect': 'reduces'}, {'pull': 9, 'effect': 'removes'}]}

    def find(self, pulls, read, **changes):
        def pages(path):
            if path != 'pulls':
                return [{'status': 'modified', 'filename': f'{CARD}/index.tsx'}]
            if pulls is None:
                not_found()
            return [{'number': n, 'draft': False, 'title': '', 'base': {'ref': 'latest' if n != 6 else 'other'}, 'head': {'sha': str(n)},
                     'created_at': OPENED, 'updated_at': NOW, **changes}
                    for n in pulls]

        with mock.patch.object(measure, 'github_pages', pages), mock.patch.object(measure, 'read_file_at', read):
            return quietly(measure.find_reviews, self.files, measure.classify(self.files), self.old)

    def test_finds_migrations(self):
        found, _ = self.find([2, 6], lambda *_: SCSS)
        self.assertEqual(found, {CARD: [{'pull': 2, 'effect': 'finishes', 'opened': OPENED}]})

    def test_only_adding_scss_does_not_count(self):
        self.assertEqual(self.find([2], lambda *_: STYLED + SCSS)[0], {})

    def draft(self, read, **changes):
        found, _ = self.find([2], read, draft=True, **changes)
        return [(r['effect'], r['draft']) for r in found.get(CARD, [])]

    def test_drafts_that_have_started(self):
        self.assertEqual(self.draft(lambda *_: SCSS, title='Migrate a batch'), [('finishes', True)])
        self.assertEqual(self.draft(lambda *_: STYLED + SCSS, title='WS-1: SCSS batch 4'), [('starts', True)])
        self.assertEqual(self.draft(lambda *_: STYLED, title='Migrate Card to SCSS'), [('starts', True)])

    def test_other_drafts_do_not_count(self):
        for title in ('Add a border to Card', 'Migrate Card/Title to SCSS', 'Migrate Cards to SCSS'):
            self.assertEqual(self.draft(lambda *_: STYLED, title=title), [], title)
        # Whatever it changes, its title has to be about the migration.
        for read in (lambda *_: SCSS, lambda *_: STYLED + SCSS):
            self.assertEqual(self.draft(read, title='Redesign Card'), [])
        self.assertEqual(self.draft(lambda *_: SCSS, title='Migrate Card to SCSS', updated_at='2020-01-01T00:00:00Z'), [])

    def test_names_outside_components(self):
        for name, title, found in (('containers/Brand', 'Move containers/Brand to SCSS', True), ('pages', 'Migrate the pages to SCSS', False)):
            self.assertEqual(measure.names(title, {'area': 'Legacy', 'component': name}), found, name)

    def test_one_unreadable_pull_request_keeps_its_old_review(self):
        found, printed = self.find([1, 2], lambda sha, _: not_found() if sha == '1' else SCSS)
        self.assertEqual(found, {CARD: [{'pull': 1, 'effect': 'reduces'}, {'pull': 2, 'effect': 'finishes', 'opened': OPENED}]})
        self.assertIn("::warning::Couldn't read pull request #1", printed)

    def test_stops_asking_when_github_is_down(self):
        read = mock.Mock(side_effect=not_found)
        found, _ = self.find([1, 2, 3, 4, 7, 9], read)
        self.assertEqual(read.call_count, measure.MAX_UNREADABLE)
        self.assertEqual(found[CARD], self.old[CARD])

    def test_keeps_everything_when_the_list_cannot_be_read(self):
        self.assertEqual(self.find(None, None)[0], self.old)


class Updating(unittest.TestCase):
    """Runs main() on a small repository, with the clock set."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo, self.data = pathlib.Path(folder.name, 'simorgh'), pathlib.Path(folder.name, 'data.json')
        (self.repo / 'ws-nextjs-app').mkdir(parents=True)
        self.data.write_text(json.dumps({
            'components': [], 'history': [{'week': '2026-12-11', 'total': 1}], 'plan_notes': {}, 'ever_emotion': [],
            'week_start': {'week': '2026-12-11', 'status': {}},
        }))
        self.git('init', '-q')
        self.commit({'docs/SCSS-Modules-Migration.mdx': PLAN, f'{CARD}/index.tsx': STYLED})

    def git(self, *args):
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', *args],
                       check=True)

    def commit(self, files):
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        self.git('add', '.')
        self.git('-c', 'commit.gpgsign=false', 'commit', '-qm', 'Change')

    def update(self, day):
        clock = mock.Mock(wraps=datetime.datetime)
        clock.now.return_value = datetime.datetime.fromisoformat(f'{day}T12:00')
        with mock.patch.object(measure, 'DATA', self.data), mock.patch.object(measure, 'github_pages', lambda _: []), \
                mock.patch('datetime.datetime', clock):
            quietly(measure.main, str(self.repo))
        return json.loads(self.data.read_text())

    def test_weeks_without_commits_are_recorded(self):
        for day in ('2026-12-18', '2026-12-21', '2026-12-24', '2026-12-29'):
            data = self.update(day)
        self.assertEqual([h['week'] for h in data['history']], ['2026-12-11', '2026-12-18', '2026-12-25', '2027-01-01'])
        self.assertEqual([h['emotion'] for h in data['history'][1:]], [1, 1, 1])
        self.assertEqual(data['history'][-1]['date'], '2026-12-29')

    def test_finished_once_the_packages_are_gone(self):
        packages = lambda *names: json.dumps({'dependencies': {name: '1.0.0' for name in names}})
        self.assertIsNone(self.update('2026-12-18')['emotion_packages'])
        self.commit({'package.json': packages('react', '@emotion/react'), 'ws-nextjs-app/package.json': packages('next'), f'{CARD}/index.tsx': SCSS})
        data = self.update('2026-12-21')
        self.assertEqual((data['emotion_packages'], data['finished']), (['@emotion/react'], None))
        self.commit({'package.json': packages('react')})
        self.assertEqual(self.update('2026-12-22')['finished'], '2026-12-22')
        # The date stays, unless Emotion comes back.
        self.assertEqual(self.update('2026-12-29')['finished'], '2026-12-22')
        self.commit({f'{CARD}/index.tsx': STYLED})
        self.assertIsNone(self.update('2026-12-30')['finished'])

    def test_started_and_finished(self):
        self.update('2026-12-18')
        self.commit({f'{CARD}/index.tsx': STYLED + SCSS})
        started = self.update('2026-12-21')['history'][-1]
        self.assertEqual((started['started'], started['finished'], started['partly']), (1, 0, 1))
        self.commit({f'{CARD}/index.tsx': SCSS})
        data = self.update('2026-12-28')
        self.assertEqual((data['history'][-1]['started'], data['history'][-1]['finished']), (0, 1))
        self.assertTrue(data['components'][0]['converted'])


if __name__ == '__main__':
    unittest.main()
