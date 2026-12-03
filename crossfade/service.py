"""叠化校样业务入口：开办、改窗、逐窗确认、按所见校样签发固定件。"""
from __future__ import annotations

import hashlib
import sqlite3
import struct
from dataclasses import dataclass

from crossfade import store
from crossfade.engine import (
    Contribution,
    CrossfadePlan,
    build_contributions,
    build_manifest,
    build_plan,
    encode_wav,
    render_track_samples,
)
from edit.revisions import get_revision
from publish.review import ReviewRecord, save_review
from publish.store import save_frozen_sample
from sources.catalog import require_recording
from sources.store import Recording


class CrossfadeNotFound(LookupError):
    pass


class ViewNotFound(LookupError):
    pass


class CrossfadeConflict(ValueError):
    pass


class HearingUnavailable(ValueError):
    """听样地址无法交付原听样（未知或已失效到不可确认）。"""


@dataclass(frozen=True)
class ViewBundle:
    proof: store.CrossfadeProof
    view: store.CrossfadeView
    plan: CrossfadePlan
    contributions: tuple[tuple[Contribution, ...], ...]
    recordings: dict[str, Recording]
    samples: list[int]
    audio: bytes


def require_proof(db: sqlite3.Connection, proof_id: str) -> store.CrossfadeProof:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        raise CrossfadeNotFound('无此叠化校样')
    return proof


def load_bundle(
    db: sqlite3.Connection, proof: store.CrossfadeProof, view: store.CrossfadeView
) -> ViewBundle:
    revision = get_revision(db, proof.draft_id, proof.revision)
    plan = build_plan(revision, view.overlap1, view.overlap2)
    contributions = build_contributions(plan)
    recordings = {
        clip.recording_id: require_recording(db, clip.recording_id) for clip in plan.clips
    }
    samples = render_track_samples(plan, contributions, recordings)
    audio = encode_wav(samples)
    return ViewBundle(proof, view, plan, contributions, recordings, samples, audio)


def load_current_bundle(db: sqlite3.Connection, proof: store.CrossfadeProof) -> ViewBundle:
    view = store.get_view(db, proof.proof_id, proof.current_seq)
    if view is None:  # 理论上不会发生
        raise ViewNotFound('校样当前版本缺失')
    return load_bundle(db, proof, view)


def load_view_by_token(db: sqlite3.Connection, proof: store.CrossfadeProof, raw: str) -> ViewBundle:
    seq = store.parse_view_token(raw)
    view = store.get_view(db, proof.proof_id, seq)
    if view is None:
        raise ViewNotFound('该校样版本不存在')
    return load_bundle(db, proof, view)


def open_proof(
    db: sqlite3.Connection, draft_id: int, revision_number: int, overlap1: int, overlap2: int
) -> store.CrossfadeProof:
    # 先读固定修订并校验三片资格与窗长，不合格不落任何校样记录。
    revision = get_revision(db, draft_id, revision_number)
    build_plan(revision, overlap1, overlap2)
    return store.create_proof_record(db, draft_id, revision_number, overlap1, overlap2)


def _contribution_slice(
    contributions: tuple[tuple[Contribution, ...], ...], start: int, end: int
) -> list[list[dict]]:
    return [
        [
            {'clip_id': item.clip_id, 'recording_id': item.recording_id,
             'source_frame': item.source_frame, 'weight': item.weight}
            for item in frame
        ]
        for frame in contributions[start:end]
    ]


def _window_pcm_sha(samples: list[int], start: int, end: int) -> str:
    pcm = struct.pack(f'<{end - start}h', *samples[start:end])
    return hashlib.sha256(pcm).hexdigest()


def change_window(
    db: sqlite3.Connection, proof_id: str, view_raw: str, window: int, frames: int
) -> store.CrossfadeProof:
    proof = require_proof(db, proof_id)
    try:
        requested_seq = store.parse_view_token(view_raw)
    except ValueError as error:
        raise ValueError('view 标识格式错误') from error
    if requested_seq != proof.current_seq:
        raise CrossfadeConflict('所见整轨版本已过时，请刷新校样页后再改窗')
    if window not in (1, 2):
        raise ValueError('窗号只能是 1 或 2')
    if store.get_confirmation(db, proof.proof_id, window) is not None:
        raise CrossfadeConflict(f'第 {window} 窗已确认；修改只针对未确认窗')

    current_view = store.get_view(db, proof.proof_id, proof.current_seq)
    assert current_view is not None
    overlaps = [current_view.overlap1, current_view.overlap2]
    overlaps[window - 1] = frames

    revision = get_revision(db, proof.draft_id, proof.revision)
    candidate_plan = build_plan(revision, overlaps[0], overlaps[1])
    candidate_contributions = build_contributions(candidate_plan)
    candidate_recordings = {
        clip.recording_id: require_recording(db, clip.recording_id) for clip in candidate_plan.clips
    }
    candidate_samples = render_track_samples(
        candidate_plan, candidate_contributions, candidate_recordings)

    # 已确认窗的“帧位、声音、贡献”三项必须与确认快照逐项一致，否则整笔拒绝。
    for confirmed in store.list_confirmations(db, proof.proof_id):
        other = confirmed.window
        candidate_window = candidate_plan.windows[other - 1]
        if (candidate_window.start, candidate_window.end) != (confirmed.start, confirmed.end):
            raise CrossfadeConflict(
                f'修改第 {window} 窗会移动已确认第 {other} 窗的帧位 '
                f'[{confirmed.start}, {confirmed.end}) → '
                f'[{candidate_window.start}, {candidate_window.end})，'
                '已确认窗三项发生变化，整笔修改拒绝，原校样与确认保留')
        candidate_slice = _contribution_slice(
            candidate_contributions, candidate_window.start, candidate_window.end)
        if candidate_slice != confirmed.snapshot[2]:
            raise CrossfadeConflict(
                f'修改第 {window} 窗会改变已确认第 {other} 窗的逐帧贡献'
                '（共享帧的混合权重或参与片段变化），已确认窗三项发生变化，'
                '整笔修改拒绝，原校样与确认保留')
        candidate_sha = _window_pcm_sha(
            candidate_samples, candidate_window.start, candidate_window.end)
        if candidate_sha != confirmed.audio_sha256:
            raise CrossfadeConflict(
                f'修改第 {window} 窗会改变已确认第 {other} 窗的声音，'
                '已确认窗三项发生变化，整笔修改拒绝，原校样与确认保留')

    store.append_view(db, proof, overlaps[0], overlaps[1])
    return require_proof(db, proof_id)


