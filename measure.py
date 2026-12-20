"""Counts how far bbc/simorgh has moved from Emotion to SCSS Modules and updates data.json.

Usage: python3 measure.py <path to a simorgh checkout>

In src/app/components, a component is a folder with an index file and its own styling, and helper
folders count towards the nearest component above them. Other areas rarely use index files, so there
every folder that contains styled files counts. Tests, stories, mocks, fixtures and the SCSS theme and
example folders are ignored.
"""
import collections
import datetime
import json
import pathlib
import re
import subprocess
import sys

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


def read_files(repo, ref='HEAD'):
    """Returns {path: contents} for the files that matter."""
    entries = []
    for line in git(repo, '-c', 'core.quotePath=false', 'ls-tree', '-r', ref, *ROOTS).decode().splitlines():
        meta, path = line.split('\t')
        if re.search(r'\.(tsx?|jsx?|scss)$', path) and not IGNORED.search(path):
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


def main(repo):
    previous = json.loads(DATA.read_text())
    commit, date = git(repo, 'log', '-1', '--format=%H %cs', 'HEAD').decode().split()
    components = classify(read_files(repo))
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

    rows = []
    for path, c in components.items():
        done = c['status'] == 'Done'
        in_plan = c['area'] == 'Components' and not done
        rows.append({
            'path': path,
            **c,
            'plan_note': note_for(c['component'], notes) if in_plan else '',
            'converted': done and path in ever_emotion,
        })
    order = ['Done', 'Partly', 'Emotion']
    rows.sort(key=lambda r: (order.index(r['status']), -r['style_lines'], r['path']))

    day = datetime.date.fromisoformat(date)
    entry = {
        # Weeks end on a Friday. The current week's entry is replaced until the week is over.
        'week': str(day + datetime.timedelta((4 - day.weekday()) % 7)),
        'date': date,
        **count(components),
    }
    history = [h for h in previous['history'] if h['week'] != entry['week']] + [entry]

    DATA.write_text(json.dumps({
        'commit': commit,
        'date': date,
        'plan_readable': plan_readable,
        'components': rows,
        'history': history,
        'plan_notes': notes,
        'ever_emotion': sorted(ever_emotion),
    }, indent=1, ensure_ascii=False) + '\n')
    print(entry)


if __name__ == '__main__':
    main(sys.argv[1])
