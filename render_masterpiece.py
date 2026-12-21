#!/usr/bin/env python3
"""
MONOCHROME NOIR — 4-Ring Concentric Rotating Physics Masterpiece
(1080x1920 @ 60fps, 45 Seconds, ~3,000 Micro-Spheres)

- Style #18: Monochrome Noir (analog charcoal film grain, pearl-white / brushed-silver /
  obsidian studio-lit micro-spheres, zero neon, clean rings with rotating central turbine)
- Native C99 720 Hz sub-stepped rigid-body physics compiled via gcc (-O3) at startup:
  100% deterministic across all 20 parallel GitHub Actions runners (~5s)!
- Supports 20-way parallel chunk rendering (--chunk K --total-chunks 20) OR single-machine render
- Sample-accurate 48 kHz stereo Noir Audio:
  grand-piano minor-9th wall notes, crisp typewriter/porcelain ball-to-ball clicks,
  turbine pings, cinematic bass ring shatters, and a lush Cm9 finale chord.
"""

import argparse
import ctypes
import math
import multiprocessing as mp
import os
import subprocess
import tempfile
import time
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ==============================================================================
# 1. GLOBAL CONFIGURATION
# ==============================================================================
W, H = 1080, 1920
FPS = 60
DURATION = 45.0
TOTAL_FRAMES = int(FPS * DURATION)  # 2,700 frames (exact 135 frames x 20 chunks!)
SUBSTEPS = 12                       # 720 Hz deterministic rigid-body physics
DT = (1.0 / FPS) / SUBSTEPS

CX, CY = W * 0.5, H * 0.535
ARENA_R = 455.0
BALL_R = 7.5                        # Tiny micro-spheres!
MAX_BALLS = 3000                    # Packs ARENA_R=455 edge-to-edge (~100% full!)

NOIR_PIANO_HZ = [
    261.63, 293.66, 311.13, 349.23, 392.00, 466.16,
    523.25, 587.33, 622.25, 783.99, 932.33,
    1046.50, 1174.66, 1244.51
]

NOIR_PALETTE = [
    (242, 242, 245),  # Pearl White
    (214, 214, 220),  # Platinum
    (180, 180, 188),  # Brushed Silver
    (144, 144, 152),  # Cool Pewter
    (112, 112, 120),  # Slate Grey
    (84,  84,  92),   # Graphite
    (60,  60,  68),   # Dark Charcoal
    (42,  42,  48),   # Gloss Obsidian
]

RING_COLORS = [
    (234, 234, 238),  # Ring 1: Pearl White
    (184, 184, 192),  # Ring 2: Brushed Silver
    (216, 216, 224),  # Ring 3: Platinum
]

TURBINE_LEN = 96.0

