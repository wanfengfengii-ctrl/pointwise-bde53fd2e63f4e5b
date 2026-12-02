import tempfile
import unittest
from pathlib import Path

from tests.support import audio, edit, freeze, intake, make_draft, preview, root, running_workspace, scenario, subroute
from web.server import initialize_workspace


class RestartTests(unittest.TestCase):
    def test_reopen_preserves_catalog_user_edits_and_receipt(self):
        # v1.reopen_catalog, v7.receipt_snapshot
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'persistent.sqlite3'
            with running_workspace(path) as first:
                self.assertEqual(intake(first).status, 200)
                self.assertEqual(intake(first, recording_id='现场补记', reference='走访次日登记').status, 200)
                recording = first.data('/recordings?recording_id=O')
                initial = make_draft(first)
                receipt = freeze(first, initial)
                manifest_url = subroute(receipt, 'manifest.json')
                saved = first.data(manifest_url)
                saved_audio = audio(first, receipt)
                revised = edit(first, initial, 'move', '1-A', 3)
                draft = root(revised)
                user_edit = preview(first, draft)
                self.assertEqual((saved['revision'], user_edit['revision']), (1, 2))
            initialize_workspace(path)
            with running_workspace(path) as second:
                self.assertEqual(second.data('/recordings?recording_id=O'), recording)
                self.assertIn('现场补记', second.request('/').text)
                self.assertEqual(intake(second).status, 200)
                self.assertEqual(preview(second, draft), user_edit)
                restored = second.data(manifest_url)
                restored_audio = audio(second, receipt)
                self.assertEqual(restored, saved)
                self.assertEqual(restored_audio, saved_audio)
                self.assertNotEqual(audio(second, draft), restored_audio)
                self.assertEqual(second.request('/receipts/F000002').status, 404)
                self.assertEqual(edit(second, draft, 'move', '1-A', 0), f'{draft}?rev=3')
                scenario('v7.receipt_snapshot', {'receipt': receipt, 'live_move': 3},
                         1, restored['revision'], {'audio_equal': True, 'manifest_equal': True},
                         {'audio_equal': restored_audio == saved_audio, 'manifest_equal': restored == saved},
                         ['web/server.py', 'publish/store.py', 'publish/receipts.py'],
                         '以重开前实际领取的冻结数据作逐字节和逐字段对照。')
