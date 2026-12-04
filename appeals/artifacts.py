from service_support import identifier, is_text

from appeals.errors import AppealConflict
from appeals.mode import MODES

REGISTER_FIELDS = ('appeal_id', 'round_id', 'edition_id', 'seat', 'appeal_seat', 'mode', 'segment_id',
                   'next_segment_id', 'position', 'completion_id', 'stop_receipt_id',
                   'original_end', 'valid_start', 'segment_seconds')
RULING_FIELDS = ('ruling_id', 'appeal_id', 'round_id', 'edition_id', 'seat', 'verdict',
                 'corrected_end', 'reason', 'deducted_seconds')
APPLICATION_FIELDS = ('application_id', 'appeal_id', 'round_id', 'edition_id', 'seat', 'status',
                      'tick')
SUPPLEMENT_FIELDS = ('receipt_id', 'appeal_id', 'round_id', 'edition_id', 'seat', 'operation_id',
                     'action', 'tick', 'elapsed', 'running', 'interval')


def registration_id(registration):
    return identifier('appeal', registration['round_id'], registration['edition_id'],
                      registration['seat'], registration['segment_id'],
                      registration['completion_id'], registration['stop_receipt_id'])


def ruling_id(ruling):
    return identifier('ruling', ruling['appeal_id'], ruling['verdict'],
                      ruling['corrected_end'], ruling['reason'])


def application_id(application):
    return identifier('application', application['appeal_id'], application['status'],
                      application['tick'])


def supplement_id(receipt):
    return identifier('supplement', receipt['appeal_id'], receipt['operation_id'])


def _require_shape(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise AppealConflict(f'invalid {label} artifact shape')


def _require_text_fields(value, fields, label):
    for field in fields:
        if not is_text(value.get(field)):
            raise AppealConflict(f'{label} has an invalid {field}')


def validate_registration(value):
    _require_shape(value, REGISTER_FIELDS, 'registration')
    _require_text_fields(value, ('appeal_id', 'round_id', 'edition_id', 'seat', 'appeal_seat',
                                 'mode', 'segment_id', 'completion_id', 'stop_receipt_id'),
                         'registration')
    if value['next_segment_id'] is not None and not is_text(value['next_segment_id']):
        raise AppealConflict('registration has an invalid next segment')
    if value['seat'] not in ('A', 'B') or value['appeal_seat'] not in ('A', 'B'):
        raise AppealConflict('registration references an unknown seat')
    if value['mode'] not in MODES:
        raise AppealConflict('registration carries an unknown mode')
    for field in ('position', 'original_end', 'valid_start', 'segment_seconds'):
        if type(value[field]) is not int or value[field] < 0:
            raise AppealConflict(f'registration has an invalid {field}')
    if registration_id(value) != value['appeal_id']:
        raise AppealConflict('registration case number does not match its content')
    return value


def validate_ruling(value):
    _require_shape(value, RULING_FIELDS, 'ruling')
    _require_text_fields(value, ('ruling_id', 'appeal_id', 'round_id', 'edition_id', 'seat',
                                 'verdict'), 'ruling')
    if value['seat'] not in ('A', 'B') or value['verdict'] not in ('approve', 'reject'):
        raise AppealConflict('ruling has an unknown verdict or seat')
    if type(value['deducted_seconds']) is not int or value['deducted_seconds'] < 0:
        raise AppealConflict('ruling has invalid deducted seconds')
    if value['verdict'] == 'approve':
        if not isinstance(value['corrected_end'], int) or value['reason'] is not None:
            raise AppealConflict('an approval needs an integer corrected end and no reason')
    else:
        if value['corrected_end'] is not None or not is_text(value['reason']):
            raise AppealConflict('a rejection needs a nonempty reason and no corrected end')
        if value['deducted_seconds'] != 0:
            raise AppealConflict('a rejection cannot deduct seconds')
    if ruling_id(value) != value['ruling_id']:
        raise AppealConflict('ruling id does not match its content')
    return value


def validate_application(value):
    _require_shape(value, APPLICATION_FIELDS, 'application')
    _require_text_fields(value, ('application_id', 'appeal_id', 'round_id', 'edition_id', 'seat',
                                 'status'), 'application')
    if value['seat'] not in ('A', 'B'):
        raise AppealConflict('application references an unknown seat')
    if value['status'] not in ('rejected', 'record_only', 'supplement_available'):
        raise AppealConflict('application has an unknown status')
    if type(value['tick']) is not int or value['tick'] < 0:
        raise AppealConflict('application has an invalid tick')
    if application_id(value) != value['application_id']:
        raise AppealConflict('application id does not match its content')
    return value


def validate_supplement_receipt(value):
    _require_shape(value, SUPPLEMENT_FIELDS, 'supplement receipt')
    _require_text_fields(value, ('receipt_id', 'appeal_id', 'round_id', 'edition_id', 'seat',
                                 'operation_id', 'action'), 'supplement receipt')
    if value['seat'] not in ('A', 'B') or value['action'] not in ('start', 'stop'):
        raise AppealConflict('supplement receipt has an unknown seat or action')
    if type(value['tick']) is not int or value['tick'] < 0:
        raise AppealConflict('supplement receipt has an invalid tick')
    if type(value['elapsed']) is not int or value['elapsed'] < 0 or not isinstance(value['running'], bool):
        raise AppealConflict('supplement receipt has invalid running state')
    if value['action'] == 'start':
        if value['interval'] is not None:
            raise AppealConflict('a supplement start receipt has no closed interval')
    elif not (isinstance(value['interval'], list) and len(value['interval']) == 2
              and all(type(endpoint) is int and endpoint >= 0 for endpoint in value['interval'])
              and value['interval'][1] >= value['interval'][0]):
        raise AppealConflict('a supplement stop receipt needs a half-open integer interval')
    if supplement_id(value) != value['receipt_id']:
        raise AppealConflict('supplement receipt id does not match its content')
    return value