# ==============================================================================
# 2. INLINE C99 720 Hz RIGID-BODY PHYSICS ENGINE (100% DETERMINISTIC)
# ==============================================================================
C_PHYSICS_SRC = r"""
#include <math.h>
#include <stdint.h>
#include <string.h>

#define MAX_BALLS 3000
#define MAX_WALL_EV 250000
#define MAX_BALL_EV 600000
#define MAX_BUMP_EV 120000
#define GRID_DIM 64
#define GRID_CELLS (GRID_DIM * GRID_DIM)

static inline double ang_diff(double a, double b) {
    double d = fmod(a - b + 3.14159265358979323846, 6.28318530717958647692);
    if (d < 0.0) d += 6.28318530717958647692;
    return fabs(d - 3.14159265358979323846);
}

static inline int movie_ball_cap(double t) {
    if (t < 11.0) {
        double u = t / 11.0;
        int c = (int)(1.0 + 94.0 * pow(u, 2.25));
        return c > MAX_BALLS ? MAX_BALLS : c;
    } else if (t < 21.0) {
        double u = (t - 11.0) / 10.0;
        int c = (int)(95.0 + 325.0 * pow(u, 1.55));
        return c > MAX_BALLS ? MAX_BALLS : c;
    } else if (t < 31.5) {
        double u = (t - 21.0) / 10.5;
        int c = (int)(420.0 + 860.0 * pow(u, 1.35));
        return c > MAX_BALLS ? MAX_BALLS : c;
    } else if (t < 42.4) {
        double u = (t - 31.5) / 10.9;
        int c = (int)(1280.0 + (MAX_BALLS - 1280.0) * pow(u, 1.12));
        return c > MAX_BALLS ? MAX_BALLS : c;
    }
    return MAX_BALLS;
}

static uint64_t rng_state = 20261221018ULL;
static inline double rand_u01(void) {
    uint64_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    rng_state = x;
    return (double)(x & 0xFFFFFFFFULL) / 4294967296.0;
}

void simulate_noir_physics(
    int total_frames, int fps, int substeps,
    double cx, double cy, double arena_r, double ball_r,
    float *out_bx, float *out_by, uint8_t *out_bc, int32_t *out_count,
    float *out_rings,
    float *out_misc,
    float *wall_ev_t, float *wall_ev_pan, float *wall_ev_v, int32_t *wall_ev_note, int32_t *wall_ev_cnt,
    float *ball_ev_t, float *ball_ev_pan, float *ball_ev_v, int32_t *ball_ev_cnt,
    float *bump_ev_t, float *bump_ev_pan, float *bump_ev_v, int32_t *bump_ev_cnt,
    float *out_shatter_t, float *out_finale_t,
    float *out_flashes, int32_t *out_flash_cnt
) {
    rng_state = 20261221018ULL;
    double dt = (1.0 / (double)fps) / (double)substeps;
    double bx[MAX_BALLS], by[MAX_BALLS], bvx[MAX_BALLS], bvy[MAX_BALLS], last_split[MAX_BALLS];
    uint8_t bc[MAX_BALLS];
    int n_balls = 1;

    bx[0] = cx + 36.0;
    by[0] = cy - 48.0;
    bvx[0] = 240.0;
    bvy[0] = -55.0;
    bc[0] = 0;
    last_split[0] = -10.0;

    double ring_r[3]     = {145.0, 250.0, 355.0};
    double ring_omega[3] = {1.55, -1.12, 0.84};
    double ring_ang[3]   = {0.5, 2.6, 4.7};
    double ring_gap[3]   = {22.0 * 3.141592653589793 / 180.0, 19.0 * 3.141592653589793 / 180.0, 17.0 * 3.141592653589793 / 180.0};
    int    ring_hp[3]    = {180, 520, 1100};
    int    ring_maxhp[3] = {180, 520, 1100};
    double ring_tmin[3]  = {9.8, 19.8, 30.2};
    double ring_tcap[3]  = {11.0, 21.0, 31.5};
    int    ring_alive[3] = {1, 1, 1};
    double ring_flash[3] = {0.0, 0.0, 0.0};

    for (int i = 0; i < 3; i++) out_shatter_t[i] = -1.0f;
    out_finale_t[0] = -1.0f;

    double turbine_ang = 0.0, turbine_alpha = 1.0, shake_amp = 0.0;
    int w_cnt = 0, b_cnt = 0, bp_cnt = 0, note_counter = 0;

    int head[GRID_CELLS];
    int next_b[MAX_BALLS];
    double min_x = cx - arena_r - 32.0;
    double min_y = cy - arena_r - 32.0;
    double cell_sz = (arena_r * 2.0 + 64.0) / (double)GRID_DIM;
    double inv_cell = 1.0 / cell_sz;

    double min_d = ball_r * 2.0;
    double min_d2 = min_d * min_d;
    double e_ball = 0.945;
    double turbine_len = 96.0, turbine_ht = 8.5, turbine_omega = -2.25;

    for (int frame = 0; frame < total_frames; frame++) {
        double t_frame = (double)frame / (double)fps;
        double fill_ratio = (double)n_balls / (double)MAX_BALLS;
        if (fill_ratio > 1.0) fill_ratio = 1.0;

        if (fill_ratio > 0.88) {
            turbine_alpha -= 1.0 / ((double)fps * 1.35);
            if (turbine_alpha < 0.0) turbine_alpha = 0.0;
        }
        if (fill_ratio >= 0.996 && out_finale_t[0] < 0.0f) {
            out_finale_t[0] = (float)t_frame;
            shake_amp = 15.0;
        }

        double gravity;
        if (fill_ratio < 0.45) {
            gravity = 1080.0;
        } else if (fill_ratio < 0.94) {
            double u = (fill_ratio - 0.45) / 0.49;
            gravity = 1080.0 * (1.0 - 0.82 * u);
        } else {
            gravity = 135.0;
        }

        int frame_flashes = 0;

        for (int step = 0; step < substeps; step++) {
            double t_now = t_frame + (double)step * dt;
            int allowed = movie_ball_cap(t_now);
            int spawn_start = n_balls;

            turbine_ang += turbine_omega * dt;

            for (int r = 0; r < 3; r++) {
                if (ring_alive[r]) {
                    ring_ang[r] = fmod(ring_ang[r] + ring_omega[r] * dt, 6.28318530717958647692);
                    if (ring_ang[r] < 0.0) ring_ang[r] += 6.28318530717958647692;
                    ring_flash[r] -= dt * 4.5;
                    if (ring_flash[r] < 0.0) ring_flash[r] = 0.0;

                    int prev_broken = (r == 0) || (!ring_alive[r - 1]);
                    if (prev_broken && t_now >= ring_tmin[r] && (ring_hp[r] <= 0 || t_now >= ring_tcap[r])) {
                        ring_alive[r] = 0;
                        out_shatter_t[r] = (float)t_now;
                        shake_amp = 20.0 + r * 5.0;
                        for (int i = 0; i < n_balls; i++) {
                            double dx = bx[i] - cx, dy = by[i] - cy;
                            double d = sqrt(dx * dx + dy * dy) + 1e-6;
                            if (fabs(d - ring_r[r]) < 90.0) {
                                bvx[i] += (dx / d) * 220.0;
                                bvy[i] += (dy / d) * 220.0;
                            }
                        }
                    }
                }
            }

            double e_wall = (n_balls < (int)(MAX_BALLS * 0.92)) ? 1.035 : 0.92;

            // Integrate balls
            for (int i = 0; i < n_balls; i++) {
                bvy[i] += gravity * dt;
                if (fill_ratio > 0.45 && fill_ratio < 0.97) {
                    double dx = bx[i] - cx, dy = by[i] - cy;
                    double d = sqrt(dx * dx + dy * dy) + 1e-6;
                    double swirl = 230.0 * (1.0 - (fill_ratio - 0.45) / 0.55);
                    bvx[i] += (-dy / d) * swirl * dt;
                    bvy[i] += (dx / d) * swirl * dt;
                }
                double s2 = bvx[i] * bvx[i] + bvy[i] * bvy[i];
                if (s2 > 1420.0 * 1420.0) {
                    double sc = 1420.0 / sqrt(s2);
                    bvx[i] *= sc; bvy[i] *= sc;
                }
                bx[i] += bvx[i] * dt;
                by[i] += bvy[i] * dt;
            }

            // 1) Rotating central chrome turbine
            if (turbine_alpha > 0.15) {
                double ca = cos(turbine_ang), sa = sin(turbine_ang);
                double min_tb = ball_r + turbine_ht, min_tb2 = min_tb * min_tb;
                for (int i = 0; i < n_balls; i++) {
                    double rx = bx[i] - cx, ry = by[i] - cy;
                    double proj = rx * ca + ry * sa;
                    if (proj < -turbine_len) proj = -turbine_len;
                    if (proj > turbine_len) proj = turbine_len;
                    double px = proj * ca, py = proj * sa;
                    double dx = rx - px, dy = ry - py;
                    double d2 = dx * dx + dy * dy;
                    if (d2 < min_tb2 && d2 > 1e-9) {
                        double dist = sqrt(d2);
                        double nx = dx / dist, ny = dy / dist;
                        double push = min_tb - dist + 0.15;
                        bx[i] += nx * push; by[i] += ny * push;
                        double svx = -turbine_omega * py, svy = turbine_omega * px;
                        double vn = (bvx[i] - svx) * nx + (bvy[i] - svy) * ny;
                        if (vn < 0.0) {
                            double imp = -1.96 * vn;
                            bvx[i] += imp * nx; bvy[i] += imp * ny;
                            if (-vn > 80.0 && bp_cnt < MAX_BUMP_EV) {
                                bump_ev_t[bp_cnt] = (float)t_now;
                                double pan = (bx[i] - cx) / arena_r;
                                bump_ev_pan[bp_cnt] = (float)(pan < -1.0 ? -1.0 : (pan > 1.0 ? 1.0 : pan));
                                double vnrm = (-vn - 80.0) / 700.0;
                                bump_ev_v[bp_cnt] = (float)(vnrm > 1.0 ? 1.0 : vnrm);
                                bp_cnt++;
                            }
                        }
                    }
                }
            }

            // 2) 2-pass flat spatial-hash exact elastic ball-to-ball solver
            for (int iter = 0; iter < 2; iter++) {
                memset(head, -1, sizeof(head));
                for (int i = 0; i < n_balls; i++) {
                    int gx = (int)((bx[i] - min_x) * inv_cell);
                    int gy = (int)((by[i] - min_y) * inv_cell);
                    if (gx < 0) gx = 0; else if (gx >= GRID_DIM) gx = GRID_DIM - 1;
                    if (gy < 0) gy = 0; else if (gy >= GRID_DIM) gy = GRID_DIM - 1;
                    int cid = gy * GRID_DIM + gx;
                    next_b[i] = head[cid];
                    head[cid] = i;
                }

                for (int i = 0; i < n_balls; i++) {
                    int gx = (int)((bx[i] - min_x) * inv_cell);
                    int gy = (int)((by[i] - min_y) * inv_cell);
                    if (gx < 0) gx = 0; else if (gx >= GRID_DIM) gx = GRID_DIM - 1;
                    if (gy < 0) gy = 0; else if (gy >= GRID_DIM) gy = GRID_DIM - 1;

                    for (int oy = -1; oy <= 1; oy++) {
                        int nyc = gy + oy;
                        if (nyc < 0 || nyc >= GRID_DIM) continue;
                        for (int ox = -1; ox <= 1; ox++) {
                            int nxc = gx + ox;
                            if (nxc < 0 || nxc >= GRID_DIM) continue;
                            for (int j = head[nyc * GRID_DIM + nxc]; j != -1; j = next_b[j]) {
                                if (j <= i) continue;
                                double dx = bx[j] - bx[i], dy = by[j] - by[i];
                                double d2 = dx * dx + dy * dy;
                                if (d2 < min_d2 && d2 > 1e-9) {
                                    double dist = sqrt(d2);
                                    double nx = dx / dist, ny = dy / dist;
                                    double ov = (min_d - dist) * 0.502;
                                    bx[i] -= nx * ov; by[i] -= ny * ov;
                                    bx[j] += nx * ov; by[j] += ny * ov;

                                    double vn = (bvx[j] - bvx[i]) * nx + (bvy[j] - bvy[i]) * ny;
                                    if (vn < 0.0) {
                                        double imp = -(1.0 + e_ball) * vn * 0.5;
                                        bvx[i] -= imp * nx; bvy[i] -= imp * ny;
                                        bvx[j] += imp * nx; bvy[j] += imp * ny;
                                        if (iter == 0 && -vn > 62.0 && b_cnt < MAX_BALL_EV) {
                                            ball_ev_t[b_cnt] = (float)t_now;
                                            double pan = ((bx[i] + bx[j]) * 0.5 - cx) / arena_r;
                                            ball_ev_pan[b_cnt] = (float)(pan < -1.0 ? -1.0 : (pan > 1.0 ? 1.0 : pan));
                                            double vnrm = (-vn - 62.0) / 720.0;
                                            ball_ev_v[b_cnt] = (float)(vnrm > 1.0 ? 1.0 : vnrm);
                                            b_cnt++;
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 3) Rotating inner rings collisions + doubling
            double r_ht = 4.0;
            for (int r = 0; r < 3; r++) {
                if (!ring_alive[r]) continue;
                double rr = ring_r[r];
                double r_in = rr - r_ht - ball_r;
                double r_out = rr + r_ht + ball_r;
                for (int i = 0; i < spawn_start; i++) {
                    double dx = bx[i] - cx, dy = by[i] - cy;
                    double dist = sqrt(dx * dx + dy * dy);
                    if (dist > r_in && dist < r_out) {
                        double ang = atan2(dy, dx);
                        if (ang_diff(ang, ring_ang[r]) < ring_gap[r]) continue;
                        double nx = dx / (dist + 1e-9), ny = dy / (dist + 1e-9);
                        double onx, ony;
                        if (dist < rr) {
                            bx[i] = cx + nx * r_in; by[i] = cy + ny * r_in;
                            onx = -nx; ony = -ny;
                        } else {
                            bx[i] = cx + nx * r_out; by[i] = cy + ny * r_out;
                            onx = nx; ony = ny;
                        }
                        double tvx = -ny * rr * ring_omega[r];
                        double tvy =  nx * rr * ring_omega[r];
                        double vn = (bvx[i] - tvx) * onx + (bvy[i] - tvy) * ony;
                        if (vn < 0.0) {
                            double imp = -(1.0 + e_wall) * vn;
                            bvx[i] += imp * onx; bvy[i] += imp * ony;
                            if (-vn > 42.0) {
                                if (ring_hp[r] > 0) ring_hp[r]--;
                                ring_flash[r] = 1.0;
                                if (w_cnt < MAX_WALL_EV) {
                                    wall_ev_t[w_cnt] = (float)t_now;
                                    double pan = dx / arena_r;
                                    wall_ev_pan[w_cnt] = (float)(pan < -1.0 ? -1.0 : (pan > 1.0 ? 1.0 : pan));
                                    double vnrm = (-vn - 42.0) / 800.0;
                                    wall_ev_v[w_cnt] = (float)(vnrm > 1.0 ? 1.0 : vnrm);
                                    wall_ev_note[w_cnt] = (note_counter++) % 14;
                                    w_cnt++;
                                }
                                if (frame_flashes < 24) {
                                    int base = (frame * 24 + frame_flashes) * 2;
                                    out_flashes[base] = (float)ang;
                                    out_flashes[base + 1] = (float)rr;
                                    frame_flashes++;
                                }
                                if (n_balls < allowed && n_balls < MAX_BALLS && (t_now - last_split[i] >= 0.16)) {
                                    last_split[i] = t_now;
                                    double tx = -ny, ty = nx;
                                    double side = (n_balls % 2 == 0) ? 1.0 : -1.0;
                                    bx[n_balls] = bx[i] + onx * (ball_r * 0.5) + tx * side * (ball_r * 1.15);
                                    by[n_balls] = by[i] + ony * (ball_r * 0.5) + ty * side * (ball_r * 1.15);
                                    bvx[n_balls] = bvx[i] * 0.92 + tx * side * (90.0 + rand_u01() * 110.0);
                                    bvy[n_balls] = bvy[i] * 0.92 + ty * side * (90.0 + rand_u01() * 110.0);
                                    bc[n_balls] = (uint8_t)(n_balls % 8);
                                    last_split[n_balls] = t_now;
                                    n_balls++;
                                }
                            }
                        }
                    }
                }
            }

            // 4) Outer master arena wall collision + doubling
            double max_r = arena_r - ball_r - 2.0;
            for (int i = 0; i < spawn_start; i++) {
                double dx = bx[i] - cx, dy = by[i] - cy;
                double dist = sqrt(dx * dx + dy * dy);
                if (dist > max_r) {
                    double nx = dx / (dist + 1e-9), ny = dy / (dist + 1e-9);
                    bx[i] = cx + nx * max_r;
                    by[i] = cy + ny * max_r;
                    double vn = bvx[i] * nx + bvy[i] * ny;
                    if (vn > 0.0) {
                        bvx[i] -= (1.0 + e_wall) * vn * nx;
                        bvy[i] -= (1.0 + e_wall) * vn * ny;
                        if (vn > 45.0) {
                            double ang = atan2(dy, dx);
                            if (w_cnt < MAX_WALL_EV) {
                                wall_ev_t[w_cnt] = (float)t_now;
                                double pan = dx / arena_r;
                                wall_ev_pan[w_cnt] = (float)(pan < -1.0 ? -1.0 : (pan > 1.0 ? 1.0 : pan));
                                double vnrm = (vn - 45.0) / 850.0;
                                wall_ev_v[w_cnt] = (float)(vnrm > 1.0 ? 1.0 : vnrm);
                                wall_ev_note[w_cnt] = (note_counter++) % 14;
                                w_cnt++;
                            }
                            if (frame_flashes < 24) {
                                int base = (frame * 24 + frame_flashes) * 2;
                                out_flashes[base] = (float)ang;
                                out_flashes[base + 1] = (float)arena_r;
                                frame_flashes++;
                            }
                            if (n_balls < allowed && n_balls < MAX_BALLS && (t_now - last_split[i] >= 0.14)) {
                                last_split[i] = t_now;
                                double tx = -ny, ty = nx;
                                double side = (n_balls % 2 == 0) ? 1.0 : -1.0;
                                bx[n_balls] = bx[i] - nx * (ball_r * 0.85) + tx * side * (ball_r * 1.15);
                                by[n_balls] = by[i] - ny * (ball_r * 0.85) + ty * side * (ball_r * 1.15);
                                double svx = bvx[i] * 0.90 + tx * side * (110.0 + rand_u01() * 120.0);
                                double svy = bvy[i] * 0.90 + ty * side * (110.0 + rand_u01() * 120.0);
                                if (fill_ratio > 0.45 && fill_ratio < 0.96) {
                                    svy -= (160.0 + rand_u01() * 220.0);
                                }
                                bvx[n_balls] = svx; bvy[n_balls] = svy;
                                bc[n_balls] = (uint8_t)(n_balls % 8);
                                last_split[n_balls] = t_now;
                                n_balls++;
                            }
                        }
                    }
                }
            }
        }

        shake_amp *= 0.84;
        if (shake_amp < 0.3) shake_amp = 0.0;
        out_count[frame] = n_balls;
        out_flash_cnt[frame] = frame_flashes;
        size_t base_b = (size_t)frame * MAX_BALLS;
        for (int i = 0; i < n_balls; i++) {
            out_bx[base_b + i] = (float)bx[i];
            out_by[base_b + i] = (float)by[i];
            out_bc[base_b + i] = bc[i];
        }
        for (int r = 0; r < 3; r++) {
            int rb = (frame * 3 + r) * 4;
            out_rings[rb + 0] = (float)ring_ang[r];
            out_rings[rb + 1] = (float)ring_alive[r];
            out_rings[rb + 2] = (float)ring_hp[r] / (float)ring_maxhp[r];
            out_rings[rb + 3] = (float)ring_flash[r];
        }
        int mb = frame * 4;
        out_misc[mb + 0] = (float)turbine_ang;
        out_misc[mb + 1] = (float)turbine_alpha;
        out_misc[mb + 2] = 0.0f;
        out_misc[mb + 3] = (float)shake_amp;
    }

    wall_ev_cnt[0] = w_cnt;
    ball_ev_cnt[0] = b_cnt;
    bump_ev_cnt[0] = bp_cnt;
}
"""


