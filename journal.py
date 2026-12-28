import sqlite3, threading, time
from settings import ROOT

class Journal:
    def __init__(self, path=None):
        self.db = sqlite3.connect(str(path or ROOT / "journal.db"), check_same_thread=False)
        self.lock = threading.RLock()
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts INTEGER, level TEXT, message TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS attempts (account TEXT, bar INTEGER, PRIMARY KEY(account,bar))")
            self.db.execute("CREATE TABLE IF NOT EXISTS ui_panel (identity TEXT PRIMARY KEY, message_id INTEGER NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS exit_monitor (account TEXT PRIMARY KEY)")
            self.db.execute("CREATE TABLE IF NOT EXISTS seen_exits (account TEXT, deal INTEGER, PRIMARY KEY(account,deal))")
    def new_exits(self,account,exits):
        """First read is a silent baseline. Subsequent broker exit deals notify once."""
        with self.lock,self.db:
            initialized=self.db.execute("INSERT OR IGNORE INTO exit_monitor VALUES (?)",(str(account),)).rowcount==0
            new=[]
            for deal in exits:
                ticket=deal.get("ticket",0)
                if ticket<=0:continue
                inserted=self.db.execute("INSERT OR IGNORE INTO seen_exits VALUES (?,?)",(str(account),int(ticket))).rowcount==1
                if initialized and inserted:new.append(deal)
            return new
    def get_panel(self, identity):
        with self.lock:
            row=self.db.execute("SELECT message_id FROM ui_panel WHERE identity=?", (identity,)).fetchone()
            return row[0] if row else None
    def save_panel(self, identity, message_id):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO ui_panel VALUES (?,?)", (identity, message_id))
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
