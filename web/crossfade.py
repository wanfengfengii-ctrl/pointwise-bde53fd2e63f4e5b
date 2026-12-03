"""叠化校样的网页处理：开办、校样页、状态/资源、改窗、确认与签发。"""
from __future__ import annotations

import sqlite3
from html import escape

from crossfade import store
from crossfade.engine import CrossfadeDraftInvalid, CrossfadeWindowInvalid
from crossfade.service import (
    CrossfadeConflict,
    CrossfadeNotFound,
    HearingUnavailable,
    ViewBundle,
    ViewNotFound,
    change_window,
    confirm_window,
    issue_receipt,
    load_bundle,
    load_current_bundle,
    load_view_by_token,
    open_proof,
    state_payload,
)
from web.edit_forms import form_integer
from web.workspace import Response, _data, _redirect, error_page, page


def _audio_response(body: bytes) -> Response:
    return Response(200, 'audio/wav', body)


def _contribution_html(records) -> str:
    items = []
    for item in records:
        items.append(
            '<span class="contrib" '
            f'data-clip="{escape(item.clip_id)}" '
            f'data-recording="{escape(item.recording_id)}" '
            f'data-source-frame="{item.source_frame}" '
            f'data-weight="{escape(item.weight)}">'
            f'{escape(item.clip_id)} · {escape(item.recording_id)} 原帧 {item.source_frame} '
            f'· 权重 {escape(item.weight)}</span>')
    return '<br>'.join(items)


def _window_table(bundle: ViewBundle, window_index: int) -> str:
    plan_window = bundle.plan.windows[window_index]
    rows = []
    for frame in range(plan_window.start, plan_window.end):
        records = bundle.contributions[frame]
        rows.append(
            f'<tr data-window="{plan_window.window}" data-frame="{frame}">'
            f'<th scope="row">{frame}</th><td>{_contribution_html(records) or "—"}</td></tr>')
    return (f'<details><summary>逐帧贡献表（{plan_window.end - plan_window.start} 帧）</summary>'
            f'<table class="frame-table"><thead><tr><th>输出帧</th><th>贡献（片段 · 录音原帧 · 有效权重）</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></details>')


def render_crossfade_page(
    db: sqlite3.Connection,
    proof_id: str,
    *,
    status: int = 200,
    message: str = '',
) -> Response:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        return error_page('无此叠化校样', 404)
    bundle = load_current_bundle(db, proof)
    confirmations = store.list_confirmations(db, proof.proof_id)
    conf_by_window = {item.window: item for item in confirmations}
    notice = (f'<p class="error" role="alert">{escape(message)}</p>' if message
              else '<p role="status">校样绑定开办时的固定修订；逐窗核对帧位、声音与贡献后确认，两窗齐备方可签发。</p>')
    view_token = store.view_token(proof.current_seq)
    full_url = f'/crossfades/{proof.proof_id}/audio.wav?view={view_token}'
    manifest_url = f'/crossfades/{proof.proof_id}/manifest.json?view={view_token}'
    state_url = f'/crossfades/{proof.proof_id}/state.json'
    receipt_html = ''
    freeze_form = f'''<form id="crossfade-freeze" method="post"
          action="/crossfades/{proof.proof_id}/freeze">
        <input type="hidden" name="view" value="{view_token}">
        <button>两窗均已确认，按所见校样签发并领取 WAV</button>
      </form>'''
    if proof.receipt:
        receipt_html = (f'<p class="confirmed" id="crossfade-receipt">已签发领取号 '
                        f'<a href="/receipts/{proof.receipt}">{proof.receipt}</a> · '
                        f'<a href="/receipts/{proof.receipt}/audio.wav">同一 WAV</a> · '
                        f'<a href="/receipts/{proof.receipt}/manifest.json">确认与逐帧贡献清单</a>'
                        f'（重开后仍可按号复领）</p>')
    windows_html = ''.join(
        _window_card(bundle, index, conf_by_window.get(index + 1))
        for index in range(2)
    )
    content = f'''{notice}
      <p id="crossfade-head" data-proof="{escape(proof.proof_id)}" data-draft="{proof.draft_id}"
         data-revision="{proof.revision}" data-view="{view_token}"
         data-length="{bundle.plan.length_frames}">
        校样号 {escape(proof.proof_id)} · 稿 <a href="/drafts/{proof.draft_id}?rev={proof.revision}">{proof.draft_id}</a>
        · 固定修订 r{proof.revision} · 整轨 {bundle.plan.length_frames} 帧 · 当前所见 {view_token}
        · <a href="{state_url}">state.json</a>
      </p>
      <section><h2>整轨播放（扣除两处重叠后的成品）</h2>
        <audio controls preload="none" src="{full_url}"></audio>
        <p><a href="{full_url}" download>下载整轨 WAV</a> · <a href="{manifest_url}">逐帧出处清单 manifest.json</a></p>
        <ul>
          <li>首窗 [{bundle.plan.windows[0].start}, {bundle.plan.windows[0].end})，长 {bundle.plan.windows[0].overlap} 帧</li>
          <li>次窗 [{bundle.plan.windows[1].start}, {bundle.plan.windows[1].end})，长 {bundle.plan.windows[1].overlap} 帧</li>
        </ul>
      </section>
      <section aria-label="两处接缝窗">{windows_html}</section>
      <section><h2>签发</h2>{receipt_html}{freeze_form}</section>'''
    return page(f'叠化校样 {proof.proof_id}', content, status)


