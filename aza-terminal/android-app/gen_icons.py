#!/usr/bin/env python3
"""Generate crisp anti-aliased Android launcher PNGs from Zoe · AZA emblem."""

import math
import pathlib
import struct
import zlib

DENSITIES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}

SPARKLE_POLY = [
    (348.0, 106.0),
    (354.0, 128.0),
    (376.0, 134.0),
    (354.0, 140.0),
    (348.0, 162.0),
    (342.0, 140.0),
    (320.0, 134.0),
    (342.0, 128.0),
]


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[float, float, float]:
    t = clamp(t)
    return (
        lerp(c1[0], c2[0], t),
        lerp(c1[1], c2[1], t),
        lerp(c1[2], c2[2], t),
    )


def tri_gradient(t: float) -> tuple[float, float, float]:
    t = clamp(t)
    c_cyan = (0x22, 0xD3, 0xEE)
    c_violet = (0xC0, 0x84, 0xFC)
    c_emerald = (0x34, 0xD3, 0x99)
    if t <= 0.5:
        return lerp_rgb(c_cyan, c_violet, t * 2.0)
    return lerp_rgb(c_violet, c_emerald, (t - 0.5) * 2.0)


def orb_gradient(t: float) -> tuple[float, float, float]:
    t = clamp(t)
    c0 = (0xF5, 0xD0, 0xFE)
    c1 = (0xC0, 0x84, 0xFC)
    c2 = (0x6B, 0x21, 0xA8)
    if t <= 0.55:
        return lerp_rgb(c0, c1, t / 0.55)
    return lerp_rgb(c1, c2, (t - 0.55) / 0.45)


def sd_round_rect(px: float, py: float, cx: float, cy: float, half_w: float, half_h: float, r: float) -> float:
    dx = abs(px - cx) - (half_w - r)
    dy = abs(py - cy) - (half_h - r)
    ax = max(dx, 0.0)
    ay = max(dy, 0.0)
    return math.hypot(ax, ay) + min(max(dx, dy), 0.0) - r


def dist_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    vx = x2 - x1
    vy = y2 - y1
    wx = px - x1
    wy = py - y1
    len_sq = vx * vx + vy * vy
    if len_sq <= 1e-12:
        return math.hypot(wx, wy)
    t = clamp((wx * vx + wy * vy) / len_sq)
    proj_x = x1 + t * vx
    proj_y = y1 + t * vy
    return math.hypot(px - proj_x, py - proj_y)


def point_in_poly_dist(px: float, py: float, poly: list[tuple[float, float]]) -> float:
    inside = False
    min_d = 1e9
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        d = dist_segment(px, py, x1, y1, x2, y2)
        if d < min_d:
            min_d = d
        if ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / (y2 - y1 + 1e-12) + x1):
            inside = not inside
    return -min_d if inside else min_d


def blend_over(
    dst_r: float, dst_g: float, dst_b: float, dst_a: float,
    src_r: float, src_g: float, src_b: float, src_a: float,
) -> tuple[float, float, float, float]:
    if src_a <= 0.0:
        return dst_r, dst_g, dst_b, dst_a
    out_a = src_a + dst_a * (1.0 - src_a)
    if out_a <= 1e-9:
        return 0.0, 0.0, 0.0, 0.0
    out_r = (src_r * src_a + dst_r * dst_a * (1.0 - src_a)) / out_a
    out_g = (src_g * src_a + dst_g * dst_a * (1.0 - src_a)) / out_a
    out_b = (src_b * src_a + dst_b * dst_a * (1.0 - src_a)) / out_a
    return out_r, out_g, out_b, out_a


