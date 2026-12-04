import json

from appeals.artifacts import (application_id, registration_id, supplement_id,
                               validate_application, validate_registration, validate_ruling,
                               validate_supplement_receipt)
from appeals.errors import AppealConflict, AppealNotFound, PendingDelivery
from appeals.mode import AT_RECEIPT, appeal_mode
from appeals.site_store import SiteAppealStore
from clock.controls import read_site_tick
from clock.ledger import TimingLedger
from seat.installations import get_installation

WAITING = 'waiting_ruling'
SUPPLEMENT_AVAILABLE = 'supplement_available'
SUPPLEMENT_RUNNING = 'supplement_running'
REJECTED = 'rejected'
RECORD_ONLY = 'record_only'
SUPPLEMENTED = 'supplemented'
PENDING_STATUSES = (WAITING, SUPPLEMENT_AVAILABLE, SUPPLEMENT_RUNNING)
TERMINAL_STATUSES = (REJECTED, RECORD_ONLY, SUPPLEMENTED)


def _segment_index(pack, segment_id):
    for index, rule in enumerate(pack.segments):
        if rule.segment_id == segment_id:
            return index
    return -1


def _completion_by_id(db, completion_id):
    for (raw,) in db.execute('SELECT result FROM completions'):
        completion = json.loads(raw)['completion']
        if completion.get('completion_id') == completion_id:
            return completion
    return None


def _receipt_by_id(db, round_id, segment_id, receipt_id):
    for (raw,) in db.execute('''SELECT receipt FROM clock_receipts
        WHERE round_id = ? AND segment_id = ? ORDER BY sequence''',
                             (round_id, segment_id)):
        receipt = json.loads(raw)
        if receipt.get('receipt_id') == receipt_id:
            return receipt
    return None


def find_completion_by_segment(db, round_id, segment_id):
    row = db.execute('SELECT result FROM completions WHERE round_id = ? AND segment_id = ?',
                     (round_id, segment_id)).fetchone()
    return None if row is None else json.loads(row[0])


def _next_segment_has_started(db, round_id, next_segment_id):
    for (raw,) in db.execute('''SELECT receipt FROM clock_receipts
        WHERE round_id = ? AND segment_id = ? ORDER BY sequence''',
                             (round_id, next_segment_id)):
        if json.loads(raw).get('action') == 'start':
            return True
    return False


def _replay_or_conflict(existing_op, endpoint, request):
    if existing_op['endpoint'] == endpoint and existing_op['request'] == request:
        return existing_op['response']
    raise AppealConflict('operation id is already bound to another appeal request')


def register_appeal(db, round_id, completion_id, stop_receipt_id, operation_id, tick_source):
    store = SiteAppealStore(db)
    request = {'round_id': round_id, 'completion_id': completion_id,
               'stop_receipt_id': stop_receipt_id, 'operation_id': operation_id}
    existing_op = store.find_operation(operation_id)
    if existing_op is not None:
        return _replay_or_conflict(existing_op, 'register', request)

    pack = _installed_pack(db, round_id)
    if pack.appeal_seat is None:
        raise AppealConflict('this round was published as an ordinary round without appeals')
    if pack.seat != pack.appeal_seat:
        raise AppealConflict('this seat is not the appeal seat frozen for the round')
    if store.load_case_row() is not None:
        raise AppealConflict('this round already has a registered appeal')

    completion = _completion_by_id(db, completion_id)
    if completion is None:
        raise AppealNotFound('unknown completion id')
    if (completion['round_id'], completion['edition_id'], completion['seat']) != \
            (round_id, pack.edition_id, pack.seat):
        raise AppealConflict('the completion belongs to another round, edition or seat')
    segment_id = completion['segment_id']
    position = _segment_index(pack, segment_id)
    if position < 0 or position != len(pack.segments) - 2:
        raise AppealConflict('only the penultimate segment of a finished round is appealable')

    stop_receipt = _receipt_by_id(db, round_id, segment_id, stop_receipt_id)
    if stop_receipt is None:
        raise AppealNotFound('unknown stop receipt id')
    if stop_receipt['action'] != 'stop' or stop_receipt['interval'] is None:
        raise AppealConflict('the cited receipt is not a real stop with a valid interval')
    interval = stop_receipt['interval']
    if completion['elapsed'] != pack.segments[position].seconds:
        raise AppealConflict('the segment allowance was not exhausted by its measured time')
    if completion['exhausted_at'] != interval[1]:
        raise AppealConflict('only a final actual stop that exhausted the allowance is appealable')

    ledger = TimingLedger(db)
    tick = read_site_tick(ledger, tick_source)
    next_segment_id = pack.segments[position + 1].segment_id
    if _next_segment_has_started(db, round_id, next_segment_id):
        raise AppealConflict('the next segment has already been started; registration is closed')
    if find_completion_by_segment(db, round_id, next_segment_id) is not None:
        raise AppealConflict('the next segment has already been finished; registration is closed')

    registration = {
        'round_id': round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'appeal_seat': pack.appeal_seat,
        'mode': appeal_mode(),
        'segment_id': segment_id,
        'next_segment_id': next_segment_id,
        'position': position,
        'completion_id': completion_id,
        'stop_receipt_id': stop_receipt_id,
        'original_end': interval[1],
        'valid_start': interval[0],
        'segment_seconds': pack.segments[position].seconds,
    }
    registration['appeal_id'] = registration_id(registration)
    validate_registration(registration)
    appeal_id = registration['appeal_id']
    response = {'appeal_id': appeal_id, 'mode': registration['mode'],
                'registration': registration}
    store.insert_case(registration, WAITING)
    store.save_operation(operation_id, 'register', request, response)
    ledger.record_tick(tick)
    return response


