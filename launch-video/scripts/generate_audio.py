"""Synthesize a crisp, modern electronic 54.8s stereo launch soundtrack (116 BPM)
for the Axiara launch video using only Python stdlib.

Palette:
  - Warm Fender Rhodes electric piano voicings (FM bell tine + warm body + stereo tremolo)
  - Soft punchy electronic kick (pitch-swept + click + gentle tanh saturation)
  - Crisp rimshot/soft-clap & swung silky 16th-note shaker/hi-hat pocket
  - Gliding warm sub-bass with upper harmonics for laptop-speaker translation
  - Real per-kick sidechain ducking across Rhodes, sub-bass, and airy synth pad
  - Subtle filtered pluck arpeggio in stereo ping-pong delay
  - Dynamic 13-scene arrangement with Scene 11 drop-out breath & Scene 13 Fmaj9 lift
  - Frame-accurate F-major tactile SFX locked to every visual beat

Outputs: public/axiara-score-raw.wav -> mastered via ffmpeg into public/axiara-score.wav
"""

from __future__ import annotations

import array
import math
import random
import wave
from pathlib import Path

SR = 44100
DURATION = 54.8
N_SAMPLES = int(SR * DURATION)
BPM = 116.0
BEAT = 60.0 / BPM  # 0.51724s
SIXTEENTH = BEAT / 4.0
TWO_PI = 2.0 * math.pi


