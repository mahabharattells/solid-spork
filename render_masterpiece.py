#!/usr/bin/env python3
"""
4-Ring Concentric Rotating Physics Masterpiece (1080x1920 @ 60fps, 45 Seconds)
- 720 Hz sub-stepped 2D rigid-body physics (12 substeps/frame)
- 4-Act Movie Pacing:
    Act 1 (0-11s):  1 -> 28 balls inside Rotating Ring 1 -> RING 1 SHATTER!
    Act 2 (11-21s): 28 -> 115 balls inside Rotating Ring 2 + Orbiting Bumpers -> RING 2 SHATTER!
    Act 3 (21-31s): 115 -> 310 balls inside Rotating Ring 3 + Central Turbine -> RING 3 SHATTER!
    Act 4 (31-45s): 310 -> 670 balls flooding the Master Arena to 100% FULL at ~42.5s!
- Zero-overlap 2-pass spatial-hash elastic marble collisions
- Sample-accurate 48 kHz stereo audio: pentatonic ring chimes, glass marble clacks,
  bumper pings, cinematic sub-bass ring shatters, and 100% full finale chord
- Multi-core parallel frame rendering for fast GitHub Actions execution (~60-120s)
"""

import argparse
import math
import multiprocessing as mp
import os
import subprocess
import time
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ==============================================================================
# 1. GLOBAL CONFIGURATION
# ==============================================================================
W, H = 1080, 1920
FPS = 60
DURATION = 45.0
TOTAL_FRAMES = int(FPS * DURATION)  # 2,700 frames
SUBSTEPS = 12                       # 720 Hz deterministic rigid-body physics
DT = (1.0 / FPS) / SUBSTEPS

CX, CY = W * 0.5, H * 0.535
ARENA_R = 455.0
BALL_R = 16.0
MAX_BALLS = 670                     # Mathematically fills ~100% of ARENA_R=455 with R=16!

GRAVITY_BASE = 1080.0
E_BALL = 0.945
E_WALL_ACTIVE = 1.035
E_WALL_PACKED = 0.92

PENTATONIC_HZ = [
    261.63, 293.66, 329.63, 392.00, 440.00,
    523.25, 587.33, 659.25, 783.99, 880.00,
    1046.50, 1174.66, 1318.51, 1567.98
]

# 3 Inner Rotating Rings + Outer Master Arena (sequentially shattered across Acts 1-3)
RING_SPECS = [
    {"r": 145.0, "omega":  1.55, "gap": math.radians(22), "color": (48, 232, 255),  "hp": 110, "t_min": 9.8,  "t_cap": 11.2, "name": "RING 1"},
    {"r": 250.0, "omega": -1.12, "gap": math.radians(19), "color": (255, 72, 165),  "hp": 320, "t_min": 19.8, "t_cap": 21.2, "name": "RING 2"},
    {"r": 355.0, "omega":  0.84, "gap": math.radians(17), "color": (70, 255, 168),  "hp": 620, "t_min": 30.2, "t_cap": 31.8, "name": "RING 3"},
]

BUMPER_R = 12.0
NUM_BUMPERS = 6
BUMPER_ORBIT_R = 298.0
BUMPER_OMEGA = -0.68

TURBINE_LEN = 96.0
TURBINE_HALF_THICK = 9.0
TURBINE_OMEGA = -2.25


def neon_color(idx: int):
    hue = (0.54 + idx * 0.0137) % 1.0
    h6 = hue * 6.0
    i = int(h6) % 6
    f = h6 - math.floor(h6)
    s, v = 0.88, 1.0
    p, q, t = v * (1.0 - s), v * (1.0 - f * s), v * (1.0 - (1.0 - f) * s)
    rgb = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return (int(rgb[0] * 255), int(rgb[1] * 255), int(rgb[2] * 255))


def angle_diff(a: float, b: float) -> float:
    d = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    return abs(d)


def movie_ball_cap(t_now: float) -> int:
    """
    Smooth 4-Act exponential pacing envelope so real collision-triggered doubling
    builds suspense across all 45 seconds and hits 100% (670 balls) around t=42.5s.
    """
    if t_now < 11.0:
        # Act 1: 1 -> 2 -> 4 -> 8 -> 16 -> 28 inside Ring 1
        return min(MAX_BALLS, int(1.0 + 27.0 * ((t_now / 11.0) ** 2.15)))
    elif t_now < 21.0:
        # Act 2: 28 -> 115 inside Ring 2
        u = (t_now - 11.0) / 10.0
        return min(MAX_BALLS, int(28.0 + 87.0 * (u ** 1.55)))
    elif t_now < 31.5:
        # Act 3: 115 -> 310 inside Ring 3
        u = (t_now - 21.0) / 10.5
        return min(MAX_BALLS, int(115.0 + 195.0 * (u ** 1.35)))
    elif t_now < 42.5:
        # Act 4: 310 -> 670 flooding the Master Arena to 100% FULL!
        u = (t_now - 31.5) / 11.0
        return min(MAX_BALLS, int(310.0 + (MAX_BALLS - 310.0) * (u ** 1.15)))
    return MAX_BALLS


