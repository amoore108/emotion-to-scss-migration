"""Counts how far bbc/simorgh has moved from Emotion to SCSS Modules and updates data.json.

Usage: python3 measure.py <path to a simorgh checkout>

In src/app/components, a component is a folder with an index file and its own styling, and helper
folders count towards the nearest component above them. Other areas rarely use index files, so there
every folder that contains styled files counts. Tests, stories, mocks, fixtures and the SCSS theme and
example folders are ignored.

Simorgh's open pull requests are read from GitHub. Set GITHUB_TOKEN to avoid its limit for anonymous
requests.
"""
import collections
import concurrent.futures
import datetime
import http.client
import itertools
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo

# The first matching area wins.
AREAS = [
    ('Components', ['src/app/components/']),
    ('Legacy', ['src/app/legacy/']),
    ('Next.js app', ['ws-nextjs-app/pages/[service]/', 'ws-nextjs-app/pages/', 'ws-nextjs-app/']),
    ('Pages', ['src/app/pages/']),
    ('Other', ['src/app/']),
]
ROOTS = ['src/app', 'ws-nextjs-app']
PLAN = 'docs/SCSS-Modules-Migration.mdx'
SIMORGH = 'bbc/simorgh'
# The branch the numbers are measured on. Only pull requests into it count as in review.
BRANCH = 'latest'
# What reading from GitHub can raise: failed or cut-off requests, and answers that aren't JSON.
READ_ERRORS = (OSError, http.client.HTTPException, ValueError)
# After this many pull requests can't be read, assume GitHub is having trouble and stop asking.
MAX_UNREADABLE = 3
# A draft that hasn't changed for this long doesn't mark anything as being worked on.
IDLE_DRAFT = datetime.timedelta(days=30)
# A draft can touch styles for other reasons, so its title has to say it's about the migration.
MIGRATION_TITLE = re.compile(r's[ac]ss|css modules|emotion|migrat', re.I)
DATA = pathlib.Path(__file__).with_name('data.json')

IGNORED = re.compile(
    r'(\.test\.|\.stories\.|/__|/fixtures?/|\.d\.ts$|/(ThemeProviderSCSSModules|Example)/|[tT]estHelper)'
)
USES_EMOTION = re.compile(
    r"""from\s+['"]@emotion/|import\s+['"]@emotion/|[\s{]css=[{"']|from\s+['"][^'"]*\.?styles?['"]"""
)
USES_SCSS = re.compile(r"""\.module\.s?css['"]""")
EMOTION_TEMPLATE = re.compile(r'(?:\bstyled(?:\.\w+|\([^`]*?\))(?:\.attrs\([^`]*?\))?|\bcss|\bkeyframes)`[^`]*`')
STYLE_FILE = re.compile(r'(^|[/.])styles?\.[tj]sx?$')
# Why an item can use Emotion but have no style lines. The first match wins.
NO_LINES_NOTES = [
    (r'\bcss\(\{', 'Has Emotion styles that the line count misses'),
    (r'@emotion/(server|cache)', 'Sets up Emotion for the app'),
    (r'\bcss\?:', 'No Emotion styles of its own, but accepts them from other components'),
    (r"""[\s{]css=\{|from\s+['"][^'"]*styles?['"]""", 'Uses Emotion styles from another folder'),
    (r'\buseTheme\b', 'No Emotion styles of its own, but reads the theme from Emotion'),
    (r'\bTheme\b', "Only uses Emotion's theme type"),
]


def git(repo, *args, stdin=None):
    return subprocess.run(
        ['git', '-C', repo, *args], input=stdin, stdout=subprocess.PIPE, check=True
    ).stdout


def matters(path):
    in_root = path.startswith(tuple(f'{root}/' for root in ROOTS))
    return bool(in_root and re.search(r'\.(tsx?|jsx?|scss)$', path) and not IGNORED.search(path))