def run_c_physics():
    t0 = time.time()
    tmp_dir = tempfile.mkdtemp(prefix="noir_phys_")
    c_path = os.path.join(tmp_dir, "phys.c")
    so_path = os.path.join(tmp_dir, "phys.so")
    with open(c_path, "w") as f:
        f.write(C_PHYSICS_SRC)

    subprocess.run(
        ["gcc", "-O3", "-shared", "-fPIC", c_path, "-lm", "-o", so_path],
        check=True,
    )
    lib = ctypes.CDLL(so_path)

    out_bx = np.zeros((TOTAL_FRAMES, MAX_BALLS), dtype=np.float32)
    out_by = np.zeros((TOTAL_FRAMES, MAX_BALLS), dtype=np.float32)
    out_bc = np.zeros((TOTAL_FRAMES, MAX_BALLS), dtype=np.uint8)
    out_count = np.zeros(TOTAL_FRAMES, dtype=np.int32)
    out_rings = np.zeros((TOTAL_FRAMES, 3, 4), dtype=np.float32)
    out_misc = np.zeros((TOTAL_FRAMES, 4), dtype=np.float32)
    out_flashes = np.zeros((TOTAL_FRAMES, 24, 2), dtype=np.float32)
    out_flash_cnt = np.zeros(TOTAL_FRAMES, dtype=np.int32)

    wall_ev_t = np.zeros(250000, dtype=np.float32)
    wall_ev_pan = np.zeros(250000, dtype=np.float32)
    wall_ev_v = np.zeros(250000, dtype=np.float32)
    wall_ev_note = np.zeros(250000, dtype=np.int32)
    wall_ev_cnt = np.zeros(1, dtype=np.int32)

    ball_ev_t = np.zeros(600000, dtype=np.float32)
    ball_ev_pan = np.zeros(600000, dtype=np.float32)
    ball_ev_v = np.zeros(600000, dtype=np.float32)
    ball_ev_cnt = np.zeros(1, dtype=np.int32)

    bump_ev_t = np.zeros(120000, dtype=np.float32)
    bump_ev_pan = np.zeros(120000, dtype=np.float32)
    bump_ev_v = np.zeros(120000, dtype=np.float32)
    bump_ev_cnt = np.zeros(1, dtype=np.int32)

    out_shatter_t = np.zeros(3, dtype=np.float32)
    out_finale_t = np.zeros(1, dtype=np.float32)

    f_ptr = ctypes.POINTER(ctypes.c_float)
    i_ptr = ctypes.POINTER(ctypes.c_int32)
    u8_ptr = ctypes.POINTER(ctypes.c_uint8)

    lib.simulate_noir_physics.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
        f_ptr, f_ptr, u8_ptr, i_ptr,
        f_ptr, f_ptr,
        f_ptr, f_ptr, f_ptr, i_ptr, i_ptr,
        f_ptr, f_ptr, f_ptr, i_ptr,
        f_ptr, f_ptr, f_ptr, i_ptr,
        f_ptr, f_ptr,
        f_ptr, i_ptr,
    ]

    lib.simulate_noir_physics(
        TOTAL_FRAMES, FPS, SUBSTEPS,
        CX, CY, ARENA_R, BALL_R,
        out_bx.ctypes.data_as(f_ptr), out_by.ctypes.data_as(f_ptr),
        out_bc.ctypes.data_as(u8_ptr), out_count.ctypes.data_as(i_ptr),
        out_rings.ctypes.data_as(f_ptr), out_misc.ctypes.data_as(f_ptr),
        wall_ev_t.ctypes.data_as(f_ptr), wall_ev_pan.ctypes.data_as(f_ptr),
        wall_ev_v.ctypes.data_as(f_ptr), wall_ev_note.ctypes.data_as(i_ptr),
        wall_ev_cnt.ctypes.data_as(i_ptr),
        ball_ev_t.ctypes.data_as(f_ptr), ball_ev_pan.ctypes.data_as(f_ptr),
        ball_ev_v.ctypes.data_as(f_ptr), ball_ev_cnt.ctypes.data_as(i_ptr),
        bump_ev_t.ctypes.data_as(f_ptr), bump_ev_pan.ctypes.data_as(f_ptr),
        bump_ev_v.ctypes.data_as(f_ptr), bump_ev_cnt.ctypes.data_as(i_ptr),
        out_shatter_t.ctypes.data_as(f_ptr), out_finale_t.ctypes.data_as(f_ptr),
        out_flashes.ctypes.data_as(f_ptr), out_flash_cnt.ctypes.data_as(i_ptr),
    )

    wc, bc, bpc = int(wall_ev_cnt[0]), int(ball_ev_cnt[0]), int(bump_ev_cnt[0])
    shatter_ts = [float(x) for x in out_shatter_t if x >= 0.0]
    finale_t = float(out_finale_t[0]) if out_finale_t[0] >= 0.0 else None

    print(
        f"[C-Physics] Done in {time.time() - t0:.2f}s | Final balls={int(out_count[-1])}/{MAX_BALLS} "
        f"| wall_hits={wc} | ball_hits={bc} | turbine_hits={bpc} "
        f"| shatters={[round(s, 2) for s in shatter_ts]} | finale_t={round(finale_t, 2) if finale_t else None}"
    )

    return {
        "bx": out_bx, "by": out_by, "bc": out_bc, "count": out_count,
        "rings": out_rings, "misc": out_misc,
        "flashes": out_flashes, "flash_cnt": out_flash_cnt,
        "wall_ev": (wall_ev_t[:wc], wall_ev_pan[:wc], wall_ev_v[:wc], wall_ev_note[:wc]),
        "ball_ev": (ball_ev_t[:bc], ball_ev_pan[:bc], ball_ev_v[:bc]),
        "bump_ev": (bump_ev_t[:bpc], bump_ev_pan[:bpc], bump_ev_v[:bpc]),
        "shatter_ts": shatter_ts,
        "finale_t": finale_t,
    }


