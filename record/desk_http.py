import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer

from appeals.desk_service import RulingConflict, get_ruling, rule_on_appeal
from appeals.desk_store import DeskRulingStore
from appeals.errors import AppealConflict, AppealNotFound
from intake.accepted import AcceptedReportStore
from intake.reconcile import ReportConflict, submit_seat_report
from record.archive import VolumeArchive
from record.closing import UnknownRound, seal_round
from record.lookup import VolumeNotFound, read_volume
from rules.editions import publish_round
from rules.publications import PublicationStore
from rules.segments import SegmentValidationError
from service_support import ApiError, build_json_handler, initialize_database, require_fields, require_text


def open_desk_database(path):
    return initialize_database(path, PublicationStore.initialize, AcceptedReportStore.initialize,
                               VolumeArchive.initialize, DeskRulingStore.initialize)


def build_desk_handler(path):
    with closing(open_desk_database(path)):
        pass

    def post(db, route, data):
        try:
            if route == '/rounds':
                return publish_round(db, data).to_json()
            if route == '/seat-reports':
                require_fields(data, 'round_id', 'report')
                require_text(data, 'round_id')
                return submit_seat_report(db, data['round_id'], data['report'])
            if route == '/volumes':
                require_fields(data, 'round_id')
                require_text(data, 'round_id')
                return seal_round(db, data['round_id'])
            if route == '/timing-appeals/rule':
                if not isinstance(data, dict) or not {'registration', 'operation_id', 'verdict'} <= set(data):
                    raise ApiError(422, 'registration, operation_id and verdict are required')
                require_text(data, 'operation_id', 'verdict')
                if not isinstance(data['registration'], dict):
                    raise ApiError(422, 'registration must be the object returned by the seat')
                if data['verdict'] == 'approve':
                    if set(data) != {'registration', 'operation_id', 'verdict', 'corrected_end'}:
                        raise ApiError(422, 'an approval needs registration, operation_id, verdict and corrected_end')
                    if not isinstance(data['corrected_end'], int) or isinstance(data['corrected_end'], bool):
                        raise ApiError(422, 'corrected_end must be an integer tick')
                    return rule_on_appeal(db, data['registration'], data['operation_id'], 'approve',
                                          corrected_end=data['corrected_end'])
                if data['verdict'] == 'reject':
                    if set(data) != {'registration', 'operation_id', 'verdict', 'reason'}:
                        raise ApiError(422, 'a rejection needs registration, operation_id, verdict and reason')
                    require_text(data, 'reason')
                    return rule_on_appeal(db, data['registration'], data['operation_id'], 'reject',
                                          reason=data['reason'])
                raise ApiError(422, 'verdict must be approve or reject')
        except SegmentValidationError as error:
            raise ApiError(422, str(error)) from error
        except (ReportConflict, AppealConflict, RulingConflict) as error:
            raise ApiError(409, str(error)) from error
        except (UnknownRound, AppealNotFound) as error:
            raise ApiError(404, str(error)) from error
        raise ApiError(404, 'unknown desk route')

    def get(db, route):
        parts = route.split('/')
        if len(parts) == 3 and parts[1] == 'volumes' and parts[2]:
            try:
                return read_volume(db, parts[2])
            except VolumeNotFound as error:
                raise ApiError(404, str(error)) from error
        if len(parts) == 3 and parts[1] == 'timing-appeals' and parts[2]:
            try:
                return get_ruling(db, parts[2])
            except AppealNotFound as error:
                raise ApiError(404, str(error)) from error
        raise ApiError(404, 'unknown desk route')

    return build_json_handler(path, post, get)


def serve_desk(path, port):
    with ThreadingHTTPServer(('127.0.0.1', port), build_desk_handler(path)) as server:
        print(f'Desk listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Debate publication and judging desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    serve_desk(args.db, args.port)


if __name__ == '__main__':
    main()