# ==============================================================================
# 2. DETERMINISTIC 720 Hz RIGID-BODY PHYSICS SIMULATION
# ==============================================================================
def run_physics():
    t0 = time.time()
    rng = np.random.default_rng(20261221)

    rings = []
    for idx, spec in enumerate(RING_SPECS):
        rings.append({
            "id": idx,
            "r": spec["r"],
            "omega": spec["omega"],
            "angle": idx * 2.1 + 0.5,
            "gap": spec["gap"],
            "color": spec["color"],
            "hp": spec["hp"],
            "max_hp": spec["hp"],
            "t_min": spec["t_min"],
            "t_cap": spec["t_cap"],
            "alive": True,
            "flash": 0.0,
            "name": spec["name"],
        })

    # Start with 1 dramatic glowing marble inside Ring 0
    balls = [{
        "x": CX + 38.0,
        "y": CY - 52.0,
        "vx": 235.0,
        "vy": -60.0,
        "c_idx": 0,
        "last_split": -10.0,
        "trail": [],
    }]

    shards = []         # Flying crystal shards on ring shatter
    shockwaves = []     # Expanding energy rings on shatter
    wall_flashes = []   # (angle, r, color, ttl)
    wall_events = []    # (t, pan, v_norm, note_idx)
    ball_events = []    # (t, pan, v_norm)
    bumper_events = []  # (t, pan, v_norm)
    shatter_events = [] # (t, ring_id)
    finale_time = None

    frame_snapshots = []
    cell_size = BALL_R * 2.15
    note_counter = 0
    shake_amp = 0.0
    banner_text = "CAN 1 BALL FILL ALL 4 RINGS?"
    banner_color = (195, 240, 255)
    banner_timer = 0.0
    turbine_angle = 0.0
    bumper_angle = 0.0
    turbine_alpha = 1.0

    def trigger_shatter(ring, t_now):
        nonlocal shake_amp, banner_text, banner_color, banner_timer
        ring["alive"] = False
        shatter_events.append((t_now, ring["id"]))
        shockwaves.append({"r": ring["r"], "max_r": ARENA_R + 70.0, "color": ring["color"], "alpha": 1.0})
        shake_amp = 22.0 + ring["id"] * 6.0
        banner_text = f"{ring['name']} SHATTERED!"
        banner_color = ring["color"]
        banner_timer = 2.6

        # Spawn 64 glowing crystal shards around the shattered ring
        for k in range(64):
            ang = (k / 64.0) * 2.0 * math.pi + rng.uniform(-0.04, 0.04)
            spd = rng.uniform(180.0, 520.0)
            shards.append({
                "x": CX + math.cos(ang) * ring["r"],
                "y": CY + math.sin(ang) * ring["r"],
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - rng.uniform(40.0, 140.0),
                "color": ring["color"],
                "size": rng.uniform(4.5, 10.5),
                "life": 1.0,
            })

        # Radial outward impulse to nearby balls for dramatic burst
        for b in balls:
            dx = b["x"] - CX
            dy = b["y"] - CY
            d = math.hypot(dx, dy) + 1e-6
            if abs(d - ring["r"]) < 95.0:
                boost = 240.0
                b["vx"] += (dx / d) * boost
                b["vy"] += (dy / d) * boost

    for frame in range(TOTAL_FRAMES):
        t_frame = frame / FPS
        fill_ratio = min(1.0, len(balls) / float(MAX_BALLS))

        # Smoothly fade out central turbine & bumpers once arena is >88% full so 100% fills cleanly
        if fill_ratio > 0.88:
            turbine_alpha = max(0.0, turbine_alpha - (1.0 / (FPS * 1.4)))
        if fill_ratio >= 0.995 and finale_time is None:
            finale_time = t_frame
            banner_text = "100% ARENA FILLED!"
            banner_color = (255, 232, 110)
            banner_timer = 6.0
            shake_amp = 16.0

        # Gravity smoothly reduces as the arena fills >50% so balls also bounce & fill the upper dome!
        if fill_ratio < 0.48:
            gravity = GRAVITY_BASE
        elif fill_ratio < 0.94:
            u = (fill_ratio - 0.48) / 0.46
            gravity = GRAVITY_BASE * (1.0 - 0.80 * u)
        else:
            gravity = 150.0

        for step in range(SUBSTEPS):
            t_now = t_frame + step * DT
            allowed_balls = movie_ball_cap(t_now)
            new_spawns = []

            # Advance rotating structures
            turbine_angle += TURBINE_OMEGA * DT
            bumper_angle += BUMPER_OMEGA * DT
            for r_idx, ring in enumerate(rings):
                if ring["alive"]:
                    ring["angle"] = (ring["angle"] + ring["omega"] * DT) % (2.0 * math.pi)
                    ring["flash"] = max(0.0, ring["flash"] - DT * 4.5)
                    # Enforce sequential dramatic shatters (Ring 1 -> Ring 2 -> Ring 3)
                    prev_broken = (r_idx == 0) or (not rings[r_idx - 1]["alive"])
                    if prev_broken and t_now >= ring["t_min"]:
                        if ring["hp"] <= 0 or t_now >= ring["t_cap"]:
                            trigger_shatter(ring, t_now)

            e_wall = E_WALL_ACTIVE if len(balls) < int(MAX_BALLS * 0.92) else E_WALL_PACKED

            # Integrate ball positions
            for b in balls:
                b["vy"] += gravity * DT
                # Gentle orbital swirl during Act 4 fill (50%..97%) so upper circle packs 100% full
                if 0.48 < fill_ratio < 0.97:
                    dx = b["x"] - CX
                    dy = b["y"] - CY
                    d = math.hypot(dx, dy) + 1e-6
                    swirl = 210.0 * (1.0 - (fill_ratio - 0.48) / 0.52)
                    b["vx"] += (-dy / d) * swirl * DT
                    b["vy"] += (dx / d) * swirl * DT
                # Speed cap for numerical stability
                spd2 = b["vx"] * b["vx"] + b["vy"] * b["vy"]
                if spd2 > 1450.0 * 1450.0:
                    sc = 1450.0 / math.sqrt(spd2)
                    b["vx"] *= sc
                    b["vy"] *= sc
                b["x"] += b["vx"] * DT
                b["y"] += b["vy"] * DT

            # 1) Rotating central 2-blade turbine collision (capsule segments)
            if turbine_alpha > 0.15:
                ca, sa = math.cos(turbine_angle), math.sin(turbine_angle)
                min_tb = BALL_R + TURBINE_HALF_THICK
                min_tb2 = min_tb * min_tb
                for b in balls:
                    rx = b["x"] - CX
                    ry = b["y"] - CY
                    proj = rx * ca + ry * sa
                    clamped = max(-TURBINE_LEN, min(TURBINE_LEN, proj))
                    px = clamped * ca
                    py = clamped * sa
                    dx = rx - px
                    dy = ry - py
                    d2 = dx * dx + dy * dy
                    if d2 < min_tb2 and d2 > 1e-9:
                        dist = math.sqrt(d2)
                        nx = dx / dist
                        ny = dy / dist
                        push = min_tb - dist + 0.2
                        b["x"] += nx * push
                        b["y"] += ny * push

                        svx = -TURBINE_OMEGA * py
                        svy = TURBINE_OMEGA * px
                        rvx = b["vx"] - svx
                        rvy = b["vy"] - svy
                        vn = rvx * nx + rvy * ny
                        if vn < 0.0:
                            imp = -(1.0 + 0.96) * vn
                            b["vx"] += imp * nx
                            b["vy"] += imp * ny
                            if -vn > 75.0:
                                pan = max(-1.0, min(1.0, (b["x"] - CX) / ARENA_R))
                                bumper_events.append((t_now, pan, min(1.0, (-vn - 75.0) / 700.0)))

            # 2) Orbiting bumper pegs collision
            if turbine_alpha > 0.15:
                min_bp = BALL_R + BUMPER_R
                min_bp2 = min_bp * min_bp
                for k in range(NUM_BUMPERS):
                    ang = bumper_angle + k * (2.0 * math.pi / NUM_BUMPERS)
                    bx = CX + math.cos(ang) * BUMPER_ORBIT_R
                    by = CY + math.sin(ang) * BUMPER_ORBIT_R
                    bvx = -math.sin(ang) * BUMPER_ORBIT_R * BUMPER_OMEGA
                    bvy = math.cos(ang) * BUMPER_ORBIT_R * BUMPER_OMEGA
                    for b in balls:
                        dx = b["x"] - bx
                        dy = b["y"] - by
                        d2 = dx * dx + dy * dy
                        if d2 < min_bp2 and d2 > 1e-9:
                            dist = math.sqrt(d2)
                            nx = dx / dist
                            ny = dy / dist
                            b["x"] += nx * (min_bp - dist + 0.15)
                            b["y"] += ny * (min_bp - dist + 0.15)
                            rvx = b["vx"] - bvx
                            rvy = b["vy"] - bvy
                            vn = rvx * nx + rvy * ny
                            if vn < 0.0:
                                imp = -(1.0 + 1.02) * vn
                                b["vx"] += imp * nx
                                b["vy"] += imp * ny
                                if -vn > 75.0:
                                    pan = max(-1.0, min(1.0, (b["x"] - CX) / ARENA_R))
                                    bumper_events.append((t_now, pan, min(1.0, (-vn - 75.0) / 700.0)))

            # 3) 2-pass spatial-hash exact elastic ball-to-ball solver
            min_d = BALL_R * 2.0
            min_d2 = min_d * min_d
            for _iter in range(2):
                grid = {}
                for i, b in enumerate(balls):
                    gx = int(b["x"] // cell_size)
                    gy = int(b["y"] // cell_size)
                    grid.setdefault((gx, gy), []).append(i)

                for (gx, gy), idxs in grid.items():
                    for ox, oy in ((0, 0), (1, 0), (0, 1), (1, 1), (-1, 1)):
                        nb = grid.get((gx + ox, gy + oy))
                        if not nb:
                            continue
                        is_same = (ox == 0 and oy == 0)
                        for a_pos, i in enumerate(idxs):
                            bi = balls[i]
                            start_k = a_pos + 1 if is_same else 0
                            for k in range(start_k, len(nb)):
                                j = nb[k]
                                bj = balls[j]
                                dx = bj["x"] - bi["x"]
                                dy = bj["y"] - bi["y"]
                                d2 = dx * dx + dy * dy
                                if d2 < min_d2 and d2 > 1e-9:
                                    dist = math.sqrt(d2)
                                    nx = dx / dist
                                    ny = dy / dist
                                    overlap = (min_d - dist) * 0.502
                                    bi["x"] -= nx * overlap
                                    bi["y"] -= ny * overlap
                                    bj["x"] += nx * overlap
                                    bj["y"] += ny * overlap

                                    rvx = bj["vx"] - bi["vx"]
                                    rvy = bj["vy"] - bi["vy"]
                                    vn = rvx * nx + rvy * ny
                                    if vn < 0.0:
                                        imp = -(1.0 + E_BALL) * vn * 0.5
                                        bi["vx"] -= imp * nx
                                        bi["vy"] -= imp * ny
                                        bj["vx"] += imp * nx
                                        bj["vy"] += imp * ny

                                        if _iter == 0 and -vn > 52.0:
                                            pan = max(-1.0, min(1.0, ((bi["x"] + bj["x"]) * 0.5 - CX) / ARENA_R))
                                            v_norm = min(1.0, (-vn - 52.0) / 720.0)
                                            ball_events.append((t_now, pan, v_norm))

            # 4) Rotating inner rings collisions (solid arc bounces & damages ring; open gap lets balls escape!)
            ring_half_thick = 4.5
            for ring in rings:
                if not ring["alive"]:
                    continue
                rr = ring["r"]
                r_inner = rr - ring_half_thick - BALL_R
                r_outer = rr + ring_half_thick + BALL_R
                for b in balls:
                    dx = b["x"] - CX
                    dy = b["y"] - CY
                    dist = math.hypot(dx, dy)
                    if r_inner < dist < r_outer:
                        ang = math.atan2(dy, dx)
                        if angle_diff(ang, ring["angle"]) < ring["gap"]:
                            continue  # Escapes cleanly through the rotating gate!

                        nx = dx / (dist + 1e-9)
                        ny = dy / (dist + 1e-9)
                        if dist < rr:
                            b["x"] = CX + nx * r_inner
                            b["y"] = CY + ny * r_inner
                            out_nx, out_ny = -nx, -ny
                        else:
                            b["x"] = CX + nx * r_outer
                            b["y"] = CY + ny * r_outer
                            out_nx, out_ny = nx, ny

                        tvx = -ny * rr * ring["omega"]
                        tvy = nx * rr * ring["omega"]
                        rvx = b["vx"] - tvx
                        rvy = b["vy"] - tvy
                        vn = rvx * out_nx + rvy * out_ny
                        if vn < 0.0:
                            imp = -(1.0 + e_wall) * vn
                            b["vx"] += imp * out_nx
                            b["vy"] += imp * out_ny

                            impact_spd = -vn
                            if impact_spd > 40.0:
                                ring["hp"] = max(0, ring["hp"] - 1)
                                ring["flash"] = 1.0
                                pan = max(-1.0, min(1.0, dx / ARENA_R))
                                v_norm = min(1.0, (impact_spd - 40.0) / 800.0)
                                wall_events.append((t_now, pan, v_norm, note_counter % len(PENTATONIC_HZ)))
                                note_counter += 1
                                wall_flashes.append([ang, rr, ring["color"], 1.0])

                                # Real collision-triggered doubling governed by 4-Act pacing curve
                                if (len(balls) + len(new_spawns) < allowed_balls) and (t_now - b["last_split"] >= 0.25):
                                    b["last_split"] = t_now
                                    tx, ty = -ny, nx
                                    side = 1.0 if (len(balls) + len(new_spawns)) % 2 == 0 else -1.0
                                    new_spawns.append({
                                        "x": b["x"] + out_nx * (BALL_R * 0.4) + tx * side * (BALL_R * 1.15),
                                        "y": b["y"] + out_ny * (BALL_R * 0.4) + ty * side * (BALL_R * 1.15),
                                        "vx": b["vx"] * 0.92 + tx * side * rng.uniform(95.0, 185.0),
                                        "vy": b["vy"] * 0.92 + ty * side * rng.uniform(95.0, 185.0),
                                        "c_idx": len(balls) + len(new_spawns),
                                        "last_split": t_now,
                                        "trail": [],
                                    })

            # 5) Outer master arena wall collision + doubling
            max_r = ARENA_R - BALL_R - 2.5
            for b in balls:
                dx = b["x"] - CX
                dy = b["y"] - CY
                dist = math.hypot(dx, dy)
                if dist > max_r:
                    nx = dx / (dist + 1e-9)
                    ny = dy / (dist + 1e-9)
                    b["x"] = CX + nx * max_r
                    b["y"] = CY + ny * max_r
                    vn = b["vx"] * nx + b["vy"] * ny
                    if vn > 0.0:
                        b["vx"] -= (1.0 + e_wall) * vn * nx
                        b["vy"] -= (1.0 + e_wall) * vn * ny

                        if vn > 45.0:
                            ang = math.atan2(dy, dx)
                            pan = max(-1.0, min(1.0, dx / ARENA_R))
                            v_norm = min(1.0, (vn - 45.0) / 850.0)
                            wall_events.append((t_now, pan, v_norm, note_counter % len(PENTATONIC_HZ)))
                            note_counter += 1
                            wall_flashes.append([ang, ARENA_R, neon_color(b["c_idx"]), 1.0])

                            if (len(balls) + len(new_spawns) < allowed_balls) and (t_now - b["last_split"] >= 0.22):
                                b["last_split"] = t_now
                                tx, ty = -ny, nx
                                side = 1.0 if (len(balls) + len(new_spawns)) % 2 == 0 else -1.0
                                sx = b["x"] - nx * (BALL_R * 0.8) + tx * side * (BALL_R * 1.1)
                                sy = b["y"] - ny * (BALL_R * 0.8) + ty * side * (BALL_R * 1.1)
                                svx = b["vx"] * 0.90 + tx * side * rng.uniform(110.0, 210.0)
                                svy = b["vy"] * 0.90 + ty * side * rng.uniform(110.0, 210.0)
                                if 0.50 < fill_ratio < 0.96:
                                    svy -= rng.uniform(150.0, 340.0)
                                new_spawns.append({
                                    "x": sx, "y": sy, "vx": svx, "vy": svy,
                                    "c_idx": len(balls) + len(new_spawns),
                                    "last_split": t_now,
                                    "trail": [],
                                })

            if new_spawns:
                balls.extend(new_spawns)

        # End-of-frame visual particle updates
        shake_amp *= 0.84
        if shake_amp < 0.3:
            shake_amp = 0.0
        if banner_timer > 0.0:
            banner_timer -= 1.0 / FPS
            if banner_timer <= 0.0 and finale_time is None:
                banner_text = "CAN 1 BALL FILL ALL 4 RINGS?"
                banner_color = (195, 240, 255)

        for b in balls:
            b["trail"].append((b["x"], b["y"]))
            if len(b["trail"]) > 6:
                b["trail"].pop(0)

        next_flashes = []
        for f in wall_flashes:
            f[3] -= 0.085
            if f[3] > 0.0:
                next_flashes.append(f)
        wall_flashes = next_flashes[-60:]

        next_shards = []
        for s in shards:
            s["vy"] += 520.0 * (1.0 / FPS)
            s["x"] += s["vx"] * (1.0 / FPS)
            s["y"] += s["vy"] * (1.0 / FPS)
            s["life"] -= 0.022
            if s["life"] > 0.0:
                next_shards.append(s)
        shards = next_shards

        next_waves = []
        for sw in shockwaves:
            sw["r"] += 26.0
            sw["alpha"] -= 0.042
            if sw["alpha"] > 0.0:
                next_waves.append(sw)
        shockwaves = next_waves

        shake_x = rng.uniform(-shake_amp, shake_amp) if shake_amp > 0.0 else 0.0
        shake_y = rng.uniform(-shake_amp, shake_amp) if shake_amp > 0.0 else 0.0
        stage_num = 4 - sum(1 for r in rings if r["alive"])
        frame_snapshots.append({
            "frame": frame,
            "t": t_frame,
            "balls": [(b["x"], b["y"], b["c_idx"] % 120, tuple(b["trail"])) for b in balls],
            "rings": [(r["r"], r["angle"], r["gap"], r["color"], r["alive"], r["hp"] / r["max_hp"], r["flash"]) for r in rings],
            "turbine": (turbine_angle, turbine_alpha),
            "bumper_angle": bumper_angle,
            "flashes": [tuple(f) for f in wall_flashes],
            "shards": [(s["x"], s["y"], s["color"], s["size"], s["life"]) for s in shards],
            "waves": [(sw["r"], sw["color"], sw["alpha"]) for sw in shockwaves],
            "shake": (shake_x, shake_y),
            "banner": (banner_text, banner_color),
            "stage": stage_num,
            "fill_pct": min(100, int(round(100.0 * len(balls) / float(MAX_BALLS)))),
        })

    elapsed = time.time() - t0
    print(
        f"[Physics] Done in {elapsed:.1f}s | Final balls={len(balls)}/{MAX_BALLS} "
        f"| wall_hits={len(wall_events)} | ball_hits={len(ball_events)} "
        f"| bumper_hits={len(bumper_events)} | shatters={len(shatter_events)} "
        f"| finale_t={finale_time}"
    )
    return frame_snapshots, wall_events, ball_events, bumper_events, shatter_events, finale_time


# ==============================================================================
# 3. PRE-RENDERED SPRITES & WORKER RENDERER
# ==============================================================================
_WORKER_ASSETS = None


def build_assets():
    y_grid, x_grid = np.ogrid[:H, :W]
    dist = np.sqrt((x_grid - CX) ** 2 + (y_grid - CY) ** 2)
    vignette = np.clip(1.0 - (dist / 1220.0) ** 1.35, 0.0, 1.0)
    bg = np.zeros((H, W, 3), dtype=np.uint8)
    bg[:, :, 0] = (5 + vignette * 12).astype(np.uint8)
    bg[:, :, 1] = (8 + vignette * 16).astype(np.uint8)
    bg[:, :, 2] = (15 + vignette * 28).astype(np.uint8)
    im = Image.fromarray(bg, "RGB")

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    bbox = [CX - ARENA_R, CY - ARENA_R, CX + ARENA_R, CY + ARENA_R]
    gd.ellipse(bbox, outline=(56, 224, 255, 145), width=18)
    glow = glow.filter(ImageFilter.GaussianBlur(15))
    im = Image.alpha_composite(im.convert("RGBA"), glow).convert("RGB")

    d = ImageDraw.Draw(im)
    d.ellipse(bbox, fill=(7, 10, 19), outline=(185, 240, 255), width=5)

    for r_bg in (145, 250, 355):
        d.ellipse([CX - r_bg, CY - r_bg, CX + r_bg, CY + r_bg], outline=(18, 28, 46), width=1)

    sp_r = int(math.ceil(BALL_R)) + 2
    sz = sp_r * 2 + 1
    yy, xx = np.mgrid[:sz, :sz]
    dx = (xx - sp_r) / BALL_R
    dy = (yy - sp_r) / BALL_R
    rr = np.sqrt(dx * dx + dy * dy)
    alpha = np.clip((1.03 - rr) * 8.0, 0.0, 1.0)
    nz = np.sqrt(np.clip(1.0 - np.minimum(rr, 1.0) ** 2, 0.0, 1.0))
    lx, ly, lz = -0.45, -0.52, 0.72
    diff = np.clip(dx * lx + dy * ly + nz * lz, 0.0, 1.0)
    hx, hy, hz = -0.25, -0.30, 0.92
    spec = np.clip(dx * hx + dy * hy + nz * hz, 0.0, 1.0) ** 22
    rim = np.clip(1.0 - nz, 0.0, 1.0) ** 2.6 * 0.35

    sprites = []
    for i in range(120):
        cr, cg, cb = neon_color(i)
        arr = np.zeros((sz, sz, 4), dtype=np.uint8)
        shade = 0.28 + 0.78 * diff + rim
        arr[:, :, 0] = np.clip(cr * shade + 255.0 * spec * 0.92, 0, 255).astype(np.uint8)
        arr[:, :, 1] = np.clip(cg * shade + 255.0 * spec * 0.92, 0, 255).astype(np.uint8)
        arr[:, :, 2] = np.clip(cb * shade + 255.0 * spec * 0.92, 0, 255).astype(np.uint8)
        arr[:, :, 3] = (alpha * 255.0).astype(np.uint8)
        sprites.append(Image.fromarray(arr, "RGBA"))

    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    fp = next((p for p in font_paths if os.path.exists(p)), None)
    if fp:
        f_title = ImageFont.truetype(fp, 48)
        f_count = ImageFont.truetype(fp, 86)
        f_sub = ImageFont.truetype(fp, 28)
        f_pill = ImageFont.truetype(fp, 30)
    else:
        f_title = f_count = f_sub = f_pill = ImageFont.load_default()

    return {
        "bg": im,
        "sprites": sprites,
        "sp_r": sp_r,
        "f_title": f_title,
        "f_count": f_count,
        "f_sub": f_sub,
        "f_pill": f_pill,
    }


def init_worker():
    global _WORKER_ASSETS
    _WORKER_ASSETS = build_assets()


def render_frame_pil(snap, assets=None):
    if assets is None:
        assets = _WORKER_ASSETS
    sx, sy = snap["shake"]
    cx, cy = CX + sx, CY + sy

    im = assets["bg"].copy()
    if abs(sx) > 0.5 or abs(sy) > 0.5:
        shifted = Image.new("RGB", (W, H), (5, 8, 15))
        shifted.paste(im, (int(round(sx)), int(round(sy))))
        im = shifted
    draw = ImageDraw.Draw(im)

    # 1) Expanding shockwave rings
    for wr, wcol, walpha in snap["waves"]:
        col = tuple(int(c * max(0.0, min(1.0, walpha))) for c in wcol)
        draw.ellipse([cx - wr, cy - wr, cx + wr, cy + wr], outline=col, width=max(2, int(10 * walpha)))

    # 2) Rotating inner rings
    for rr, ang, gap, base_col, alive, hp_frac, flash in snap["rings"]:
        if not alive:
            continue
        heat = max(0.0, 1.0 - hp_frac)
        r_c = int(min(255, base_col[0] * (1 - heat * 0.4) + 255 * (heat * 0.6 + flash * 0.5)))
        g_c = int(min(255, base_col[1] * (1 - heat * 0.2) + 240 * (heat * 0.35 + flash * 0.5)))
        b_c = int(min(255, base_col[2] * (1 - heat * 0.6) + 220 * (flash * 0.5)))
        col = (r_c, g_c, b_c)

        start_deg = math.degrees(ang + gap)
        end_deg = math.degrees(ang - gap + 2.0 * math.pi)
        bbox = [cx - rr, cy - rr, cx + rr, cy + rr]
        dim_col = (r_c // 3, g_c // 3, b_c // 3)
        draw.arc(bbox, start=start_deg, end=end_deg, fill=dim_col, width=15)
        draw.arc(bbox, start=start_deg, end=end_deg, fill=col, width=7)

        for cap_a in (ang + gap, ang - gap):
            ex = cx + math.cos(cap_a) * rr
            ey = cy + math.sin(cap_a) * rr
            draw.ellipse([ex - 6, ey - 6, ex + 6, ey + 6], fill=(255, 255, 255))

    # 3) Wall impact arc flashes
    for fang, fr, fcol, ttl in snap["flashes"]:
        deg = math.degrees(fang)
        col = tuple(int(c * min(1.0, ttl * 1.15)) for c in fcol)
        bbox = [cx - fr, cy - fr, cx + fr, cy + fr]
        draw.arc(bbox, start=deg - 10, end=deg + 10, fill=col, width=max(3, int(11 * ttl)))

    # 4) Rotating central crystal turbine + orbiting bumper pegs
    t_ang, t_alpha = snap["turbine"]
    if t_alpha > 0.05:
        ca, sa = math.cos(t_ang), math.sin(t_ang)
        x1, y1 = cx - ca * TURBINE_LEN, cy - sa * TURBINE_LEN
        x2, y2 = cx + ca * TURBINE_LEN, cy + sa * TURBINE_LEN
        glow_c = (int(80 * t_alpha), int(215 * t_alpha), int(255 * t_alpha))
        core_c = (int(235 * t_alpha), int(250 * t_alpha), int(255 * t_alpha))
        draw.line([(x1, y1), (x2, y2)], fill=glow_c, width=18)
        draw.line([(x1, y1), (x2, y2)], fill=core_c, width=8)
        draw.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], fill=core_c, outline=glow_c, width=4)

        b_ang = snap["bumper_angle"]
        for k in range(NUM_BUMPERS):
            ang = b_ang + k * (2.0 * math.pi / NUM_BUMPERS)
            bx = cx + math.cos(ang) * BUMPER_ORBIT_R
            by = cy + math.sin(ang) * BUMPER_ORBIT_R
            bc = (int(255 * t_alpha), int(195 * t_alpha), int(75 * t_alpha))
            draw.ellipse([bx - BUMPER_R - 2, by - BUMPER_R - 2, bx + BUMPER_R + 2, by + BUMPER_R + 2], fill=bc)
            draw.ellipse([bx - BUMPER_R + 4, by - BUMPER_R + 4, bx + BUMPER_R - 4, by + BUMPER_R - 4], fill=(255, 250, 235))

    # 5) Motion trails
    balls_snap = snap["balls"]
    if len(balls_snap) < 280:
        for bx, by, c_idx, trail in balls_snap:
            if len(trail) >= 2:
                cr, cg, cb = neon_color(c_idx)
                for idx_t, (tx, ty) in enumerate(trail[:-1]):
                    frac = (idx_t + 1) / float(len(trail))
                    tr = BALL_R * (0.28 + 0.42 * frac)
                    tcol = (int(cr * frac * 0.45), int(cg * frac * 0.45), int(cb * frac * 0.45))
                    draw.ellipse([tx + sx - tr, ty + sy - tr, tx + sx + tr, ty + sy + tr], fill=tcol)

    # 6) 3D Shaded Neon Marbles
    sprites = assets["sprites"]
    sp_r = assets["sp_r"]
    for bx, by, c_idx, _ in balls_snap:
        sp = sprites[c_idx]
        im.paste(sp, (int(bx + sx) - sp_r, int(by + sy) - sp_r), sp)

    # 7) Flying ring shatter shards
    for shx, shy, shcol, shsz, shlife in snap["shards"]:
        col = tuple(int(c * max(0.0, min(1.0, shlife))) for c in shcol)
        r_s = shsz * max(0.3, shlife)
        draw.ellipse([shx + sx - r_s, shy + sy - r_s, shx + sx + r_s, shy + sy + r_s], fill=col)

    # 8) Sleek Cinematic HUD
    b_text, b_col = snap["banner"]
    draw.text((W * 0.5, 145), b_text, fill=b_col, font=assets["f_title"], anchor="mm")
    draw.text((W * 0.5, 248), f"{len(balls_snap)}", fill=(255, 255, 255), font=assets["f_count"], anchor="mm")
    draw.text((W * 0.5, 308), "BALLS", fill=(150, 182, 212), font=assets["f_sub"], anchor="mm")

    bar_w, bar_h = 680, 26
    bar_x0 = int(W * 0.5 - bar_w * 0.5)
    bar_y0 = 1620
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + bar_h], radius=13, fill=(22, 32, 52), outline=(70, 110, 150), width=2)
    fill_w = max(24, int(bar_w * (snap["fill_pct"] / 100.0)))
    fill_col = (255, 224, 95) if snap["fill_pct"] >= 99 else (64, 232, 255)
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fill_w, bar_y0 + bar_h], radius=13, fill=fill_col)

    draw.text(
        (W * 0.5, 1685),
        f"STAGE {snap['stage']}/4   •   ARENA FILL: {snap['fill_pct']}%",
        fill=(210, 235, 255),
        font=assets["f_pill"],
        anchor="mm",
    )
    return im