# ==============================================================================
# 3. MONOCHROME NOIR RENDERER (CLEAN RINGS + ROTATING TURBINE, NO BUMPER BALLS)
# ==============================================================================
_ASSETS = None
_SIM_DATA = None
_SHATTER_FX = None


def build_noir_assets():
    yy, xx = np.mgrid[:H, :W].astype(np.float32)
    dist = np.sqrt((xx - CX) ** 2 + (yy - CY) ** 2) / 1180.0
    vig = np.clip(1.0 - dist * 0.42, 0.52, 1.0)
    rng = np.random.default_rng(181818)
    grain = rng.normal(0, 3.8, (H, W)).astype(np.float32)
    paper_lines = (np.sin(yy * 0.55) * 1.4).astype(np.float32)

    base_v = np.clip(28.0 * vig + grain + paper_lines, 10, 48).astype(np.uint8)
    bg = np.stack([base_v, base_v, np.clip(base_v.astype(np.int16) + 2, 0, 255).astype(np.uint8)], axis=-1)
    im = Image.fromarray(bg, "RGB")
    d = ImageDraw.Draw(im)

    bbox = [CX - ARENA_R, CY - ARENA_R, CX + ARENA_R, CY + ARENA_R]
    d.ellipse(bbox, fill=(16, 16, 18), outline=(232, 232, 236), width=5)

    for r_bg in (145, 250, 355):
        d.ellipse([CX - r_bg, CY - r_bg, CX + r_bg, CY + r_bg], outline=(34, 34, 38), width=1)

    sp_r = int(math.ceil(BALL_R)) + 1
    sz = sp_r * 2 + 1
    sy, sx = np.mgrid[:sz, :sz].astype(np.float32)
    dx = (sx - sp_r) / BALL_R
    dy = (sy - sp_r) / BALL_R
    rr = np.sqrt(dx * dx + dy * dy)
    alpha = np.clip((1.04 - rr) * 6.5, 0.0, 1.0)
    nz = np.sqrt(np.clip(1.0 - np.minimum(rr, 1.0) ** 2, 0.0, 1.0))

    lx, ly, lz = -0.46, -0.52, 0.72
    diff = np.clip(dx * lx + dy * ly + nz * lz, 0.0, 1.0)
    hx, hy, hz = -0.26, -0.32, 0.91
    spec = (np.clip(dx * hx + dy * hy + nz * hz, 0.0, 1.0) ** 22) * 0.95
    rim = (np.clip(1.0 - nz, 0.0, 1.0) ** 2.4) * 0.28

    sprites = []
    for cr, cg, cb in NOIR_PALETTE:
        arr = np.zeros((sz, sz, 4), dtype=np.float32)
        shade = 0.24 + 0.80 * diff + rim
        arr[:, :, 0] = cr * shade + 255.0 * spec
        arr[:, :, 1] = cg * shade + 255.0 * spec
        arr[:, :, 2] = cb * shade + 255.0 * spec
        arr[:, :, 3] = alpha * 255.0
        sprites.append(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA"))

    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    fp = next((p for p in font_paths if os.path.exists(p)), None)
    if fp:
        f_title = ImageFont.truetype(fp, 48)
        f_count = ImageFont.truetype(fp, 88)
        f_sub = ImageFont.truetype(fp, 28)
        f_pill = ImageFont.truetype(fp, 30)
    else:
        f_title = f_count = f_sub = f_pill = ImageFont.load_default()

    return {
        "bg": im, "sprites": sprites, "sp_r": sp_r,
        "f_title": f_title, "f_count": f_count, "f_sub": f_sub, "f_pill": f_pill,
    }


def precompute_shatter_particles(shatter_ts):
    rng = np.random.default_rng(909)
    ring_rs = [145.0, 250.0, 355.0]
    events = []
    for rid, st in enumerate(shatter_ts):
        if st < 0:
            continue
        shards = []
        for k in range(72):
            ang = (k / 72.0) * 2.0 * math.pi + rng.uniform(-0.04, 0.04)
            spd = rng.uniform(170.0, 480.0)
            shards.append((
                CX + math.cos(ang) * ring_rs[rid],
                CY + math.sin(ang) * ring_rs[rid],
                math.cos(ang) * spd,
                math.sin(ang) * spd - rng.uniform(40.0, 140.0),
                rng.uniform(3.5, 8.0),
            ))
        events.append((rid, st, ring_rs[rid], shards))
    return events


def render_frame_pil(frame_idx, sim, assets, shatter_fx_list):
    t_now = frame_idx / float(FPS)
    t_ang, t_alpha, _unused, shake_amp = sim["misc"][frame_idx]

    if shake_amp > 0.3:
        sx = math.sin(frame_idx * 19.7) * shake_amp
        sy = math.cos(frame_idx * 23.3) * shake_amp
    else:
        sx = sy = 0.0
    cx, cy = CX + sx, CY + sy

    im = assets["bg"].copy()
    if abs(sx) > 0.5 or abs(sy) > 0.5:
        shifted = Image.new("RGB", (W, H), (20, 20, 22))
        shifted.paste(im, (int(round(sx)), int(round(sy))))
        im = shifted
    draw = ImageDraw.Draw(im)

    # 1) Expanding monochrome shockwaves on ring shatter
    for rid, st, r0, _shards in shatter_fx_list:
        dt_s = t_now - st
        if 0.0 <= dt_s < 0.75:
            frac = dt_s / 0.75
            wr = r0 + frac * 420.0
            v = int(235 * (1.0 - frac))
            draw.ellipse([cx - wr, cy - wr, cx + wr, cy + wr], outline=(v, v, v), width=max(2, int(8 * (1.0 - frac))))

    # 2) Rotating inner rings
    ring_rs = (145.0, 250.0, 355.0)
    ring_gaps = (22.0, 19.0, 17.0)
    alive_cnt = 0
    for r in range(3):
        ang, alive, hp_frac, flash = sim["rings"][frame_idx, r]
        if alive < 0.5:
            continue
        alive_cnt += 1
        rr = ring_rs[r]
        gap = ring_gaps[r]
        base = RING_COLORS[r]
        heat = max(0.0, 1.0 - hp_frac)
        c = tuple(int(min(255, base[k] + (255 - base[k]) * (heat * 0.65 + flash * 0.5))) for k in range(3))
        start_deg = math.degrees(ang) + gap
        end_deg = math.degrees(ang) + 360.0 - gap
        bbox = [cx - rr, cy - rr, cx + rr, cy + rr]
        draw.arc(bbox, start=start_deg, end=end_deg, fill=c, width=6)
        for cap_a in (ang + math.radians(gap), ang - math.radians(gap)):
            ex = cx + math.cos(cap_a) * rr
            ey = cy + math.sin(cap_a) * rr
            draw.ellipse([ex - 5, ey - 5, ex + 5, ey + 5], fill=(250, 250, 252))

    # 3) Crisp white-silver wall impact ticks
    fc = int(sim["flash_cnt"][frame_idx])
    for k in range(fc):
        fang, fr = sim["flashes"][frame_idx, k]
        deg = math.degrees(fang)
        draw.arc([cx - fr, cy - fr, cx + fr, cy + fr], start=deg - 7, end=deg + 7, fill=(250, 250, 255), width=8)

    # 4) Rotating central chrome turbine (orbiting bumper balls removed!)
    if t_alpha > 0.05:
        ca, sa = math.cos(t_ang), math.sin(t_ang)
        x1, y1 = cx - ca * TURBINE_LEN, cy - sa * TURBINE_LEN
        x2, y2 = cx + ca * TURBINE_LEN, cy + sa * TURBINE_LEN
        v_outer = int(140 * t_alpha)
        v_inner = int(238 * t_alpha)
        draw.line([(x1, y1), (x2, y2)], fill=(v_outer, v_outer, v_outer + 4), width=16)
        draw.line([(x1, y1), (x2, y2)], fill=(v_inner, v_inner, v_inner + 3), width=7)
        draw.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(v_inner, v_inner, v_inner), outline=(v_outer, v_outer, v_outer), width=3)

    # 5) 3,000 Studio-Lit Monochrome Micro-Spheres
    n_balls = int(sim["count"][frame_idx])
    bx_arr = sim["bx"][frame_idx]
    by_arr = sim["by"][frame_idx]
    bc_arr = sim["bc"][frame_idx]
    sprites = assets["sprites"]
    sp_r = assets["sp_r"]
    ox_i = int(round(sx)) - sp_r
    oy_i = int(round(sy)) - sp_r

    for i in range(n_balls):
        sp = sprites[int(bc_arr[i])]
        im.paste(sp, (int(bx_arr[i]) + ox_i, int(by_arr[i]) + oy_i), sp)

    # 6) Monochrome shatter shards
    for rid, st, _r0, shards in shatter_fx_list:
        dt_s = t_now - st
        if 0.0 <= dt_s < 1.1:
            life = 1.0 - (dt_s / 1.1)
            v = int(240 * life)
            col = (v, v, v)
            for x0, y0, vx0, vy0, sz0 in shards:
                px = x0 + vx0 * dt_s + sx
                py = y0 + vy0 * dt_s + 260.0 * dt_s * dt_s + sy
                r_s = sz0 * max(0.25, life)
                draw.ellipse([px - r_s, py - r_s, px + r_s, py + r_s], fill=col)

    # 7) Editorial Monochrome Noir HUD
    finale_t = sim["finale_t"]
    banner_text = "CAN 1 BALL FILL ALL 4 RINGS?"
    banner_col = (232, 232, 236)
    if finale_t is not None and t_now >= finale_t:
        banner_text = "100% ARENA FILLED"
        banner_col = (255, 255, 255)
    else:
        for rid, st, _r0, _sh in shatter_fx_list:
            if 0.0 <= (t_now - st) < 2.4:
                banner_text = f"RING {rid + 1} SHATTERED"
                banner_col = (255, 255, 255)

    draw.text((W * 0.5, 145), banner_text, fill=banner_col, font=assets["f_title"], anchor="mm")
    draw.text((W * 0.5, 248), f"{n_balls:,}", fill=(252, 252, 255), font=assets["f_count"], anchor="mm")
    draw.text((W * 0.5, 310), "BALLS", fill=(158, 158, 166), font=assets["f_sub"], anchor="mm")

    fill_pct = min(100, int(round(100.0 * n_balls / float(MAX_BALLS))))
    bar_w, bar_h = 680, 22
    bar_x0 = int(W * 0.5 - bar_w * 0.5)
    bar_y0 = 1622
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + bar_h], radius=11, fill=(26, 26, 30), outline=(128, 128, 136), width=2)
    fill_w = max(20, int(bar_w * (fill_pct / 100.0)))
    fill_col = (255, 255, 255) if fill_pct >= 99 else (206, 206, 214)
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fill_w, bar_y0 + bar_h], radius=11, fill=fill_col)

    stage_num = 4 - alive_cnt
    draw.text(
        (W * 0.5, 1685),
        f"STAGE {stage_num}/4   •   ARENA FILL: {fill_pct}%",
        fill=(212, 212, 220),
        font=assets["f_pill"],
        anchor="mm",
    )
    return im


