import math
import struct
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

BG_TOP = (8, 17, 31, 255)
BG_BOTTOM = (18, 49, 74, 255)
CYAN = (116, 247, 255, 255)
BLUE = (37, 111, 230, 255)
WHITE = (246, 251, 255, 255)
GREEN = (142, 240, 187, 255)


def mix(a, b, t):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(4))


def blend(dst, src):
    sr, sg, sb, sa = src
    dr, dg, db, da = dst
    alpha = sa / 255
    inv = 1 - alpha
    return (
        int(sr * alpha + dr * inv),
        int(sg * alpha + dg * inv),
        int(sb * alpha + db * inv),
        min(255, int(sa + da * inv)),
    )


def set_pixel(pixels, size, x, y, color):
    if 0 <= x < size and 0 <= y < size:
        pixels[y][x] = blend(pixels[y][x], color)


def rounded_tile(pixels, size):
    radius = size * 0.23
    pad = max(1, int(size * 0.035))
    for y in range(size):
        t = y / max(1, size - 1)
        color = mix(BG_TOP, BG_BOTTOM, t)
        for x in range(size):
            left = pad
            right = size - pad - 1
            top = pad
            bottom = size - pad - 1
            dx = max(left + radius - x, 0, x - (right - radius))
            dy = max(top + radius - y, 0, y - (bottom - radius))
            if dx * dx + dy * dy <= radius * radius:
                set_pixel(pixels, size, x, y, color)


def circle(pixels, size, cx, cy, radius, color):
    r2 = radius * radius
    for y in range(max(0, int(cy - radius)), min(size, int(cy + radius + 1))):
        for x in range(max(0, int(cx - radius)), min(size, int(cx + radius + 1))):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                set_pixel(pixels, size, x, y, color)


def arc(pixels, size, cx, cy, radius, thickness, start_deg, end_deg, color):
    outer = radius + thickness / 2
    inner = radius - thickness / 2
    start = math.radians(start_deg)
    end = math.radians(end_deg)
    if end < start:
        end += math.tau
    for y in range(max(0, int(cy - outer)), min(size, int(cy + outer + 1))):
        for x in range(max(0, int(cx - outer)), min(size, int(cx + outer + 1))):
            dist = math.hypot(x - cx, y - cy)
            if not inner <= dist <= outer:
                continue
            angle = math.atan2(y - cy, x - cx)
            if angle < start:
                angle += math.tau
            if start <= angle <= end:
                set_pixel(pixels, size, x, y, color)


def line(pixels, size, x1, y1, x2, y2, thickness, color):
    dx = x2 - x1
    dy = y2 - y1
    denom = dx * dx + dy * dy or 1
    pad = thickness + 1
    for y in range(max(0, int(min(y1, y2) - pad)), min(size, int(max(y1, y2) + pad + 1))):
        for x in range(max(0, int(min(x1, x2) - pad)), min(size, int(max(x1, x2) + pad + 1))):
            t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / denom))
            px = x1 + t * dx
            py = y1 + t * dy
            if (x - px) ** 2 + (y - py) ** 2 <= (thickness / 2) ** 2:
                set_pixel(pixels, size, x, y, color)


def triangle(pixels, size, pts, color):
    (x1, y1), (x2, y2), (x3, y3) = pts
    minx = max(0, int(min(x1, x2, x3)))
    maxx = min(size - 1, int(max(x1, x2, x3)))
    miny = max(0, int(min(y1, y2, y3)))
    maxy = min(size - 1, int(max(y1, y2, y3)))

    def edge(ax, ay, bx, by, px, py):
        return (px - ax) * (by - ay) - (py - ay) * (bx - ax)

    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            a = edge(x1, y1, x2, y2, x, y)
            b = edge(x2, y2, x3, y3, x, y)
            c = edge(x3, y3, x1, y1, x, y)
            if (a >= 0 and b >= 0 and c >= 0) or (a <= 0 and b <= 0 and c <= 0):
                set_pixel(pixels, size, x, y, color)


def render(size):
    pixels = [[(0, 0, 0, 0) for _ in range(size)] for _ in range(size)]
    rounded_tile(pixels, size)
    circle(pixels, size, size * 0.70, size * 0.30, size * 0.26, (37, 111, 230, 70))
    circle(pixels, size, size * 0.78, size * 0.68, size * 0.22, (37, 190, 177, 60))
    arc(pixels, size, size * 0.50, size * 0.52, size * 0.29, max(2, size * 0.06), 138, 330, CYAN)
    arc(pixels, size, size * 0.50, size * 0.52, size * 0.29, max(2, size * 0.06), -42, 150, BLUE)
    triangle(pixels, size, [(size * 0.77, size * 0.46), (size * 0.66, size * 0.38), (size * 0.68, size * 0.54)], CYAN)
    triangle(pixels, size, [(size * 0.23, size * 0.58), (size * 0.34, size * 0.66), (size * 0.32, size * 0.50)], BLUE)
    line(pixels, size, size * 0.37, size * 0.61, size * 0.58, size * 0.38, max(2, size * 0.07), WHITE)
    line(pixels, size, size * 0.50, size * 0.64, size * 0.64, size * 0.64, max(1, size * 0.045), GREEN)
    circle(pixels, size, size * 0.36, size * 0.62, max(2, size * 0.06), WHITE)
    circle(pixels, size, size * 0.36, size * 0.62, max(1, size * 0.025), BG_TOP)
    line(pixels, size, size * 0.55, size * 0.42, size * 0.64, size * 0.42, max(1, size * 0.035), WHITE)
    return pixels


def png_bytes(pixels):
    size = len(pixels)
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for pixel in row:
            raw.extend(pixel)

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    data = b"\\x89PNG\\r\\n\\x1a\\n"
    data += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    data += chunk(b"IEND", b"")
    return data


def ico_dib_bytes(pixels):
    size = len(pixels)
    xor = bytearray()
    for row in reversed(pixels):
        for r, g, b, a in row:
            xor.extend([b, g, r, a])

    mask_stride = ((size + 31) // 32) * 4
    mask = bytes(mask_stride * size)
    header = struct.pack(
        "<IIIHHIIIIII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        len(xor) + len(mask),
        0,
        0,
        0,
        0,
    )
    return header + xor + mask


def main():
    images = []
    for size in [16, 24, 32, 48, 64, 128, 256]:
        pixels = render(size)
        png = png_bytes(pixels)
        (ASSETS / f"CodexSwitch-{size}.png").write_bytes(png)
        images.append((size, ico_dib_bytes(pixels)))
        if size == 256:
            (ASSETS / "CodexSwitch.png").write_bytes(png)

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    body = bytearray()
    for size, data in images:
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                0 if size == 256 else size,
                0 if size == 256 else size,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        body.extend(data)
        offset += len(data)
    (ASSETS / "CodexSwitch.ico").write_bytes(header + entries + body)
    print(ASSETS / "CodexSwitch.ico")


if __name__ == "__main__":
    main()
