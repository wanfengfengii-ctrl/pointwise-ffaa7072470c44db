import json

from service_support import canonical


class SiteAppealStore:
    """Persistence for the single appeal case this site may host."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS appeal_cases (
            slot INTEGER PRIMARY KEY CHECK (slot = 1),
            registration TEXT NOT NULL,
            status TEXT NOT NULL,
            ruling TEXT,
            application TEXT,
            next_start_tick INTEGER,
            supplement_started_at INTEGER,
            supplement_elapsed INTEGER NOT NULL DEFAULT 0
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS appeal_operations (
            operation_id TEXT PRIMARY KEY,
            endpoint TEXT NOT NULL,
            request TEXT NOT NULL,
            response TEXT NOT NULL,
            status_code INTEGER NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS supplement_receipts (
            operation_id TEXT PRIMARY KEY,
            sequence INTEGER NOT NULL UNIQUE,
            receipt TEXT NOT NULL
        )''')

    # -- generic idempotent operation ledger ---------------------------------

    def find_operation(self, operation_id):
        row = self.db.execute(
            'SELECT endpoint, request, response, status_code FROM appeal_operations WHERE operation_id = ?',
            (operation_id,)).fetchone()
        if row is None:
            return None
        return {'endpoint': row[0], 'request': json.loads(row[1]),
                'response': json.loads(row[2]), 'status_code': row[3]}

    def save_operation(self, operation_id, endpoint, request, response, status_code=200):
        self.db.execute('''INSERT INTO appeal_operations
            (operation_id, endpoint, request, response, status_code) VALUES (?, ?, ?, ?, ?)''',
                        (operation_id, endpoint, canonical(request), canonical(response), status_code))

    # -- case row -------------------------------------------------------------

    def load_case_row(self):
        row = self.db.execute(
            '''SELECT registration, status, ruling, application, next_start_tick,
                      supplement_started_at, supplement_elapsed
               FROM appeal_cases WHERE slot = 1''').fetchone()
        if row is None:
            return None
        return {
            'registration': json.loads(row[0]),
            'status': row[1],
            'ruling': None if row[2] is None else json.loads(row[2]),
            'application': None if row[3] is None else json.loads(row[3]),
            'next_start_tick': row[4],
            'supplement_started_at': row[5],
            'supplement_elapsed': row[6],
        }

    def insert_case(self, registration, status):
        self.db.execute('''INSERT INTO appeal_cases
            (slot, registration, status, supplement_elapsed) VALUES (1, ?, ?, 0)''',
                        (canonical(registration), status))

    def save_case(self, case):
        self.db.execute('''UPDATE appeal_cases SET
            registration = ?, status = ?, ruling = ?, application = ?, next_start_tick = ?,
            supplement_started_at = ?, supplement_elapsed = ? WHERE slot = 1''',
                        (canonical(case['registration']), case['status'],
                         None if case['ruling'] is None else canonical(case['ruling']),
                         None if case['application'] is None else canonical(case['application']),
                         case['next_start_tick'], case['supplement_started_at'],
                         case['supplement_elapsed']))

    # -- supplement receipts --------------------------------------------------

    def list_supplement_receipts(self):
        rows = self.db.execute('SELECT receipt FROM supplement_receipts ORDER BY sequence')
        return [json.loads(row[0]) for row in rows]

    def next_supplement_sequence(self):
        return self.db.execute(
            'SELECT COALESCE(MAX(sequence), 0) + 1 FROM supplement_receipts').fetchone()[0]

    def save_supplement_receipt(self, operation_id, sequence, receipt):
        self.db.execute('''INSERT INTO supplement_receipts (operation_id, sequence, receipt)
            VALUES (?, ?, ?)''', (operation_id, sequence, canonical(receipt)))
