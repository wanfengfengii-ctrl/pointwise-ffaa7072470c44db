from appeals.artifacts import ruling_id, validate_registration, validate_ruling
from appeals.desk_store import DeskRulingStore
from appeals.errors import AppealConflict, AppealNotFound
from rules.editions import load_edition


class RulingConflict(AppealConflict):
    pass


def rule_on_appeal(db, registration, operation_id, verdict, corrected_end=None, reason=None):
    store = DeskRulingStore(db)
    request = {'registration': registration, 'operation_id': operation_id, 'verdict': verdict,
               'corrected_end': corrected_end, 'reason': reason}
    prior_op = store.find_operation(operation_id)
    if prior_op is not None:
        if prior_op['request'] == request:
            return prior_op['response']
        raise RulingConflict('ruling operation id is already bound to another request')

    validate_registration(registration)
    edition = load_edition(db, registration['round_id'])
    if edition is None:
        raise AppealNotFound('the referenced round has no frozen edition')
    pack = edition.pack_for(registration['seat'])
    if pack is None or pack.edition_id != registration['edition_id']:
        raise AppealConflict('the registration does not belong to the frozen edition')
    if pack.appeal_seat != registration['seat'] or registration['appeal_seat'] != pack.appeal_seat:
        raise AppealConflict('the registration seat is not the frozen appeal seat')

    appeal_id = registration['appeal_id']
    prior = store.load(appeal_id)
    if prior is not None:
        raise RulingConflict('this appeal case already has a ruling')

    if verdict == 'approve':
        if not isinstance(corrected_end, int) or isinstance(corrected_end, bool):
            raise RulingConflict('an approval needs an integer corrected end')
        if corrected_end < registration['valid_start'] or corrected_end >= registration['original_end']:
            raise RulingConflict(
                'corrected end must be the valid start or later and earlier than the original end')
        deducted = registration['original_end'] - corrected_end
        ruling = {
            'appeal_id': appeal_id,
            'round_id': registration['round_id'],
            'edition_id': registration['edition_id'],
            'seat': registration['seat'],
            'verdict': 'approve',
            'corrected_end': corrected_end,
            'reason': None,
            'deducted_seconds': deducted,
        }
    elif verdict == 'reject':
        ruling = {
            'appeal_id': appeal_id,
            'round_id': registration['round_id'],
            'edition_id': registration['edition_id'],
            'seat': registration['seat'],
            'verdict': 'reject',
            'corrected_end': None,
            'reason': reason,
            'deducted_seconds': 0,
        }
    else:
        raise RulingConflict('verdict must be approve or reject')
    ruling['ruling_id'] = ruling_id(ruling)
    validate_ruling(ruling)
    response = {'appeal_id': appeal_id, 'ruling': ruling,
                'deducted_seconds': ruling['deducted_seconds']}
    store.save(registration, ruling, operation_id, request, response)
    return response


def get_ruling(db, appeal_id):
    stored = DeskRulingStore(db).load(appeal_id)
    if stored is None:
        raise AppealNotFound('unknown appeal case')
    return {'appeal_id': appeal_id, 'ruling': stored['ruling'],
            'registration': stored['registration'], 'operation_id': stored['operation_id']}
