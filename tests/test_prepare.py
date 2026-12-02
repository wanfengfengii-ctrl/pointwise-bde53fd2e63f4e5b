import hashlib
import struct

from edit.store import list_drafts
from tests.support import (
    WorkspaceTestCase, audio, intake, make_draft, preview, ranges, read_form, scenario, sounding, wave_beats,
)


class PrepareTests(WorkspaceTestCase):
    def test_preview_source_order(self):
        # v1, v1.source_offset
        url = make_draft(self.browser, 2, 5, 3)
        data = preview(self.browser, url)
        expected = [[3, 2, '渡口'], [4, 3, '铜铃'], [5, 4, '米船']]
        actual = [[beat['target_beat'], beat['source_beat'], beat['value']]
                  for beat in data['beats'] if beat['recording_id'] is not None]
        self.assertEqual(data['length'], 6)
        self.assertEqual(ranges(data, 'gap'), [[0, 3]])
        self.assertTrue(all(beat['source_beat'] is None for beat in data['beats'][:3]))
        self.assertEqual(actual, expected)
        cues = data['cues']
        self.assertEqual([cue['target_beat'] for cue in cues], [3, 4, 5])
        self.assertEqual([cue['source_beat'] for cue in cues], [2, 3, 4])
        self.assertEqual([cue['excerpts'] for cue in cues],
                         [['桥边旧景'], ['桥边旧景'], ['桥边旧景', '码头回忆']])
        self.assertTrue(all(cue['reference'] == '访谈卡 GQ-08' for cue in cues))
        page = self.browser.request(url).text
        self.assertIn('原拍 4', page)
        self.assertIn('audio.wav?rev=1', page)
        payload = audio(self.browser, url)
        samples = wave_beats(payload)
        for target, _, value in expected:
            number = int(hashlib.sha256(value.encode('utf-8')).hexdigest()[:4], 16)
            period = number % 37 + 12
            expected_samples = [9000 if index % period < period // 2 else -9000 for index in range(1600)]
            self.assertEqual(list(struct.unpack('<1600h', samples[target])), expected_samples)
        heard = sounding(payload)
        self.assertEqual(heard, [3, 4, 5])
        scenario('v1.source_offset', {'recording': 'O', 'source': [2, 5], 'target_start': 3},
                 expected, actual, [3, 4, 5], heard,
                 ['audition/sequence.py', 'audition/playback.py', 'audition/cues.py', 'web/workspace.py'],
                 '手列源拍、目标拍和录段边界，按约定周期逐样本比较 PCM。')

    def test_immutable_recording(self):
        # v1.immutable_recording
        url = make_draft(self.browser, 2, 5, 3)
        catalog = self.browser.data('/recordings?recording_id=O')
        old = preview(self.browser, url)
        old_audio = audio(self.browser, url)
        self.assertEqual(intake(self.browser).status, 200)
        for changes in ({'reference': '不一致的出处'}, {'speaker': '另一个人'},
                        {'beats': '换\n了\n八\n拍\n的\n原\n始\n件'},
                        {'excerpts': '0:8:另一个录段'}):
            with self.subTest(changes=changes):
                reply = intake(self.browser, **changes)
                self.assertEqual(reply.status, 409)
                self.assertIn('已登记了不同资料', reply.text)
        self.assertEqual(self.browser.data('/recordings?recording_id=O'), catalog)
        self.assertEqual(preview(self.browser, url), old)
        self.assertEqual(audio(self.browser, url), old_audio)

    def test_out_of_range_source(self):
        # v2, v2.source_boundary
        valid = make_draft(self.browser, 6, 8, 0)
        valid_preview = preview(self.browser, valid)
        self.assertEqual([beat['value'] for beat in valid_preview['beats']], ['榕荫', '收伞'])
        with self.db() as db:
            before = list_drafts(db)
        form = read_form(self.browser.request('/'), 'create')
        fields = dict(title='越界稿', recording_id='O', source_start=6, source_end=9, target_start=0)
        reply = self.browser.submit(form, **fields)
        self.assertEqual(reply.status, 400)
        self.assertIn('源区间超过录音末拍', reply.text)
        self.assertEqual(read_form(reply, 'create').fields['source_end'], '9')
        missing = self.browser.submit(form, **(fields | {'recording_id': '不存在'}))
        self.assertEqual(missing.status, 404)
        with self.db() as db:
            self.assertEqual(list_drafts(db), before)
        self.assertEqual(preview(self.browser, valid), valid_preview)

    def test_invalid_recording_does_not_enter_catalog(self):
        empty = intake(self.browser, recording_id='EMPTY', beats='', excerpts='')
        self.assertEqual(empty.status, 400)
        self.assertIn('至少需要一拍', empty.text)
        too_long = intake(self.browser, recording_id='TAIL', excerpts='0:9:越界')
        self.assertEqual(too_long.status, 400)
        for number in ('EMPTY', 'TAIL'):
            self.assertEqual(self.browser.request(f'/recordings?recording_id={number}').status, 404)
