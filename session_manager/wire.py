"""Minimal lossless editing of Antigravity's unencrypted protobuf summary map."""

from collections.abc import Callable, Iterator


def varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("无效的整数")
    out = bytearray()
    while value >= 128:
        out.append(128 | (value & 127))
        value >>= 7
    return bytes(out + bytes([value]))


def field(number: int, data: bytes) -> bytes:
    return varint(number * 8 + 2) + varint(len(data)) + data


def fields(buf: bytes) -> Iterator[tuple[int, bytes | None, bytes]]:
    """Field number, delimited payload (if any), exact original encoded bytes."""
    pos = 0

    def read() -> int:
        nonlocal pos
        result = 0
        for shift in range(0, 70, 7):
            if pos == len(buf):
                break
            b = buf[pos]
            pos += 1
            result |= (b & 127) << shift
            if b < 128:
                return result
        raise ValueError("摘要数据长度异常")

    while pos < len(buf):
        start = pos
        tag = read()
        number, kind = divmod(tag, 8)
        payload = None
        if not number:
            raise ValueError("摘要字段异常")
        if kind == 0:
            read()
        elif kind in (1, 5):
            pos += 8 if kind == 1 else 4
        elif kind == 2:
            length = read()
            payload = buf[pos : pos + length]
            pos += length
        else:
            raise ValueError("不支持的摘要格式")
        if pos > len(buf):
            raise ValueError("摘要数据不完整")
        yield number, payload, buf[start:pos]


def get(buf: bytes, number: int) -> bytes:
    matches = [data for n, data, _ in fields(buf) if n == number]
    if len(matches) > 1 or None in matches:
        raise ValueError("发现无法安全改写的摘要字段")
    return matches[0] if matches else b""


def replace(buf: bytes, number: int, data: bytes) -> bytes:
    get(buf, number)
    result = bytearray()
    seen = False
    for n, _, original in fields(buf):
        if n == number:
            result.extend(field(n, data))
            seen = True
        else:
            result.extend(original)
    if not seen:
        result.extend(field(number, data))
    return bytes(result)


def named(summary: bytes, title: str) -> bytes:
    # 1 = display text, 15 = conversation annotations, 15.1 = manual title
    text = title.encode()
    annotations = replace(get(summary, 15), 1, text)
    return replace(replace(summary, 15, annotations), 1, text)


def edit_map(buf: bytes, sid: str, transform: Callable[[bytes], bytes] | None) -> bytes:
    out = bytearray()
    for number, entry, original in fields(buf):
        if number == 1 and entry is not None and get(entry, 1) == sid.encode():
            if transform is not None:
                out.extend(field(1, replace(entry, 2, transform(get(entry, 2)))))
        else:
            out.extend(original)
    return bytes(out)
