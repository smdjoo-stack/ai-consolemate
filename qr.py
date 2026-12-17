"""아주 작은 QR 코드 만들기 (외부 서비스·추가 설치 없음). 짧은 주소(주소창에 넣는 글) 전용.

바이트 모드, 오류정정 M, 버전 1~6 (최대 106글자). 결과는 SVG 글자로 돌려줍니다.
"""

# 버전: (데이터 코드워드 수, 블록당 오류정정 코드워드 수, 블록 수, 정렬 무늬 위치)
_V = {1: (16, 10, 1, []), 2: (28, 16, 1, [6, 18]), 3: (44, 26, 1, [6, 22]), 4: (64, 18, 2, [6, 26]),
      5: (86, 24, 2, [6, 30]), 6: (108, 16, 4, [6, 34])}

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs(data, n):
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            nxt[j + 1] ^= _mul(c, _EXP[i])
        gen = nxt
    rem = [0] * n
    for b in data:
        f = b ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(n):
            rem[i] ^= _mul(gen[i + 1], f)
    return rem


def _codewords(raw, ver):
    dcw, ecn, blocks, _ = _V[ver]
    bits = "0100" + format(len(raw), "08b") + "".join(format(b, "08b") for b in raw)
    bits += "0" * min(4, dcw * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = 0
    while len(data) < dcw:
        data.append(0xEC if pad % 2 == 0 else 0x11)
        pad += 1
    per = dcw // blocks
    dblocks = [data[i * per:(i + 1) * per] for i in range(blocks)]
    eblocks = [_rs(b, ecn) for b in dblocks]
    out = []
    for i in range(per):
        for b in dblocks:
            out.append(b[i])
    for i in range(ecn):
        for b in eblocks:
            out.append(b[i])
    return out


def _format_bits(mask):
    d = (0b00 << 3) | mask          # 오류정정 M = 00
    r = d << 10
    for i in range(14, 9, -1):
        if r >> i & 1:
            r ^= 0x537 << (i - 10)
    return ((d << 10) | r) ^ 0x5412


def _build(raw, ver):
    n = 17 + 4 * ver
    m = [[None] * n for _ in range(n)]

    def put(r, c, v):
        if 0 <= r < n and 0 <= c < n:
            m[r][c] = v

    def finder(r0, c0):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                inside = 0 <= dr <= 6 and 0 <= dc <= 6
                dark = inside and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                put(r0 + dr, c0 + dc, dark)
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    for i in range(8, n - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    pos = _V[ver][3]
    for r in pos:
        for c in pos:
            if m[r][c] is not None:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)
    put(n - 8, 8, True)                  # 항상 검은 칸
    reserved = [[m[r][c] is not None for c in range(n)] for r in range(n)]
    for i in range(9):                   # 형식 정보 자리
        for r, c in ((8, i), (i, 8)):
            if not reserved[r][c]:
                reserved[r][c] = True
                m[r][c] = False
    for i in range(8):
        for r, c in ((8, n - 1 - i), (n - 1 - i, 8)):
            if not reserved[r][c]:
                reserved[r][c] = True
                m[r][c] = False

    cw = _codewords(raw, ver)
    bits = [(b >> (7 - i)) & 1 for b in cw for i in range(8)] + [0] * (0 if ver == 1 else 7)
    k = 0
    c = n - 1
    up = True
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for cc in (c, c - 1):
                if not reserved[r][cc]:
                    m[r][cc] = bool(bits[k]) if k < len(bits) else False
                    k += 1
        up = not up
        c -= 2
    return m, reserved


_MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
          lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
          lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
          lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]


def _penalty(g):
    n = len(g)
    p = 0
    for rows in (g, [list(x) for x in zip(*g)]):
        for line in rows:
            run = 1
            for i in range(1, n):
                if line[i] == line[i - 1]:
                    run += 1
                    if run == 5:
                        p += 3
                    elif run > 5:
                        p += 1
                else:
                    run = 1
            s = "".join("1" if v else "0" for v in line)
            p += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if g[r][c] == g[r][c + 1] == g[r + 1][c] == g[r + 1][c + 1]:
                p += 3
    dark = sum(v for row in g for v in row)
    p += 10 * (abs(dark * 100 // (n * n) - 50) // 5)
    return p


def matrix(text):
    raw = text.encode("utf-8")
    ver = next((v for v in _V if len(raw) <= _V[v][0] - 2), None)
    if ver is None:
        raise ValueError("주소가 너무 깁니다.")
    base, reserved = _build(raw, ver)
    n = len(base)
    best = None
    for mk in range(8):
        g = [row[:] for row in base]
        for r in range(n):
            for c in range(n):
                if not reserved[r][c] and _MASKS[mk](r, c):
                    g[r][c] = not g[r][c]
        f = _format_bits(mk)
        for i in range(15):
            bit = bool(f >> i & 1)
            if i < 6:
                g[i][8] = bit
            elif i == 6:
                g[7][8] = bit
            elif i == 7:
                g[8][8] = bit
            elif i == 8:
                g[8][7] = bit
            else:
                g[8][14 - i] = bit
            if i < 8:
                g[8][n - 1 - i] = bit
            else:
                g[n - 15 + i][8] = bit
        g[n - 8][8] = True
        sc = _penalty(g)
        if best is None or sc < best[0]:
            best = (sc, g)
    return best[1]


def svg(text, scale=6, quiet=4):
    g = matrix(text)
    n = len(g)
    size = (n + quiet * 2) * scale
    cells = "".join(f'<rect x="{(c + quiet) * scale}" y="{(r + quiet) * scale}" width="{scale}" height="{scale}"/>'
                    for r in range(n) for c in range(n) if g[r][c])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
            f'shape-rendering="crispEdges"><rect width="{size}" height="{size}" fill="#fff"/>'
            f'<g fill="#000">{cells}</g></svg>')
