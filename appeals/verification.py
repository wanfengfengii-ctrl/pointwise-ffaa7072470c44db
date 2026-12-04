"""Desk-side verification of the appeal evidence carried by a seat report."""
from appeals.artifacts import (application_id, registration_id, ruling_id, supplement_id,
                               validate_application, validate_registration,
                               validate_ruling, validate_supplement_receipt)
from appeals.mode import AT_RECEIPT
from intake.evidence import EvidenceMismatch
from service_support import canonical

APPEAL_FIELDS = ('appeal_id', 'registration', 'ruling', 'application', 'supplement_receipts')
TERMINAL = ('rejected', 'record_only', 'supplemented')
LANDING_STATUSES = ('rejected', 'record_only', 'supplement_available')


def _fail(message):
    return EvidenceMismatch(message)


def verify_appeal_evidence(pack, report, verified_segments, start_tick_lookup):
    """Validate the appeal block and return the corrected formal seconds for the old segment.

    ``verified_segments`` maps segment_id to the independently verified original
    VerifiedSegment. ``start_tick_lookup(segment_id)`` returns the tick of the
    first successful clock start recorded for that segment in the original
    receipts, or None when the segment never started.
    """
    appeal = report.appeal
    if pack.appeal_seat is None:
        if appeal is not None:
            raise _fail('an ordinary round report cannot carry appeal evidence')
        return None
    if pack.seat != pack.appeal_seat:
        if appeal is not None:
            raise _fail('only the frozen appeal seat may carry appeal evidence')
        return None
    if appeal is None:
        raise _fail('the appeal seat report is missing its settled appeal evidence')
    if set(appeal) != set(APPEAL_FIELDS):
        raise _fail('the appeal evidence needs registration, ruling, application and receipts')

    registration = validate_registration(appeal['registration'])
    registration['appeal_id'] = registration_id(registration)
    if canonical(registration) != canonical(appeal['registration']):
        raise _fail('registration case number does not match its content')
    if (registration['round_id'], registration['edition_id'], registration['seat'],
            registration['appeal_seat']) != (pack.round_id, pack.edition_id, pack.seat,
                                             pack.appeal_seat):
        raise _fail('registration does not belong to this round, edition and appeal seat')

    old_segment = verified_segments[registration['segment_id']]
    old_completion = old_segment.completion
    if old_completion['completion_id'] != registration['completion_id']:
        raise _fail('registration completion does not match the original finish evidence')
    last_receipt = old_segment.receipts[-1]
    if last_receipt['receipt_id'] != registration['stop_receipt_id'] \
            or last_receipt['action'] != 'stop' or last_receipt['interval'] is None:
        raise _fail('registration stop receipt does not match the original final stop')
    interval = last_receipt['interval']
    if (registration['original_end'], registration['valid_start']) != (interval[1], interval[0]):
        raise _fail('registration interval endpoints do not match the original stop')
    if registration['segment_seconds'] != old_segment.seconds \
            or old_completion['elapsed'] != old_segment.seconds:
        raise _fail('the appealed segment did not exhaust its fixed allowance')

    ruling = validate_ruling(dict(appeal['ruling']))
    ruling['ruling_id'] = ruling_id(ruling)
    if canonical(ruling) != canonical(appeal['ruling']):
        raise _fail('ruling id does not match its content')
    if (ruling['appeal_id'], ruling['round_id'], ruling['edition_id'], ruling['seat']) != \
            (registration['appeal_id'], pack.round_id, pack.edition_id, pack.seat):
        raise _fail('ruling does not correspond to this case')
    if ruling['verdict'] == 'approve':
        if not (registration['valid_start'] <= ruling['corrected_end']
                < registration['original_end']):
            raise _fail('corrected end is outside the valid half-open interval')
        expected_deducted = registration['original_end'] - ruling['corrected_end']
        if ruling['deducted_seconds'] != expected_deducted:
            raise _fail('deducted seconds do not match the corrected end')
    elif ruling['deducted_seconds'] != 0:
        raise _fail('a rejected appeal cannot deduct seconds')

    application = validate_application(dict(appeal['application']))
    application['application_id'] = application_id(application)
    if canonical(application) != canonical(appeal['application']):
        raise _fail('application id does not match its content')
    if (application['appeal_id'], application['round_id'], application['edition_id'],
            application['seat']) != (registration['appeal_id'], pack.round_id, pack.edition_id,
                                     pack.seat):
        raise _fail('application does not correspond to this case')
    if application['status'] not in LANDING_STATUSES:
        raise _fail('the reported application is not a first landing status')

    next_segment_id = registration['next_segment_id']
    next_start_tick = start_tick_lookup(next_segment_id)
    started_before_landing = next_start_tick is not None \
        and next_start_tick <= application['tick']
    expected_status = _expected_status(ruling, registration, started_before_landing)
    if application['status'] != expected_status:
        raise _fail('application status contradicts the next segment first start')
    _check_ordering(registration, application, next_start_tick)

    supplement_seconds = _verify_supplements(appeal['supplement_receipts'], registration, ruling,
                                             application)
    formal_old = (old_segment.seconds - ruling['deducted_seconds'] + supplement_seconds)
    return {
        'segment_id': registration['segment_id'],
        'formal_seconds': formal_old,
        'supplement_seconds': supplement_seconds,
    }