def read_files(repo, ref='HEAD'):
    """Returns {path: contents} for the files that matter."""
    entries = []
    for line in git(repo, '-c', 'core.quotePath=false', 'ls-tree', '-r', ref, *ROOTS).decode().splitlines():
        meta, path = line.split('\t')
        if matters(path):
            entries.append((path, meta.split()[2]))
    out = git(repo, 'cat-file', '--batch', stdin=''.join(f'{sha}\n' for _, sha in entries).encode())
    files, position = {}, 0
    for path, _ in entries:
        end = out.index(b'\n', position)
        size = int(out[position:end].split()[2])
        files[path] = out[end + 1:end + 1 + size].decode('utf8', 'replace')
        position = end + size + 2
    return files


def area_of(folder):
    for area, prefixes in AREAS:
        for prefix in prefixes:
            if (folder + '/').startswith(prefix):
                return area, folder[len(prefix):] or folder.rsplit('/', 1)[-1]
    raise ValueError(f'{folder} is outside the areas being counted')


def emotion_lines(path, text):
    if STYLE_FILE.search(path):
        return text.count('\n')
    return sum(match.count('\n') + 1 for match in EMOTION_TEMPLATE.findall(text))


def no_lines_note(text):
    return next((note for pattern, note in NO_LINES_NOTES if re.search(pattern, text)), '')


def classify(files):
    """Returns {folder: {area, component, status, style_lines, lines_note}} for every folder with its own styling."""
    components = AREAS[0][1][0]
    indexed = {p.rsplit('/', 1)[0] for p in files if re.search(r'/index\.[tj]sx?$', p)}
    found = collections.defaultdict(lambda: {'emotion': False, 'scss': False, 'lines': 0, 'text': ''})
    for path, text in files.items():
        folder = path.rsplit('/', 1)[0]
        if path.startswith(components):
            while folder not in indexed and '/' in folder[len(components):]:
                folder = folder.rsplit('/', 1)[0]
        if folder + '/' == components:
            continue
        unit = found[folder]
        if path.endswith('.scss'):
            unit['scss'] = True
            continue
        if STYLE_FILE.search(path) or USES_EMOTION.search(text):
            unit['emotion'] = True
            unit['text'] += text
        unit['scss'] |= bool(USES_SCSS.search(text))
        unit['lines'] += emotion_lines(path, text)
    result = {}
    for folder, u in found.items():
        if u['emotion'] or u['scss']:
            area, name = area_of(folder)
            result[folder] = {
                'component': name,
                'area': area,
                'status': 'Partly' if u['emotion'] and u['scss'] else 'Emotion' if u['emotion'] else 'Done',
                'style_lines': u['lines'] if u['emotion'] else 0,
                'lines_note': no_lines_note(u['text']) if u['emotion'] and not u['lines'] else '',
            }
    return result


def count(components):
    """Totals for one week, overall and by area."""

    def totals(items):
        counts = collections.Counter(c['status'] for c in items)
        return {'done': counts['Done'], 'partly': counts['Partly'], 'emotion': counts['Emotion'], 'total': len(items)}

    items = list(components.values())
    return {
        **totals(items),
        'areas': {area: totals([c for c in items if c['area'] == area]) for area, _ in AREAS},
    }


def plan_notes(plan):
    """Reads the blocked table and the deferred list. Returns None if either can't be found."""

    def section(title):
        match = re.search(rf'^## {title}\n(.*?)(?=^## |\Z)', plan, re.S | re.M)
        return match[1] if match else ''

    notes = {}
    blocked = re.findall(r'^\| `([^`]+)` \| (.+?) \|$', section('Blocked components'), re.M)
    for name, reason in blocked:
        reason = reason.replace('`', '')
        notes[name] = f'Blocked: {reason[0].lower()}{reason[1:]}'
    deferred = re.findall(r'^- \*\*(.+?)\*\* — (.+)$', section('Deferred to the end'), re.M)
    for title, text in deferred:
        for name in re.findall(r'`([^`]+)`', text.split('. ')[0]):
            notes.setdefault(name, f'Deferred: {re.sub("^The ", "", title)}')
    return notes if blocked and deferred else None


def note_for(name, notes):
    if name in notes:
        return notes[name]
    for pattern, note in notes.items():
        if pattern.endswith('/*') and (name + '/').startswith(pattern[:-1]):
            return note
    return ''