def sample_svg(x: float, y: float, aa: float) -> tuple[float, float, float, float]:
    # Background rounded rect: [0, 512], rx=112
    d_bg = sd_round_rect(x, y, 256.0, 256.0, 256.0, 256.0, 112.0)
    bg_alpha = clamp(0.5 - d_bg / aa)
    if bg_alpha <= 0.0:
        return 0.0, 0.0, 0.0, 0.0

    t_diag = clamp((x + y) / 1024.0)
    r, g, b = lerp_rgb((0x0B, 0x12, 0x20), (0x05, 0x07, 0x0C), t_diag)
    a = bg_alpha

    # Outer gradient border: rect x=28, y=28, w=456, h=456, rx=92, stroke-width=14, opacity=0.88
    d_border_rect = sd_round_rect(x, y, 256.0, 256.0, 228.0, 228.0, 92.0)
    d_border = abs(d_border_rect) - 7.0
    border_cov = clamp(0.5 - d_border / aa) * 0.88 * bg_alpha
    if border_cov > 0.0:
        t_tri = clamp(((x - 28.0) + (y - 28.0)) / 912.0)
        br, bg_c, bb = tri_gradient(t_tri)
        r, g, b, a = blend_over(r, g, b, a, br, bg_c, bb, border_cov)

    # Cyan chevron: M118 178 L212 256 L118 334, stroke-width=32
    d_chev = min(
        dist_segment(x, y, 118.0, 178.0, 212.0, 256.0),
        dist_segment(x, y, 212.0, 256.0, 118.0, 334.0),
    ) - 16.0
    chev_cov = clamp(0.5 - d_chev / aa) * bg_alpha
    if chev_cov > 0.0:
        r, g, b, a = blend_over(r, g, b, a, 0x22, 0xD3, 0xEE, chev_cov)

    # Emerald underscore: (242, 334) -> (378, 334), stroke-width=32
    d_line = dist_segment(x, y, 242.0, 334.0, 378.0, 334.0) - 16.0
    line_cov = clamp(0.5 - d_line / aa) * bg_alpha
    if line_cov > 0.0:
        r, g, b, a = blend_over(r, g, b, a, 0x34, 0xD3, 0x99, line_cov)

    # Dashed violet halo: cx=348, cy=186, r=64, stroke-width=7, opacity=0.42, dasharray="14 10"
    hx = x - 348.0
    hy = y - 186.0
    h_dist = math.hypot(hx, hy)
    d_halo = abs(h_dist - 64.0) - 3.5
    halo_rad_cov = clamp(0.5 - d_halo / aa)
    if halo_rad_cov > 0.0:
        theta = math.atan2(hy, hx)
        if theta < 0.0:
            theta += 2.0 * math.pi
        arc = theta * 64.0
        phase = arc % 24.0
        # Soft anti-aliasing on dash ends
        d_dash = max(phase - 14.0, -phase)
        if phase > 19.0:
            d_dash = 24.0 - phase
        dash_cov = clamp(0.5 - d_dash / aa) if phase <= 19.0 else clamp(0.5 - (24.0 - phase) / aa)
        halo_cov = halo_rad_cov * dash_cov * 0.42 * bg_alpha
        if halo_cov > 0.0:
            r, g, b, a = blend_over(r, g, b, a, 0xC0, 0x84, 0xFC, halo_cov)

    # Glowing Zoe orb: cx=348, cy=186, r=42
    d_orb = h_dist - 42.0
    orb_cov = clamp(0.5 - d_orb / aa) * bg_alpha
    if orb_cov > 0.0:
        # Radial gradient centered at (35%, 35%) of bbox -> (335.4, 173.4), radius 0.65*84 = 54.6
        gt = math.hypot(x - 335.4, y - 173.4) / 54.6
        or_r, or_g, or_b = orb_gradient(gt)
        r, g, b, a = blend_over(r, g, b, a, or_r, or_g, or_b, orb_cov)

    # 4-point sparkle: #f0abfc, opacity 0.9
    if 316.0 <= x <= 380.0 and 102.0 <= y <= 166.0:
        d_sp = point_in_poly_dist(x, y, SPARKLE_POLY)
        sp_cov = clamp(0.5 - d_sp / aa) * 0.9 * bg_alpha
        if sp_cov > 0.0:
            r, g, b, a = blend_over(r, g, b, a, 0xF0, 0xAB, 0xFC, sp_cov)

    return r, g, b, a


def encode_png_rgba(width: int, height: int, pixels: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        start = y * stride
        raw.extend(pixels[start:start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def render_icon(size: int) -> bytes:
    # 2x supersampling for crisp anti-aliased edges
    ss = 2
    scale = 512.0 / float(size)
    aa = max(1.0, scale * 0.85)
    offsets = (0.25, 0.75)
    buf = bytearray(size * size * 4)

    idx = 0
    for py in range(size):
        for px in range(size):
            acc_r = acc_g = acc_b = acc_a = 0.0
            for oy in offsets:
                sy = (py + oy) * scale
                for ox in offsets:
                    sx = (px + ox) * scale
                    sr, sg, sb, sa = sample_svg(sx, sy, aa)
                    acc_r += sr * sa
                    acc_g += sg * sa
                    acc_b += sb * sa
                    acc_a += sa
            inv = 1.0 / (ss * ss)
            out_a = acc_a * inv
            if out_a > 1e-6:
                out_r = acc_r * inv / out_a
                out_g = acc_g * inv / out_a
                out_b = acc_b * inv / out_a
            else:
                out_r = out_g = out_b = 0.0
            buf[idx] = int(clamp(out_r, 0.0, 255.0) + 0.5)
            buf[idx + 1] = int(clamp(out_g, 0.0, 255.0) + 0.5)
            buf[idx + 2] = int(clamp(out_b, 0.0, 255.0) + 0.5)
            buf[idx + 3] = int(clamp(out_a * 255.0, 0.0, 255.0) + 0.5)
            idx += 4

    return encode_png_rgba(size, size, bytes(buf))


def main() -> None:
    app_dir = pathlib.Path(__file__).resolve().parent
    res_dir = app_dir / "res"
    for density, size in DENSITIES.items():
        out_dir = res_dir / f"mipmap-{density}"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "ic_launcher.png"
        png_bytes = render_icon(size)
        out_file.write_bytes(png_bytes)
        print(f"Generated {out_file} ({size}x{size}, {len(png_bytes)} bytes)")


if __name__ == "__main__":
    main()