def _window_card(bundle: ViewBundle, index: int, confirmed: store.Confirmation | None) -> str:
    window_plan = bundle.plan.windows[index]
    window = window_plan.window
    current_heard = store.hearing_token(bundle.proof.proof_id, bundle.proof.current_seq, window)
    audio_url = (f'/crossfades/{bundle.proof.proof_id}/window.wav'
                 f'?window={window}&heard={current_heard}')
    if confirmed is not None:
        status_html = (
            f'<p class="confirmed" data-window="{window}" data-confirmed="1">'
            f'第 {window} 窗已确认：帧位 [{confirmed.start}, {confirmed.end})，'
            f'所确认听样 <code>{escape(confirmed.heard)}</code></p>')
        edit_form = ''
        confirm_form = ''
    else:
        status_html = f'<p data-window="{window}" data-confirmed="0">第 {window} 窗待确认。</p>'
        current_frames = bundle.view.overlap1 if window == 1 else bundle.view.overlap2
        edit_form = f'''<form id="crossfade-overlap-{window}" method="post"
              action="/crossfades/{bundle.proof.proof_id}/overlap">
          <input type="hidden" name="view" value="{store.view_token(bundle.proof.current_seq)}">
          <input type="hidden" name="window" value="{window}">
          <label>第 {window} 窗长度（帧，≥2 且不超过相邻短片）
            <input name="frames" type="number" min="2" value="{current_frames}" required></label>
          <button>改窗并刷新校样</button>
        </form>'''
        confirm_form = f'''<form id="crossfade-confirm-{window}" method="post"
              action="/crossfades/{bundle.proof.proof_id}/confirm">
          <input type="hidden" name="window" value="{window}">
          <input type="hidden" name="heard" value="{escape(current_heard)}">
          <button>确认第 {window} 窗的帧位、声音与贡献</button>
        </form>'''
    return f'''<section class="window-card" data-window="{window}">
        <h3>接缝窗 {window} · 输出帧 [{window_plan.start}, {window_plan.end})
          · 长 {window_plan.end - window_plan.start} 帧</h3>
        <audio controls preload="none" src="{audio_url}"></audio>
        <p><a href="{audio_url}" download>下载本窗听样 WAV</a></p>
        {status_html}{edit_form}{confirm_form}
        {_window_table(bundle, index)}
      </section>'''


def render_draft_crossfade_section(
    db: sqlite3.Connection, draft_id: int, revision_number: int,
    fields: dict[str, str] | None = None,
) -> str:
    proofs = store.list_proofs_for_draft(db, draft_id)
    items = ''.join(
        f'<li><a href="/crossfades/{escape(proof.proof_id)}">{escape(proof.proof_id)}</a> '
        f'· 绑定 r{proof.revision} · 当前 V{proof.current_seq}'
        f'{" · 已签发 " + escape(proof.receipt) if proof.receipt else " · 未签发"}</li>'
        for proof in proofs) or '<li>本稿还没有叠化校样</li>'
    values = fields or {}
    overlap1 = escape(values.get('overlap1', '1200'))
    overlap2 = escape(values.get('overlap2', '1200'))
    return f'''<section><h2>叠化校样（三片首尾相接、全有声）</h2>
      <p>对当前所见正式修订 r{revision_number} 开办双接缝叠化；每窗填不少于 2 帧的整数，
        且不超过相邻短片。开办后在校样页播放整轨与两窗听样，逐窗确认后签发。</p>
      <form id="crossfade-create" method="post" action="/drafts/{draft_id}/crossfades">
        <input type="hidden" name="revision" value="{revision_number}">
        <label>首窗 overlap1（帧） <input name="overlap1" type="number" min="2" value="{overlap1}" required></label>
        <label>次窗 overlap2（帧） <input name="overlap2" type="number" min="2" value="{overlap2}" required></label>
        <button>开办叠化校样</button>
      </form>
      <h3>本稿校样</h3><ul>{items}</ul></section>'''


def handle_crossfade_create(db: sqlite3.Connection, draft_id: int, fields: dict[str, str]) -> Response:
    try:
        revision = form_integer(fields.get('revision', ''), '正式修订号', identifier=True)
        overlap1 = form_integer(fields.get('overlap1', ''), '首窗长度')
        overlap2 = form_integer(fields.get('overlap2', ''), '次窗长度')
        proof = open_proof(db, draft_id, revision, overlap1, overlap2)
    except (CrossfadeDraftInvalid, CrossfadeWindowInvalid, ValueError) as error:
        from web.workspace import render_workspace
        try:
            return render_workspace(db, draft_id, revision if 'revision' in locals() else None,
                                    status=400, message=str(error),
                                    crossfade_fields=fields)
        except Exception:
            return error_page(str(error), 400)
    return _redirect(f'/crossfades/{proof.proof_id}')