def clamp(v: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def midi_to_hz(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def smoothstep(x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x * x * (3.0 - 2.0 * x)


def energy_envelope(t: float) -> tuple[float, float]:
    """Returns (music_filter_open [0..1], drum_gain [0..1]) locked to the 13 scenes."""
    # S01 (0-2.7): intimate opening, zero drums
    if t < 2.7:
        return 0.35 + 0.15 * (t / 2.7), 0.0
    # S02 (2.7-6.2): rising gradient sweep, soft hat tease
    if t < 6.2:
        u = (t - 2.7) / 3.5
        return 0.48 + 0.38 * smoothstep(u), 0.0
    # S03-S05 (6.2-18.3): crisp groove drops in!
    if t < 18.3:
        return 0.88, 1.0
    # S06-S07 (18.3-28.6): slightly warmer tuck so UI clicks & card whooshes shine
    if t < 28.6:
        return 0.68, 0.84
    # S08 (28.6-32.7): slight dip on DISPROVED beat (30.95-32.25)
    if t < 32.7:
        if 30.95 <= t <= 32.25:
            return 0.56, 0.25
        return 0.80, 0.90
    # S09 (32.7-35.7): building back up to refine click
    if t < 35.7:
        u = (t - 32.7) / 3.0
        return 0.78 + 0.20 * u, 0.88 + 0.14 * u
    # S10 (35.7-39.8): peak crisp energy during progressive disclosure
    if t < 39.8:
        return 1.0, 1.06
    # S11 (39.8-41.6): clean editorial drop-out breath!
    if t < 41.6:
        return 0.54, 0.0
    # S12 (41.6-48.6): uplifting second drop
    if t < 48.6:
        return 0.98, 1.02
    # S13 (48.6-54.8): warm resolution, drums stop after 48.7
    u = (t - 48.6) / 6.2
    return 0.88 * (1.0 - 0.35 * u), 0.0


def main() -> None:
    rng = random.Random(20261231)

    # Separate buses so sidechain ducking & stereo reverb feel genuinely produced!
    bus_music_l = array.array("f", [0.0]) * N_SAMPLES
    bus_music_r = array.array("f", [0.0]) * N_SAMPLES
    bus_drums_l = array.array("f", [0.0]) * N_SAMPLES
    bus_drums_r = array.array("f", [0.0]) * N_SAMPLES
    bus_sfx_l = array.array("f", [0.0]) * N_SAMPLES
    bus_sfx_r = array.array("f", [0.0]) * N_SAMPLES
    bus_reverb_in = array.array("f", [0.0]) * N_SAMPLES
    sidechain = array.array("f", [1.0]) * N_SAMPLES

    def pan_gains(pan: float) -> tuple[float, float]:
        p = max(-0.96, min(0.96, pan))
        return math.sqrt(0.5 * (1.0 - p)), math.sqrt(0.5 * (1.0 + p))

    # ── Instrument 1: Soft Punchy Electronic Kick (+ writes sidechain duck curve) ──
    def add_kick(t0: float, amp: float = 0.78, duck_depth: float = 0.44) -> None:
        i0 = max(0, int(t0 * SR))
        dur = 0.29
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        phase = 0.0
        n = i1 - i0
        for k in range(n):
            dt = k / SR
            # Crisp punch envelope: 145 Hz -> 45 Hz fast pitch sweep
            freq = 45.0 + 102.0 * math.exp(-dt * 26.0)
            phase += TWO_PI * freq / SR
            body = math.sin(phase) * math.exp(-dt * 11.5)
            # Subtle warm transient click (first 5ms)
            click = math.sin(TWO_PI * 1950.0 * dt) * math.exp(-dt * 420.0) * 0.14
            # Slight soft saturation gives crisp presence on small speakers
            s = math.tanh((body + click) * 1.45) * amp
            if dt < 0.002:
                s *= dt / 0.002
            idx = i0 + k
            bus_drums_l[idx] += s
            bus_drums_r[idx] += s

        # Sidechain pump envelope (~190ms smooth recovery)
        sc_n = min(N_SAMPLES - i0, int(0.24 * SR))
        for k in range(sc_n):
            dt = k / SR
            if dt < 0.008:
                duck = 1.0 - duck_depth * (dt / 0.008)
            else:
                duck = 1.0 - duck_depth * math.exp(-(dt - 0.008) * 14.0)
            idx = i0 + k
            if duck < sidechain[idx]:
                sidechain[idx] = duck

    # ── Instrument 2: Crisp Rimshot / Soft Clap ──
    def add_rim_clap(t0: float, amp: float = 0.24, pan: float = 0.04) -> None:
        i0 = max(0, int(t0 * SR))
        dur = 0.14
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        gl, gr = pan_gains(pan)
        bp_lp = 0.0
        bp_hp = 0.0
        for k in range(i1 - i0):
            dt = k / SR
            # 3 micro-flam noise bursts create an organic stereo soft clap
            clap_env = (
                math.exp(-dt * 42.0) * 0.72
                + (math.exp(-(dt - 0.009) * 58.0) * 0.45 if dt >= 0.009 else 0.0)
                + (math.exp(-(dt - 0.017) * 32.0) * 0.55 if dt >= 0.017 else 0.0)
            )
            n_val = rng.uniform(-1.0, 1.0)
            bp_lp += 0.34 * (n_val - bp_lp)
            bp_hp += 0.07 * (bp_lp - bp_hp)
            noise_band = (bp_lp - bp_hp) * clap_env
            # Tight woody rim tone
            rim = (
                math.sin(TWO_PI * 760.0 * dt) * 0.55
                + math.sin(TWO_PI * 1680.0 * dt) * 0.25
            ) * math.exp(-dt * 85.0)
            val = (noise_band * 0.95 + rim * 0.34) * amp
            idx = i0 + k
            bus_drums_l[idx] += val * gl
            bus_drums_r[idx] += val * gr
            bus_reverb_in[idx] += val * 0.26

    # ── Instrument 3: Silky Closed Hat / Shaker ──
    def add_hat(t0: float, amp: float = 0.10, decay: float = 48.0, pan: float = 0.18) -> None:
        i0 = max(0, int(t0 * SR))
        dur = min(0.28, 6.0 / decay)
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        gl, gr = pan_gains(pan)
        prev = 0.0
        lp = 0.0
        for k in range(i1 - i0):
            dt = k / SR
            env = math.exp(-dt * decay)
            if dt < 0.0018:
                env *= dt / 0.0018
            n_val = rng.uniform(-1.0, 1.0)
            # Crisp high-pass noise for silky modern shaker/hat sheen
            hp = n_val - prev
            prev = 0.86 * prev + 0.14 * n_val
            lp += 0.62 * (hp - lp)
            val = lp * env * amp
            idx = i0 + k
            bus_drums_l[idx] += val * gl
            bus_drums_r[idx] += val * gr
            if decay < 20.0:
                bus_reverb_in[idx] += val * 0.22

    # ── Instrument 4: Warm Fender Rhodes / Electric Piano (FM tine + tremolo) ──
    def add_rhodes_chord(
        t0: float,
        dur: float,
        midis: list[float],
        amp: float = 0.19,
        brightness: float = 0.85,
        reverb_send: float = 0.38,
        tremolo_hz: float = 2.6,
        stagger: float = 0.011,
    ) -> None:
        for idx_n, m in enumerate(midis):
            nt0 = t0 + idx_n * stagger
            i0 = max(0, int(nt0 * SR))
            i1 = min(N_SAMPLES, int((nt0 + dur) * SR))
            if i1 <= i0:
                continue
            f = midi_to_hz(m)
            pan = ((idx_n / max(1, len(midis) - 1)) - 0.5) * 0.62
            gl, gr = pan_gains(pan)
            # Velocity warmth: lower notes fuller, upper notes delicate
            n_amp = amp * (1.08 - 0.045 * idx_n) / math.sqrt(len(midis))
            tine_amt = 0.32 * brightness * (1.0 + 0.18 * (idx_n / len(midis)))
            # Classic Rhodes gentle FM bell tine at 14:1 or 7:1 ratio
            mod_ratio = 7.0 if m < 65 else 4.0
            ph_base = rng.uniform(0.0, TWO_PI)
            trem_ph = idx_n * 0.55
            rel_s = int(min(0.45, dur * 0.35) * SR)
            n = i1 - i0
            for k in range(n):
                dt = k / SR
                if dt < 0.008:
                    att = dt / 0.008
                else:
                    att = 1.0
                rel = 1.0 if k < n - rel_s else ((n - k) / max(1, rel_s)) ** 1.6
                # Warm decaying body + fast-decaying glassy bell tine
                body_env = math.exp(-dt * 1.15) * att * rel
                tine_env = math.exp(-dt * 10.5) * att * rel
                ph = ph_base + TWO_PI * f * dt
                mod = math.sin(TWO_PI * (f * mod_ratio) * dt) * tine_env * tine_amt * 1.3
                sig = (
                    math.sin(ph + mod) * body_env
                    + 0.20 * math.sin(2.0 * ph) * body_env * brightness
                    + 0.06 * math.sin(3.0 * ph) * math.exp(-dt * 3.8) * brightness
                )
                # Subtle stereo autopan/tremolo warmth
                trem_l = 0.90 + 0.10 * math.sin(TWO_PI * tremolo_hz * dt + trem_ph)
                trem_r = 0.90 + 0.10 * math.sin(TWO_PI * tremolo_hz * dt + trem_ph + 1.45)
                vl = sig * n_amp * gl * trem_l
                vr = sig * n_amp * gr * trem_r
                pos = i0 + k
                bus_music_l[pos] += vl
                bus_music_r[pos] += vr
                bus_reverb_in[pos] += (vl + vr) * 0.5 * reverb_send

    # ── Instrument 5: Warm Gliding Sub-Bass (with mild harmonics for small speakers) ──
    def render_bass(segments: list[tuple[float, float, float]]) -> None:
        phase = 0.0
        cur_f = midi_to_hz(segments[0][2])
        for seg_idx, (t0, t1, midi) in enumerate(segments):
            target_f = midi_to_hz(midi)
            i0 = max(0, int(t0 * SR))
            i1 = min(N_SAMPLES, int(t1 * SR))
            n = i1 - i0
            if n <= 0:
                continue
            for k in range(n):
                dt = k / SR
                t = t0 + dt
                # Smooth 65ms portamento glide between roots!
                glide_c = 0.0026 if seg_idx > 0 else 1.0
                cur_f += (target_f - cur_f) * glide_c
                phase += TWO_PI * cur_f / SR
                # Subtle rhythmic sustain + warmth
                env = min(1.0, dt / 0.025)
                if k > n - int(0.06 * SR):
                    env *= (n - k) / max(1, int(0.06 * SR))
                _, d_gain = energy_envelope(t)
                b_gain = 0.25 if d_gain > 0.1 else (0.14 if t >= 48.6 else 0.0)
                if 39.8 <= t < 41.6:
                    b_gain = 0.11
                if t < 6.1:
                    b_gain = 0.08 * smoothstep((t - 3.6) / 2.2) if t > 3.6 else 0.0
                raw = math.sin(phase) + 0.28 * math.sin(2.0 * phase) + 0.08 * math.sin(3.0 * phase)
                val = math.tanh(raw * 1.18) * env * b_gain
                pos = i0 + k
                bus_music_l[pos] += val
                bus_music_r[pos] += val

    # ── Instrument 6: Airy Pluck Arpeggio (filtered triangle + ping-pong echo) ──
    def add_arp_pluck(t0: float, midi: float, amp: float = 0.055, pan: float = 0.0) -> None:
        i0 = max(0, int(t0 * SR))
        dur = 0.26
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        gl, gr = pan_gains(pan)
        f = midi_to_hz(midi)
        lp = 0.0
        for k in range(i1 - i0):
            dt = k / SR
            env = math.exp(-dt * 12.5)
            if dt < 0.004:
                env *= dt / 0.004
            # Soft warm triangle + slight 2nd harmonic
            tri = (2.0 / math.pi) * math.asin(math.sin(TWO_PI * f * dt))
            raw = tri + 0.22 * math.sin(TWO_PI * 2.0 * f * dt) * math.exp(-dt * 18.0)
            cutoff = 0.14 + 0.42 * math.exp(-dt * 16.0)
            lp += cutoff * (raw - lp)
            val = lp * env * amp
            pos = i0 + k
            bus_music_l[pos] += val * gl
            bus_music_r[pos] += val * gr
            bus_reverb_in[pos] += val * 0.34

    # ── Instrument 7: Tactile SFX helpers (in F major!) ──
    def add_sfx_tone(
        t0: float,
        dur: float,
        freq: float,
        amp: float,
        attack: float = 0.005,
        release: float = 0.16,
        pan: float = 0.0,
        harmonic2: float = 0.12,
        reverb_send: float = 0.32,
    ) -> None:
        i0 = max(0, int(t0 * SR))
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        gl, gr = pan_gains(pan)
        att_s = max(1, int(attack * SR))
        rel_s = max(1, int(release * SR))
        n = i1 - i0
        for k in range(n):
            u = k / max(1, n - 1)
            if k < att_s:
                env = smoothstep(k / att_s)
            elif k > n - rel_s:
                env = ((n - k) / rel_s) ** 2
            else:
                env = math.exp(-u * 2.2)
            ph = TWO_PI * freq * (k / SR)
            s = math.sin(ph) + harmonic2 * math.sin(2.0 * ph)
            val = s * amp * env
            pos = i0 + k
            bus_sfx_l[pos] += val * gl
            bus_sfx_r[pos] += val * gr
            bus_reverb_in[pos] += val * reverb_send

    def add_whoosh(
        t0: float,
        dur: float,
        amp: float,
        pan_start: float = -0.35,
        pan_end: float = 0.35,
        brightness: float = 0.16,
    ) -> None:
        i0 = max(0, int(t0 * SR))
        i1 = min(N_SAMPLES, int((t0 + dur) * SR))
        n = i1 - i0
        lp = 0.0
        lp2 = 0.0
        for k in range(n):
            u = k / max(1, n - 1)
            env = math.sin(math.pi * u) ** 1.65
            alpha = brightness * (0.16 + 0.84 * math.sin(math.pi * u))
            noise = rng.uniform(-1.0, 1.0)
            lp += alpha * (noise - lp)
            lp2 += (alpha * 0.72) * (lp - lp2)
            gl, gr = pan_gains(pan_start + (pan_end - pan_start) * u)
            val = lp2 * amp * env
            pos = i0 + k
            bus_sfx_l[pos] += val * gl
            bus_sfx_r[pos] += val * gr
            bus_reverb_in[pos] += val * 0.25

    def add_click(t0: float, amp: float = 0.18, pitch: float = 1520.0, pan: float = 0.0) -> None:
        i0 = max(0, int(t0 * SR))
        i1 = min(N_SAMPLES, int((t0 + 0.028) * SR))
        gl, gr = pan_gains(pan)
        ph = 0.0
        for k in range(i1 - i0):
            dt = k / SR
            u = dt / 0.028
            f = pitch * (1.0 - 0.56 * (u ** 0.7))
            ph += TWO_PI * f / SR
            s = math.sin(ph) * math.exp(-dt * 190.0) + math.sin(TWO_PI * 220.0 * dt) * math.exp(-dt * 240.0) * 0.65
            val = s * amp
            pos = i0 + k
            bus_sfx_l[pos] += val * gl
            bus_sfx_r[pos] += val * gr

    # ══════════════════════════════════════════════════════════════════════
    # 1. CHORD PROGRESSION: Fmaj9 → Dm11 → Bbmaj9 → C13sus4 (lush & modern!)
    # ══════════════════════════════════════════════════════════════════════
    # (start, duration, midi voicings, bass_midi, brightness, hit_style)
    sections = [
        # S01: Intimate Fmaj9 hold
        (0.05, 2.75, [53, 60, 64, 67, 69], 41, 0.72, "hold"),
        # S02: Warm rising swell
        (2.70, 3.60, [53, 60, 64, 67, 72], 41, 0.85, "swell"),
        # S03: Groove enters — Fmaj9 -> Dm11
        (6.20, 2.07, [53, 60, 64, 67, 72], 41, 0.92, "groove"),
        (8.27, 2.07, [50, 57, 60, 65, 67], 38, 0.90, "groove"),
        # S04: Bbmaj9 -> C13sus4
        (10.34, 1.85, [46, 53, 58, 62, 69], 46, 0.94, "groove"),
        (12.19, 1.80, [48, 55, 58, 62, 69], 48, 0.96, "groove"),
        # S05: Fmaj9 -> Dm11
        (13.99, 2.15, [53, 60, 64, 67, 69], 41, 0.88, "groove"),
        (16.14, 2.16, [50, 57, 60, 64, 67], 38, 0.86, "groove"),
        # S06-S07: Intimate Rhodes pocket (warmer brightness so UI SFX cuts cleanly)
        (18.30, 2.58, [46, 53, 58, 62, 65], 46, 0.72, "groove"),
        (20.88, 2.22, [48, 55, 58, 62, 67], 48, 0.70, "groove"),
        (23.10, 2.75, [53, 60, 64, 67, 72], 41, 0.74, "groove"),
        (25.85, 2.75, [50, 57, 60, 65, 67], 38, 0.72, "groove"),
        # S08: Submit -> DISPROVED brief harmonic tension (Gm11)
        (28.60, 2.35, [46, 53, 58, 62, 69], 46, 0.82, "groove"),
        (30.95, 1.75, [55, 58, 62, 65, 69], 43, 0.65, "hold"),
        # S09: C13sus4 building forward
        (32.70, 3.00, [48, 55, 58, 62, 69], 48, 0.92, "groove"),
        # S10: Peak energy Bbmaj9 -> C13sus4
        (35.70, 2.07, [46, 53, 58, 62, 69], 46, 1.00, "groove"),
        (37.77, 2.03, [48, 55, 58, 62, 69], 48, 1.04, "groove"),
        # S11: Signature editorial breath — single glowing Dm11 chord in reverb!
        (39.80, 1.90, [50, 57, 60, 64, 69], 38, 0.78, "hold"),
        # S12: Uplifting second drop — Fmaj9 -> Bbmaj9 -> C13sus4
        (41.60, 2.35, [53, 60, 64, 67, 72], 41, 0.98, "groove"),
        (43.95, 2.35, [46, 53, 58, 62, 69], 46, 1.00, "groove"),
        (46.30, 2.30, [48, 55, 58, 62, 69], 48, 1.02, "groove"),
        # S13: Big luminous Fmaj9 resolution!
        (48.62, 6.15, [53, 60, 64, 67, 69, 72, 76], 41, 0.96, "hold"),
    ]

    bass_segs: list[tuple[float, float, float]] = []
    for t0, dur, voicings, bass_m, bright, style in sections:
        bass_segs.append((t0, t0 + dur, bass_m))
        if style == "groove":
            # Sleek modern electronic Rhodes double-hit rhythm (downbeat + dotted syncopated push)
            add_rhodes_chord(t0, min(dur, BEAT * 2.4), voicings, amp=0.19, brightness=bright, reverb_send=0.38)
            if dur >= BEAT * 3.0:
                add_rhodes_chord(
                    t0 + BEAT * 2.5,
                    dur - BEAT * 2.5 + 0.15,
                    voicings,
                    amp=0.145,
                    brightness=bright * 0.92,
                    reverb_send=0.40,
                )
        else:
            add_rhodes_chord(
                t0,
                dur + 0.25,
                voicings,
                amp=0.20 if t0 >= 48.0 else 0.175,
                brightness=bright,
                reverb_send=0.48 if t0 >= 48.0 or (39.7 <= t0 <= 40.0) else 0.42,
                stagger=0.018 if t0 >= 48.0 else 0.013,
            )

    render_bass(bass_segs)

    # ══════════════════════════════════════════════════════════════════════
    # 2. 116 BPM GROOVE (soft punchy kick, rim/clap, swung silky shaker/hats)
    # ══════════════════════════════════════════════════════════════════════
    bar_t = 6.20
    bar_idx = 0
    while bar_t < 48.5:
        for b in range(4):
            bt = bar_t + b * BEAT
            if bt >= 48.5:
                break
            _, d_gain = energy_envelope(bt)
            if d_gain <= 0.02:
                continue

            # Kick: crisp four-on-the-floor with subtle variation (skip beat 3 occasionally in chill zone)
            kick_amp = 0.62 * d_gain
            if 18.3 <= bt < 28.6 and b == 2:
                add_kick(bt + BEAT * 0.5, amp=kick_amp * 0.72, duck_depth=0.32)
            else:
                add_kick(bt, amp=kick_amp, duck_depth=0.42)

            # Soft rim/clap on beats 2 & 4
            if b in (1, 3):
                human = rng.uniform(-0.003, 0.004)
                add_rim_clap(bt + human, amp=0.22 * d_gain, pan=0.05 if b == 1 else -0.05)

            # Swung 16th-note shaker/hat pocket
            for s in range(4):
                swing = SIXTEENTH * 0.10 if (s % 2 == 1) else 0.0
                ht = bt + s * SIXTEENTH + swing
                if ht >= 48.5:
                    break
                if s == 2:
                    # Off-beat open hat shimmer during high-energy sections
                    is_lift = (35.7 <= ht < 39.8) or (41.6 <= ht < 48.4)
                    add_hat(
                        ht,
                        amp=(0.11 if is_lift else 0.088) * d_gain,
                        decay=17.0 if is_lift else 34.0,
                        pan=0.22 if b % 2 == 0 else -0.22,
                    )
                else:
                    vel = 0.048 if s == 0 else 0.036
                    add_hat(ht, amp=vel * d_gain, decay=58.0, pan=0.28 if s % 2 == 0 else -0.28)
        bar_t += BEAT * 4.0
        bar_idx += 1

    # One soft warm closing kick impact right on Scene 13 confirmation (48.66s)
    add_kick(48.66, amp=0.58, duck_depth=0.36)

    # ══════════════════════════════════════════════════════════════════════
    # 3. LIGHT MODERN PLUCK ARPEGGIO (F major pentatonic sparkles)
    # ══════════════════════════════════════════════════════════════════════
    arp_scale = [69, 72, 74, 76, 79, 76, 74, 72]  # A4 C5 D5 E5 G5...
    at = 6.20
    a_step = 0
    while at < 48.4:
        if (6.2 <= at < 18.2) or (32.7 <= at < 39.6) or (41.6 <= at < 48.4):
            midi = arp_scale[a_step % len(arp_scale)]
            # Oct lift on peak sections
            if (35.7 <= at < 39.6) or (41.6 <= at < 48.4):
                if a_step % 4 == 3:
                    midi += 12
            amp = 0.042 if (10.2 <= at < 18.2) else 0.052
            pan = -0.38 if (a_step % 2 == 0) else 0.38
            add_arp_pluck(at, midi, amp=amp, pan=pan)
        at += BEAT * 0.5  # eighth-note shimmer
        a_step += 1

    # ══════════════════════════════════════════════════════════════════════
    # 4. FRAME-LOCKED TACTILE SFX (harmonized in F major!)
    # ══════════════════════════════════════════════════════════════════════
    # S01 (0-2.7): seed dot ping + delicate ascending pixel grains
    add_sfx_tone(0.08, 0.70, midi_to_hz(77), 0.13, attack=0.004, release=0.60, harmonic2=0.18)
    for idx in range(16):
        pt = 0.34 + idx * 0.105
        midi = [65, 69, 72, 74, 76, 77, 81][idx % 7]
        add_sfx_tone(pt, 0.11, midi_to_hz(midi), 0.032, attack=0.002, release=0.09, pan=math.sin(idx) * 0.5)
    add_sfx_tone(2.15, 0.85, midi_to_hz(72), 0.08, attack=0.008, release=0.72, pan=-0.2)
    add_sfx_tone(2.18, 0.85, midi_to_hz(77), 0.08, attack=0.008, release=0.72, pan=0.2)

    # S02 (2.7-6.2): rising gradient sweep
    add_whoosh(2.65, 1.85, 0.22, -0.35, 0.35, brightness=0.16)
    add_sfx_tone(3.88, 1.5, midi_to_hz(81), 0.068, attack=0.08, release=1.3, pan=0.15)
    add_sfx_tone(4.02, 1.5, midi_to_hz(84), 0.058, attack=0.08, release=1.3, pan=-0.15)

    # S03 pullback swell
    add_whoosh(6.05, 0.95, 0.17, 0.25, -0.25, brightness=0.14)

    # S04 signal pulses
    for i, m in enumerate([69, 72, 74, 77]):
        add_sfx_tone(10.85 + i * 0.22, 0.24, midi_to_hz(m), 0.048, attack=0.004, release=0.20, pan=-0.48)
        add_sfx_tone(11.65 + i * 0.22, 0.28, midi_to_hz(m + 7), 0.052, attack=0.004, release=0.24, pan=0.48)

    # S05 badge to corner icon
    add_whoosh(15.62, 1.48, 0.18, 0.0, -0.58, brightness=0.20)
    add_sfx_tone(17.12, 0.34, midi_to_hz(77), 0.06, attack=0.004, release=0.28, pan=-0.45)

    # S06 drawer clicks
    add_click(19.52, amp=0.22, pitch=1580.0, pan=0.42)
    add_whoosh(19.65, 0.65, 0.11, -0.6, -0.2, brightness=0.14)
    add_click(21.72, amp=0.22, pitch=1480.0, pan=-0.42)

    # S07 three card docks
    for i, dt in enumerate([26.28, 26.75, 27.22]):
        add_whoosh(dt - 0.34, 0.40, 0.09, (i - 1) * 0.5, (i - 1) * 0.15, brightness=0.22)
        add_sfx_tone(dt, 0.18, midi_to_hz([72, 76, 77][i]), 0.072, attack=0.003, release=0.15, pan=(i - 1) * 0.28)

    # S08 send click + subtle DISPROVED cue
    add_click(30.55, amp=0.26, pitch=1700.0, pan=0.28)
    add_whoosh(30.72, 0.78, 0.15, 0.3, 0.0, brightness=0.16)
    add_sfx_tone(31.22, 0.55, midi_to_hz(62), 0.060, attack=0.01, release=0.48, pan=-0.12)
    add_sfx_tone(31.34, 0.65, midi_to_hz(58), 0.064, attack=0.01, release=0.58, pan=0.12)

    # S09 return click
    add_click(35.05, amp=0.26, pitch=1780.0, pan=0.30)
    add_sfx_tone(35.08, 0.36, midi_to_hz(77), 0.068, attack=0.004, release=0.30, pan=0.2)

    # S10 progressive ticks
    for i, (st, midi) in enumerate([(36.50, 69), (37.36, 72), (38.50, 77), (39.44, 81)]):
        add_sfx_tone(st, 0.40, midi_to_hz(midi), 0.088, attack=0.004, release=0.34, pan=(i - 1.5) * 0.22)

    # S12 split ticks + Signed report lock chime
    for i, off in enumerate([0.48, 1.48, 2.54, 3.60, 4.60]):
        add_sfx_tone(41.6 + off + 0.34, 0.26, midi_to_hz(72 + i * 2), 0.048, attack=0.004, release=0.22, pan=-0.32)
    add_sfx_tone(46.72, 1.15, midi_to_hz(77), 0.095, attack=0.006, release=1.0, pan=-0.2)
    add_sfx_tone(46.76, 1.15, midi_to_hz(84), 0.090, attack=0.006, release=1.0, pan=0.2)

    # S13 emerald confirmation chord + rising gradient return bloom
    for i, m in enumerate([77, 81, 84, 88]):
        add_sfx_tone(48.72 + i * 0.06, 2.4, midi_to_hz(m), 0.085, attack=0.012, release=2.1, pan=(i - 1.5) * 0.28)
    add_whoosh(50.45, 2.1, 0.18, -0.3, 0.3, brightness=0.14)

    # ══════════════════════════════════════════════════════════════════════
    # 5. SIMPLE LUSH STEREO REVERB (4-delay feedback diffuser) + MIX
    # ══════════════════════════════════════════════════════════════════════
    rev_l = array.array("f", [0.0]) * N_SAMPLES
    rev_r = array.array("f", [0.0]) * N_SAMPLES
    comb_l = (int(0.0311 * SR), int(0.0397 * SR))
    comb_r = (int(0.0347 * SR), int(0.0439 * SR))
    fb = 0.62
    d_l0, d_l1 = comb_l
    d_r0, d_r1 = comb_r
    lp_rl = 0.0
    lp_rr = 0.0
    for i in range(N_SAMPLES):
        x = bus_reverb_in[i]
        v_l = x
        v_r = x
        if i >= d_l0:
            v_l += fb * rev_l[i - d_l0]
        if i >= d_l1:
            v_l += (fb * 0.65) * rev_l[i - d_l1]
        if i >= d_r0:
            v_r += fb * rev_r[i - d_r0]
        if i >= d_r1:
            v_r += (fb * 0.65) * rev_r[i - d_r1]
        # Warm velvet high-cut damping inside reverb tank
        lp_rl += 0.32 * (v_l * 0.42 - lp_rl)
        lp_rr += 0.32 * (v_r * 0.42 - lp_rr)
        rev_l[i] = lp_rl
        rev_r[i] = lp_rr

    # Final bus sum with sidechain ducking applied cleanly to music bus + subtle ping-pong echo
    pp_l = int(BEAT * 0.75 * SR)  # dotted-8th stereo shimmer
    pp_r = int(BEAT * 0.50 * SR)
    fade_in = int(0.06 * SR)
    fade_out = int(1.9 * SR)

    out_l = array.array("f", [0.0]) * N_SAMPLES
    out_r = array.array("f", [0.0]) * N_SAMPLES
    lp_ml = 0.0
    lp_mr = 0.0

    for i in range(N_SAMPLES):
        t = i / SR
        sc = sidechain[i]
        filt_open, _ = energy_envelope(t)
        # Gentle dynamic warm low-pass on music bus matching scene arc
        alpha = 0.16 + 0.78 * filt_open
        lp_ml += alpha * (bus_music_l[i] * sc - lp_ml)
        lp_mr += alpha * (bus_music_r[i] * sc - lp_mr)

        ml = lp_ml + (0.14 * out_r[i - pp_r] if i >= pp_r else 0.0)
        mr = lp_mr + (0.14 * out_l[i - pp_l] if i >= pp_l else 0.0)

        out_l[i] = ml * 0.90 + bus_drums_l[i] * 0.88 + bus_sfx_l[i] * 0.92 + rev_l[i] * 0.42
        out_r[i] = mr * 0.90 + bus_drums_r[i] * 0.88 + bus_sfx_r[i] * 0.92 + rev_r[i] * 0.42

    peak = 1e-6
    for i in range(N_SAMPLES):
        al = abs(out_l[i])
        ar = abs(out_r[i])
        if al > peak:
            peak = al
        if ar > peak:
            peak = ar
    norm = 0.88 / peak

    pcm = array.array("h")
    for i in range(N_SAMPLES):
        env = 1.0
        if i < fade_in:
            env = i / fade_in
        elif i > N_SAMPLES - fade_out:
            u = (N_SAMPLES - i) / fade_out
            env = u * u
        sl = math.tanh(out_l[i] * norm * 1.12) * env * 0.94
        sr = math.tanh(out_r[i] * norm * 1.12) * env * 0.94
        pcm.append(int(clamp(sl) * 32767))
        pcm.append(int(clamp(sr) * 32767))

    out_path = Path(__file__).resolve().parent.parent / "public" / "axiara-score-raw.wav"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    print(f"Wrote {out_path} ({DURATION:.1f}s @ {BPM:.0f} BPM, peak pre-norm={peak:.3f})")


if __name__ == "__main__":
    main()
