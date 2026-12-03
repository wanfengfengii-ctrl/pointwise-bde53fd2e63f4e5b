"""叠化校样的帧几何、精确权重与 PCM/清单生成。

帧就是 8000 Hz PCM 的一个采样，每拍 1600 帧（与 audition.playback 一致）。
本模块不访问数据库：输入是固定修订里的片段放置，输出是可复算的逐帧贡献。
"""
from __future__ import annotations

import io
import struct
import wave
from dataclasses import dataclass
from fractions import Fraction

from audition.playback import BEAT_SAMPLES, SAMPLE_RATE, _signal
from edit.store import DraftRevision
from sources.store import Recording

FRAME_PER_BEAT = BEAT_SAMPLES  # 1600
WINDOW_COUNT = 2
MIN_WINDOW_FRAMES = 2

# 清单 rule 字段的固定口径说明；service 签发的清单原样带上。
RULE_TEXT = (
    '三片按固定修订的片内顺序排列，输出帧号从零起、区间左闭右开：'
    '首片保留其在原稿目标坐标中的起点，首片之前已有的空拍在成品中仍为空帧；'
    '两片之间的重叠帧区间即对应接缝窗。'
    '窗 1 长度为 overlap1 帧、窗 2 长度为 overlap2 帧（均为不少于 2 的整数，'
    '且不超过相邻两片的较短片长）。窗内本地帧号 i 从 0 起，窗长 W：'
    '前片原始权重为 (W-1-i)/(W-1)，后片为 i/(W-1)；'
    '故窗首帧后片权重为 0、前片为 1，窗末帧前片权重为 0、后片为 1，'
    '除首末帧外两片权重均严格为正。只被一个窗覆盖的帧，有效权重就是该窗权重；'
    '同时被两个窗覆盖的帧（短中段同时落入前后接缝），把各窗赋予同一片段的原始权重'
    '相加后除以覆盖该帧的窗数，得到非负且合计为 1 的有效权重；'
    '不处于任何窗内的单片区权重为 1，逐样本保留原声音。'
    '每个输出帧只产生一个混合样本。PCM 样本由各贡献的原录帧整数样本乘以'
    '清单中的精确权重字符串（按 Fraction 解析）求和，再按就近取整、半数取偶'
    '（与 Python round(Fraction) 一致）转为有符号 16 位整数；'
    'WAV 为 8000 Hz、单声道、16 位 PCM。'
)


class CrossfadeDraftInvalid(ValueError):
    """固定修订不满足三片首尾相接、全有声的开办条件。"""


class CrossfadeWindowInvalid(ValueError):
    """窗长不是合法的至少两帧整数或超过相邻短片。"""


@dataclass(frozen=True)
class ClipFrames:
    clip_id: str
    recording_id: str
    source_start: int  # 录音内起始帧（含）
    length: int         # 片长（帧）


@dataclass(frozen=True)
class WindowPlan:
    window: int       # 1 或 2
    start: int        # 输出帧起（含）
    end: int          # 输出帧止（不含）
    overlap: int      # 窗长 = end - start

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class Contribution:
    clip_id: str
    recording_id: str
    source_frame: int
    weight: str  # 精确权重字符串，如 "1"、"0"、"599/2398"


@dataclass(frozen=True)
class CrossfadePlan:
    draft_id: int
    revision: int
    clips: tuple[ClipFrames, ClipFrames, ClipFrames]
    origin_frames: int  # 首片在原修订目标坐标中的起帧（其前为空帧）
    clip_starts: tuple[int, int, int]  # 各片在成品输出坐标中的起帧
    windows: tuple[WindowPlan, WindowPlan]
    overlaps: tuple[int, int]
    length_frames: int


def qualify_three_clips(revision: DraftRevision) -> tuple:
    """返回按目标起拍排序的三个片段；不合格抛 CrossfadeDraftInvalid。"""
    clips = tuple(sorted(revision.clips, key=lambda clip: clip.target.start))
    if len(clips) != WINDOW_COUNT + 1:
        raise CrossfadeDraftInvalid('叠化校样需要固定修订上恰好有三片片段')
    first, middle, last = clips
    if first.target.end != middle.target.start or middle.target.end != last.target.start:
        raise CrossfadeDraftInvalid('三片须在原稿时间轴上首尾相接，端点可以相接但不能有缺口')
    if any(clip.muted for clip in clips):
        raise CrossfadeDraftInvalid('叠化校样的三片都必须全有声，不能含静音选区')
    return clips


def _validate_overlap(value: int, window: int, adjacent_lengths: tuple[int, int]) -> int:
    if type(value) is not int:
        raise CrossfadeWindowInvalid(f'第 {window} 窗长度须为整数帧')
    if value < MIN_WINDOW_FRAMES:
        raise CrossfadeWindowInvalid(f'第 {window} 窗至少填 {MIN_WINDOW_FRAMES} 帧')
    limit = min(adjacent_lengths)
    if value > limit:
        raise CrossfadeWindowInvalid(
            f'第 {window} 窗为 {value} 帧，不能超过相邻短片的 {limit} 帧')
    return value


