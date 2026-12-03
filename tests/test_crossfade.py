"""叠化校样（CROSSFADE.md）的网页链与业务规则回归。

覆盖三片夹具的三条明示剧本、状态码矩阵、逐帧权重可复算 PCM、
改窗冲突时已确认窗三项不变、失效听样不可再确认、签发与重开复领。
"""
from __future__ import annotations

import io
import json
import struct
import tempfile
import unittest
import wave
from contextlib import closing
from fractions import Fraction
from pathlib import Path

from crossfade import store as crossfade_store
from crossfade.engine import WindowPlan, build_contributions, build_plan
from crossfade.service import load_bundle
from examples.crossfade_seed import prepare as prepare_three_clips
from tests.support import Browser, intake, read_form, redirect, root, running_workspace
from web.server import connect_workspace, initialize_workspace


def _json(browser: Browser, route: str) -> dict:
    reply = browser.request(route)
    assert reply.status == 200, (route, reply.status, reply.text[:500])
    return json.loads(reply.body)


def _wav_samples(payload: bytes) -> tuple[tuple[int, int, int, int], list[int]]:
    with wave.open(io.BytesIO(payload), 'rb') as stream:
        params = (stream.getnchannels(), stream.getsampwidth(),
                  stream.getframerate(), stream.getnframes())
        raw = stream.readframes(stream.getnframes())
    return params, list(struct.unpack(f'<{params[3]}h', raw))


def _source_sample(recording_beats: list[str], source_frame: int) -> int:
    from audition.playback import _signal
    beat_index, within = divmod(source_frame, 1600)
    samples = struct.unpack('<1600h', _signal(recording_beats[beat_index]))
    return samples[within]


def _recompute_samples(manifest: dict, beats: list[str]) -> list[int]:
    result = []
    for frame in manifest['frames']:
        if not frame:
            result.append(0)
            continue
        mixed = Fraction(0)
        for item in frame:
            mixed += Fraction(_source_sample(beats, item['source_frame'])) * Fraction(item['weight'])
        result.append(round(mixed))
    return result


def _create_proof(browser: Browser, draft_url: str, w1: int, w2: int) -> str:
    form = read_form(browser.request(draft_url), 'crossfade-create')
    return redirect(browser.submit(form, overlap1=str(w1), overlap2=str(w2)))


def _state(browser: Browser, proof_url: str) -> dict:
    return _json(browser, f'{proof_url}/state.json')


def _window_audio(browser: Browser, proof_url: str, window: int, heard: str) -> bytes:
    reply = browser.request(f'{proof_url}/window.wav?window={window}&heard={heard}')
    assert reply.status == 200, reply.text
    return reply.body


def _confirm(browser: Browser, proof_url: str, window: int, heard: str):
    return browser.request(f'{proof_url}/confirm', {'window': str(window), 'heard': heard})


def _freeze(browser: Browser, proof_url: str, view: str):
    return browser.request(f'{proof_url}/freeze', {'view': view})


class CrossfadeFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.path = Path(self._temp.name) / 'crossfade-test.sqlite3'
        self.addCleanup(self._temp.cleanup)
        self._cm = running_workspace(self.path)
        self.browser = self._cm.__enter__()
        self.addCleanup(self._cm.__exit__, None, None, None)

    def test_bullet_one_two_windows_1200_issue_and_reopen(self):
        browser = self.browser
        path = self.path
        draft_url = prepare_three_clips(browser)
        proof_url = _create_proof(browser, draft_url, 1200, 1200)
        self.assertEqual(proof_url, '/crossfades/X000001')

        state = _state(browser, proof_url)
        self.assertEqual(state['draft_id'], 1)
        self.assertEqual(state['revision'], 3)
        self.assertEqual(state['length_frames'], 2400)
        self.assertEqual(state['view'], 'V1')
        self.assertEqual([(w['window'], w['start'], w['end']) for w in state['windows']],
                         [(1, 400, 1600), (2, 800, 2000)])
        self.assertTrue(all(not w['confirmed'] for w in state['windows']))
        heard = {w['window']: w['heard'] for w in state['windows']}

        full_reply = browser.request(f'{proof_url}/audio.wav?view=V1')
        self.assertEqual(full_reply.status, 200)
        self.assertEqual(full_reply.headers['Content-Type'], 'audio/wav')
        params, full_samples = _wav_samples(full_reply.body)
        self.assertEqual(params, (1, 2, 8000, 2400))

        w1_payload = _window_audio(browser, proof_url, 1, heard[1])
        w2_payload = _window_audio(browser, proof_url, 2, heard[2])
        _, w1_samples = _wav_samples(w1_payload)
        _, w2_samples = _wav_samples(w2_payload)
        self.assertEqual(w1_samples, full_samples[400:1600])
        self.assertEqual(w2_samples, full_samples[800:2000])

        manifest = _json(browser, f'{proof_url}/manifest.json?view=V1')
        self.assertEqual(manifest['length_frames'], 2400)
        frame1000 = manifest['frames'][1000]
        self.assertEqual([(c['clip_id'], c['recording_id'], c['source_frame'])
                          for c in frame1000],
                         [('2-L', 'O', 1000), ('3-L', 'O', 2200), ('3-R', 'O', 3400)])
        for frame in manifest['frames']:
            total = sum((Fraction(c['weight']) for c in frame), Fraction(0))
            self.assertEqual(total, 1, frame)
            self.assertTrue(all(Fraction(c['weight']) >= 0 for c in frame))
        recording = browser.data('/recordings?recording_id=O')
        self.assertEqual(_recompute_samples(manifest, recording['beats']), full_samples)

        # 只确认首窗时签发 409，且没有产生领取号。
        self.assertEqual(_confirm(browser, proof_url, 1, heard[1]).status, 303)
        state_after_w1 = _state(browser, proof_url)
        self.assertEqual([w['confirmed'] for w in state_after_w1['windows']], [True, False])
        denied = _freeze(browser, proof_url, 'V1')
        self.assertEqual(denied.status, 409)
        self.assertIn('两窗均', denied.text)
        self.assertEqual(browser.request('/receipts/F000001').status, 404)

        # 次窗确认后签发 F000001，领取 WAV 与校样整轨同一字节。
        self.assertEqual(_confirm(browser, proof_url, 2, heard[2]).status, 303)
        issued = _freeze(browser, proof_url, 'V1')
        self.assertEqual(issued.status, 303)
        receipt = redirect(issued)
        self.assertEqual(receipt, '/receipts/F000001')
        receipt_audio = browser.request(f'{receipt}/audio.wav').body
        self.assertEqual(receipt_audio, full_reply.body)
        receipt_manifest = browser.data(f'{receipt}/manifest.json')
        self.assertEqual(receipt_manifest['frames'], manifest['frames'])
        self.assertEqual(receipt_manifest['rule'], manifest['rule'])
        self.assertEqual(receipt_manifest['confirmations'], [
            {'window': 1, 'start': 400, 'end': 1600, 'heard': heard[1]},
            {'window': 2, 'start': 800, 'end': 2000, 'heard': heard[2]},
        ])

        self.assertEqual(browser.request(proof_url).status, 200)
        lookup = browser.request('/receipts?receipt=F000001')
        self.assertEqual(lookup.status, 200)
        self.assertEqual(lookup.body, browser.request(receipt).body)
        self.assertIn('叠化校样确认与逐帧贡献', lookup.text)

        # 重开同一数据库：校样可续办、固定件可复领且逐字节/逐字段一致；重复签发同号。
        self._cm.__exit__(None, None, None)
        initialize_workspace(path)
        with running_workspace(path) as browser2:
            self.assertEqual(_state(browser2, proof_url)['windows'][0]['confirmed'], True)
            self.assertEqual(browser2.request(f'{receipt}/audio.wav').body, receipt_audio)
            self.assertEqual(browser2.data(f'{receipt}/manifest.json'), receipt_manifest)
            self.assertEqual(browser2.request(proof_url).status, 200)
            again = _freeze(browser2, proof_url, 'V1')
            self.assertEqual(again.status, 303)
            self.assertEqual(again.headers['Location'], receipt)

    def test_bullet_two_confirmed_window_protects_and_stale_heard_rejected(self):
        browser = self.browser
        path = self.path
        draft_url = prepare_three_clips(browser)
        proof_url = _create_proof(browser, draft_url, 1200, 400)
        proof_id = 'X000001'  # 独立临时库中本测试只开办一份校样
        state = _state(browser, proof_url)
        self.assertEqual(state['view'], 'V1')
        self.assertEqual([(w['start'], w['end']) for w in state['windows']],
                         [(400, 1600), (1600, 2000)])
        h1_v1 = state['windows'][0]['heard']
        h2_v1 = state['windows'][1]['heard']
        w1_before = _window_audio(browser, proof_url, 1, h1_v1)
        w2_before = _window_audio(browser, proof_url, 2, h2_v1)
        self.assertEqual(_confirm(browser, proof_url, 1, h1_v1).status, 303)

        reply = browser.request(f'{proof_url}/overlap',
                                {'view': 'V1', 'window': '2', 'frames': '200'})
        self.assertEqual(reply.status, 303, reply.text)
        state2 = _state(browser, proof_url)
        self.assertEqual(state2['view'], 'V2')
        self.assertEqual([(w['window'], w['start'], w['end'], w['confirmed'])
                          for w in state2['windows']],
                         [(1, 400, 1600, True), (2, 1800, 2000, False)])
        h1_v2 = state2['windows'][0]['heard']
        self.assertEqual(_window_audio(browser, proof_url, 1, h1_v2), w1_before)
        self.assertIn(h1_v1, browser.request(proof_url).text)

        # 旧次窗听样地址仍交付原听样，但失效听样不可再确认。
        old_w2 = browser.request(f'{proof_url}/window.wav?window=2&heard={h2_v1}')
        self.assertEqual(old_w2.status, 200)
        self.assertEqual(old_w2.body, w2_before)
        stale_confirm = _confirm(browser, proof_url, 2, h2_v1)
        self.assertEqual(stale_confirm.status, 409)
        self.assertIn('失效', stale_confirm.text)

        denied = browser.request(f'{proof_url}/overlap',
                                 {'view': 'V2', 'window': '2', 'frames': '1200'})
        self.assertEqual(denied.status, 409)
        self.assertIn('整笔修改拒绝', denied.text)
        self.assertIn(proof_id, denied.text)
        self.assertIn('第 1 窗已确认', denied.text)
        state3 = _state(browser, proof_url)
        self.assertEqual(state3['view'], 'V2')
        self.assertEqual([(w['start'], w['end']) for w in state3['windows']],
                         [(400, 1600), (1800, 2000)])
        self.assertTrue(state3['windows'][0]['confirmed'])
        with closing(connect_workspace(path)) as db:
            confs = crossfade_store.list_confirmations(db, proof_id)
            self.assertEqual([(c.window, c.heard, c.view_seq) for c in confs],
                             [(1, f'{proof_id}-v1-w1', 1)])
            self.assertIsNone(crossfade_store.get_view(db, proof_id, 3))
        self.assertEqual(_confirm(browser, proof_url, 2, f'{proof_id}-v9-w2').status, 409)

    def test_bullet_two_second_proof_on_same_revision_uses_distinct_number(self):
        # 同一固定修订上“另开校样”：第二份校样号递增，各自确认互不影响。
        browser = self.browser
        draft_url = prepare_three_clips(browser)
        first = _create_proof(browser, draft_url, 1200, 1200)
        second = _create_proof(browser, draft_url, 1200, 400)
        self.assertEqual((first, second), ('/crossfades/X000001', '/crossfades/X000002'))
        s1 = _state(browser, first)
        s2 = _state(browser, second)
        self.assertEqual([(w['start'], w['end']) for w in s2['windows']],
                         [(400, 1600), (1600, 2000)])
        self.assertEqual(_confirm(browser, second, 1, s2['windows'][0]['heard']).status, 303)
        # 第一份校样仍两窗未确认，不受第二份确认影响。
        self.assertEqual([w['confirmed'] for w in _state(browser, first)['windows']],
                         [False, False])

    def test_bullet_three_same_sound_but_new_contribution_still_rejects(self):
        browser = self.browser
        path = self.path
        draft_url = prepare_three_clips(browser, recording_id='O9', beats=('9', '9', '9'))
        proof_url = _create_proof(browser, draft_url, 1200, 400)
        proof_id = 'X000001'
        state = _state(browser, proof_url)
        h1 = state['windows'][0]['heard']
        self.assertEqual(_confirm(browser, proof_url, 1, h1).status, 303)
        manifest_v1 = _json(browser, f'{proof_url}/manifest.json?view=V1')
        w1_snapshot = manifest_v1['frames'][400:1600]
        w1_audio = _window_audio(browser, proof_url, 1, h1)

        denied = browser.request(f'{proof_url}/overlap',
                                 {'view': 'V1', 'window': '2', 'frames': '1200'})
        self.assertEqual(denied.status, 409)
        self.assertIn('逐帧贡献', denied.text)
        state_after = _state(browser, proof_url)
        self.assertEqual(state_after['view'], 'V1')
        self.assertEqual([(w['start'], w['end']) for w in state_after['windows']],
                         [(400, 1600), (1600, 2000)])

        # 独立按引擎复算候选 (1200,1200)：首窗声音碰巧相同，
        # 但共享区 [800,1600) 内末片新增贡献。
        with closing(connect_workspace(path)) as db:
            proof = crossfade_store.get_proof(db, proof_id)
            from edit.revisions import get_revision
            revision = get_revision(db, proof.draft_id, proof.revision)
            candidate_plan = build_plan(revision, 1200, 1200)
            candidate_contrib = build_contributions(candidate_plan)
            candidate_view = crossfade_store.CrossfadeView(proof_id, 99, 1200, 1200)
            candidate = load_bundle(db, proof, candidate_view)
            _, snap_samples = _wav_samples(w1_audio)
            self.assertEqual(candidate.samples[400:1600], snap_samples)
            self.assertNotEqual([list(f) for f in candidate_contrib[400:1600]], w1_snapshot)
            self.assertEqual([c.source_frame for c in candidate_contrib[800]], [800, 2000, 3200])
            self.assertTrue(any(c.clip_id == '3-R' for c in candidate_contrib[800]))

    def test_status_matrix_and_draft_qualification(self):
        browser = self.browser
        draft_url = prepare_three_clips(browser)
        draft_id = draft_url.rsplit('/', 1)[1].split('?')[0]

        for bad in ({'overlap1': '1', 'overlap2': '1200'},
                    {'overlap1': '1601', 'overlap2': '1200'},
                    {'overlap1': '1200', 'overlap2': 'abc'},
                    {'overlap1': '-2', 'overlap2': '1200'},
                    {'overlap1': '12.5', 'overlap2': '1200'}):
            form = read_form(browser.request(draft_url), 'crossfade-create')
            reply = browser.submit(form, revision='3', **bad)
            self.assertEqual(reply.status, 400, (bad, reply.status, reply.text[:200]))
            self.assertIn('帧', reply.text)
            self.assertEqual(browser.request('/crossfades/X000001').status, 404)

        self.assertEqual(browser.request('/drafts/999/crossfades',
                                        {'revision': '1', 'overlap1': '2', 'overlap2': '2'}).status, 404)
        reply = browser.request(f'/drafts/{draft_id}/crossfades',
                                {'revision': '99', 'overlap1': '1200', 'overlap2': '1200'})
        self.assertEqual(reply.status, 404)

        # 单片稿不满足三片资格 → 400。
        self.assertEqual(intake(browser, recording_id='W').status, 200)
        form = read_form(browser.request('/'), 'create')
        single = redirect(browser.submit(form, title='单片稿', recording_id='W',
                                         source_start=0, source_end=8, target_start=0))
        reply = browser.request(f'{root(single)}/crossfades',
                                {'revision': '1', 'overlap1': '1200', 'overlap2': '1200'})
        self.assertEqual(reply.status, 400)
        self.assertIn('三片', reply.text)

        proof_url = _create_proof(browser, draft_url, 1200, 1200)
        self.assertEqual(proof_url, '/crossfades/X000001')
        self.assertEqual(browser.request('/crossfades/X999999').status, 404)
        self.assertEqual(browser.request('/crossfades/X999999/state.json').status, 404)
        self.assertEqual(browser.request(f'{proof_url}/audio.wav?view=V9').status, 404)
        self.assertEqual(browser.request(f'{proof_url}/manifest.json?view=bogus').status, 400)
        self.assertEqual(browser.request(
            f'{proof_url}/window.wav?window=3&heard=X000001-v1-w1').status, 400)
        self.assertEqual(browser.request(
            f'{proof_url}/window.wav?window=1&heard=NOPE').status, 409)
        self.assertEqual(browser.request(f'{proof_url}/nope', {}).status, 404)

    def test_overlap_edit_requires_current_view_and_unconfirmed_window(self):
        browser = self.browser
        draft_url = prepare_three_clips(browser)
        proof_url = _create_proof(browser, draft_url, 1200, 1200)
        state = _state(browser, proof_url)
        self.assertEqual(_confirm(browser, proof_url, 1, state['windows'][0]['heard']).status, 303)
        stale = browser.request(f'{proof_url}/overlap',
                                {'view': 'V0', 'window': '2', 'frames': '200'})
        self.assertEqual(stale.status, 409)
        confirmed_edit = browser.request(f'{proof_url}/overlap',
                                         {'view': 'V1', 'window': '1', 'frames': '200'})
        self.assertEqual(confirmed_edit.status, 409)
        self.assertIn('已确认', confirmed_edit.text)
        bad = browser.request(f'{proof_url}/overlap',
                              {'view': 'V1', 'window': '2', 'frames': '1'})
        self.assertEqual(bad.status, 400)
        self.assertEqual(_state(browser, proof_url)['view'], 'V1')
        self.assertEqual(_confirm(browser, proof_url, 2, state['windows'][1]['heard']).status, 303)
        locked = browser.request(f'{proof_url}/overlap',
                                 {'view': 'V1', 'window': '2', 'frames': '200'})
        self.assertEqual(locked.status, 409)