def render_frame_bytes(snap):
    return render_frame_pil(snap).tobytes()


# ==============================================================================
# 4. SAMPLE-ACCURATE 48 kHz STEREO AUDIO SYNTHESIS
# ==============================================================================
def synthesize_audio(wav_path, wall_events, ball_events, bumper_events, shatter_events, finale_time):
    t0 = time.time()
    sr = 48000
    n_samples = int(sr * DURATION)
    audio = np.zeros((n_samples, 2), dtype=np.float32)

    chimes = []
    chime_len = int(sr * 0.24)
    tc = np.arange(chime_len, dtype=np.float32) / sr
    for hz in PENTATONIC_HZ:
        env = np.exp(-tc * 15.0) * (1.0 - np.exp(-tc * 450.0))
        sig = (
            0.70 * np.sin(2.0 * np.pi * hz * tc)
            + 0.22 * np.sin(2.0 * np.pi * hz * 2.0 * tc) * np.exp(-tc * 22.0)
            + 0.08 * np.sin(2.0 * np.pi * hz * 3.0 * tc) * np.exp(-tc * 34.0)
        ) * env
        chimes.append(sig.astype(np.float32))

    clacks = []
    clack_len = int(sr * 0.032)
    tk = np.arange(clack_len, dtype=np.float32) / sr
    for f0 in (1920.0, 2240.0, 2560.0, 2890.0, 3220.0, 3580.0):
        env = np.exp(-tk * 190.0) * (1.0 - np.exp(-tk * 3000.0))
        sig = (0.65 * np.sin(2.0 * np.pi * f0 * tk) + 0.35 * np.sin(2.0 * np.pi * f0 * 1.49 * tk)) * env
        clacks.append(sig.astype(np.float32))

    ping_len = int(sr * 0.09)
    tp = np.arange(ping_len, dtype=np.float32) / sr
    bumper_ping = (
        0.65 * np.sin(2.0 * np.pi * 1480.0 * tp) + 0.35 * np.sin(2.0 * np.pi * 2220.0 * tp)
    ) * np.exp(-tp * 42.0) * (1.0 - np.exp(-tp * 900.0))
    bumper_ping = bumper_ping.astype(np.float32)

    shat_len = int(sr * 0.72)
    ts = np.arange(shat_len, dtype=np.float32) / sr
    rng = np.random.default_rng(777)
    freq_sweep = 75.0 * np.exp(-ts * 4.2) + 28.0
    phase = 2.0 * np.pi * np.cumsum(freq_sweep) / sr
    sub_boom = np.sin(phase) * np.exp(-ts * 4.5) * (1.0 - np.exp(-ts * 180.0))
    sparkle = (
        0.35 * np.sin(2.0 * np.pi * 2093.0 * ts) * np.exp(-ts * 9.0)
        + 0.25 * np.sin(2.0 * np.pi * 2637.0 * ts) * np.exp(-ts * 11.0)
        + 0.22 * rng.standard_normal(shat_len) * np.exp(-ts * 24.0)
    )
    shatter_fx = (0.72 * sub_boom + 0.32 * sparkle).astype(np.float32)

    def mix_mono(idx0, sig, gain, pan):
        if idx0 < 0 or idx0 >= n_samples:
            return
        end = min(n_samples, idx0 + len(sig))
        seg = sig[: end - idx0]
        gl = gain * math.sqrt(max(0.0, 0.5 * (1.0 - pan)))
        gr = gain * math.sqrt(max(0.0, 0.5 * (1.0 + pan)))
        audio[idx0:end, 0] += seg * gl
        audio[idx0:end, 1] += seg * gr

    wall_bucket = {}
    for t_ev, pan, v_norm, n_idx in wall_events:
        bkt = int(t_ev * 30.0)
        cnt = wall_bucket.get(bkt, 0)
        if cnt >= 5:
            continue
        wall_bucket[bkt] = cnt + 1
        gain = (0.13 + 0.22 * v_norm) / (1.0 + 0.16 * cnt)
        mix_mono(int(t_ev * sr), chimes[n_idx], gain, pan)

    ball_bucket = {}
    for k, (t_ev, pan, v_norm) in enumerate(ball_events):
        bkt = int(t_ev * 45.0)
        cnt = ball_bucket.get(bkt, 0)
        if cnt >= 6:
            continue
        ball_bucket[bkt] = cnt + 1
        gain = (0.045 + 0.11 * v_norm) / (1.0 + 0.18 * cnt)
        mix_mono(int(t_ev * sr), clacks[k % len(clacks)], gain, pan)

    bump_bucket = {}
    for t_ev, pan, v_norm in bumper_events:
        bkt = int(t_ev * 35.0)
        cnt = bump_bucket.get(bkt, 0)
        if cnt >= 3:
            continue
        bump_bucket[bkt] = cnt + 1
        mix_mono(int(t_ev * sr), bumper_ping, 0.08 + 0.10 * v_norm, pan)

    for t_ev, _rid in shatter_events:
        mix_mono(int(t_ev * sr), shatter_fx, 0.85, 0.0)

    if finale_time is not None:
        fin_len = int(sr * 2.5)
        tf = np.arange(fin_len, dtype=np.float32) / sr
        env = np.exp(-tf * 1.1) * (1.0 - np.exp(-tf * 18.0))
        chord = sum(np.sin(2.0 * np.pi * f * tf) for f in (261.63, 329.63, 392.00, 493.88, 587.33)) * (0.14 * env)
        mix_mono(int(finale_time * sr), chord.astype(np.float32), 0.70, 0.0)

    audio = np.tanh(audio * 1.35) * 0.92
    fade_n = int(sr * 0.4)
    audio[-fade_n:, :] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)[:, None]

    pcm = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    print(f"[Audio] Synthesized {DURATION}s stereo 48kHz WAV in {time.time() - t0:.1f}s -> {wav_path}")


