import unittest
from copy import deepcopy

from tests.support import Match, make_draft

APPEALS = '/timing-appeals'


class AppealAccountingTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())
        self.site = self.match.sites['A']
        self.desk = self.match.desk
        self.tick = self.match.clocks['A'].set

    def _draft(self, round_id):
        draft = make_draft(round_id, a=(('P', 5), ('Q', 6)), b=(('P', 5),))
        draft['appeal_seat'] = 'A'
        return draft

    def _run_appeal(self, round_id, supplement_schedule=None, corrected_end=3, verdict='approve'):
        self.match.open_round(self._draft(round_id))
        self.match.clock('A', round_id, 'P', 'p-start', 'start')
        self.tick(8)
        stop = self.match.clock('A', round_id, 'P', 'p-stop', 'stop')
        p_finish = self.match.finish('A', round_id, 'P', 'p-finish')
        opened = self.site.post(APPEALS + '/register', {
            'round_id': round_id,
            'completion_id': p_finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'register'})
        rule_request = {'registration': opened['registration'], 'operation_id': 'rule',
                        'verdict': verdict}
        if verdict == 'approve':
            rule_request['corrected_end'] = corrected_end
        else:
            rule_request['reason'] = '原记录无误'
        ruled = self.desk.post(APPEALS + '/rule', rule_request)
        self.tick(9)
        self.desk.stop()
        applied = self.site.post(APPEALS + '/apply',
                                 {'ruling': ruled['ruling'], 'operation_id': 'apply'})
        self.site.reopen()
        receipts = []
        if applied['status'] == 'supplement_available' and supplement_schedule is not None:
            start_tick, stop_tick = supplement_schedule
            self.tick(start_tick)
            receipts.append(self.site.post(APPEALS + '/supplement', {
                'appeal_id': opened['appeal_id'], 'operation_id': 's-start',
                'action': 'start'})['receipt'])
            self.tick(stop_tick)
            receipts.append(self.site.post(APPEALS + '/supplement', {
                'appeal_id': opened['appeal_id'], 'operation_id': 's-stop',
                'action': 'stop'})['receipt'])
        self.desk.start()
        return opened, ruled, applied, receipts

    def _finish_and_seal(self, round_id, q_start=16, q_stop=19):
        self.tick(q_start)
        self.match.clock('A', round_id, 'Q', 'q-start', 'start')
        self.tick(q_stop)
        self.match.clock('A', round_id, 'Q', 'q-stop', 'stop')
        report = self.match.finish('A', round_id, 'Q', 'q-finish')['report']
        other = self.match.finish('B', round_id, 'P', 'b-finish')['report']
        return report, other

    def test_formal_seconds_with_full_supplement(self):
        opened, ruled, applied, receipts = self._run_appeal('R1', (10, 15))
        self.assertEqual(receipts[-1]['interval'], [10, 12])
        report, other = self._finish_and_seal('R1')
        self.match.submit('R1', other)
        self.match.submit('R1', report)
        volume = self.match.seal('R1')
        self.assertEqual([row['seconds'] for row in volume['seats'][0]['segments']], [5, 3])
        source = volume['sources']['A']['P']
        self.assertEqual(source['appeal']['appeal_id'], opened['appeal_id'])
        # Original completion and receipts are preserved untouched.
        self.assertEqual(source['completion']['elapsed'], 5)
        self.assertEqual(source['receipts'][-1]['interval'], [0, 5])

    def test_short_supplement_counts_actual_time(self):
        # An early stop only counts the actual spoken time.
        self._run_appeal('R2', (10, 11))
        report, other = self._finish_and_seal('R2')
        self.match.submit('R2', other)
        self.match.submit('R2', report)
        volume = self.match.seal('R2')
        # 5 original - 2 deducted + 1 actual supplement = 4.
        self.assertEqual(volume['seats'][0]['segments'][0]['seconds'], 4)

    def test_same_tick_supplement_is_zero(self):
        self._run_appeal('R3', (10, 10))
        report, other = self._finish_and_seal('R3')
        self.match.submit('R3', other)
        self.match.submit('R3', report)
        volume = self.match.seal('R3')
        # 5 - 2 + 0 = 3.
        self.assertEqual(volume['seats'][0]['segments'][0]['seconds'], 3)

    def test_rejected_keeps_original_seconds(self):
        self._run_appeal('R4', None, verdict='reject')
        report, other = self._finish_and_seal('R4')
        self.match.submit('R4', other)
        self.match.submit('R4', report)
        volume = self.match.seal('R4')
        self.assertEqual(volume['seats'][0]['segments'][0]['seconds'], 5)
        self.assertEqual(volume['sources']['A']['P']['appeal']['supplement_receipts'], [])

    def test_tampered_supplement_interval_rejected(self):
        self._run_appeal('R5', (10, 15))
        report, other = self._finish_and_seal('R5')
        self.match.submit('R5', other)
        altered = deepcopy(report)
        altered['appeal']['supplement_receipts'][-1]['interval'][1] += 1
        self.match.submit('R5', altered, 409)
        # The clean report is still accepted.
        accepted = self.match.submit('R5', report)
        self.assertEqual(accepted['missing_seats'], [])

    def test_missing_appeal_block_rejected(self):
        self._run_appeal('R6', (10, 15))
        report, other = self._finish_and_seal('R6')
        self.match.submit('R6', other)
        stripped = deepcopy(report)
        del stripped['appeal']
        self.match.submit('R6', stripped, 409)

    def test_volume_read_back_after_reopen(self):
        self._run_appeal('R7', (10, 15))
        report, other = self._finish_and_seal('R7')
        self.match.submit('R7', other)
        self.match.submit('R7', report)
        volume = self.match.seal('R7')
        self.desk.reopen()
        self.assertEqual(self.desk.get('/volumes/' + volume['volume_id']), volume)

    def test_supplement_truncates_at_deducted_cap(self):
        # A long supplement run is truncated to the deducted allowance (2 seconds).
        opened, ruled, applied, receipts = self._run_appeal('R10', (10, 30))
        self.assertEqual(receipts[0]['interval'], None)
        self.assertEqual(receipts[-1]['interval'], [10, 12])
        self.assertEqual(receipts[-1]['elapsed'], 2)
        report, other = self._finish_and_seal('R10', q_start=31, q_stop=34)
        self.match.submit('R10', other)
        self.match.submit('R10', report)
        volume = self.match.seal('R10')
        # 5 - 2 + 2 = 5.
        self.assertEqual(volume['seats'][0]['segments'][0]['seconds'], 5)

    def test_supplement_replay_is_idempotent(self):
        opened, ruled, applied, receipts = self._run_appeal('R11', (10, 15))
        # Re-issue the stop after a site restart: must replay the identical receipt.
        stop_request = {'appeal_id': opened['appeal_id'], 'operation_id': 's-stop',
                        'action': 'stop'}
        self.site.reopen()
        replayed = self.site.post('/timing-appeals/supplement', stop_request)
        self.assertEqual(replayed['receipt'], receipts[-1])
        # A reused operation id with changed action conflicts.
        self.site.post('/timing-appeals/supplement',
                       {'appeal_id': opened['appeal_id'], 'operation_id': 's-stop',
                        'action': 'start'}, 409)

    def test_terminal_get_exposes_full_evidence(self):
        opened, ruled, applied, receipts = self._run_appeal('R12', (10, 15))
        body = self.site.get('/timing-appeals/' + opened['appeal_id'])
        self.assertEqual(body['status'], 'supplemented')
        self.assertEqual(body['registration'], opened['registration'])
        self.assertEqual(body['ruling'], ruled['ruling'])
        self.assertEqual(body['application'], applied)
        self.assertEqual(body['supplement_receipts'], receipts)


class EligibilityTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())
        self.site = self.match.sites['A']
        self.tick = self.match.clocks['A'].set

    def test_auto_exhausted_without_final_stop_not_appealable(self):
        draft = make_draft('R8', a=(('P', 5), ('Q', 6)), b=(('P', 5),))
        draft['appeal_seat'] = 'A'
        self.match.open_round(draft)
        # Start P and let it auto-exhaust at the deadline, then finish without a real stop.
        self.match.clock('A', 'R8', 'P', 'p-start', 'start')
        self.tick(5)
        finish = self.match.finish('A', 'R8', 'P', 'p-finish')
        # Only a start receipt exists; citing it as the stop is a business conflict (409),
        # and an unrelated id is unknown (404).
        start_receipt = self.match.clock('A', 'R8', 'P', 'p-start', 'start')
        self.site.post(APPEALS + '/register', {
            'round_id': 'R8', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': start_receipt['receipt_id'], 'operation_id': 'reg'}, 409)
        self.site.post(APPEALS + '/register', {
            'round_id': 'R8', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': 'clock-nope', 'operation_id': 'reg2'}, 404)

    def test_single_segment_round_not_appealable(self):
        draft = make_draft('R9', a=(('P', 5),), b=(('P', 5),))
        draft['appeal_seat'] = 'A'
        self.match.open_round(draft)
        self.match.clock('A', 'R9', 'P', 'p-start', 'start')
        self.tick(8)
        stop = self.match.clock('A', 'R9', 'P', 'p-stop', 'stop')
        finish = self.match.finish('A', 'R9', 'P', 'p-finish')
        self.site.post(APPEALS + '/register', {
            'round_id': 'R9', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'reg'}, 409)


if __name__ == '__main__':
    unittest.main()
