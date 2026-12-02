from tests.support import (
    WorkspaceTestCase, audio, edit, freeze, make_draft, preview, ranges, read_form, redirect,
    root, scenario, sounding, split_move_copy, subroute,
)


class ReleaseTests(WorkspaceTestCase):
    def test_frozen_playback_after_edit(self):
        # v7, v7.receipt_snapshot
        approved = make_draft(self.browser, 2, 5, 1)
        receipt = freeze(self.browser, approved)
        first_audio = audio(self.browser, receipt)
        manifest_url = subroute(receipt, 'manifest.json')
        manifest = self.browser.data(manifest_url)
        self.assertEqual(manifest['revision'], 1)
        self.assertEqual(manifest['length'], 4)
        self.assertEqual(ranges(manifest, 'gap'), [[0, 1]])
        self.assertEqual(first_audio, audio(self.browser, approved))
        self.assertEqual([(cue['target_beat'], cue['source_beat']) for cue in manifest['cues']],
                         [(1, 2), (2, 3), (3, 4)])
        updated = edit(self.browser, approved, 'move', '1-A', 4)
        self.assertEqual(preview(self.browser, root(approved))['revision'], 2)
        self.assertNotEqual(audio(self.browser, updated), first_audio)
        self.assertEqual(audio(self.browser, receipt), first_audio)
        self.assertEqual(self.browser.data(manifest_url), manifest)
        self.assertEqual(self.browser.request('/receipts/F999999').status, 404)

    def test_review_qualification_is_per_revision(self):
        # v7.review_revision
        a = make_draft(self.browser)
        approved = redirect(self.browser.submit(read_form(self.browser.request(a), 'review')))
        b = edit(self.browser, approved, 'move', '1-A', 1)
        denied = self.browser.submit(read_form(self.browser.request(b), 'freeze'))
        self.assertEqual(denied.status, 409)
        self.assertIn('该修订尚未审核', denied.text)
        self.assertEqual(self.browser.request('/receipts/F000001').status, 404)
        issued = redirect(self.browser.submit(read_form(self.browser.request(a), 'freeze')))
        self.assertEqual(issued, '/receipts/F000001')
        self.assertEqual(self.browser.data(subroute(issued, 'manifest.json'))['revision'], 1)
        self.assertEqual(sounding(audio(self.browser, issued)), list(range(8)))

    def test_mute_manifest_retains_original_credits_and_copy_sound(self):
        # v7.mute_manifest
        initial = make_draft(self.browser)
        old = read_form(self.browser.request(initial), 'mute')
        split_move_copy(self.browser, initial)
        muted = redirect(self.browser.submit(old, start=1, end=6))
        receipt = freeze(self.browser, muted)
        manifest = self.browser.data(subroute(receipt, 'manifest.json'))
        self.assertEqual(manifest['revision'], 5)
        self.assertEqual(ranges(manifest, 'muted'), [[1, 4], [8, 10]])
        expected = [(1, 1), (2, 2), (3, 3), (8, 4), (9, 5)]
        self.assertEqual([(c['target_beat'], c['source_beat']) for c in manifest['cues'] if c['state'] == 'muted'], expected)
        self.assertTrue(all(cue['reference'] == '访谈卡 GQ-08' for cue in manifest['cues']))
        self.assertEqual([cue['source_beat'] for cue in manifest['cues'][4:8]], [4, 5, 6, 7])
        self.assertEqual(sounding(audio(self.browser, receipt)), [0, 4, 5, 6, 7, 10, 11])

    def test_empty_track_cannot_freeze(self):
        # v8, v8.reviewed_empty
        initial = make_draft(self.browser)
        empty = edit(self.browser, initial, 'delete', '1-A')
        self.assertEqual(preview(self.browser, empty)['length'], 0)
        self.assertIn('空轨', self.browser.request(empty).text)
        self.assertEqual(sounding(audio(self.browser, empty)), [])
        approved = redirect(self.browser.submit(read_form(self.browser.request(empty), 'review')))
        self.assertIn('已审核', self.browser.request(approved).text)
        failed = self.browser.submit(read_form(self.browser.request(approved), 'freeze'))
        self.assertEqual(failed.status, 409)
        self.assertIn('空轨不可冻结', failed.text)
        with self.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM frozen_samples').fetchone()[0], 0)
        self.assertEqual(self.browser.request('/receipts/F000001').status, 404)
        self.assertEqual(freeze(self.browser, initial), '/receipts/F000001')

    def test_silent_but_occupied_can_freeze(self):
        # v8.silent_occupied
        initial = make_draft(self.browser, 2, 4, 0)
        muted = redirect(self.browser.submit(read_form(self.browser.request(initial), 'mute'), start=0, end=2))
        receipt = freeze(self.browser, muted)
        data = self.browser.data(subroute(receipt, 'manifest.json'))
        self.assertEqual((data['length'], data['occupied']), (2, 2))
        self.assertEqual(ranges(data, 'muted'), [[0, 2]])
        self.assertEqual([c['source_beat'] for c in data['cues']], [2, 3])
        heard = sounding(audio(self.browser, receipt))
        self.assertEqual(heard, [])
        scenario('v8.silent_occupied', {'source': [2, 4], 'mute': [0, 2]},
                 2, data['occupied'], [], heard,
                 ['audition/coverage.py', 'publish/freeze.py', 'publish/receipts.py'],
                 '两拍均有出处，领到的 PCM 中没有有声拍。')