def _installed_pack(db, round_id):
    pack = get_installation(db, round_id)
    if pack is None:
        raise AppealNotFound('round is not installed at this seat')
    return pack


def apply_ruling(db, ruling, operation_id, tick_source):
    store = SiteAppealStore(db)
    request = {'ruling': ruling, 'operation_id': operation_id}
    existing_op = store.find_operation(operation_id)
    if existing_op is not None:
        return _replay_or_conflict(existing_op, 'apply', request)
    case = store.load_case_row()
    if case is None:
        raise AppealNotFound('unknown appeal case')
    validate_ruling(ruling)
    registration = case['registration']
    appeal_id = registration['appeal_id']
    if ruling['appeal_id'] != appeal_id:
        raise AppealConflict('the ruling belongs to another appeal case')
    if (ruling['round_id'], ruling['edition_id'], ruling['seat']) != \
            (registration['round_id'], registration['edition_id'], registration['seat']):
        raise AppealConflict('the ruling does not match this case registration')
    if case['status'] not in PENDING_STATUSES or case['ruling'] is not None:
        raise AppealConflict('this case has already received a ruling')

    ledger = TimingLedger(db)
    tick = read_site_tick(ledger, tick_source)
    if ruling['verdict'] == 'reject':
        status = REJECTED
    elif _next_segment_has_started(db, registration['round_id'], registration['next_segment_id']):
        status = RECORD_ONLY
    else:
        status = SUPPLEMENT_AVAILABLE
    application = {
        'appeal_id': appeal_id,
        'round_id': registration['round_id'],
        'edition_id': registration['edition_id'],
        'seat': registration['seat'],
        'status': status,
        'tick': tick,
    }
    application['application_id'] = application_id(application)
    validate_application(application)
    case['ruling'] = ruling
    case['application'] = application
    case['status'] = status
    store.save_case(case)
    response = dict(application)
    store.save_operation(operation_id, 'apply', request, response)
    ledger.record_tick(tick)
    return response


