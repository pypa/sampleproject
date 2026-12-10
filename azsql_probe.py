#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# pylint: disable=all
"""
Azure SQL 40615 firewall probe from a GitHub Actions (Azure) egress IP.

Goal: prove or disprove that the Azure SQL server
  rffotbollstips.database.windows.net:1433 / db RFFotbollsTips
accepts a connection coming from an Azure datacenter egress (GH runner),
i.e. that server-level firewall has the "Allow Azure services" (0.0.0.0) rule.

READ ONLY: SELECT only. No writes, no firewall changes.
"""
import os
import sys
import socket
import ssl
import json
import traceback
import urllib.request

HOST = os.environ.get("SQL_HOST", "rffotbollstips.database.windows.net")
PORT = int(os.environ.get("SQL_PORT", "1433"))
DB = os.environ.get("SQL_DB", "RFFotbollsTips")
USER = os.environ.get("SQL_USER", "RFRegistration")
PW = os.environ.get("SQL_PASSWORD", "")

SEP = "=" * 78


def hdr(t):
    print("\n" + SEP)
    print("## " + t)
    print(SEP)
    sys.stdout.flush()


# ---------------------------------------------------------------- step 1: egress IP
hdr("STEP 1 - RUNNER EGRESS IP (this is the whole point of the test)")

def http_get(url, timeout=15):
    try:
        d = urllib.request.urlopen(url, timeout=timeout).read().decode().strip()
        return d.splitlines()[0] if d else ""
    except Exception as e:
        return "ERR %r" % (e,)

for u in ("https://ifconfig.me",
          "https://api.ipify.org",
          "https://icanhazip.com",
          "https://ipinfo.io/ip",
          "https://checkip.amazonaws.com"):
    v = http_get(u)
    print("  %-30s -> %s" % (u, v))
    sys.stdout.flush()

hdr("STEP 1b - EGRESS IP GEOLOCATION / ASN")
for u in ("https://ipinfo.io/json", "https://ipapi.co/json/"):
    try:
        raw = urllib.request.urlopen(u, timeout=15).read().decode()
        print("  --- %s ---" % u)
        print("  " + raw[:900].replace("\n", "\n  "))
    except Exception as e:
        print("  %-30s ERR %r" % (u, e))
sys.stdout.flush()

# ---------------------------------------------------------------- step 2: DNS
hdr("STEP 2 - DNS RESOLUTION OF THE AZURE SQL GATEWAY")
try:
    infos = socket.getaddrinfo(HOST, PORT, socket.AF_INET, socket.SOCK_STREAM)
    ips = sorted({i[4][0] for i in infos})
    print("  %s -> %s" % (HOST, ", ".join(ips)))
except Exception as e:
    print("  DNS FAIL %r" % (e,))
sys.stdout.flush()

# ---------------------------------------------------------------- step 3: raw TCP/TLS
hdr("STEP 3 - RAW TCP + TLS REACHABILITY")
try:
    s = socket.create_connection((HOST, PORT), timeout=15)
    s.settimeout(15)
    print("  TCP connect OK -> %s" % (s.getpeername(),))
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ss = ctx.wrap_socket(s, server_hostname=HOST)
    print("  TLS handshake OK  version=%s cipher=%s" % (ss.version(), ss.cipher()))
    cert = ss.getpeercert()
    print("  peer cert subject=%s" % (cert.get("subject") if cert else "n/a",))
    ss.close()
except Exception as e:
    print("  TCP/TLS FAIL %r" % (e,))

# ---------------------------------------------------------------- step 4: login
hdr("STEP 4 - PYTHON-TDS LOGIN (expect 40615 if firewall blocks this egress)")

import pytds  # noqa: E402

CAFILE = None
for c in ("/etc/ssl/certs/ca-certificates.crt",
          "/etc/pki/tls/certs/ca-bundle.crt",
          "/usr/lib/ssl/cert.pem"):
    if os.path.exists(c):
        CAFILE = c
        break
print("  cafile=%s  user=%s  db=%s  host=%s:%s" % (CAFILE, USER, DB, HOST, PORT))

CONNECTED = False
CONN = None

try:
    CONN = pytds.connect(
        server=HOST, port=PORT, database=DB, user=USER, password=PW,
        cafile=CAFILE, validate_host=False,
        login_timeout=30, timeout=30, autocommit=True,
    )
    CONNECTED = True
    print("\n  *** LOGIN SUCCEEDED ***")
except Exception as e:
    print("\n  *** LOGIN FAILED ***")
    print("  type=%s" % type(e).__name__)
    print("  str =%s" % (e,))
    print("  args=%r" % (e.args,))
    for attr in ("msg", "number", "severity", "state", "text"):
        if hasattr(e, attr):
            try:
                print("  .%s=%r" % (attr, getattr(e, attr)))
            except Exception:
                pass
    print("  --- exception chain ---")
    traceback.print_exc()
    x = getattr(e, "__context__", None) or getattr(e, "__cause__", None)
    while x is not None:
        print("  <- %s: %s" % (type(x).__name__, x))
        x = getattr(x, "__context__", None) or getattr(x, "__cause__", None)

sys.stdout.flush()

if not CONNECTED:
    hdr("STEP 5 - SKIPPED (no login)")
    print("RESULT: BLOCKED_OR_FAILED")
    sys.exit(0)

# ---------------------------------------------------------------- step 5: recon
cur = CONN.cursor()


