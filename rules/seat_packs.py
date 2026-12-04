from dataclasses import dataclass

from rules.segments import SegmentRule, SegmentValidationError, normalize_segments
from service_support import is_text


@dataclass(frozen=True)
class SeatPack:
    round_id: str
    edition_id: str
    seat: str
    segments: tuple[SegmentRule, ...]
    appeal_seat: str | None = None


def make_seat_pack(round_id, edition_id, seat, segments, appeal_seat=None):
    return SeatPack(round_id, edition_id, seat, tuple(segments), appeal_seat)


def encode_seat_pack(pack):
    data = {
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segments': [rule.to_json() for rule in pack.segments],
    }
    if pack.appeal_seat is not None:
        data['appeal_seat'] = pack.appeal_seat
    return data


def decode_seat_pack(raw):
    if not isinstance(raw, dict) or not {'round_id', 'edition_id', 'seat', 'segments'} <= set(raw) \
            <= {'round_id', 'edition_id', 'seat', 'segments', 'appeal_seat'}:
        raise SegmentValidationError('invalid seat pack shape')
    if not is_text(raw['round_id']) or not is_text(raw['edition_id']):
        raise SegmentValidationError('invalid round or edition in seat pack')
    if raw['seat'] not in ('A', 'B'):
        raise SegmentValidationError('unknown seat in seat pack')
    appeal_seat = raw.get('appeal_seat')
    if appeal_seat is not None and appeal_seat not in ('A', 'B'):
        raise SegmentValidationError('unknown appeal seat in seat pack')
    return make_seat_pack(raw['round_id'], raw['edition_id'], raw['seat'],
                          normalize_segments(raw['segments']), appeal_seat)
