import sqlite3, threading, time
from settings import ROOT

class Journal:
    def __init__(self, path=None):
        self.db = sqlite3.connect(str(path or ROOT / "journal.db"), check_same_thread=False)
        self.lock = threading.RLock()
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts INTEGER, level TEXT, message TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS attempts (account TEXT, bar INTEGER, PRIMARY KEY(account,bar))")
    def add(self, level, message):
        with self.lock, self.db:
            self.db.execute("INSERT INTO events(ts,level,message) VALUES (?,?,?)", (int(time.time()), level, str(message)[:1500]))
    def recent(self, limit=30):
        with self.lock:
            return self.db.execute("SELECT ts,level,message FROM events ORDER BY id DESC LIMIT ?",(limit,)).fetchall()
    def reserve(self, account, bar):
        with self.lock, self.db:
            cursor = self.db.execute("INSERT OR IGNORE INTO attempts VALUES (?,?)",(str(account),int(bar)))
            return cursor.rowcount == 1