# ==============================================================================
# 5. MAIN ENTRYPOINT
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(description="Render 45s 60fps 4-Ring Physics Masterpiece")
    parser.add_argument("--out", default="masterpiece_45s_60fps.mp4", help="Output MP4 path")
    parser.add_argument("--qa-sheet", default="qa_masterpiece_8panel.png", help="8-panel QA proof sheet path")
    parser.add_argument("--qa-only", action="store_true", help="Run full 45s physics + audio + QA sheet only")
    parser.add_argument("--workers", type=int, default=max(1, mp.cpu_count()), help="Parallel render workers")
    args = parser.parse_args()

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    wav_path = os.path.join(out_dir, "masterpiece_audio.wav")
    raw_mp4 = os.path.join(out_dir, "masterpiece_video_only.mp4")

    snapshots, wall_events, ball_events, bumper_events, shatter_events, finale_time = run_physics()
    synthesize_audio(wav_path, wall_events, ball_events, bumper_events, shatter_events, finale_time)

    assets = build_assets()
    qa_times = [2, 8, 14, 20, 26, 32, 38, 44]
    pw, ph = 360, 640
    sheet = Image.new("RGB", (pw * 4, ph * 2), (5, 8, 15))
    for idx, sec in enumerate(qa_times):
        f_idx = min(TOTAL_FRAMES - 1, sec * FPS)
        panel = render_frame_pil(snapshots[f_idx], assets).resize((pw, ph), Image.LANCZOS)
        sheet.paste(panel, ((idx % 4) * pw, (idx // 4) * ph))
    sheet.save(args.qa_sheet)
    print(f"[QA] Saved 8-panel proof sheet -> {args.qa_sheet}")

    if args.qa_only:
        print("[Done] --qa-only completed cleanly.")
        return

    t_ren = time.time()
    print(f"[Render] Encoding {TOTAL_FRAMES} frames @ {W}x{H} {FPS}fps using {args.workers} workers...")
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        raw_mp4,
    ]
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    with mp.Pool(processes=args.workers, initializer=init_worker) as pool:
        for i, frame_bytes in enumerate(pool.imap(render_frame_bytes, snapshots, chunksize=16)):
            proc.stdin.write(frame_bytes)
            if (i + 1) % 300 == 0:
                print(f"  rendered {i + 1}/{TOTAL_FRAMES} frames ({100.0 * (i + 1) / TOTAL_FRAMES:.0f}%)")

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg video encode failed with exit code {proc.returncode}")
    print(f"[Render] Video track encoded in {time.time() - t_ren:.1f}s")

    mux_cmd = [
        "ffmpeg", "-y",
        "-i", raw_mp4,
        "-i", wav_path,
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        "-shortest",
        args.out,
    ]
    subprocess.run(mux_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for tmp in (raw_mp4, wav_path):
        if os.path.exists(tmp):
            os.remove(tmp)

    mb = os.path.getsize(args.out) / (1024 * 1024)
    print(f"[SUCCESS] Final MP4 ready: {args.out} ({mb:.2f} MB)")


if __name__ == "__main__":
    main()