def init_worker(sim, shatter_fx_list):
    global _ASSETS, _SIM_DATA, _SHATTER_FX
    _ASSETS = build_noir_assets()
    _SIM_DATA = sim
    _SHATTER_FX = shatter_fx_list


def worker_render_bytes(frame_idx):
    return render_frame_pil(frame_idx, _SIM_DATA, _ASSETS, _SHATTER_FX).tobytes()


# ==============================================================================
# 4. MONOCHROME NOIR 48 kHz STEREO AUDIO
# ==============================================================================
def synthesize_noir_audio(wav_path, sim):
    t0 = time.time()
    sr = 48000
    n_samples = int(sr * DURATION)
    audio = np.zeros((n_samples, 2), dtype=np.float32)

    pianos = []
    p_len = int(sr * 0.34)
    tp = np.arange(p_len, dtype=np.float32) / sr
    for hz in NOIR_PIANO_HZ:
        env = np.exp(-tp * 9.5) * (1.0 - np.exp(-tp * 520.0))
        sig = (
            0.62 * np.sin(2.0 * np.pi * hz * tp)
            + 0.24 * np.sin(2.0 * np.pi * hz * 2.0 * tp) * np.exp(-tp * 14.0)
            + 0.10 * np.sin(2.0 * np.pi * hz * 3.0 * tp) * np.exp(-tp * 22.0)
            + 0.04 * np.sin(2.0 * np.pi * hz * 4.0 * tp) * np.exp(-tp * 32.0)
        ) * env
        pianos.append(sig.astype(np.float32))

    clicks = []
    c_len = int(sr * 0.022)
    tc = np.arange(c_len, dtype=np.float32) / sr
    rng = np.random.default_rng(18)
    for f0 in (2150.0, 2550.0, 2950.0, 3350.0, 3750.0, 4150.0):
        env = np.exp(-tc * 240.0) * (1.0 - np.exp(-tc * 3800.0))
        sig = (
            0.55 * np.sin(2.0 * np.pi * f0 * tc)
            + 0.25 * np.sin(2.0 * np.pi * f0 * 1.62 * tc)
            + 0.20 * rng.standard_normal(c_len) * np.exp(-tc * 380.0)
        ) * env
        clicks.append(sig.astype(np.float32))

    b_len = int(sr * 0.11)
    tb = np.arange(b_len, dtype=np.float32) / sr
    bell_ping = (
        0.65 * np.sin(2.0 * np.pi * 1760.0 * tb) + 0.35 * np.sin(2.0 * np.pi * 2637.0 * tb)
    ) * np.exp(-tb * 36.0) * (1.0 - np.exp(-tb * 950.0))
    bell_ping = bell_ping.astype(np.float32)

    s_len = int(sr * 0.75)
    ts = np.arange(s_len, dtype=np.float32) / sr
    fsweep = 70.0 * np.exp(-ts * 4.5) + 27.0
    phase = 2.0 * np.pi * np.cumsum(fsweep) / sr
    thud = np.sin(phase) * np.exp(-ts * 4.4) * (1.0 - np.exp(-ts * 190.0))
    shat = (
        0.30 * np.sin(2.0 * np.pi * 1975.5 * ts) * np.exp(-ts * 10.0)
        + 0.22 * np.sin(2.0 * np.pi * 2489.0 * ts) * np.exp(-ts * 12.0)
        + 0.25 * rng.standard_normal(s_len) * np.exp(-ts * 26.0)
    )
    shatter_fx = (0.74 * thud + 0.30 * shat).astype(np.float32)

    def mix_mono(idx0, sig, gain, pan):
        if idx0 < 0 or idx0 >= n_samples:
            return
        end = min(n_samples, idx0 + len(sig))
        seg = sig[: end - idx0]
        gl = gain * math.sqrt(max(0.0, 0.5 * (1.0 - pan)))
        gr = gain * math.sqrt(max(0.0, 0.5 * (1.0 + pan)))
        audio[idx0:end, 0] += seg * gl
        audio[idx0:end, 1] += seg * gr

    wt, wpan, wv, wnote = sim["wall_ev"]
    wall_bkt = {}
    for i in range(len(wt)):
        t_ev = float(wt[i])
        bkt = int(t_ev * 28.0)
        cnt = wall_bkt.get(bkt, 0)
        if cnt >= 5:
            continue
        wall_bkt[bkt] = cnt + 1
        gain = (0.12 + 0.22 * float(wv[i])) / (1.0 + 0.18 * cnt)
        mix_mono(int(t_ev * sr), pianos[int(wnote[i])], gain, float(wpan[i]))

    bt, bpan, bv = sim["ball_ev"]
    ball_bkt = {}
    for i in range(len(bt)):
        t_ev = float(bt[i])
        bkt = int(t_ev * 50.0)
        cnt = ball_bkt.get(bkt, 0)
        if cnt >= 7:
            continue
        ball_bkt[bkt] = cnt + 1
        gain = (0.04 + 0.095 * float(bv[i])) / (1.0 + 0.20 * cnt)
        mix_mono(int(t_ev * sr), clicks[i % len(clicks)], gain, float(bpan[i]))

    pt, ppan, pv = sim["bump_ev"]
    bump_bkt = {}
    for i in range(len(pt)):
        t_ev = float(pt[i])
        bkt = int(t_ev * 32.0)
        cnt = bump_bkt.get(bkt, 0)
        if cnt >= 3:
            continue
        bump_bkt[bkt] = cnt + 1
        mix_mono(int(t_ev * sr), bell_ping, 0.075 + 0.09 * float(pv[i]), float(ppan[i]))

    for st in sim["shatter_ts"]:
        mix_mono(int(st * sr), shatter_fx, 0.85, 0.0)

    if sim["finale_t"] is not None:
        fin_len = int(sr * 2.8)
        tf = np.arange(fin_len, dtype=np.float32) / sr
        env = np.exp(-tf * 1.05) * (1.0 - np.exp(-tf * 24.0))
        chord = sum(np.sin(2.0 * np.pi * f * tf) for f in (130.81, 196.00, 233.08, 293.66, 311.13, 392.00)) * (0.13 * env)
        mix_mono(int(sim["finale_t"] * sr), chord.astype(np.float32), 0.72, 0.0)

    audio = np.tanh(audio * 1.35) * 0.92
    fade_n = int(sr * 0.45)
    audio[-fade_n:, :] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)[:, None]

    pcm = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    print(f"[Audio] Synthesized {DURATION}s Noir stereo 48kHz WAV in {time.time() - t0:.2f}s -> {wav_path}")


