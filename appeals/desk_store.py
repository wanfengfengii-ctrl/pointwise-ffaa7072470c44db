import json

from service_support import canonical


class DeskRulingStore:
    """Desk persistence of the single ruling per appeal case."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS appeal_rulings (
            appeal_id TEXT PRIMARY KEY,
            registration TEXT NOT NULL,
            ruling TEXT NOT NULL,
            operation_id TEXT NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS appeal_ruling_operations (
            operation_id TEXT PRIMARY KEY,
            request TEXT NOT NULL,
            response TEXT NOT NULL
        )''')

    def load(self, appeal_id):
        row = self.db.execute(
            'SELECT registration, ruling, operation_id FROM appeal_rulings WHERE appeal_id = ?',
            (appeal_id,)).fetchone()
        if row is None:
            return None
        return {'registration': json.loads(row[0]), 'ruling': json.loads(row[1]),
                'operation_id': row[2]}

    def find_operation(self, operation_id):
        row = self.db.execute('SELECT request, response FROM appeal_ruling_operations WHERE operation_id = ?',
                              (operation_id,)).fetchone()
        return None if row is None else {'request': json.loads(row[0]), 'response': json.loads(row[1])}

    def save(self, registration, ruling, operation_id, request, response):
        self.db.execute('''INSERT INTO appeal_rulings
            (appeal_id, registration, ruling, operation_id) VALUES (?, ?, ?, ?)''',
                        (ruling['appeal_id'], canonical(registration), canonical(ruling), operation_id))
        self.db.execute('''INSERT INTO appeal_ruling_operations
            (operation_id, request, response) VALUES (?, ?, ?)''',
                        (operation_id, canonical(request), canonical(response)))
