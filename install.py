"""Steam판 High on Life 한글패치 설치, 검사 및 제거."""
import argparse
from contextlib import suppress
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import zlib


ROOT = Path(__file__).resolve().parent
PATCH = ROOT / 'patch'
ORIGINAL = 'Oregon-WindowsNoEditor.pak'
INSTALLED = 'Oregon-WindowsNoEditor_KO_P.pak'
PAKS = Path('Oregon/Content/Paks')
STEAM_APP = '1583230'


class GameVersionError(ValueError):
    """Steam pak에서 기대한 파일을 읽거나 검증할 수 없다."""


def steam_roots():
    if os.name == 'nt':
        import winreg

        keys = [
            (winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
            (winreg.HKEY_LOCAL_MACHINE, r'Software\Valve\Steam', 'InstallPath'),
        ]
        for hive, name, value in keys:
            for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
                with suppress(OSError):
                    with winreg.OpenKey(hive, name, 0, winreg.KEY_READ | view) as key:
                        path, _ = winreg.QueryValueEx(key, value)
                    if path:
                        yield Path(path)
    for variable in ('ProgramFiles(x86)', 'ProgramFiles'):
        if os.environ.get(variable):
            yield Path(os.environ[variable]) / 'Steam'


def vdf_pairs(path):
    with suppress(OSError, UnicodeError):
        data = path.read_text(encoding='utf-8-sig')
        pattern = r'^\s*"([^"\r\n]+)"[^\S\r\n]+"((?:\\.|[^"\\\r\n])*)"'
        for key, value in re.findall(pattern, data, re.MULTILINE):
            yield key.lower(), re.sub(r'\\([\\"])', r'\1', value)


def steam_paks():
    libraries = set()
    for root in steam_roots():
        libraries.add(root)
        for key, value in vdf_pairs(root / 'steamapps/libraryfolders.vdf'):
            if (key == 'path' or key.isdigit()) and Path(value).is_absolute():
                libraries.add(Path(value))
    for library in sorted(libraries):
        steamapps = library / 'steamapps'
        appmanifest = steamapps / f'appmanifest_{STEAM_APP}.acf'
        folder = dict(vdf_pairs(appmanifest)).get('installdir')
        if folder and Path(folder).name == folder and folder not in ('.', '..'):
            yield steamapps / 'common' / folder / PAKS
        yield steamapps / 'common/HighOnLife' / PAKS


def find_paks(path, action):
    def has_game(folder):
        return ((folder / ORIGINAL).is_file()
                or action == 'remove' and (folder / INSTALLED).is_file())

    if path is None:
        for folder in steam_paks():
            if has_game(folder):
                return folder
        if not sys.stdin.isatty():
            raise ValueError('Steam 게임 폴더를 찾지 못했습니다. 게임 폴더 경로를 인수로 지정하세요.')
        path = input('Steam에서 「로컬 파일 탐색」으로 연 게임 폴더 경로를 입력하세요.\n> ')

    path = path.strip().strip('"')
    if not path:
        raise ValueError('게임 폴더 경로를 입력해야 합니다.')
    root = Path(path).expanduser().resolve()
    for folder in (root / PAKS, root / 'Content/Paks', root):
        if has_game(folder):
            return folder
    raise ValueError(f'지정한 경로에서 게임 pak을 찾지 못했습니다. {root}')


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def is_expected(data, expected):
    return len(data) == expected['size'] and hashlib.sha256(data).hexdigest() == expected['sha256']


def load_manifest():
    manifest = json.loads((PATCH / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['format'] != 'CTD1' or len(manifest['files']) != manifest.get('count'):
        raise ValueError('지원하지 않는 배포판 manifest입니다.')
    return manifest


def read_originals(pak_path, entries, pak_reader):
    name = pak_path.name
    try:
        pak = pak_reader(pak_path)
        with pak.f:
            if pak.version != 11:
                raise ValueError('pak 형식이 바뀌었습니다.')
            originals = {}
            for name, entry in entries.items():
                if name not in pak.files:
                    raise ValueError('필요한 경로가 없습니다.')
                if pak.entry(pak.files[name])['usize'] != entry['original']['size']:
                    raise ValueError('원본 크기가 다릅니다.')
                data = pak.read_stdlib(name)
                if not is_expected(data, entry['original']):
                    raise ValueError('원본 SHA-256이 다릅니다.')
                originals[name] = data
    except (AssertionError, ValueError, RuntimeError, KeyError, IndexError, struct.error, zlib.error) as error:
        raise GameVersionError(f'게임 버전이 다름. {name} ({error or "pak 읽기 실패"})') from error
    return originals


def verify_pak(path, expected):
    if not path.is_file():
        raise ValueError(f'설치된 패치 pak이 없습니다. {path}')
    if path.stat().st_size != expected['size'] or sha256_file(path) != expected['sha256']:
        raise ValueError('패치 pak의 크기 또는 SHA-256이 일치하지 않습니다.')


def install(folder, originals, manifest, apply_delta, write_pak):
    files = {}
    for name, entry in manifest['files'].items():
        filename = entry['delta']
        if not re.fullmatch(r'\d{3}\.ctd', filename, re.ASCII):
            raise ValueError('차분 파일 이름이 올바르지 않습니다.')
        delta = (PATCH / filename).read_bytes()
        try:
            result = apply_delta(originals.pop(name), delta, entry['result']['size'])
        except (ValueError, lzma.LZMAError) as error:
            raise ValueError(f'차분 파일을 적용할 수 없습니다. {filename} · {name}') from error
        if not is_expected(result, entry['result']):
            raise ValueError(f'차분 결과의 크기 또는 SHA-256이 일치하지 않습니다. {name}')
        files[name] = result
        if len(files) % 100 == 0:
            print(f'차분 적용 {len(files)}/{len(manifest["files"])}', flush=True)

    destination = folder / INSTALLED
    with tempfile.TemporaryDirectory(prefix='.highonlife-ko-', dir=folder) as temporary:
        staged = Path(temporary) / INSTALLED
        write_pak(staged, files)
        verify_pak(staged, manifest['pak'])
        os.replace(staged, destination)
    print(f'설치 완료. {destination}')
    print(f'패치 pak SHA-256 {manifest["pak"]["sha256"]}')


def main():
    if sys.version_info < (3, 8):
        print('Python 3.8 이상이 필요합니다.', file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'check', 'remove'), help='실행할 작업')
    parser.add_argument('path', nargs='?', help='Steam 게임 폴더 또는 Paks 폴더')
    parser.add_argument('--game-dir', help='Steam 게임 폴더 또는 Paks 폴더')
    args = parser.parse_args()
    if args.path is not None and args.game_dir is not None:
        parser.error('게임 폴더 경로는 한 번만 지정하세요.')
    try:
        folder = find_paks(args.game_dir if args.game_dir is not None else args.path, args.action)
        if args.action == 'remove':
            (folder / INSTALLED).unlink(missing_ok=True)
            print(f'제거 확인 완료. {folder / INSTALLED}')
            return 0

        sys.path.insert(0, str(ROOT / 'tools'))
        from delta import apply_delta
        from pak import Pak, write_pak

        manifest = load_manifest()
        originals = read_originals(folder / ORIGINAL, manifest['files'], Pak)
        print(f'원본 pak의 대상 파일 {len(originals)}개를 확인했습니다.')
        if args.action == 'check':
            verify_pak(folder / INSTALLED, manifest['pak'])
            print(f'검사 완료. 패치 pak SHA-256 {manifest["pak"]["sha256"]}')
        else:
            install(folder, originals, manifest, apply_delta, write_pak)
    except (OSError, ValueError, KeyError, EOFError) as error:
        print(f'오류. {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