def handle_crossfade_page(db: sqlite3.Connection, proof_id: str) -> Response:
    return render_crossfade_page(db, proof_id)


def handle_crossfade_state(db: sqlite3.Connection, proof_id: str) -> Response:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        return error_page('无此叠化校样', 404)
    return _data(state_payload(db, proof))


def handle_crossfade_audio(db: sqlite3.Connection, proof_id: str, view_raw: str) -> Response:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        return error_page('无此叠化校样', 404)
    try:
        bundle = load_view_by_token(db, proof, view_raw) if view_raw else load_current_bundle(db, proof)
    except ViewNotFound as error:
        return error_page(str(error), 404)
    except ValueError as error:
        return error_page(str(error), 400)
    return _audio_response(bundle.audio)


def handle_crossfade_manifest(db: sqlite3.Connection, proof_id: str, view_raw: str) -> Response:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        return error_page('无此叠化校样', 404)
    try:
        bundle = load_view_by_token(db, proof, view_raw) if view_raw else load_current_bundle(db, proof)
    except ViewNotFound as error:
        return error_page(str(error), 404)
    except ValueError as error:
        return error_page(str(error), 400)
    from crossfade.engine import build_manifest
    return _data(build_manifest(bundle.plan, bundle.contributions))


def handle_window_audio(db: sqlite3.Connection, proof_id: str, window_raw: str, heard: str) -> Response:
    proof = store.get_proof(db, proof_id)
    if proof is None:
        return error_page('无此叠化校样', 404)
    try:
        window = form_integer(window_raw, '窗号', identifier=True)
    except ValueError as error:
        return error_page(str(error), 400)
    if window not in (1, 2):
        return error_page('窗号只能是 1 或 2', 400)
    hearing = store.get_hearing(db, heard or '')
    if (hearing is None or hearing.proof_id != proof.proof_id or hearing.window != window):
        return error_page('无法交付该听样地址所指的窗听样', 409)
    view = store.get_view(db, proof.proof_id, hearing.view_seq)
    if view is None:
        return error_page('该听样对应的校样版本已不存在', 409)
    bundle = load_bundle(db, proof, view)
    window_plan = bundle.plan.windows[window - 1]
    pcm = bundle.samples[window_plan.start:window_plan.end]
    from crossfade.engine import encode_wav
    return _audio_response(encode_wav(pcm))


def handle_crossfade_action(
    db: sqlite3.Connection, proof_id: str, action: str, fields: dict[str, str]
) -> Response:
    if action == 'overlap':
        return _action_overlap(db, proof_id, fields)
    if action == 'confirm':
        return _action_confirm(db, proof_id, fields)
    if action == 'freeze':
        return _action_freeze(db, proof_id, fields)
    return error_page('无此叠化办理动作', 404)


def _action_overlap(db: sqlite3.Connection, proof_id: str, fields: dict[str, str]) -> Response:
    try:
        view_raw = fields.get('view', '')
        window = form_integer(fields.get('window', ''), '窗号', identifier=True)
        frames = form_integer(fields.get('frames', ''), '窗长度')
        change_window(db, proof_id, view_raw, window, frames)
    except CrossfadeNotFound as error:
        return error_page(str(error), 404)
    except (CrossfadeConflict, HearingUnavailable) as error:
        return render_crossfade_page(db, proof_id, status=409, message=str(error))
    except (CrossfadeDraftInvalid, CrossfadeWindowInvalid, ValueError) as error:
        proof = store.get_proof(db, proof_id)
        if proof is None:
            return error_page('无此叠化校样', 404)
        return render_crossfade_page(db, proof_id, status=400, message=str(error))
    return _redirect(f'/crossfades/{proof_id}')


def _action_confirm(db: sqlite3.Connection, proof_id: str, fields: dict[str, str]) -> Response:
    try:
        window = form_integer(fields.get('window', ''), '窗号', identifier=True)
        heard = fields.get('heard', '')
        confirm_window(db, proof_id, window, heard)
    except CrossfadeNotFound as error:
        return error_page(str(error), 404)
    except (CrossfadeConflict, HearingUnavailable) as error:
        return render_crossfade_page(db, proof_id, status=409, message=str(error))
    except ValueError as error:
        return render_crossfade_page(db, proof_id, status=400, message=str(error))
    return _redirect(f'/crossfades/{proof_id}')


def _action_freeze(db: sqlite3.Connection, proof_id: str, fields: dict[str, str]) -> Response:
    try:
        receipt = issue_receipt(db, proof_id, fields.get('view', ''))
    except CrossfadeNotFound as error:
        return error_page(str(error), 404)
    except CrossfadeConflict as error:
        return render_crossfade_page(db, proof_id, status=409, message=str(error))
    except ValueError as error:
        return render_crossfade_page(db, proof_id, status=400, message=str(error))
    return _redirect(f'/receipts/{receipt}')
