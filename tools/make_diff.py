"""원본과 완성 pak으로부터 배포용 patch 폴더를 만든다."""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from delta import COPY, INSERT, MAGIC, apply_delta
from pak import Pak, write_pak


ANCHOR_SIZE = 8
ANCHOR_STRIDE = 4
MAX_CANDIDATES = 8


def extend_match(source, target, offset, pos):
    """일치 길이를 찾아 복사한다. 긴 구간은 블록 단위로 비교한다."""
    limit = min(len(source) - offset, len(target) - pos)
    size = ANCHOR_SIZE
    while size + 256 <= limit:
        if source[offset + size:offset + size + 256] != target[pos + size:pos + size + 256]:
            break
        size += 256
    while size < limit and source[offset + size] == target[pos + size]:
        size += 1
    return size


def make_commands(source, target):
    commands = bytearray(MAGIC)
    if source == target:
        if source:
            commands.extend(COPY.pack(0, 0, len(source)))
        return commands

    anchors = {}
    for offset in range(0, len(source) - ANCHOR_SIZE + 1, ANCHOR_STRIDE):
        key = source[offset:offset + ANCHOR_SIZE]
        offsets = anchors.setdefault(key, [])
        if len(offsets) < MAX_CANDIDATES:
            offsets.append(offset)

    pos = start = 0
    preferred_shift = 0
    while pos + ANCHOR_SIZE <= len(target):
        key = target[pos:pos + ANCHOR_SIZE]
        preferred = pos + preferred_shift
        if preferred >= 0 and source[preferred:preferred + ANCHOR_SIZE] == key:
            candidates = (preferred, *anchors.get(key, ()))
        else:
            candidates = anchors.get(key, ())
        limit = len(target) - pos
        best = 0
        for offset in candidates:
            if len(source) - offset <= best:
                continue
            if best >= ANCHOR_SIZE and source[offset + best] != target[pos + best]:
                continue
            size = extend_match(source, target, offset, pos)
            if size > best:
                best_offset, best = offset, size
                if best == limit:
                    break
        if not best:
            pos += 1
            continue

        preferred_shift = best_offset - pos
        while pos > start and best_offset and target[pos - 1] == source[best_offset - 1]:
            pos -= 1
            best_offset -= 1
            best += 1
        if pos > start:
            commands.extend(INSERT.pack(1, pos - start))
            commands.extend(target[start:pos])
        commands.extend(COPY.pack(0, best_offset, best))
        pos += best
        start = pos
    if start < len(target):
        commands.extend(INSERT.pack(1, len(target) - start))
        commands.extend(target[start:])
    return commands


def edge_commands(source, target):
    """큰 파일에서 앞뒤 공통 구간만 복사하는 빠른 경로. 중간 변경분이 작을 때만 쓴다."""
    if len(source) < (256 << 10):
        return None
    limit = min(len(source), len(target))
    head = 0
    while head + 65536 <= limit and source[head:head + 65536] == target[head:head + 65536]:
        head += 65536
    while head < limit and source[head] == target[head]:
        head += 1
    tail = 0
    while (tail + 65536 <= limit - head
           and source[len(source) - tail - 65536:len(source) - tail] == target[len(target) - tail - 65536:len(target) - tail]):
        tail += 65536
    while tail < limit - head and source[-1 - tail] == target[-1 - tail]:
        tail += 1
    if len(target) - head - tail > (1 << 20):
        return None
    commands = bytearray(MAGIC)
    if head:
        commands.extend(COPY.pack(0, 0, head))
    middle = target[head:len(target) - tail]
    if middle:
        commands.extend(INSERT.pack(1, len(middle)))
        commands.extend(middle)
    if tail:
        commands.extend(COPY.pack(0, len(source) - tail, tail))
    return commands


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def describe(data):
    return {'size': len(data), 'sha256': sha256(data)}


def build(original, reference, output):
    if output.exists():
        raise ValueError(f'출력 경로가 이미 있습니다: {output}')
    reference_bytes = reference.read_bytes()
    manifest = {'format': 'CTD1', 'pak': describe(reference_bytes), 'files': {}}
    source = Pak(original)
    with source.f:
        expected = Pak(reference)
        with expected.f:
            if expected.version != 11:
                raise ValueError('정답 pak은 v11이어야 합니다.')
            missing = sorted(expected.files.keys() - source.files.keys())
            if missing:
                raise ValueError('원본 경로가 없습니다. 통째 삽입을 중단합니다.\n' + '\n'.join(missing))
            files = {}
            patches = {}
            for index, name in enumerate(sorted(expected.files), 1):
                before = source.read_stdlib(name)
                after = expected.read(name)
                commands = edge_commands(before, after) or make_commands(before, after)
                patch = lzma.compress(commands, format=lzma.FORMAT_XZ, preset=6)
                if apply_delta(before, patch, len(after)) != after:
                    raise ValueError(f'차분 재현 실패: {name}')
                filename = f'{index:03d}.ctd'
                patches[filename] = patch
                files[name] = after
                manifest['files'][name] = {
                    'original': describe(before),
                    'result': describe(after),
                    'delta': filename,
                }
                print(f'{filename}  {len(before):,} → {len(after):,} 바이트  {name}', flush=True)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        temporary = Path(temporary)
        pak = temporary / 'verify.pak'
        write_pak(pak, files)
        if pak.read_bytes() != reference_bytes:
            raise ValueError('재구성한 pak이 정답 pak과 바이트 단위로 일치하지 않습니다.')
        manifest['count'] = len(manifest['files'])
        staging = temporary / 'patch'
        staging.mkdir()
        for name, data in patches.items():
            (staging / name).write_bytes(data)
        with (staging / 'manifest.json').open('w', encoding='utf-8', newline='\n') as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        staging.rename(output)
    print('최종 pak SHA-256', manifest['pak']['sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path, help='Steam 원본 pak')
    parser.add_argument('reference', type=Path, help='완성된 한글패치 pak')
    parser.add_argument('output', type=Path, help='새로 만들 patch 폴더')
    args = parser.parse_args()
    try:
        build(args.original, args.reference, args.output)
    except (OSError, ValueError, RuntimeError, lzma.LZMAError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
