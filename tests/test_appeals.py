import unittest
from unittest.mock import patch

from tests.support import Match, make_draft

APPEALS = '/timing-appeals'


class AppealTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())
        self.site = self.match.sites['A']
        self.desk = self.match.desk
        self.tick = self.match.clocks['A'].set

    def _draft(self, round_id='R1', appeal_seat='A'):
        draft = make_draft(round_id, a=(('P', 5), ('Q', 6)), b=(('P', 5),))
        if appeal_seat is not None:
            draft['appeal_seat'] = appeal_seat
        return draft

    def _exhaust_p(self, round_id='R1'):
        self.match.clock('A', round_id, 'P', 'p-start', 'start')
        self.tick(8)
        stop = self.match.clock('A', round_id, 'P', 'p-stop', 'stop')
        finish = self.match.finish('A', round_id, 'P', 'p-finish')
        return stop, finish

    def _register(self, round_id='R1', stop=None, finish=None, op='register'):
        return self.site.post(APPEALS + '/register', {
            'round_id': round_id,
            'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'],
            'operation_id': op,
        })

    def _rule(self, registration, verdict='approve', corrected_end=3, op='rule', reason=None):
        request = {'registration': registration, 'operation_id': op, 'verdict': verdict}
        if verdict == 'approve':
            request['corrected_end'] = corrected_end
        else:
            request['reason'] = reason or '原记录无误'
        return self.desk.post(APPEALS + '/rule', request)

    def _open_round(self, round_id='R1', mode=None, appeal_seat='A'):
        if mode is None:
            return self.match.open_round(self._draft(round_id, appeal_seat))
        with patch('appeals.site_service.appeal_mode', return_value=mode):
            return self.match.open_round(self._draft(round_id, appeal_seat))


class RegistrationTest(AppealTest):
    def test_ordinary_round_has_no_appeal(self):
        self.match.open_round(make_draft('R1', a=(('P', 5), ('Q', 6)), b=(('P', 5),)))
        stop, finish = self._exhaust_p()
        self.site.post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'reg'}, 409)

    def test_non_appeal_seat_rejected(self):
        self._open_round(appeal_seat='A')
        # Seat B was frozen without appeal rights.
        self.match.clock('B', 'R1', 'P', 'b-start', 'start')
        self.match.clocks['B'].set(8)
        stop = self.match.clock('B', 'R1', 'P', 'b-stop', 'stop')
        finish = self.match.finish('B', 'R1', 'P', 'b-finish')
        self.match.sites['B'].post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'reg'}, 409)

    def test_unknown_references_404(self):
        self._open_round()
        stop, finish = self._exhaust_p()
        self.site.post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': 'nope',
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'reg1'}, 404)
        self.site.post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': 'nope', 'operation_id': 'reg2'}, 404)
        self.site.get(APPEALS + '/appeal-unknown', 404)
        self.desk.get(APPEALS + '/appeal-unknown', 404)

    def test_bad_shape_422(self):
        self._open_round()
        self.site.post(APPEALS + '/register',
                       {'round_id': 'R1', 'operation_id': 'reg'}, 422)
        stop, finish = self._exhaust_p()
        self.site.post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': ''}, 422)

    def test_registration_closes_after_next_start(self):
        self._open_round()
        stop, finish = self._exhaust_p()
        self.tick(9)
        self.match.clock('A', 'R1', 'Q', 'q-start', 'start')
        self.site.post(APPEALS + '/register', {
            'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
            'stop_receipt_id': stop['receipt_id'], 'operation_id': 'late'}, 409)

    def test_registration_replay_and_changed_params(self):
        self._open_round()
        stop, finish = self._exhaust_p()
        payload = {'round_id': 'R1', 'completion_id': finish['completion']['completion_id'],
                   'stop_receipt_id': stop['receipt_id'], 'operation_id': 'reg'}
        first = self.site.post(APPEALS + '/register', payload)
        self.site.reopen()
        self.assertEqual(self.site.post(APPEALS + '/register', payload), first)
        changed = dict(payload, operation_id='reg')
        changed['stop_receipt_id'] = finish['completion']['completion_id']
        self.site.post(APPEALS + '/register', changed, 409)
        # Second registration in the same round is refused.
        payload2 = dict(payload, operation_id='reg2')
        self.site.post(APPEALS + '/register', payload2, 409)

    def test_waiting_ruling_get_202(self):
        self._open_round()
        stop, finish = self._exhaust_p()
        opened = self._register(stop=stop, finish=finish)
        body = self.site.get(APPEALS + '/' + opened['appeal_id'], 202)
        self.assertEqual(body['status'], 'waiting_ruling')


