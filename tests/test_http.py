import tempfile
from pathlib import Path

from tests.support import (
    WorkspaceTestCase, audio, freeze, intake, make_draft, preview, ranges, read_form, redirect,
    root, running_workspace, scenario, sounding, split_move_copy, subroute,
)


class HttpTests(WorkspaceTestCase):
    def test_same_coordinates_bind_to_each_tabs_preview(self):
        # v5.preview_binding
        results = []
        for use_old in (True, False):
            first = make_draft(self.browser)
            left_tab = read_form(self.browser.request(first), 'mute')
            filled = split_move_copy(self.browser, first)
            right_tab = read_form(self.browser.request(root(filled)), 'mute')
            self.assertEqual(left_tab.route, right_tab.route)
            self.assertEqual(left_tab.fields['viewed_revision'], '1')
            self.assertEqual(right_tab.fields['viewed_revision'], '4')
            submitted = self.browser.submit(left_tab if use_old else right_tab, start=1, end=6)
            updated = redirect(submitted)
            results.append(ranges(preview(self.browser, updated), 'muted'))
        self.assertEqual(results, [[[1, 4], [8, 10]], [[1, 6]]])

    def test_preview_routes_report_missing_and_invalid_revisions(self):
        first = make_draft(self.browser)
        self.assertEqual(self.browser.request('/drafts/999').status, 404)
        for suffix in ('', '/preview.json', '/audio.wav'):
            reply = self.browser.request(f'{root(first)}{suffix}?rev=99')
            self.assertEqual(reply.status, 404)
            self.assertIn('该稿无此修订', reply.text)
        self.assertEqual(self.browser.request(f'{root(first)}?rev=bogus').status, 400)
        form = read_form(self.browser.request(first), 'mute')
        self.assertEqual(self.browser.submit(form, viewed_revision=99, start=1, end=2).status, 404)
        self.assertEqual(self.browser.submit(form, start='一', end=2).status, 400)
        self.assertEqual(self.browser.submit(form, start=3, end=3).status, 400)
        self.assertEqual(preview(self.browser, root(first))['revision'], 1)

    def test_receipt_lookup_form_serves_same_assets(self):
        receipt = freeze(self.browser, make_draft(self.browser, 0, 2))
        lookup = self.browser.request('/receipts?receipt=' + receipt.rsplit('/', 1)[1])
        direct = self.browser.request(receipt)
        self.assertEqual(lookup.status, 200)
        self.assertEqual(lookup.body, direct.body)
        for suffix in ('', '/audio.wav', '/manifest.json'):
            missing = self.browser.request('/receipts/F999999' + suffix)
            self.assertEqual(missing.status, 404)
            self.assertIn('无此固定件', missing.text)


def demo() -> None:
    with tempfile.TemporaryDirectory() as directory:
        with running_workspace(Path(directory) / 'demo.sqlite3') as browser:
            registered = intake(browser)
            assert registered.status == 200 and '录音 O 已登记，共 8 拍' in registered.text
            initial = make_draft(browser)
            tab = read_form(browser.request(initial), 'mute')
            split_move_copy(browser, initial)
            muted = redirect(browser.submit(tab, start=1, end=6))
            receipt = freeze(browser, muted)
            manifest = browser.data(subroute(receipt, 'manifest.json'))
            expected = [[1, 4], [8, 10]]
            actual = ranges(preview(browser, muted), 'muted')
            assert actual == expected, actual
            frozen_ranges = ranges(manifest, 'muted')
            sound = sounding(audio(browser, receipt))
            expected_sound = [0, 4, 5, 6, 7, 10, 11]
            assert frozen_ranges == expected and sound == expected_sound, (frozen_ranges, sound)
            original_sources = [[cue['target_beat'], cue['source_beat']] for cue in manifest['cues']
                                if cue['state'] == 'muted']
            assert original_sources == [[1, 1], [2, 2], [3, 3], [8, 4], [9, 5]], original_sources
            assert manifest['revision'] == 5 and len(manifest['cues']) == 12
            print(f"录音 O → 审听稿 r{manifest['revision']} → 固定领取号 {receipt.rsplit('/', 1)[1]}")
            scenario('v7.mute_manifest', {'recording': 'O', 'view': 1, 'selection': [1, 6],
                      'split': 4, 'move': 8, 'copy': 4}, expected, actual,
                     {'muted': expected, 'sounding': expected_sound}, {'muted': frozen_ranges, 'sounding': sound},
                     ['web/workspace.py', 'edit/mutes.py', 'publish/freeze.py', 'publish/receipts.py'],
                     '手列两处原片落位并逐拍读取固定 WAV 的非零样本，再核对静音出处。')


if __name__ == '__main__':
    demo()