def fetch(url, headers={}):
    """Returns what's at a URL. Tries again after a network failure, a 429 or a 5xx."""
    for wait in (1, 3, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as response:
                return response.read()
        except (OSError, http.client.HTTPException) as error:
            passing = not isinstance(error, urllib.error.HTTPError) or error.code == 429 or error.code >= 500
            if wait is None or not passing:
                raise
            time.sleep(wait)


def github_pages(path):
    """Yields every item of a paginated list from simorgh's GitHub API."""
    headers = {'Accept': 'application/vnd.github+json'}
    if os.environ.get('GITHUB_TOKEN'):
        headers['Authorization'] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    for page in itertools.count(1):
        query = urllib.parse.urlencode({'state': 'open', 'per_page': 100, 'page': page})
        items = json.loads(fetch(f'https://api.github.com/repos/{SIMORGH}/{path}?{query}', headers))
        yield from items
        if len(items) < 100:
            return


def read_file_at(commit, path):
    url = f'https://raw.githubusercontent.com/{SIMORGH}/{commit}/{urllib.parse.quote(path)}'
    return fetch(url).decode('utf8', 'replace')


def apply_pull(files, pull):
    """Returns a copy of files with the pull request's changes."""
    files, changed = dict(files), []
    for file in github_pages(f"pulls/{pull['number']}/files"):
        if file['status'] in ('removed', 'renamed'):
            files.pop(file.get('previous_filename', file['filename']), None)
        if file['status'] != 'removed' and matters(file['filename']):
            changed.append(file['filename'])
    pool = concurrent.futures.ThreadPoolExecutor(8)
    try:
        files.update(zip(changed, pool.map(lambda path: read_file_at(pull['head']['sha'], path), changed)))
    finally:
        # If one file can't be read, don't go on to the rest.
        pool.shutdown(cancel_futures=True)
    return files


def effect_of(before, after):
    """How a pull request moves an unfinished item forward, or None if it doesn't."""
    if after is None:
        return 'removes'
    if after['status'] == 'Done':
        return 'finishes'
    # Only adding SCSS next to the Emotion styles isn't a migration.
    if after['status'] == 'Partly' and after['style_lines'] < before['style_lines']:
        return 'reduces'
    return None


def names(title, item):
    """Whether a migration pull request's title names a component."""
    name = item['component']
    # Outside components, a name like pages or av-embeds is too general to look for.
    distinct = item['area'] == 'Components' or '/' in name or name[0].isupper()
    return bool(distinct and re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/])", title))


def draft_effect(title, before, after):
    """Like effect_of, but also counts a draft that has only just been started."""
    adds_scss = after and before['status'] == 'Emotion' and after['status'] == 'Partly'
    return effect_of(before, after) or ('starts' if adds_scss or names(title, before) else None)


def find_reviews(files, components, previous):
    """Returns {folder: [{pull, effect, opened}]} for open pull requests into BRANCH. Drafts also have draft: True.

    previous is the last answer. It's used for any pull request that can't be read, so that one
    doesn't hold up the rest of the numbers.
    """
    unfinished = {path: c for path, c in components.items() if c['status'] != 'Done'}

    def before(number=None):
        """What the last update said about one pull request, or about all of them."""
        return {
            path: [r for r in previous.get(path, []) if number in (None, r['pull'])] for path in unfinished
        }

    try:
        pulls = list(github_pages('pulls'))
    except READ_ERRORS as error:
        print(f"::warning::Couldn't list the open pull requests ({error!r}). Keeping the old reviews.")
        return {path: found for path, found in before().items() if found}

    reviews, unreadable = collections.defaultdict(list), 0
    now = datetime.datetime.now(datetime.timezone.utc)
    for pull in pulls:
        # A pull request into another branch wouldn't change BRANCH when it merges.
        if pull['base']['ref'] != BRANCH:
            continue
        if pull['draft'] and (
            not MIGRATION_TITLE.search(pull['title'])
            or now - datetime.datetime.fromisoformat(pull['updated_at']) > IDLE_DRAFT
        ):
            continue
        after = None
        if unreadable < MAX_UNREADABLE:
            try:
                after = classify(apply_pull(files, pull))
            except READ_ERRORS as error:
                unreadable += 1
                print(f"::warning::Couldn't read pull request #{pull['number']} ({error!r}). Keeping its old review.")
                if unreadable == MAX_UNREADABLE:
                    print('::warning::Keeping the old reviews for the remaining pull requests too.')
        if after is None:
            for path, found in before(pull['number']).items():
                reviews[path] += found
            continue
        for path, item in unfinished.items():
            if pull['draft']:
                effect = draft_effect(pull['title'], item, after.get(path))
            else:
                effect = effect_of(item, after.get(path))
            if effect:
                review = {'pull': pull['number'], 'effect': effect, 'opened': pull['created_at']}
                reviews[path].append({**review, 'draft': True} if pull['draft'] else review)
    return reviews


