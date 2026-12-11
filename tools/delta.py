"""CTD1 차분을 적용한다. 모든 정수는 리틀 엔디언 uint32다."""
import lzma
from struct import Struct


MAGIC = b'CTD1'
COPY = Struct('<BII')  # 0, 원본 오프셋, 복사 길이
INSERT = Struct('<BI')  # 1, 삽입 길이, 이어서 리터럴 바이트


def apply_delta(original, compressed, result_size):
    # 각 명령은 최소 1바이트를 출력하고 최대 9바이트를 사용한다.
    limit = len(MAGIC) + COPY.size * result_size
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 << 20)
    commands = decoder.decompress(compressed, max_length=limit + 1)
    if (len(commands) > limit or not decoder.eof or decoder.unused_data
            or not commands.startswith(MAGIC)):
        raise ValueError('차분 헤더 또는 압축 스트림이 올바르지 않습니다.')

    data = memoryview(commands)
    source = memoryview(original)
    result = bytearray()
    pos = len(MAGIC)
    while pos < len(data):
        kind = data[pos]
        if kind == 0 and pos + COPY.size <= len(data):
            _, offset, size = COPY.unpack_from(data, pos)
            pos += COPY.size
            chunk = source[offset:offset + size]
        elif kind == 1 and pos + INSERT.size <= len(data):
            _, size = INSERT.unpack_from(data, pos)
            pos += INSERT.size
            chunk = data[pos:pos + size]
            pos += size
        else:
            raise ValueError('알 수 없거나 잘린 차분 명령입니다.')
        if not size or len(chunk) != size or len(result) + size > result_size:
            raise ValueError('차분 명령이 데이터 범위를 벗어났습니다.')
        result.extend(chunk)
    if len(result) != result_size:
        raise ValueError('차분 적용 결과 크기가 일치하지 않습니다.')
    return bytes(result)
