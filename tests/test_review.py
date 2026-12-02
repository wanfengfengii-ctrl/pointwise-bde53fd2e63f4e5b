from edit.store import list_edit_facts, list_mute_records
from sources.ranges import BeatRange
from tests.support import (
    WorkspaceTestCase, audio, clip_starting, draft_id, edit, make_draft, preview, ranges, read_form,
    redirect, root, scenario, sounding, split_move_copy, split_out_moved_beat_five,
)


class ReviewTests(WorkspaceTestCase):
    def test_current_copy_selection(self):
        # v3, v3.copy_isolation
        url = split_move_copy(self.browser, make_draft(self.browser))
        form = read_form(self.browser.request(url), 'mute')
        updated = redirect(self.browser.submit(form, start=4, end=6))
        data = preview(self.browser, updated)
        self.assertEqual(ranges(data, 'muted'), [[4, 6]])
        self.assertEqual([data['beats'][beat]['source_beat'] for beat in (4, 5, 8, 9)], [4, 5, 4, 5])
        self.assertEqual(sounding(audio(self.browser, updated)), [0, 1, 2, 3, 6, 7, 8, 9, 10, 11])
        for beat in (4, 5, 8, 9):
            self.assertEqual(data['cues'][beat]['reference'], '访谈卡 GQ-08')

    def test_reject_occupied_move(self):
        # v4, v4.overlap_edges
        initial = make_draft(self.browser, 0, 5)
        split = edit(self.browser, initial, 'split', '1-A', 3)
        view = preview(self.browser, split)
        left, right = (clip_starting(view, target) for target in (0, 3))
        space = edit(self.browser, split, 'move', right, 5)
        touching = edit(self.browser, space, 'move', left, 2)
        before = preview(self.browser, touching)
        before_audio = audio(self.browser, touching)
        self.assertEqual([item['target'] for item in before['clips']],
                         [{'start': 2, 'end': 5}, {'start': 5, 'end': 7}])
        number = draft_id(touching)
        with self.db() as db:
            facts = list_edit_facts(db, number)
        form = read_form(self.browser.request(touching), 'edit')
        rejected = self.browser.submit(form, verb='move', clip_id=left, at=3)
        self.assertEqual(rejected.status, 409)
        self.assertIn('目标占用', rejected.text)
        self.assertEqual(read_form(rejected, 'edit').fields['at'], '3')
        self.assertEqual(preview(self.browser, root(touching)), before)
        self.assertEqual(audio(self.browser, root(touching)), before_audio)
        with self.db() as db:
            self.assertEqual(list_edit_facts(db, number), facts)

    def test_reject_stale_edit(self):
        # v4.stale_edit
        first = make_draft(self.browser)
        old = read_form(self.browser.request(first), 'edit')
        new = edit(self.browser, first, 'move', '1-A', 2)
        current = preview(self.browser, new)
        payload = audio(self.browser, new)
        denied = self.browser.submit(old, verb='delete', clip_id='1-A')
        self.assertEqual(denied.status, 409)
        self.assertIn('编辑所依据的修订已过时', denied.text)
        self.assertEqual(read_form(denied, 'edit').fields['revision'], '1')
        self.assertEqual(preview(self.browser, root(new)), current)
        self.assertEqual(audio(self.browser, root(new)), payload)
        with self.db() as db:
            facts = list_edit_facts(db, draft_id(new))
        self.assertEqual([(fact.revision, fact.action.verb, fact.action.at) for fact in facts], [(2, 'move', 2)])

    def test_split_move_and_copy(self):
        # v5, v5.disjoint_mute
        first = make_draft(self.browser)
        original = read_form(self.browser.request(first), 'mute')
        filled = split_move_copy(self.browser, first)
        updated = redirect(self.browser.submit(original, start=1, end=6))
        data = preview(self.browser, updated)
        expected = [[1, 4], [8, 10]]
        actual = ranges(data, 'muted')
        self.assertEqual(data['revision'], 5)
        self.assertEqual(ranges(preview(self.browser, filled), 'muted'), [])
        self.assertEqual(actual, expected)
        self.assertEqual([beat['state'] for beat in data['beats'][4:8]], ['audible'] * 4)
        self.assertEqual([beat['source_beat'] for beat in data['beats'][8:10]], [4, 5])
        heard = sounding(audio(self.browser, updated))
        heard_expected = [0, 4, 5, 6, 7, 10, 11]
        self.assertEqual(heard, heard_expected)
        with self.db() as db:
            records = list_mute_records(db, draft_id(first))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].revision, 5)
        self.assertEqual(records[0].viewed_revision, 1)
        self.assertEqual(records[0].original, BeatRange(1, 6))
        self.assertEqual(records[0].locations, (BeatRange(1, 4), BeatRange(8, 10)))
        scenario('v5.disjoint_mute', {'view': 1, 'selection': [1, 6], 'split': 4, 'move': 8, 'copy': 4},
                 expected, actual, heard_expected, heard,
                 ['web/review_forms.py', 'edit/actions.py', 'edit/mutes.py', 'audition/playback.py'],
                 '原拍 1 至 3 留位，原拍 4 和 5 落在目标 8 和 9，回填副本继续发声。')

    def test_unrelated_move_keeps_old_selection_complete(self):
        # v5.unrelated_move
        first = make_draft(self.browser)
        original = read_form(self.browser.request(first), 'mute')
        split = edit(self.browser, first, 'split', '1-A', 6)
        right = clip_starting(preview(self.browser, split), 6)
        moved = edit(self.browser, split, 'move', right, 9)
        updated = redirect(self.browser.submit(original, start=1, end=6))
        result = preview(self.browser, updated)
        self.assertEqual(result['revision'], preview(self.browser, moved)['revision'] + 1)
        self.assertEqual(ranges(result, 'muted'), [[1, 6]])
        self.assertEqual(ranges(result, 'gap'), [[6, 9]])
        self.assertEqual(sounding(audio(self.browser, updated)), [0, 9, 10])

    def test_deleted_beat_rejects_entire_selection(self):
        # v6, v6.atomic_reject, v6.selection_echo
        first = make_draft(self.browser)
        original = read_form(self.browser.request(first), 'mute')
        filled = split_move_copy(self.browser, first)
        cut = split_out_moved_beat_five(self.browser, filled)
        before = preview(self.browser, cut)
        self.assertEqual(before['beats'][5]['source_beat'], 5)
        self.assertEqual(before['beats'][9]['state'], 'gap')
        before_audio = audio(self.browser, cut)
        number = draft_id(first)
        with self.db() as db:
            before_records = list_mute_records(db, number)
            before_facts = list_edit_facts(db, number)
        rejected = self.browser.submit(original, start=1, end=6)
        self.assertEqual(rejected.status, 409)
        self.assertIn('原选区不完整', rejected.text)
        self.assertIn('原圈选 r1 [1, 6)', rejected.text)
        self.assertIn('audio.wav?rev=1', rejected.text)
        echoed = read_form(rejected, 'mute')
        self.assertEqual(echoed, type(original)(original.route, {'viewed_revision': '1', 'start': '1', 'end': '6'}))
        after = preview(self.browser, root(cut))
        self.assertEqual(after, before)
        self.assertEqual(audio(self.browser, root(cut)), before_audio)
        with self.db() as db:
            records = list_mute_records(db, number)
            self.assertEqual(records, before_records)
            self.assertEqual(list_edit_facts(db, number), before_facts)
        scenario('v6.atomic_reject', {'view': 1, 'selection': [1, 6], 'deleted_target': 9},
                 409, rejected.status, {'head': before['revision'], 'new_mutes': 0},
                 {'head': after['revision'], 'new_mutes': len(records) - len(before_records)},
                 ['web/workspace.py', 'edit/mutes.py', 'edit/store.py'],
                 '原拍 5 已删除，仍发声的同源副本不能补齐。与提交前的业务读数逐项比较。')

    def test_gap_in_original_selection_cannot_be_filled_later(self):
        first = make_draft(self.browser, 0, 3, 3)
        original = read_form(self.browser.request(first), 'mute')
        filled = edit(self.browser, first, 'copy', '1-A', 0)
        denied = self.browser.submit(original, start=2, end=4)
        self.assertEqual(denied.status, 409)
        self.assertIn('原选区不完整', denied.text)
        self.assertEqual(ranges(preview(self.browser, root(filled)), 'muted'), [])
        self.assertEqual(sounding(audio(self.browser, root(filled))), list(range(6)))

    def test_effective_mutes_follow_edits_and_are_copied_at_copy_time(self):
        initial = make_draft(self.browser, 0, 5)
        form = read_form(self.browser.request(initial), 'mute')
        muted = redirect(self.browser.submit(form, start=1, end=4))
        split = edit(self.browser, muted, 'split', '1-A', 2)
        right = clip_starting(preview(self.browser, split), 2)
        moved = edit(self.browser, split, 'move', right, 6)
        copied = edit(self.browser, moved, 'copy', right, 2)
        self.assertEqual(ranges(preview(self.browser, copied), 'muted'), [[1, 4], [6, 8]])
        self.assertEqual(sounding(audio(self.browser, copied)), [0, 4, 8])
        deleted = edit(self.browser, copied, 'delete', right)
        self.assertEqual(ranges(preview(self.browser, deleted), 'muted'), [[1, 4]])
        self.assertEqual(sounding(audio(self.browser, deleted)), [0, 4])