def build_plan(revision: DraftRevision, overlap1: int, overlap2: int) -> CrossfadePlan:
    """按“首片起点保留、两片顺序保留、扣除两处重叠”构造成品帧几何。"""
    clips = qualify_three_clips(revision)
    lengths = tuple(clip.target.length * FRAME_PER_BEAT for clip in clips)
    overlap1 = _validate_overlap(overlap1, 1, (lengths[0], lengths[1]))
    overlap2 = _validate_overlap(overlap2, 2, (lengths[1], lengths[2]))

    origin = clips[0].target.start * FRAME_PER_BEAT
    source_starts = tuple(clip.source.start * FRAME_PER_BEAT for clip in clips)
    frame_clips = tuple(
        ClipFrames(clip.clip_id, clip.recording_id, source_start, length)
        for clip, source_start, length in zip(clips, source_starts, lengths)
    )

    # 首片仍从原起点坐标开始；后片被前一个接缝向左拉入重叠区。
    start0 = origin
    start1 = origin + lengths[0] - overlap1          # 首窗起 = 次片入点
    window1 = WindowPlan(1, start1, origin + lengths[0], overlap1)

    start2 = start1 + lengths[1] - overlap2           # 次窗起 = 末片入点
    window2 = WindowPlan(2, start2, start1 + lengths[1], overlap2)

    clip_starts = (start0, start1, start2)
    length_frames = start2 + lengths[2]  # 成品从帧 0 到末片终点
    return CrossfadePlan(
        draft_id=revision.draft_id,
        revision=revision.number,
        clips=frame_clips,
        origin_frames=origin,
        clip_starts=clip_starts,
        windows=(window1, window2),
        overlaps=(overlap1, overlap2),
        length_frames=length_frames,
    )


def _weight_string(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f'{value.numerator}/{value.denominator}'


def build_contributions(plan: CrossfadePlan) -> tuple[tuple[Contribution, ...], ...]:
    """逐输出帧计算有效权重与原录帧号；每帧贡献按首片、中段、末片顺序排列。"""
    frames: list[tuple[Contribution, ...]] = []
    for frame in range(plan.length_frames):
        active = [
            index for index, (start, clip) in enumerate(zip(plan.clip_starts, plan.clips))
            if start <= frame < start + clip.length
        ]
        raw_weights = {index: Fraction(0) for index in active}
        covering_windows = 0
        for window in plan.windows:
            if window.start <= frame < window.end:
                covering_windows += 1
                local = frame - window.start
                denominator = window.overlap - 1  # W 个帧点、W-1 个线性间隔
                front_index = window.window - 1   # 窗 1：片0→片1；窗 2：片1→片2
                rear_index = window.window
                raw_weights[front_index] += Fraction(denominator - local, denominator)
                raw_weights[rear_index] += Fraction(local, denominator)

        contributions: list[Contribution] = []
        if not active:
            frames.append(())
            continue
        if covering_windows == 0:
            # 单片区：几何上只可能有一片。
            effective = {index: Fraction(1) for index in active}
        else:
            effective = {
                index: raw_weights[index] / covering_windows for index in active
            }
        total = sum(effective.values(), Fraction(0))
        if total != 1:
            raise RuntimeError(f'帧 {frame} 有效权重合计 {total} != 1')
        for index in active:
            clip = plan.clips[index]
            source_frame = clip.source_start + (frame - plan.clip_starts[index])
            contributions.append(Contribution(
                clip_id=clip.clip_id,
                recording_id=clip.recording_id,
                source_frame=source_frame,
                weight=_weight_string(effective[index]),
            ))
        frames.append(tuple(contributions))
    return tuple(frames)


_BEAT_SAMPLE_CACHE: dict[str, tuple[int, ...]] = {}


def beat_samples(value: str) -> tuple[int, ...]:
    """取一拍 1600 个 16 位样本（与 audition.playback._signal 同口径）。"""
    cached = _BEAT_SAMPLE_CACHE.get(value)
    if cached is None:
        cached = struct.unpack(f'<{BEAT_SAMPLES}h', _signal(value))
        _BEAT_SAMPLE_CACHE[value] = cached
    return cached


def recording_frame_sample(recording: Recording, source_frame: int) -> int:
    beat_index, within = divmod(source_frame, FRAME_PER_BEAT)
    return beat_samples(recording.beats[beat_index])[within]


def round_pcm(value: Fraction) -> int:
    """精确加权和 → 有符号 16 位整数：就近取整、半数取偶。"""
    rounded = round(value)  # Fraction.__round__ 为 round-half-to-even，返回 int
    if rounded < -32768:
        return -32768
    if rounded > 32767:
        return 32767
    return rounded


def render_track_samples(
    plan: CrossfadePlan,
    contributions: tuple[tuple[Contribution, ...], ...],
    recordings: dict[str, Recording],
) -> list[int]:
    """凭原录帧与清单权重复算整轨样本（与 WAV 输出同一函数，保证可复算）。"""
    samples: list[int] = []
    for frame, records in enumerate(contributions):
        if not records:
            samples.append(0)
            continue
        mixed = Fraction(0)
        for record in records:
            recording = recordings[record.recording_id]
            source = recording_frame_sample(recording, record.source_frame)
            mixed += Fraction(source) * Fraction(record.weight)
        samples.append(round_pcm(mixed))
    if len(samples) != plan.length_frames:
        raise RuntimeError('样本数与成品帧长不一致')
    return samples


def encode_wav(samples: list[int]) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as out:
        out.setparams((1, 2, SAMPLE_RATE, len(samples), 'NONE', 'not compressed'))
        out.writeframesraw(struct.pack(f'<{len(samples)}h', *samples))
    return buffer.getvalue()


def window_sample_slice(samples: list[int], window: WindowPlan) -> list[int]:
    return samples[window.start:window.end]


def build_manifest(plan: CrossfadePlan, contributions: tuple[tuple[Contribution, ...], ...]) -> dict:
    return {
        'draft_id': plan.draft_id,
        'revision': plan.revision,
        'length_frames': plan.length_frames,
        'rule': RULE_TEXT,
        'frames': [
            [
                {
                    'clip_id': item.clip_id,
                    'recording_id': item.recording_id,
                    'source_frame': item.source_frame,
                    'weight': item.weight,
                }
                for item in frame
            ]
            for frame in contributions
        ],
    }