class CrossfadeEngineInvariantTests(unittest.TestCase):
    def _plan(self, w1: int, w2: int, target_start_beat: int = 0):
        from edit.placement import ClipPlacement
        from edit.store import DraftRevision
        from sources.ranges import BeatRange
        clips = (
            ClipPlacement('c0', 'O', BeatRange(0, 1),
                          BeatRange(target_start_beat, target_start_beat + 1)),
            ClipPlacement('c1', 'O', BeatRange(1, 2),
                          BeatRange(target_start_beat + 1, target_start_beat + 2)),
            ClipPlacement('c2', 'O', BeatRange(2, 3),
                          BeatRange(target_start_beat + 2, target_start_beat + 3)),
        )
        return build_plan(DraftRevision(1, '夹具', 3, clips), w1, w2)

    def test_weight_invariants_across_window_sizes(self):
        for w1 in (2, 3, 4, 7, 400, 1199, 1200, 1600):
            for w2 in (2, 3, 5, 400, 1200, 1600):
                plan = self._plan(w1, w2)
                contrib = build_contributions(plan)
                self.assertEqual(plan.length_frames, 4800 - w1 - w2)
                self.assertEqual(plan.windows[0], WindowPlan(1, 1600 - w1, 1600, w1))
                self.assertEqual(plan.windows[1].start, 1600 - w1 + 1600 - w2)
                for records in contrib:
                    if records:
                        self.assertEqual(sum((Fraction(c.weight) for c in records), Fraction(0)), 1)
                    self.assertTrue(all(Fraction(c.weight) >= 0 for c in records))
                # 窗内除首末帧外，相邻两片在有效权重中都严格为正。
                for win in plan.windows:
                    front, rear = f'c{win.window - 1}', f'c{win.window}'
                    for local in range(1, win.overlap - 1):
                        weights = {c.clip_id: Fraction(c.weight)
                                   for c in contrib[win.start + local]}
                        self.assertGreater(weights[front], 0, (w1, w2, win, local))
                        self.assertGreater(weights[rear], 0, (w1, w2, win, local))

    def test_fixture_endpoint_zeros_and_frame_1000_weights(self):
        plan = self._plan(1200, 1200)
        contrib = build_contributions(plan)
        weights_at = lambda f: {c.clip_id: Fraction(c.weight) for c in contrib[f]}
        self.assertEqual(weights_at(400)['c1'], 0)    # 首窗首帧：后片未入
        self.assertEqual(weights_at(1599)['c0'], 0)  # 首窗末帧：前片已退
        self.assertEqual(weights_at(800)['c2'], 0)    # 次窗首帧：后片未入
        self.assertEqual(weights_at(1999)['c1'], 0)   # 次窗末帧：前片已退
        at1000 = weights_at(1000)
        self.assertEqual(at1000['c0'], Fraction(599, 2398))
        self.assertEqual(at1000['c1'], Fraction(1599, 2398))
        self.assertEqual(at1000['c2'], Fraction(200, 2398))
        self.assertEqual([c.source_frame for c in contrib[1000]], [1000, 2200, 3400])
        # 单片区权重为 1：例如帧 100（仅首片）与帧 2399（仅末片）。
        self.assertEqual(weights_at(100), {'c0': Fraction(1)})
        self.assertEqual(weights_at(2399), {'c2': Fraction(1)})

    def test_leading_empty_beats_preserved(self):
        plan = self._plan(1200, 1200, target_start_beat=3)
        contrib = build_contributions(plan)
        self.assertEqual(plan.origin_frames, 4800)
        self.assertEqual(plan.length_frames, 7200)
        self.assertTrue(all(frame == () for frame in contrib[:4800]))
        self.assertEqual((plan.windows[0].start, plan.windows[0].end), (5200, 6400))
        self.assertEqual((plan.windows[1].start, plan.windows[1].end), (5600, 6800))
        self.assertEqual([c.source_frame for c in contrib[6000]], [1200, 2400, 3600])


if __name__ == '__main__':
    unittest.main()