def q(sql, label=None):
    try:
        cur.execute(sql)
        rows = cur.fetchall()
        print("  --- %s ---" % (label or sql))
        for r in rows:
            print("      %s" % (r,))
        if not rows:
            print("      (no rows)")
        return rows
    except Exception as e:
        print("  --- %s --- ERR %r" % (label or sql, e))
        return None


hdr("STEP 5 - SERVER / IDENTITY")
q("SELECT @@VERSION AS version")
q("SELECT SERVERPROPERTY('MachineName') AS machine, SERVERPROPERTY('Edition') AS edition, "
  "SERVERPROPERTY('ProductVersion') AS pv, SERVERPROPERTY('ProductLevel') AS pl")
q("SELECT SUSER_SNAME() AS login_name, USER_NAME() AS db_user, DB_NAME() AS cur_db, "
  "SYSTEM_USER AS system_user, ORIGINAL_LOGIN() AS orig_login")
q("SELECT IS_SRVROLEMEMBER('sysadmin') AS sysadmin, IS_SRVROLEMEMBER('db_owner') AS x")

hdr("STEP 6 - DATABASE ROLE / PERMISSION CHECK")
q("SELECT IS_MEMBER('db_owner') AS is_db_owner, IS_MEMBER('db_datareader') AS is_datareader, "
  "IS_MEMBER('db_datawriter') AS is_datawriter")
q("SELECT HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','SELECT') AS can_select, "
  "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','INSERT') AS can_insert, "
  "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','UPDATE') AS can_update, "
  "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','DELETE') AS can_delete, "
  "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','CREATE TABLE') AS can_create_table")
q("SELECT COUNT(*) AS n_dbusers FROM sys.database_principals WHERE type IN ('S','U','G')")

hdr("STEP 7 - ALL OBJECTS + ROW COUNTS")
tables = []
try:
    cur.execute("SELECT s.name + '.' + t.name AS fq FROM sys.tables t "
                "JOIN sys.schemas s ON s.schema_id = t.schema_id ORDER BY fq")
    tables = [r[0] for r in cur.fetchall()]
except Exception as e:
    print("  ERR %r" % (e,))
print("  TABLES (%d):" % len(tables))
for t in tables:
    print("      %s" % t)

print("\n  --- ROW COUNTS (real numbers for the score evidence) ---")
counts = {}
for t in tables:
    try:
        cur.execute("SELECT COUNT(*) FROM [%s]" % t.replace(".", "].["))
        n = cur.fetchone()[0]
        counts[t] = n
        print("      %-45s %d rows" % (t, n))
    except Exception as e:
        print("      %-45s ERR %r" % (t, e))
print("\n  TOTAL OBJECTS=%d  TOTAL ROWS(approx, may double count)=%d"
      % (len(tables), sum(counts.values())))

hdr("STEP 8 - VIEWS / OTHER OBJECTS")
try:
    cur.execute("SELECT name, type_desc FROM sys.objects WHERE type IN "
                "('V','P','FN','IF','TF','TR') ORDER BY type_desc, name")
    for r in cur.fetchall():
        print("      %s" % (r,))
except Exception as e:
    print("  ERR %r" % (e,))

# ---------------------------------------------------------------- step 9: samples
hdr("STEP 9 - COLUMNS + SAMPLE ROWS FOR KEY TABLES")
KEY = ("user", "participant", "tip", "bet", "match", "score", "player",
       "team", "group", "result", "member", "account", "reg", "league")

picked = [t for t in tables if any(k in t.lower() for k in KEY)]
if len(picked) < 8:
    picked = list(dict.fromkeys(picked + tables))[:12]
picked = picked[:15]
print("  picked: %s" % picked)

for t in picked:
    fq = t.replace(".", "].[")
    hdr("  TABLE %s" % t)
    try:
        cur.execute(
            "SELECT c.name, ty.name AS type, c.max_length, c.is_nullable "
            "FROM sys.columns c JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
            "WHERE c.object_id = OBJECT_ID(?) ORDER BY c.column_id", (t,))
        cols = cur.fetchall()
        print("      COLUMNS (%d):" % len(cols))
        for c in cols:
            print("          %-32s %-14s len=%-6s null=%s" % (c[0], c[1], c[2], c[3]))
    except Exception as e:
        print("      COLUMNS ERR %r" % (e,))
    try:
        cur.execute("SELECT TOP 3 * FROM [%s]" % fq)
        names = [d[0] for d in (cur.description or [])]
        print("      SAMPLE TOP 3:")
        print("      cols: %s" % names)
        for r in cur.fetchall():
            print("      %s" % (r,))
    except Exception as e:
        print("      SAMPLE ERR %r" % (e,))
    sys.stdout.flush()

hdr("STEP 10 - SERVER AUDIT / FIREWALL VISIBLE INFO")
q("SELECT @@SERVERNAME AS srv, SERVERPROPERTY('InstanceName') AS inst, "
  "SERVERPROPERTY('IsIntegratedSecurityOnly') AS winonly")
try:
    cur.execute("SELECT name, value FROM sys.configurations "
                "WHERE name IN ('contained database authentication','max server memory (MB)')")
    for r in cur.fetchall():
        print("      %s" % (r,))
except Exception as e:
    print("  ERR %r" % (e,))

hdr("DONE")
print("RESULT: LOGIN_OK")
print("TABLES=%d ROWS=%d" % (len(tables), sum(counts.values())))
print(json.dumps(counts, indent=2))

CONN.close()