def confirm_window(
    db: sqlite3.Connection, proof_id: str, window: int, heard: str
) -> store.Confirmation:
    proof = require_proof(db, proof_id)
    if window not in (1, 2):
        raise ValueError('窗号只能是 1 或 2')
    hearing = store.get_hearing(db, heard or '')
    if (hearing is None or hearing.proof_id != proof.proof_id
            or hearing.window != window):
        raise HearingUnavailable('该听样地址无法交付本校样本窗的听样，不能确认')
    if hearing.view_seq != proof.current_seq:
        raise HearingUnavailable('该听样已随校样改窗失效，请播放当前听样后再确认')

    existing = store.get_confirmation(db, proof.proof_id, window)
    if existing is not None:
        if existing.heard == heard:
            return existing  # 同一确认重复提交，幂等受理
        raise CrossfadeConflict(f'第 {window} 窗已经确认，不能用另一个听样重复确认')

    bundle = load_current_bundle(db, proof)
    window_plan = bundle.plan.windows[window - 1]
    pcm_sha = _window_pcm_sha(bundle.samples, window_plan.start, window_plan.end)
    snapshot_contributions = _contribution_slice(
        bundle.contributions, window_plan.start, window_plan.end)
    confirmation = store.Confirmation(
        proof_id=proof.proof_id,
        window=window,
        heard=hearing.token,
        view_seq=proof.current_seq,
        start=window_plan.start,
        end=window_plan.end,
        audio_sha256=pcm_sha,
        snapshot=(window_plan.start, window_plan.end, snapshot_contributions),
    )
    store.save_confirmation(db, confirmation)
    return confirmation


def issue_receipt(db: sqlite3.Connection, proof_id: str, view_raw: str) -> str:
    proof = require_proof(db, proof_id)
    try:
        requested_seq = store.parse_view_token(view_raw)
    except ValueError as error:
        raise ValueError('view 标识格式错误') from error
    if requested_seq != proof.current_seq:
        raise CrossfadeConflict('签发所依据的整轨所见版本已过时，请打开当前校样页签发')
    if proof.receipt:
        return proof.receipt  # 已签发：按号复领同一固定件，不另开号

    confirmations = store.list_confirmations(db, proof.proof_id)
    if len(confirmations) != 2 or {item.window for item in confirmations} != {1, 2}:
        raise CrossfadeConflict('两窗均逐窗确认后，才可按所见校样签发')

    bundle = load_current_bundle(db, proof)
    manifest = build_manifest(bundle.plan, bundle.contributions)
    manifest['confirmations'] = [
        {'window': item.window, 'start': item.start, 'end': item.end, 'heard': item.heard}
        for item in sorted(confirmations, key=lambda item: item.window)
    ]
    # 叠化双窗确认是该固定修订的审定结论；同时写入普通审核表以沿用固定件外键与领取链路。
    save_review(db, ReviewRecord(proof.draft_id, proof.revision))
    frozen = save_frozen_sample(
        db, ReviewRecord(proof.draft_id, proof.revision), bundle.audio, manifest)
    store.set_proof_receipt(db, proof.proof_id, frozen.receipt)
    return frozen.receipt


def state_payload(db: sqlite3.Connection, proof: store.CrossfadeProof) -> dict:
    bundle = load_current_bundle(db, proof)
    confirmed = {item.window: item for item in store.list_confirmations(db, proof.proof_id)}
    windows = []
    for window_plan in bundle.plan.windows:
        window = window_plan.window
        windows.append({
            'window': window,
            'start': window_plan.start,
            'end': window_plan.end,
            'heard': store.hearing_token(proof.proof_id, proof.current_seq, window),
            'confirmed': window in confirmed,
        })
    return {
        'draft_id': proof.draft_id,
        'revision': proof.revision,
        'length_frames': bundle.plan.length_frames,
        'view': store.view_token(proof.current_seq),
        'windows': windows,
    }
