import sqlite3, threading, time, json, datetime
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
            self.db.execute("CREATE TABLE IF NOT EXISTS trade_memory (account TEXT, position INTEGER, school TEXT, details TEXT, entry_time INTEGER, outcome REAL, exit_time INTEGER, PRIMARY KEY(account,position))")
            self.db.execute("CREATE TABLE IF NOT EXISTS close_attempts (account TEXT, position INTEGER, ts INTEGER, PRIMARY KEY(account,position))")
            self.db.execute("CREATE TABLE IF NOT EXISTS ai_usage (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS paper_results (id INTEGER PRIMARY KEY, ts INTEGER, details TEXT, net REAL)")
            if "account" not in [r[1] for r in self.db.execute("PRAGMA table_info(paper_results)")]:
                self.db.execute("ALTER TABLE paper_results ADD COLUMN account TEXT NOT NULL DEFAULT 'legacy'")
            self.db.execute("CREATE TABLE IF NOT EXISTS coach_reports (account TEXT PRIMARY KEY, report TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS pending_send (account TEXT PRIMARY KEY, ts INTEGER)")
    @staticmethod
    def legacy_key(account):
        key=str(account)
        return key.rsplit("|",1)[-1] if key.startswith("DEMO|") else key
    def migrate_identity(self,identity):
        """Move only verifiably owned legacy rows; never guess a server."""
        legacy=self.legacy_key(identity)
        if legacy==identity:return
        with self.lock,self.db:
            rows=list(self.db.execute("SELECT position,details FROM trade_memory WHERE account=?",(legacy,)))
            for pos,raw in rows:
                try:owner=json.loads(raw).get("identity")
                except (ValueError,TypeError):continue
                if owner==identity:
                    moved=self.db.execute("UPDATE OR IGNORE trade_memory SET account=? WHERE account=? AND position=?",(identity,legacy,pos)).rowcount
                    if moved:
                        self.db.execute("UPDATE OR IGNORE close_attempts SET account=? WHERE account=? AND position=?",(identity,legacy,pos))
    def review_pending(self,account):
        """Explicit acknowledgement only; legacy uncertainty cannot be server-attributed."""
        with self.lock,self.db:
            self.db.execute("DELETE FROM pending_send WHERE account IN (?,?)",(str(account),self.legacy_key(account)))
    def coach_report(self,account):
        with self.lock:
            row=self.db.execute("SELECT report FROM coach_reports WHERE account=?",(str(account),)).fetchone()
        return json.loads(row[0]) if row else {}
    def save_coach(self,account,report):
        with self.lock,self.db:
            self.db.execute("INSERT OR REPLACE INTO coach_reports VALUES(?,?)",(str(account),json.dumps(report,ensure_ascii=False,allow_nan=False)))
    def coach_outcomes(self,account,identity=None):
        with self.lock:
            data=list(self.db.execute("SELECT school,outcome,details FROM trade_memory WHERE account=? AND outcome IS NOT NULL ORDER BY exit_time DESC,position DESC LIMIT 2000",(str(account),)))
        result=[]
        for k,v,d in reversed(data):
            details=json.loads(d)
            if identity is not None and details.get("identity")!=identity:continue
            if details.get("source")=="ai" or k=="Manual":continue
            result.append({"school":k,"net":v,"risk_estimate":details.get("filled_risk_estimate") or details.get("risk_estimate")})
        return result
    def pending_send(self,account):
        with self.lock:return self.db.execute("SELECT 1 FROM pending_send WHERE account IN (?,?)",(str(account),self.legacy_key(account))).fetchone() is not None
    def mark_send(self,account):
        with self.lock,self.db:
            return self.db.execute("INSERT OR IGNORE INTO pending_send SELECT ?,? WHERE NOT EXISTS (SELECT 1 FROM pending_send WHERE account IN (?,?))",(str(account),int(time.time()),str(account),self.legacy_key(account))).rowcount==1
    def clear_send(self,account):
        with self.lock,self.db:self.db.execute("DELETE FROM pending_send WHERE account=?",(str(account),))
    def record_entry(self,account,position,school,details):
        if not position or int(position)<=0:return
        with self.lock,self.db:
            self.db.execute("INSERT OR IGNORE INTO trade_memory(account,position,school,details,entry_time) VALUES(?,?,?,?,?)",(str(account),int(position),school,json.dumps(details,ensure_ascii=False,allow_nan=False),int(time.time())))
    def memory_entry(self,account,position):
        with self.lock:
            row=self.db.execute("SELECT school,details,entry_time FROM trade_memory WHERE account=? AND position=?",(str(account),int(position))).fetchone()
        return {"school":row[0],"details":json.loads(row[1]),"entry_time":row[2]} if row else None
    def record_outcome(self,account,position,net,exit_time=None):
        with self.lock,self.db:
            self.db.execute("UPDATE trade_memory SET outcome=?,exit_time=? WHERE account=? AND position=? AND outcome IS NULL",(float(net),int(exit_time or time.time()),str(account),int(position)))
    def pending_memory(self,account):
        with self.lock:return [row[0] for row in self.db.execute("SELECT position FROM trade_memory WHERE account=? AND outcome IS NULL ORDER BY entry_time DESC LIMIT 100",(str(account),))]
    def learning_stats(self,account=None):
        with self.lock:
            query="SELECT school,COUNT(*),SUM(CASE WHEN outcome>0 THEN 1 ELSE 0 END),SUM(outcome),AVG(outcome) FROM trade_memory WHERE outcome IS NOT NULL"
            args=()
            if account is not None:query+=" AND account=?";args=(str(account),)
            return [{"school":k,"count":n,"wins":w,"net":net,"average":avg} for k,n,w,net,avg in self.db.execute(query+" GROUP BY school",args)]
    def results(self,account):
        with self.lock:
            return [{"school":k,"net":v,"time":t,"source":json.loads(details).get("source","unknown")} for k,v,t,details in self.db.execute("SELECT school,outcome,exit_time,details FROM trade_memory WHERE account=? AND outcome IS NOT NULL ORDER BY exit_time,position",(str(account),))]
    def entry_labels(self,account,positions):
        with self.lock:
            result={}
            # Batch queries keep long broker history from blocking the UI/DB.
            ids=list(set(positions))
            for i in range(0,len(ids),500):
                part=ids[i:i+500]
                query="SELECT position,school,details FROM trade_memory WHERE account=? AND position IN ("+",".join("?" for _ in part)+")"
                for pid,school,details in self.db.execute(query,(str(account),*part)):
                    result[pid]=(school,json.loads(details).get("direction","—"))
            return result
    def scores(self,account,identity=None):
        if identity is None:return {r["school"]:r["average"] for r in self.learning_stats(account) if r["count"]>=20}
        groups={}
        for r in self.coach_outcomes(account,identity):
            v=r.get("risk_estimate")
            if isinstance(v,(float,int)) and v>0:groups.setdefault(r["school"],[]).append(r["net"]/v)
        # Compare risk-normalized returns rather than different lot sizes.
        return {k:sum(v[-40:])/len(v[-40:]) for k,v in groups.items() if len(v)>=20}
    def reserve_close(self,account,position):
        with self.lock,self.db:
            return self.db.execute("INSERT OR IGNORE INTO close_attempts SELECT ?,?,? WHERE NOT EXISTS (SELECT 1 FROM close_attempts WHERE account IN (?,?) AND position=?)",(str(account),int(position),int(time.time()),str(account),self.legacy_key(account),int(position))).rowcount==1
    def reserve_ai(self,limit=0):
        day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        with self.lock,self.db:
            self.db.execute("INSERT OR IGNORE INTO ai_usage VALUES(?,0)",(day,))
            if limit and self.db.execute("SELECT calls FROM ai_usage WHERE day=?",(day,)).fetchone()[0]>=limit:return False
            self.db.execute("UPDATE ai_usage SET calls=calls+1 WHERE day=?",(day,))
            return True
    def ai_count(self):
        day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        with self.lock:
            row=self.db.execute("SELECT calls FROM ai_usage WHERE day=?",(day,)).fetchone()
        return row[0] if row else 0
    def add_paper(self,details,net,account="legacy"):
        with self.lock,self.db:self.db.execute("INSERT INTO paper_results(ts,details,net,account) VALUES(?,?,?,?)",(int(time.time()),json.dumps(details,ensure_ascii=False),float(net),str(account)))
    def paper_stats(self,account=None):
        with self.lock:
            n,net=self.db.execute("SELECT COUNT(*),COALESCE(SUM(net),0) FROM paper_results"+(" WHERE account=?" if account is not None else ""),(str(account),) if account is not None else ()).fetchone()
        return {"count":n,"net":net}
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


    def reserve_submission(self,account,bar):
        """One transaction after all checks; before the potentially uncertain API call."""
        account=str(account)
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if self.db.execute("SELECT 1 FROM pending_send WHERE account IN (?,?)",(account,self.legacy_key(account))).fetchone():
                    self.db.rollback();return "pending"
                if not self.db.execute("INSERT OR IGNORE INTO attempts SELECT ?,? WHERE NOT EXISTS (SELECT 1 FROM attempts WHERE account IN (?,?) AND bar=?)",(account,int(bar),account,self.legacy_key(account),int(bar))).rowcount:
                    self.db.rollback();return "candle"
                self.db.execute("INSERT INTO pending_send VALUES (?,?)",(account,int(time.time())))
                self.db.commit();return "ok"
            except BaseException:
                self.db.rollback();raise