def supplement_action(db, appeal_id, operation_id, action, tick_source):
    store = SiteAppealStore(db)
    request = {'appeal_id': appeal_id, 'operation_id': operation_id, 'action': action}
    existing_op = store.find_operation(operation_id)
    if existing_op is not None:
        return _replay_or_conflict(existing_op, 'supplement', request)
    case = store.load_case_row()
    if case is None:
        raise AppealNotFound('unknown appeal case')
    registration = case['registration']
    if registration['appeal_id'] != appeal_id:
        raise AppealConflict('the supplement request belongs to another appeal case')
    ruling = case['ruling']
    if ruling is None or ruling['verdict'] != 'approve' or case['status'] in (RECORD_ONLY, REJECTED):
        raise AppealConflict('this case has no supplement entitlement')

    ledger = TimingLedger(db)
    tick = read_site_tick(ledger, tick_source)
    cap = ruling['deducted_seconds']
    if action == 'start':
        if case['status'] != SUPPLEMENT_AVAILABLE:
            raise AppealConflict('a supplement is already running or already settled')
        if _next_segment_has_started(db, registration['round_id'], registration['next_segment_id']):
            raise AppealConflict('the next segment has started; only the old record is corrected')
        case['status'] = SUPPLEMENT_RUNNING
        case['supplement_started_at'] = tick
        running, interval, elapsed = True, None, case['supplement_elapsed']
    elif action == 'stop':
        if case['status'] != SUPPLEMENT_RUNNING or case['supplement_started_at'] is None:
            raise AppealConflict('the supplement has no open run to stop')
        start = case['supplement_started_at']
        end = min(tick, start + cap - case['supplement_elapsed'])
        elapsed = case['supplement_elapsed'] + (end - start)
        interval = [start, end]
        running = False
        case['supplement_elapsed'] = elapsed
        case['supplement_started_at'] = None
        case['status'] = SUPPLEMENTED
    else:
        raise AppealConflict('unknown supplement action')

    receipt = {
        'appeal_id': appeal_id,
        'round_id': registration['round_id'],
        'edition_id': registration['edition_id'],
        'seat': registration['seat'],
        'operation_id': operation_id,
        'action': action,
        'tick': tick,
        'elapsed': elapsed,
        'running': running,
        'interval': interval,
    }
    receipt['receipt_id'] = supplement_id(receipt)
    validate_supplement_receipt(receipt)
    sequence = store.next_supplement_sequence()
    store.save_case(case)
    store.save_supplement_receipt(operation_id, sequence, receipt)
    response = {'appeal_id': appeal_id, 'receipt': receipt}
    store.save_operation(operation_id, 'supplement', request, response)
    ledger.record_tick(tick)
    return response


def get_appeal(db, appeal_id):
    store = SiteAppealStore(db)
    case = store.load_case_row()
    if case is None or case['registration']['appeal_id'] != appeal_id:
        raise AppealNotFound('unknown appeal case')
    status = case['status']
    result = {'appeal_id': appeal_id, 'status': status}
    result['registration'] = case['registration']
    if case['ruling'] is not None:
        result['ruling'] = case['ruling']
    if case['application'] is not None:
        result['application'] = case['application']
    receipts = store.list_supplement_receipts()
    if receipts:
        result['supplement_receipts'] = receipts
    if status in PENDING_STATUSES:
        raise PendingDelivery('the appeal case is still pending', result)
    return result


# -- guards shared with the clock / finish flows ------------------------------

def guard_next_segment_start(db, round_id, segment_id):
    """409 guard for a protected first start of the segment after the appeal."""
    case = SiteAppealStore(db).load_case_row()
    if case is None or case['registration']['round_id'] != round_id \
            or case['registration']['next_segment_id'] != segment_id:
        return
    if _next_segment_has_started(db, round_id, segment_id):
        return
    status = case['status']
    if status == WAITING and case['registration']['mode'] != AT_RECEIPT:
        raise AppealConflict('the next segment is held until the appeal ruling lands')
    if status in (SUPPLEMENT_AVAILABLE, SUPPLEMENT_RUNNING):
        raise AppealConflict('the next segment stays held until the supplement settles')


def note_next_segment_start(db, round_id, segment_id, tick):
    case = SiteAppealStore(db).load_case_row()
    if case is None or case['registration']['round_id'] != round_id \
            or case['registration']['next_segment_id'] != segment_id:
        return
    if case['next_start_tick'] is None:
        case['next_start_tick'] = tick
        SiteAppealStore(db).save_case(case)


def require_appeal_settled_to_finish(db, round_id, segment_id):
    """Raise PendingDelivery (202) while an open appeal blocks the next finish."""
    case = SiteAppealStore(db).load_case_row()
    if case is None or case['registration']['round_id'] != round_id \
            or case['registration']['next_segment_id'] != segment_id:
        return
    status = case['status']
    if status in TERMINAL_STATUSES:
        return
    obligations = {
        WAITING: 'awaiting ruling',
        SUPPLEMENT_AVAILABLE: 'awaiting supplement',
        SUPPLEMENT_RUNNING: 'awaiting supplement stop',
    }[status]
    raise PendingDelivery('the next segment cannot finish before the appeal settles', {
        'status': 202,
        'appeal_id': case['registration']['appeal_id'],
        'segment_id': segment_id,
        'pending': obligations,
    })


def appeal_evidence_for_report(db):
    store = SiteAppealStore(db)
    case = store.load_case_row()
    if case is None or case['status'] not in TERMINAL_STATUSES:
        return None
    return {
        'appeal_id': case['registration']['appeal_id'],
        'registration': case['registration'],
        'ruling': case['ruling'],
        'application': case['application'],
        'supplement_receipts': store.list_supplement_receipts(),
    }
