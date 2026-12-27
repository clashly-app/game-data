#!/usr/bin/env python3
"""Fetch and compare the game's own tables. README.md explains all of it.

    python3 update.py                    # fetch the newest version, if it is not here yet
    python3 update.py --fingerprint SHA  # fetch a certain client build
    python3 update.py --diff OLD NEW     # compare two version folders, for example 19.32.5 19.32.20

Needs Python 3.14+ and curl. Every downloaded file is checked against the SHA-1 in the game's own fingerprint.json.
"""
import argparse, concurrent.futures as cf, csv, hashlib, io, json, lzma, os, re, subprocess, sys, tempfile, zipfile
from pathlib import Path

try:
    from compression import zstd
except ImportError:
    sys.exit('update.py needs Python 3.14 or later')

ROOT = Path(__file__).resolve().parent
ASSETS = 'https://game-assets.clashofclans.com'
APP = 'https://d.apkpure.net/b/XAPK/com.supercell.clashofclans?version=latest'
REPORTS = 'https://api.github.com/repos/NotAmti/Clash-of-Clans-Datamine/contents/reports'
WANTED = re.compile(r'(logic|csv)/[\w.-]+\.csv|localization/(texts|en)\.csv')
BATTLE = '''buildings traps characters heroes pets character_items special_abilities spells projectiles weapons squads
guardians globals townhall_levels mini_levels seasonal_defense seasonal_defense_archetypes seasonal_defense_modules
battle_modifiers'''.split()


def curl(*args) -> bytes:
    p = subprocess.run(['curl', '-fsSL', '-m', '60', '--retry', '2', *args], capture_output=True)
    if p.returncode:
        raise OSError(f'{args[-1]} does not answer as expected: {(p.stderr.decode().strip() or "no reason given").splitlines()[-1]}')
    return p.stdout


# --- which build is the newest

class Remote(io.RawIOBase):
    """A file on a web server that is read in ranges, so that zipfile can open one member of a 1 GB package."""

    def __init__(self, url):
        head = curl('-r', '0-0', '-D', '-', '-o', '/dev/null', '-w', '\nURL %{url_effective}', url).decode()
        self.url, self.pos = head.rsplit('URL ', 1)[1].strip(), 0
        size = re.findall(r'(?i)content-range: bytes 0-0/(\d+)', head)
        if not size:
            raise OSError(f'{url} does not serve parts of the package')
        self.size = int(size[-1])

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        data = curl('-r', f'{self.pos}-{min(self.pos + len(b), self.size) - 1}', self.url)
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def from_app():
    """The build packed into the newest Android app."""
    with zipfile.ZipFile(io.BufferedReader(Remote(APP), 1 << 20)) as package:
        return [json.loads(package.read('assets/fingerprint.json'))['sha']]


def from_reports():
    """The builds of the last three public datamine reports. Their dates do not always follow the version."""
    token = os.environ.get('GITHUB_TOKEN')  # GitHub answers 60 questions an hour per address without one
    ask = ['-H', f'Authorization: Bearer {token}'] if token else []
    last = sorted((f for f in json.loads(curl(*ask, REPORTS)) if f['name'].endswith('.md')), key=lambda f: f['name'])[-3:]
    return [re.search(r'\b[0-9a-f]{40}\b', curl(f['download_url']).decode())[0] for f in last]


def manifest_of(sha: str) -> tuple[bytes, dict]:
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError(f'{sha!r} is not a fingerprint (40 characters, 0-9 and a-f)')
    data = curl(f'{ASSETS}/{sha}/fingerprint.json')
    m = json.loads(data)
    if m['sha'] != sha or not re.fullmatch(r'\d+(\.\d+)*', m['version']):
        raise ValueError(f'the fingerprint.json of {sha} names another build or no version')
    return data, m


def order(version: str) -> list[int]:
    return [int(n) for n in version.split('-')[0].split('.')]


