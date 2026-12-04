import argparse
import time
from contextlib import closing
from http.server import ThreadingHTTPServer

from appeals import site_service
from appeals.errors import AppealConflict, AppealNotFound, PendingDelivery
from appeals.site_store import SiteAppealStore
from appeals.site_service import (get_appeal, guard_next_segment_start,
                                  note_next_segment_start, register_appeal,
                                  require_appeal_settled_to_finish, supplement_action)
from clock.controls import ClockConflict, apply_clock_action
from clock.ledger import TimingLedger
from clock.receipts import initialize_clock_receipts
from seat.completion import FinishConflict, finish_segment, initialize_completions
from seat.installations import InstallConflict, bind_site, initialize_installations, install_seat
from seat.progression import initialize_progress
from service_support import (ApiError, PendingResult, build_json_handler, initialize_database,
                             require_fields, require_text)


def open_site_database(path, seat):
    return initialize_database(path, initialize_installations, initialize_progress,
                               TimingLedger.initialize, initialize_clock_receipts,
                               initialize_completions, SiteAppealStore.initialize,
                               lambda db: bind_site(db, seat))


def _monotonic_seconds():
    return time.monotonic_ns() // 1_000_000_000


def build_site_handler(path, seat, tick_source=_monotonic_seconds):
    with closing(open_site_database(path, seat)):
        pass

    def post(db, route, data):
        try:
            if route == '/install':
                require_fields(data, 'seat', 'pack')
                if data['seat'] != seat:
                    raise InstallConflict('request seat does not match this site')
                return install_seat(db, seat, data['pack'])
            if route in ('/clock', '/finish'):
                fields = ('round_id', 'segment_id', 'operation_id')
                require_fields(data, *fields, *(['action'] if route == '/clock' else []))
                require_text(data, *fields)
                arguments = (db, data['round_id'], data['segment_id'], data['operation_id'])
                if route == '/clock':
                    return _clock(db, data, arguments, tick_source)
                return _finish(db, arguments, tick_source)
            if route == '/timing-appeals/register':
                require_fields(data, 'round_id', 'completion_id', 'stop_receipt_id', 'operation_id')
                require_text(data, 'round_id', 'completion_id', 'stop_receipt_id', 'operation_id')
                return register_appeal(db, data['round_id'], data['completion_id'],
                                       data['stop_receipt_id'], data['operation_id'], tick_source)
            if route == '/timing-appeals/apply':
                require_fields(data, 'ruling', 'operation_id')
                require_text(data, 'operation_id')
                if not isinstance(data['ruling'], dict):
                    raise ApiError(422, 'ruling must be the object returned by the desk')
                return site_service.apply_ruling(db, data['ruling'], data['operation_id'], tick_source)
            if route == '/timing-appeals/supplement':
                require_fields(data, 'appeal_id', 'operation_id', 'action')
                require_text(data, 'appeal_id', 'operation_id')
                if data['action'] not in ('start', 'stop'):
                    raise ApiError(422, 'supplement action must be start or stop')
                return supplement_action(db, data['appeal_id'], data['operation_id'],
                                         data['action'], tick_source)
        except AppealNotFound as error:
            raise ApiError(404, str(error)) from error
        except (InstallConflict, ClockConflict, FinishConflict, AppealConflict) as error:
            raise ApiError(409, str(error)) from error
        except PendingResult:
            raise
        raise ApiError(404, 'unknown site route')

    def get(db, route):
        parts = route.split('/')
        if len(parts) == 3 and parts[1] == 'timing-appeals' and parts[2]:
            try:
                return get_appeal(db, parts[2])
            except AppealNotFound as error:
                raise ApiError(404, str(error)) from error
            except PendingDelivery:
                raise
        raise ApiError(404, 'unknown site route')

    return build_json_handler(path, post, get)


def _clock(db, data, arguments, tick_source):
    _db, round_id, segment_id, operation_id = arguments
    guard_next_segment_start(db, round_id, segment_id)
    receipt = apply_clock_action(db, round_id, segment_id, operation_id, data['action'], tick_source)
    if data['action'] == 'start':
        note_next_segment_start(db, round_id, segment_id, receipt['tick'])
    return receipt


def _finish(db, arguments, tick_source):
    _db, round_id, segment_id, operation_id = arguments
    require_appeal_settled_to_finish(db, round_id, segment_id)
    return finish_segment(db, round_id, segment_id, operation_id, tick_source)


def serve_site(path, seat, port, tick_source=_monotonic_seconds):
    handler = build_site_handler(path, seat, tick_source)
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        print(f'Seat {seat} listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Debate timing seat')
    parser.add_argument('--db', required=True)
    parser.add_argument('--seat', choices=('A', 'B'), required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    serve_site(args.db, args.seat, args.port)


if __name__ == '__main__':
    main()