def _expected_status(ruling, registration, started_before_landing):
    if ruling['verdict'] == 'reject':
        return 'rejected'
    if started_before_landing:
        return 'record_only'
    return 'supplement_available'


def _check_ordering(registration, application, next_start_tick):
    """The landing and the next segment first start ordering must be consistent."""
    if next_start_tick is None:
        return
    if application['status'] == 'record_only':
        if next_start_tick > application['tick']:
            raise _fail('record_only landing requires the next segment start before the ruling landed')
    elif next_start_tick < application['tick'] and registration['mode'] != AT_RECEIPT:
        raise _fail('a next segment started before the ruling is only possible in at_receipt mode')


def _verify_supplements(raw_receipts, registration, ruling, application):
    if not isinstance(raw_receipts, list):
        raise _fail('supplement receipts must be a list')
    if application['status'] in ('rejected', 'record_only'):
        if raw_receipts:
            raise _fail('a rejected or record-only case cannot carry supplement receipts')
        return 0
    if not raw_receipts:
        raise _fail('an available supplement must be settled before the report is accepted')
    cap = ruling['deducted_seconds']
    elapsed = 0
    started = False
    last_tick = application['tick']
    for index, raw in enumerate(raw_receipts):
        receipt = validate_supplement_receipt(dict(raw))
        receipt['receipt_id'] = supplement_id(receipt)
        if canonical(receipt) != canonical(raw):
            raise _fail('supplement receipt origin does not match its content')
        if (receipt['appeal_id'], receipt['round_id'], receipt['edition_id'], receipt['seat']) != \
                (registration['appeal_id'], registration['round_id'], registration['edition_id'],
                 registration['seat']):
            raise _fail('supplement receipt belongs to another case')
        if receipt['tick'] < last_tick:
            raise _fail('supplement receipts must follow the landing tick')
        last_tick = receipt['tick']
        expected_action = 'start' if index == 0 else 'stop'
        if index >= 2 or receipt['action'] != expected_action:
            raise _fail('a supplement is one start followed by one stop')
        if receipt['action'] == 'start':
            if receipt['running'] is not True or receipt['interval'] is not None \
                    or receipt['elapsed'] != 0:
                raise _fail('invalid supplement start receipt')
            started = True
        else:
            if not started or receipt['running'] is not False:
                raise _fail('supplement stop without a matching start')
            interval = receipt['interval']
            if interval[0] != raw_receipts[0]['tick'] or interval[1] < interval[0]:
                raise _fail('supplement interval does not match its start')
            elapsed = interval[1] - interval[0]
            if receipt['elapsed'] != elapsed or elapsed > cap:
                raise _fail('supplement elapsed time exceeds the deducted allowance')
    if len(raw_receipts) != 2 or not started:
        raise _fail('the supplement must be closed by a stop receipt')
    return elapsed