def newest() -> str:
    found = {}
    for name, source in ('app package (mirror)', from_app), ('datamine reports (GitHub)', from_reports):
        try:
            for sha in source():
                found[sha] = manifest_of(sha)[1]['version']
                print(f'{name}: {found[sha]} {sha}')
        except (OSError, ValueError, LookupError, TypeError, zipfile.BadZipFile) as e:
            print(f'{name}: no answer that can be used ({e})')
    if not found:
        sys.exit('No source named a build. Nothing was changed. README.md, "Where it comes from", says what to do.')
    return max(found, key=lambda sha: order(found[sha]))


# --- fetch

def unpack(data: bytes) -> bytes:
    if data[:4] == b'Sig:':
        data = data[68:]  # "Sig:" and a 64-byte signature
    if data[:4] == b'\x28\xb5\x2f\xfd':
        return zstd.decompress(data)
    if data[:1] == b'\x5d':  # LZMA with a 4-byte length where the standard has 8
        return lzma.LZMADecompressor().decompress(data[:9] + bytes(4) + data[9:])
    return data


def versions() -> dict[str, str]:
    """The version folders here, oldest first, with their fingerprints."""
    here = {p.parent.name: json.loads(p.read_bytes())['sha'] for p in ROOT.glob('[0-9]*/fingerprint.json')}
    return dict(sorted(here.items(), key=lambda v: order(v[0])))


def fetch(sha: str):
    here = versions()
    for name, s in here.items():
        if s == sha:
            return print(f'{name} ({sha}) is already here. Nothing to do.')
    head, manifest = manifest_of(sha)
    name = manifest['version']
    if (ROOT / name).exists():  # another build with the same number
        name += '-' + sha[:8]
        if (ROOT / name).exists():
            sys.exit(f'The folder {name} exists and is not a complete version. Move it away first.')
    files = {f['file']: f['sha'] for f in manifest['files'] if WANTED.fullmatch(f['file'])}
    if 'logic/buildings.csv' not in files:
        sys.exit(f'The file list of {sha} has no logic/buildings.csv: the game changed its layout. Nothing was changed.')
    older = [v for v in here if order(v) <= order(name)]

    with tempfile.TemporaryDirectory(prefix='.tmp-', dir=ROOT) as tmp:
        new = Path(tmp) / name

        def get(file):
            raw = curl(f'{ASSETS}/{sha}/{file}')
            if hashlib.sha1(raw).hexdigest() != files[file]:
                raise ValueError(f'{file}: the checksum differs from fingerprint.json')
            write(new / 'tables' / file, unpack(raw))

        write(new / 'fingerprint.json', head)
        print(f'Fetching {len(files)} files of {name}')
        with cf.ThreadPoolExecutor(4) as pool:
            try:
                list(pool.map(get, files))
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
        report = compare(ROOT / older[-1], new) if older else 'No older version is here to compare with.'
        new.rename(ROOT / name)
    print(f'{name} is complete, all {len(files)} checksums fit.\n\n{report}')


def write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# --- compare

def table(path: Path) -> tuple[list[str], dict[tuple[str, int], dict[str, str]]]:
    """The columns and the rows of a table by (name, level), with blank cells filled in from the row above."""
    lines = list(csv.reader(io.StringIO(path.read_text('utf-8-sig'), newline='')))
    columns = [c or f'column {i + 1}' for i, c in enumerate(lines[0])]
    rows, name, above = {}, '', []
    for cells in lines[2:]:
        if cells and cells[0]:
            name = cells[0]
            if path.stem != 'townhall_levels':  # there, a blank is the value of the Town Hall below
                above = []
        if path.stem != 'battle_modifiers':  # there, the rows are separate rules and a blank is a blank
            cells = [c or a for c, a in zip(cells, above or [''] * len(cells))]
        above = cells
        row = dict(zip(columns, cells))
        level = 1
        while (name, level) in rows:
            level += 1
        # Super troops start at the level the player sees, for example 5.
        seen = row.get('VisualLevel', '')
        rows[name, int(seen) if seen.isdigit() and (name, int(seen)) not in rows else level] = row
    return columns, rows