def week_of(day):
    """The Friday that ends the week a day is in."""
    return day + datetime.timedelta((4 - day.weekday()) % 7)


def emotion_packages(repo):
    """The @emotion packages simorgh still installs, or None if that can't be read."""
    found = set()
    try:
        for path in ('package.json', 'ws-nextjs-app/package.json'):
            package = json.loads(git(repo, 'show', f'HEAD:{path}'))
            for kind in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies'):
                found |= {name for name in package.get(kind, {}) if name.startswith('@emotion/')}
    except (subprocess.CalledProcessError, ValueError) as error:
        print(f"::warning::Couldn't read simorgh's packages ({error!r}).")
        return None
    return sorted(found)


def main(repo):
    previous = json.loads(DATA.read_text())
    commit, date = git(repo, 'log', '-1', '--format=%H %cs', 'HEAD').decode().split()
    files = read_files(repo)
    components = classify(files)
    if len(components) < previous['history'][-1]['total'] / 2:
        sys.exit(f'Only found {len(components)} components, so something is wrong. Nothing was updated.')

    ever_emotion = set(previous['ever_emotion']) | {
        path for path, c in components.items() if c['status'] != 'Done'
    }
    notes = plan_notes(git(repo, 'show', f'HEAD:{PLAN}').decode())
    plan_readable = notes is not None
    if not plan_readable:
        print("::warning::Couldn't read the blocked and deferred lists in the migration plan. Keeping the old notes.")
        notes = previous['plan_notes']

    reviews = find_reviews(files, components, {c['path']: c['reviews'] for c in previous['components']})
    rows = []
    for path, c in components.items():
        done = c['status'] == 'Done'
        in_plan = c['area'] == 'Components' and not done
        rows.append({
            'path': path,
            **c,
            'plan_note': note_for(c['component'], notes) if in_plan else '',
            'reviews': reviews.get(path, []),
            'converted': done and path in ever_emotion,
        })
    order = ['Done', 'Partly', 'Emotion']
    rows.sort(key=lambda r: (order.index(r['status']), -r['style_lines'], r['path']))

    # Today, not the commit's date, so a week without commits is recorded as one without progress.
    today = datetime.datetime.now(zoneinfo.ZoneInfo('Europe/London')).date()
    entry = {
        # The current week's entry is replaced until the week is over.
        'week': str(week_of(today)),
        'date': str(today),
        **count(components),
    }
    # Each item's status at the end of last week, so the page can say what moved this week.
    # Partially migrated can go up or down for good reasons, so its net change says little.
    start = previous['week_start']
    if start['week'] != entry['week']:
        start = {'week': entry['week'], 'status': {r['path']: r['status'] for r in previous['components']}}
    moved = collections.Counter((start['status'].get(path), c['status']) for path, c in components.items())
    entry['started'] = moved['Emotion', 'Partly']
    entry['finished'] = moved['Partly', 'Done']
    history = [h for h in previous['history'] if h['week'] != entry['week']] + [entry]

    # The migration is finished once everything is done and the packages have gone too.
    packages = emotion_packages(repo)
    finished = previous.get('finished')
    if entry['partly'] or entry['emotion'] or packages:
        finished = None
    elif packages is not None:
        finished = finished or str(today)

    DATA.write_text(json.dumps({
        'commit': commit,
        'date': date,
        'plan_readable': plan_readable,
        'emotion_packages': packages,
        'finished': finished,
        'components': rows,
        'history': history,
        'plan_notes': notes,
        'ever_emotion': sorted(ever_emotion),
        'week_start': start,
    }, indent=1, ensure_ascii=False) + '\n')
    print(entry)


if __name__ == '__main__':
    main(sys.argv[1])
