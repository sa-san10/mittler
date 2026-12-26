"""CFR exports share one clock across render chunks and setlist entries."""
from fractions import Fraction
from math import lcm


def frame_rate(fps, step=1):
    return Fraction(str(fps)).limit_denominator(1_000_000) / step


def boundary(frames, fps, units):
    """Round only the absolute boundary, never a series of individual lengths."""
    return round(frames * units / frame_rate(fps))


def movie_clock(fps, sample_rate=48000):
    # MP4 edit lists use the movie clock, which defaults to only 1000 ticks/s.
    num = frame_rate(fps).numerator
    scale = lcm(num, sample_rate)
    return ['-movie_timescale', str(scale if scale <= 2**31 - 1 else num)]


def video_concat(manifest, parts, fps):
    """Return FFmpeg input and copy options for generated, same-rate MP4s."""
    lines = []
    total = last = 0
    for name, frames in parts:
        total += frames
        end = boundary(total, fps, 1_000_000)
        lines.append(f'file {name}\nduration {(end-last)/1_000_000:.6f}\n')
        last = end
    manifest.write_text(''.join(lines), encoding='ascii')
    # PTS follows display order (including B frames), N follows decode order.
    # The first segment may be only one frame and have no decoder delay.
    rate = frame_rate(fps)
    tick = f'round({rate.denominator}/{rate.numerator}/TB)'
    timing = f'setts=pts=round(PTS/{tick})*{tick}:dts=(N-2)*{tick}:duration={tick}'
    return ['-f', 'concat', '-i', str(manifest.resolve())], ['-c:v', 'copy', '-bsf:v', timing]
