"""Kraken decoder for the unencrypted Chained Together pak."""
from struct import unpack_from


def _require(condition, message):
    if not condition:
        raise ValueError(message)


class _MSB:
    """Bounded bit reader for tables and the forward/reverse LZ bitstreams."""

    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.bits = 0
        self.count = 0

    def read(self, count):
        while self.count < count:
            _require(self.pos < len(self.data), 'Truncated Kraken bitstream')
            self.bits = (self.bits << 8) | self.data[self.pos]
            self.pos += 1
            self.count += 8
        self.count -= count
        value = self.bits >> self.count
        self.bits &= (1 << self.count) - 1
        return value

    def unary(self):
        zeros = 0
        while not self.read(1):
            zeros += 1
        return zeros


_REVERSE = bytes(int('{:08b}'.format(n)[::-1], 2) for n in range(256))


def _symbol_runs(bits, count, extra, unary):
    codes = iter(unary)
    symbol = 0
    if extra & 1:
        width = next(codes) + 1
        _require(width <= 8, 'Invalid Kraken alphabet gap')
        symbol = (1 << width) - 1 + bits.read(width)
    symbols = []
    for _ in range(extra // 2):
        width = next(codes)
        _require(width <= 8, 'Invalid Kraken alphabet run')
        length = (1 << width) + bits.read(width)
        _require(symbol + length <= 256 and len(symbols) + length < count,
                 'Invalid Kraken alphabet run')
        symbols.extend(range(symbol, symbol + length))
        width = next(codes) + 1
        _require(width <= 8, 'Invalid Kraken alphabet gap')
        symbol += length + (1 << width) - 1 + bits.read(width)
    _require(len(symbols) < count and symbol + count - len(symbols) <= 256,
             'Invalid Kraken alphabet runs')
    symbols.extend(range(symbol, symbol + count - len(symbols)))
    return symbols


def _rice_alphabet(bits, count, rice):
    extra = 0
    if count != 256:
        range_size = 2 * min(count, 257 - count)
        width = (range_size - 1).bit_length()
        short = (1 << width) - range_size
        extra = bits.read(width - 1)
        if extra >= short:
            extra = (extra << 1) + bits.read(1) - short
    unary = [bits.unary() for _ in range(count + extra)]
    values = [(q << rice) | bits.read(rice) for q in unary[:count]]
    return values, _symbol_runs(bits, count, extra, unary[count:])


def _huffman_table(data):
    # RVA 04c93640 dispatches between the sparse/dense and Rice-coded headers.
    bits = _MSB(data)
    if bits.read(1):
        _require(bits.read(1) == 0, 'Invalid Kraken Huffman header')
        rice = bits.read(2)
        count = bits.read(8) + 1
        _require(count >= 2, 'Invalid Kraken Huffman symbol count')
        values, symbols = _rice_alphabet(bits, count, rice)
        average = 30
        alphabet = []
        for symbol, value in zip(symbols, values):
            delta = (value >> 1) ^ -(value & 1)
            length = delta + (average >> 2) + 1
            average = (average + delta) & 255
            alphabet.append((length, symbol))
    else:
        if bits.read(1):
            raise ValueError('Unsupported Kraken dense Huffman header')
        count = bits.read(8)
        if count == 1:
            return bits.read(8), bits.pos
        _require(count >= 2, 'Invalid Kraken Huffman symbol count')
        width = bits.read(3)
        _require(width <= 4, 'Invalid Kraken Huffman length width')
        alphabet = []
        for _ in range(count):
            symbol = bits.read(8)
            alphabet.append((bits.read(width) + 1, symbol))

    table = [0] * 2048
    position = 0
    _require(len({symbol for _, symbol in alphabet}) == len(alphabet),
             'Duplicate Kraken Huffman symbol')
    for length, symbol in sorted(alphabet, key=lambda entry: entry[0]):
        _require(1 <= length <= 11, 'Invalid Kraken Huffman code length')
        step = 1 << (11 - length)
        _require(position % step == 0 and position + step <= 2048,
                 'Invalid Kraken Huffman code space')
        code = position // step
        reversed_code = ((_REVERSE[code & 255] << 8) | _REVERSE[code >> 8]) >> (16 - length)
        table[reversed_code::1 << length] = [(symbol << 4) | length] * step
        position += step
    _require(position == 2048, 'Incomplete Kraken Huffman code space')
    return table, bits.pos


def _huffman_three(data, size, table):
    _require(len(data) >= 2, 'Truncated Kraken Huffman streams')
    split = unpack_from('<H', data)[0] + 2
    _require(split <= len(data), 'Invalid Kraken Huffman split')
    out = bytearray(size)
    # The first and third streams advance. The second starts at the end.
    for lane, start, stop, stride in (
        (0, 2, split, 1),
        (1, len(data) - 1, split - 1, -1),
        (2, split, len(data), 1),
    ):
        cursor = start
        buffer = count = 0
        for index in range(lane, size, 3):
            while count < 11 and cursor != stop:
                buffer |= data[cursor] << count
                cursor += stride
                count += 8
            entry = table[buffer & 2047]
            width = entry & 15
            if width > count:
                raise ValueError('Truncated Kraken Huffman stream')
            out[index] = entry >> 4
            buffer >>= width
            count -= width
        used = abs(cursor - start) - count // 8
        if lane == 0:
            _require(used == split - 2, 'Unconsumed Kraken Huffman stream')
        elif lane == 1:
            reverse_used = used
        else:
            _require(used + reverse_used == len(data) - split,
                     'Unconsumed Kraken Huffman streams')
    return out


def _huffman(data, size, six_streams):
    table, start = _huffman_table(data)
    if isinstance(table, int):
        _require(start == len(data), 'Trailing Kraken Huffman data')
        return bytes((table,)) * size
    if six_streams:
        _require(start + 3 <= len(data), 'Truncated Kraken Huffman split')
        middle = start + 3 + int.from_bytes(data[start:start + 3], 'little')
        _require(middle <= len(data), 'Invalid Kraken Huffman split')
        half = (size + 1) // 2
        return (_huffman_three(data[start + 3:middle], half, table)
                + _huffman_three(data[middle:], size - half, table))
    return _huffman_three(data[start:], size, table)


def _rle(data, size, depth):
    _require(data, 'Truncated Kraken RLE')
    if len(data) == 1:
        return data * size
    if data[0]:
        prefix, end = _array(data, 0, size * 2 + 256, depth)
        data = bytes(prefix) + data[end:]
        front = 0
    else:
        front = 1
    back = len(data)
    repeated = b'\0'
    out = bytearray()
    while front < back:
        command = data[back - 1]
        back -= 1
        if command == 0 or command >= 0x30:
            copy = 15 - (command & 15)
            run = command >> 4
        elif command == 1:
            repeated = data[front:front + 1]
            front += 1
            _require(front <= back, 'Truncated Kraken RLE value')
            continue
        else:
            _require(front < back, 'Truncated Kraken RLE command')
            back -= 1
            word = command * 256 + data[back]
            if command >= 0x10:
                copy = word & 63
                run = (word - 0x1000) >> 6
            elif command >= 9:
                copy, run = 0, (word - 0x8ff) << 7
            else:
                copy, run = (word - 0x1ff) << 6, 0
        _require(front + copy <= back and len(out) + copy + run <= size,
                 'Kraken RLE exceeds its bounds')
        out.extend(data[front:front + copy])
        front += copy
        out.extend(repeated * run)
    _require(len(out) == size, 'Incorrect Kraken RLE size')
    return out


def _array(data, start, limit, depth=0):
    _require(depth < 24 and start + 2 <= len(data), 'Invalid Kraken array')
    first = data[start]
    kind = (first >> 4) & 7
    _require(kind <= 5, 'Unsupported Kraken entropy array type {}'.format(kind))
    if first & 128:
        width = 3 if kind else 2
        _require(start + width <= len(data), 'Truncated Kraken array header')
        header = int.from_bytes(data[start:start + width], 'big')
        if kind:
            packed = header & 1023
            size = packed + 1 + ((header >> 10) & 1023)
        else:
            packed = size = header & 4095
    else:
        width = 5 if kind else 3
        _require(start + width <= len(data), 'Truncated Kraken array header')
        header = int.from_bytes(data[start:start + width], 'big')
        packed = header & 0x3ffff
        if kind:
            size = ((header >> 18) & 0x3ffff) + 1
            _require(packed < size, 'Invalid Kraken compressed array length')
        else:
            _require(header == packed, 'Invalid Kraken stored array header')
            size = packed
    end = start + width + packed
    _require(size <= limit and end <= len(data), 'Kraken array exceeds its bounds')
    payload = data[start + width:end]
    if kind == 0:
        return payload, end
    if kind == 1:
        return _tans(payload, size), end
    if kind in (2, 4):
        return _huffman(payload, size, kind == 4), end
    if kind == 3:
        return _rle(payload, size, depth + 1), end
    return _multiarray(payload, size, depth + 1), end


def _multiarray(data, size, depth):
    _require(data and (data[0] & 127) >= 2, 'Invalid Kraken multi-array header')
    _require(data[0] < 128, 'Unsupported Kraken indexed multi-array')
    out = bytearray()
    position = 1
    for _ in range(data[0]):
        chunk, position = _array(data, position, size - len(out), depth)
        out.extend(chunk)
    _require(len(out) == size and position == len(data), 'Incorrect Kraken multi-array size')
    return out


def _quantum(data, out, size):
    _require(len(data) >= 3, 'Truncated Kraken chunk')
    header = int.from_bytes(data[:3], 'big')
    if header & 0x800000:
        mode = (header >> 19) & 15
        length = header & 0x7ffff
        _require(length + 3 == len(data), 'Incorrect Kraken chunk size')
        if length == size and mode == 0:
            out.extend(data[3:])
        else:
            _lz(data[3:], out, size, mode)
    else:
        decoded, end = _array(data, 0, size)
        _require(len(decoded) == size and end == len(data), 'Incorrect Kraken entropy chunk size')
        out.extend(decoded)


def decompress(data: bytes, raw_size: int) -> bytes:
    """Decode one independent Oodle stream from the pak."""
    _require(raw_size >= 0, 'Invalid Kraken output size')
    out = bytearray()
    position = 0
    while len(out) < raw_size:
        _require(position + 2 <= len(data), 'Truncated Kraken stream header')
        flags, compressor = data[position:position + 2]
        _require(flags in (0x8c, 0xcc) and compressor == 6,
                 'Unsupported Oodle stream header')
        position += 2
        size = min(0x40000, raw_size - len(out))
        if flags & 0x40:
            _require(position + size <= len(data), 'Truncated stored Kraken block')
            out.extend(data[position:position + size])
            position += size
            continue
        _require(position + 3 <= len(data), 'Truncated Kraken quantum header')
        header = int.from_bytes(data[position:position + 3], 'big')
        position += 3
        length = (header & 0x3ffff) + 1
        if header == 0x7ffff:
            _require(position < len(data), 'Truncated constant Kraken block')
            out.extend(data[position:position + 1] * size)
            position += 1
        else:
            _require(header < 0x3ffff and length <= size and position + length <= len(data),
                     'Unsupported or truncated Kraken quantum')
            if length == size:
                out.extend(data[position:position + length])
            else:
                _require(size <= 0x20000, 'Unsupported multi-chunk Kraken quantum')
                _quantum(data[position:position + length], out, size)
            position += length
    _require(position == len(data), 'Trailing Kraken stream data')
    return bytes(out)

def _lz(data, out, size, mode):
    _require(mode in (0, 1) and len(data) >= 8, 'Invalid Kraken LZ chunk')
    target = len(out) + size
    position = 0
    if not out:
        out.extend(data[:8])
        position = 8

    _require(position < len(data) and data[position] < 128,
             'Unsupported Kraken separate excess stream')

    literals, position = _array(data, position, size)
    commands, position = _array(data, position, size)
    _require(position < len(data), 'Truncated Kraken offsets')
    divisor = 0
    if data[position] & 128:
        divisor = data[position] - 127
        position += 1
    offset_codes, position = _array(data, position, len(commands))
    remainders = None
    if divisor > 1:
        remainders, position = _array(data, position, len(offset_codes))
        _require(len(remainders) == len(offset_codes), 'Invalid Kraken offset remainders')
    length_codes, position = _array(data, position, size // 4)
    offsets, lengths = _lz_numbers(data[position:], offset_codes, divisor,
                                   remainders, length_codes)
    _lz_copy(out, target, mode, literals, commands, offsets, lengths)


def _lz_numbers(data, codes, divisor, remainders, length_codes):
    forward = _MSB(data)
    backward = _MSB(data[::-1])
    readers = (forward, backward)
    zeros = backward.unary()
    _require(zeros <= 18, 'Invalid Kraken excess count')
    count = (1 << zeros) - 1 + backward.read(zeros)
    offsets = []
    for index, code in enumerate(codes):
        reader = readers[index & 1]
        if divisor:
            width = code >> 3
            offset = (((8 | (code & 7)) << width) | reader.read(width)) - 8
            if divisor > 1:
                offset = offset * divisor + remainders[index]
        elif code < 240:
            width = (code >> 4) + 4
            offset = (((16 << width) | (reader.read(width) << 4)) - 248
                      + (code & 15))
        else:
            width = code - 224
            offset = 0x7eff00 + (1 << width) + reader.read(width)
        offsets.append(offset)
    lengths = []
    index = 0
    for code in length_codes:
        length = code + 3
        if code == 255 and count:
            _require(index < count, 'Missing Kraken excess value')
            reader = readers[index & 1]
            zeros = reader.unary()
            _require(zeros <= 12, 'Invalid Kraken excess value')
            length += ((1 << zeros) | reader.read(zeros)) * 64 + reader.read(6) - 64
            index += 1
        lengths.append(length)
    _require(index == count and forward.pos + backward.pos == len(data),
             'Unconsumed Kraken LZ bits')
    return offsets, lengths


def _lz_copy(out, target, mode, literals, commands, offsets, lengths):
    recent = [8, 8, 8]
    literal_pos = offset_pos = length_pos = 0
    # RVA 04c26500 and 04c26ae0 use the same command layout. Mode 0
    # reconstructs literals by adding the byte at the previous match offset.
    for command in commands:
        copy = command & 3
        if copy == 3:
            _require(length_pos < len(lengths), 'Missing Kraken literal count')
            copy = lengths[length_pos]
            length_pos += 1
        if copy:
            literal_pos = _copy_literals(out, target, mode, literals,
                                         literal_pos, copy, recent[0])
        selector = command >> 6
        if selector == 3:
            _require(offset_pos < len(offsets), 'Missing Kraken match offset')
            offset = offsets[offset_pos]
            offset_pos += 1
            recent = [offset, recent[0], recent[1]]
        else:
            offset = recent.pop(selector)
            recent.insert(0, offset)
        match = (command >> 2) & 15
        if match == 15:
            _require(length_pos < len(lengths), 'Missing Kraken match count')
            match = lengths[length_pos] + 14
            length_pos += 1
        else:
            match += 2
        start = len(out)
        _require(0 < offset <= start and start + match <= target, 'Invalid Kraken match')
        source = start - offset
        if match <= offset:
            out.extend(out[source:source + match])
        else:
            repeats, tail = divmod(match, offset)
            out.extend(out[source:start] * repeats + out[source:source + tail])
    literal_pos = _copy_literals(out, target, mode, literals, literal_pos,
                                 target - len(out), recent[0])
    _require(offset_pos == len(offsets) and length_pos == len(lengths)
             and literal_pos == len(literals),
             'Unconsumed Kraken command streams')


def _copy_literals(out, target, mode, literals, position, count, offset):
    end = position + count
    _require(end <= len(literals) and len(out) + count <= target,
             'Invalid Kraken literal run')
    if mode == 1:
        out.extend(literals[position:end])
    elif count:
        _require(0 < offset <= len(out), 'Invalid Kraken literal offset')
        for literal in literals[position:end]:
            out.append((literal + out[-offset]) & 255)
    return end

def _tans_weights(bits, table_bits):
    if bits.read(1):
        rice = bits.read(3)
        count = bits.read(8) + 1
        _require(count >= 2, 'Invalid Kraken tANS symbol count')
        values, symbols = _rice_alphabet(bits, count, 0)
        average = 6
        weights = []
        for symbol, unary in zip(symbols, values):
            width = unary + rice
            _require(width <= 15, 'Invalid Kraken tANS weight width')
            value = (1 << width) + bits.read(width) - (1 << rice)
            prediction = average >> 2
            if value <= 2 * prediction:
                value = prediction + ((value >> 1) ^ -(value & 1))
            average += min(value, 2 * prediction) - prediction
            weights.append((symbol, value + 1))
        return weights

    count = bits.read(3) + 1
    width = bits.read(table_bits.bit_length())
    _require(0 < width <= table_bits, 'Invalid Kraken sparse tANS weight width')
    weight = 0
    weights = []
    for _ in range(count):
        symbol = bits.read(8)
        weight += bits.read(width)
        _require(weight > 0, 'Invalid Kraken sparse tANS weight')
        weights.append((symbol, weight))
    weights.append((bits.read(8), (1 << table_bits) - sum(w for _, w in weights)))
    return sorted(weights)


def _tans_table(weights, table_bits):
    size = 1 << table_bits
    _require(len({symbol for symbol, _ in weights}) == len(weights)
             and all(weight >= 1 for _, weight in weights)
             and sum(weight for _, weight in weights) == size,
             'Invalid Kraken tANS distribution')

    # Symbols of weight one occupy the end of the state table. The others
    # are distributed over four consecutive lanes in cyclic proportions.
    singles = [symbol for symbol, weight in weights if weight == 1]
    normal_size = size - len(singles)
    lanes = [[] for _ in range(4)]
    cumulative = 0
    for symbol, weight in weights:
        if weight == 1:
            continue
        state = weight
        for lane, entries in enumerate(lanes):
            count = (weight + ((cumulative - lane - 1) & 3)) >> 2
            for _ in range(count):
                width = table_bits - (state.bit_length() - 1)
                entries.append((symbol, width, (state << width) & (size - 1)))
                state += 1
        cumulative += weight
    table = [entry for lane in lanes for entry in lane]
    _require(len(table) == normal_size, 'Invalid Kraken tANS state table')
    table.extend((symbol, table_bits, 0) for symbol in singles)
    return table


def _tans(data, size):
    # RVA 04c959c0 uses five states and two opposing LSB-first streams.
    _require(len(data) >= 8 and size >= 5, 'Truncated Kraken tANS array')
    bits = _MSB(data)
    _require(bits.read(1) == 0, 'Invalid Kraken tANS header')
    table_bits = bits.read(2) + 8
    table = _tans_table(_tans_weights(bits, table_bits), table_bits)

    streams = (data[bits.pos:], data[bits.pos:][::-1])
    positions = [0, 0]
    buffers = [0, 0]
    available = [0, 0]

    def read(lane, width):
        count = available[lane]
        buffer = buffers[lane]
        position = positions[lane]
        stream = streams[lane]
        while count < width:
            if position == len(stream):
                raise ValueError('Truncated Kraken tANS stream')
            buffer |= stream[position] << count
            position += 1
            count += 8
        positions[lane] = position
        available[lane] = count - width
        buffers[lane] = buffer >> width
        return buffer & ((1 << width) - 1)

    states = [read(i & 1, table_bits) for i in range(5)]
    out = bytearray(size)
    for index in range(size - 5):
        state = index % 5
        symbol, width, base = table[states[state]]
        out[index] = symbol
        states[state] = base + read((index // 5) & 1, width)
    _require(sum(positions) == len(streams[0]) and all(state < 256 for state in states),
             'Invalid Kraken tANS final state')
    out[-5:] = bytes(states)
    return out