class RulingTest(AppealTest):
    def _registered(self, mode=None):
        self._open_round(mode=mode)
        stop, finish = self._exhaust_p()
        opened = self._register(stop=stop, finish=finish)
        return opened

    def test_approve_and_reject_ruling_fields(self):
        opened = self._registered()
        ruled = self._rule(opened['registration'])
        self.assertEqual(ruled['deducted_seconds'], 2)
        self.assertEqual(ruled['ruling']['corrected_end'], 3)
        self.desk.reopen()
        read_back = self.desk.get(APPEALS + '/' + opened['appeal_id'])
        self.assertEqual(read_back['ruling'], ruled['ruling'])
        # Replay with same params.
        self.assertEqual(self._rule(opened['registration']), ruled)

    def test_corrected_end_may_equal_valid_start(self):
        opened = self._registered()
        # corrected_end may equal the valid interval start (0), deducting the whole span.
        ruled = self._rule(opened['registration'], corrected_end=0, op='rule0')
        self.assertEqual(ruled['deducted_seconds'], 5)

    def test_corrected_end_out_of_range_409(self):
        opened = self._registered()
        request = {'registration': opened['registration'], 'operation_id': 'bad',
                   'verdict': 'approve', 'corrected_end': 5}
        self.desk.post(APPEALS + '/rule', request, 409)
        request['corrected_end'] = -1
        self.desk.post(APPEALS + '/rule', request, 409)

    def test_reject_requires_reason(self):
        opened = self._registered()
        bad = {'registration': opened['registration'], 'operation_id': 'r', 'verdict': 'reject'}
        self.desk.post(APPEALS + '/rule', bad, 422)

    def test_ruling_changed_params_409(self):
        opened = self._registered()
        good = {'registration': opened['registration'], 'operation_id': 'r1',
                'verdict': 'approve', 'corrected_end': 3}
        self.desk.post(APPEALS + '/rule', good)
        good['corrected_end'] = 2
        self.desk.post(APPEALS + '/rule', good, 409)


class ReserveFlowTest(AppealTest):
    def test_reserve_holds_next_start_until_settled(self):
        with patch('appeals.site_service.appeal_mode', return_value='reserve'):
            self.match.open_round(self._draft())
            stop, finish = self._exhaust_p()
            opened = self._register(stop=stop, finish=finish)
            self.assertEqual(opened['mode'], 'reserve')
            # First Q start is held while waiting for a ruling.
            self.tick(10)
            self.match.clock('A', 'R1', 'Q', 'q-start', 'start', 409)
            held = self.match.finish('A', 'R1', 'Q', 'q-finish', 202)
            self.assertEqual(held['appeal_id'], opened['appeal_id'])
            ruled = self._rule(opened['registration'])
            self.tick(11)
            self.desk.stop()
            applied = self.site.post(APPEALS + '/apply',
                                     {'ruling': ruled['ruling'], 'operation_id': 'apply'})
            self.site.reopen()
            self.assertEqual(applied['status'], 'supplement_available')
            # Q remains held until the supplement settles.
            self.match.clock('A', 'R1', 'Q', 'q-early', 'start', 409)
            self.match.finish('A', 'R1', 'Q', 'q-finish', 202)
            self.tick(12)
            self.site.post(APPEALS + '/supplement',
                           {'appeal_id': opened['appeal_id'], 'operation_id': 's-start',
                            'action': 'start'})
            self.site.get(APPEALS + '/' + opened['appeal_id'], 202)
            self.tick(17)
            stopped = self.site.post(APPEALS + '/supplement',
                                     {'appeal_id': opened['appeal_id'], 'operation_id': 's-stop',
                                      'action': 'stop'})
            self.assertEqual(stopped['receipt']['interval'], [12, 14])
            self.assertEqual(self.site.get(APPEALS + '/' + opened['appeal_id'])['status'],
                             'supplemented')
            self.desk.start()

    def test_rejected_releases_next_segment(self):
        with patch('appeals.site_service.appeal_mode', return_value='reserve'):
            self.match.open_round(self._draft())
            stop, finish = self._exhaust_p()
            opened = self._register(stop=stop, finish=finish)
            ruled = self._rule(opened['registration'], verdict='reject')
            self.tick(9)
            self.desk.stop()
            applied = self.site.post(APPEALS + '/apply',
                                     {'ruling': ruled['ruling'], 'operation_id': 'apply'})
            self.site.reopen()
            self.assertEqual(applied['status'], 'rejected')
            self.site.post(APPEALS + '/supplement',
                           {'appeal_id': opened['appeal_id'], 'operation_id': 's',
                            'action': 'start'}, 409)
            self.desk.start()


class AtReceiptFlowTest(AppealTest):
    def test_next_start_before_landing_is_record_only(self):
        with patch('appeals.site_service.appeal_mode', return_value='at_receipt'):
            self.match.open_round(self._draft())
            stop, finish = self._exhaust_p()
            opened = self._register(stop=stop, finish=finish)
            self.assertEqual(opened['mode'], 'at_receipt')
            self.tick(10)
            # Q may start while the ruling is still pending.
            self.match.clock('A', 'R1', 'Q', 'q-start', 'start')
            ruled = self._rule(opened['registration'])
            self.tick(11)
            self.desk.stop()
            applied = self.site.post(APPEALS + '/apply',
                                     {'ruling': ruled['ruling'], 'operation_id': 'apply'})
            self.site.reopen()
            self.assertEqual(applied['status'], 'record_only')
            self.site.post(APPEALS + '/supplement',
                           {'appeal_id': opened['appeal_id'], 'operation_id': 's',
                            'action': 'start'}, 409)
            self.assertEqual(self.site.get(APPEALS + '/' + opened['appeal_id'])['status'],
                             'record_only')
            self.desk.start()

    def test_no_next_start_keeps_supplement_available(self):
        with patch('appeals.site_service.appeal_mode', return_value='at_receipt'):
            self.match.open_round(self._draft())
            stop, finish = self._exhaust_p()
            opened = self._register(stop=stop, finish=finish)
            ruled = self._rule(opened['registration'])
            self.tick(11)
            self.desk.stop()
            applied = self.site.post(APPEALS + '/apply',
                                     {'ruling': ruled['ruling'], 'operation_id': 'apply'})
            self.site.reopen()
            self.assertEqual(applied['status'], 'supplement_available')
            self.desk.start()


if __name__ == '__main__':
    unittest.main()