# ==============================================================================
# 5. MAIN ENTRYPOINT (SUPPORTS 20-WAY PARALLEL CHUNKS OR SINGLE RUN)
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(description="Render 45s 60fps Monochrome Noir 4-Ring Physics Masterpiece")
    parser.add_argument("--out", default="noir_masterpiece_45s_60fps.mp4", help="Output MP4 path")
    parser.add_argument("--audio-out", default="", help="Optional WAV output path (used by chunk 0 in parallel mode)")
    parser.add_argument("--qa-sheet", default="", help="Optional 8-panel QA proof sheet path")
    parser.add_argument("--chunk", type=int, default=-1, help="Parallel chunk index (0 .. total-chunks-1). -1 = full video")
    parser.add_argument("--total-chunks", type=int, default=20, help="Total parallel chunks (default 20)")
    parser.add_argument("--qa-only", action="store_true", help="Run full 45s C physics + audio + QA sheet only")
    parser.add_argument("--workers", type=int, default=max(1, mp.cpu_count()), help="Parallel render workers per runner")
    args = parser.parse_args()

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)

    sim = run_c_physics()
    shatter_fx_list = precompute_shatter_particles(sim["shatter_ts"])

    # Audio generation (for single-machine mode, --qa-only, or chunk 0 when --audio-out is set)
    wav_path = args.audio_out if args.audio_out else os.path.join(out_dir, "noir_audio.wav")
    if args.chunk <= 0:
        synthesize_noir_audio(wav_path, sim)

    # Optional 8-panel QA proof sheet
    if args.qa_sheet:
        assets = build_noir_assets()
        qa_times = [2, 8, 14, 20, 26, 32, 38, 44]
        pw, ph = 360, 640
        sheet = Image.new("RGB", (pw * 4, ph * 2), (18, 18, 20))
        for idx, sec in enumerate(qa_times):
            f_idx = min(TOTAL_FRAMES - 1, sec * FPS)
            panel = render_frame_pil(f_idx, sim, assets, shatter_fx_list).resize((pw, ph), Image.LANCZOS)
            sheet.paste(panel, ((idx % 4) * pw, (idx // 4) * ph))
        sheet.save(args.qa_sheet)
        print(f"[QA] Saved 8-panel proof sheet -> {args.qa_sheet}")

    if args.qa_only:
        print("[Done] --qa-only completed cleanly.")
        return

    # Determine frame slice
    if args.chunk >= 0:
        base_n = TOTAL_FRAMES // args.total_chunks
        rem = TOTAL_FRAMES % args.total_chunks
        f_start = args.chunk * base_n + min(args.chunk, rem)
        f_end = f_start + base_n + (1 if args.chunk < rem else 0)
        target_mp4 = args.out
        print(f"[Chunk {args.chunk:02d}/{args.total_chunks}] Rendering frames [{f_start}, {f_end}) ({f_end - f_start} frames) using {args.workers} workers...")
    else:
        f_start, f_end = 0, TOTAL_FRAMES
        target_mp4 = os.path.join(out_dir, "noir_video_only.mp4")
        print(f"[Render] Rendering all {TOTAL_FRAMES} frames using {args.workers} workers...")

    t_ren = time.time()
    # High-quality mezzanine chunk encode (final compression happens in assemble / post-mux pass)
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-c:v", "libx264", "-preset", "fast", "-crf", "15",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        target_mp4,
    ]
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    with mp.Pool(processes=args.workers, initializer=init_worker, initargs=(sim, shatter_fx_list)) as pool:
        for i, frame_bytes in enumerate(pool.imap(worker_render_bytes, range(f_start, f_end), chunksize=8)):
            proc.stdin.write(frame_bytes)

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg encode failed with exit code {proc.returncode}")

    mb = os.path.getsize(target_mp4) / (1024 * 1024)
    print(f"[Render] Encoded {f_end - f_start} frames in {time.time() - t_ren:.1f}s -> {target_mp4} ({mb:.2f} MB)")

    # If chunk mode, stop here (GitHub Actions assemble job concatenates & compresses all 20 chunks!)
    if args.chunk >= 0:
        return

    # Single-machine mode: mux + post-render compression pass
    compress_cmd = [
        "ffmpeg", "-y",
        "-i", target_mp4,
        "-i", wav_path,
        "-c:v", "libx264", "-preset", "slow", "-crf", "25",
        "-maxrate", "4.5M", "-bufsize", "9M",
        "-profile:v", "high", "-level", "4.2",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-movflags", "+faststart",
        "-shortest",
        args.out,
    ]
    subprocess.run(compress_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for tmp in (target_mp4, wav_path):
        if os.path.exists(tmp):
            os.remove(tmp)
    final_mb = os.path.getsize(args.out) / (1024 * 1024)
    print(f"[SUCCESS] Final compressed MP4 ready: {args.out} ({final_mb:.2f} MB)")


if __name__ == "__main__":
    main()