def spans(levels) -> str:
    """1, 2, 3, 7 -> 1-3, 7"""
    out = []
    for n in sorted(levels):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ', '.join(f'{a}-{b}' if b > a else str(a) for a, b in out)


def by_name(keys) -> str:
    names = {}
    for name, level in keys:
        names.setdefault(name, []).append(level)
    return '; '.join(f'{name} {spans(levels)}' for name, levels in names.items())


def compare(old: Path, new: Path) -> str:
    """Write everything to <new>/CHANGES.md and return a summary."""
    def tables(folder):
        return {p.relative_to(folder / 'tables').with_suffix('').as_posix(): p for p in (folder / 'tables').rglob('*.csv')}

    a, b = tables(old), tables(new)
    if not a or not b:
        sys.exit(f'{old if not a else new} has no tables')
    rank = {f'logic/{t}': i for i, t in enumerate(BATTLE)}
    text, short, rest = [f'# {old.name} -> {new.name}', ''], [], []
    for what, only in ('Tables only in the old version', a.keys() - b.keys()), ('New tables', b.keys() - a.keys()):
        if only:
            text += [f'{what}: {", ".join(sorted(only))}', '']
            short.append(text[-2])
    # Rows of lists without levels are matched by position, so a line put in the middle shifts the ones after it
    for t in sorted(a.keys() & b.keys(), key=lambda t: (rank.get(t, 99), t)):
        if a[t].read_bytes() == b[t].read_bytes():
            continue
        (ca, ra), (cb, rb) = table(a[t]), table(b[t])
        lines = []
        for what, items in (('columns added', ', '.join(c for c in cb if c not in ca)),
                            ('columns removed', ', '.join(c for c in ca if c not in cb)),
                            ('rows added', by_name(k for k in rb if k not in ra)),
                            ('rows removed', by_name(k for k in ra if k not in rb))):
            if items:
                lines.append(f'{what}: {items}')
        same = {}  # one line for all levels with the same change
        for (name, level), row in rb.items():
            before = ra.get((name, level))
            for c in dict.fromkeys(cb + ca) if before else ():
                x, y = before.get(c, ''), row.get(c, '')
                if x != y:
                    same.setdefault((name, c, x, y), []).append(level)
        lines += [f'{t} | {name} {spans(levels)} | {c} | {x or "(blank)"} -> {y or "(blank)"}'.replace('\n', '\\n')
                  for (name, c, x, y), levels in same.items()]
        text += [f'## {t}', '', *('- ' + x for x in lines or ['only the notation differs']), '']
        if t in rank:
            short += [f'\n{t}: {len(lines)} lines', *('  ' + x[:200] for x in lines[:8])]
            if len(lines) > 8:
                short.append(f'  ... and {len(lines) - 8} more')
        else:
            rest.append(f'{t} ({len(lines)})')
    if rest:
        short.append(f'\nOther tables with changes (lines): {", ".join(rest)}')
    if len(text) == 2:
        text.append('No table differs.')
        short.append(text[-1])
    (new / 'CHANGES.md').write_text('\n'.join(text).rstrip() + '\n')
    return '\n'.join([f'{old.name} -> {new.name}, in full in {new.name}/CHANGES.md', *short])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--fingerprint', metavar='SHA')
    g.add_argument('--diff', nargs=2, metavar=('OLD', 'NEW'))
    args = p.parse_args()
    try:
        if args.diff:
            old, new = (ROOT / Path(v).name for v in args.diff)
            return print(compare(old, new))
        sha = args.fingerprint or newest()
        if not args.fingerprint:
            have = versions()
            version = manifest_of(sha)[1]['version']
            if have and sha not in have.values() and order(version) < order(list(have)[-1]):
                return print(f'The sources know nothing newer than {version}; {list(have)[-1]} is already here.')
        fetch(sha)
    except (OSError, ValueError, LookupError, lzma.LZMAError, zstd.ZstdError) as e:
        sys.exit(f'Stopped, nothing was added: {e}')


if __name__ == '__main__':
    main()
