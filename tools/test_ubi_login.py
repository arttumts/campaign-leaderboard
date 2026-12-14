"""Tests the Ubisoft-account login used for club tags, from your own computer.

Run:  py test_ubi_login.py   (Windows)   or   python3 test_ubi_login.py
It asks for the separate Ubisoft account's email and password (the password isn't shown while typing)
and makes 3 requests: Ubisoft login -> Nadeo token -> club tag of that same account.
Nothing is saved and the password or tokens are never printed. Only the Python standard library is used.
"""
import base64
import getpass
import json
import urllib.error
import urllib.request

UA = "campaign-leaderboard club tag login test / github.com/arttumts"
APP_ID = "86263886-327a-4328-ac69-527f0d20a237"


def call(url, headers, body=None, method="POST"):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"User-Agent": UA, "Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:300]


email = input("Ubisoft email: ").strip()
pw = getpass.getpass("Password (not shown): ")
auth = base64.b64encode(f"{email}:{pw}".encode()).decode()

print("\n1/3 Ubisoft login …")
code, res = call("https://public-ubiservices.ubi.com/v3/profiles/sessions",
                 {"Ubi-AppId": APP_ID, "Authorization": "Basic " + auth}, {})
if code != 200:
    print(f"   FAILED: HTTP {code}: {res}")
    if code == 403:
        print("   -> Ubisoft refuses this account's login from here too, so it's the account, not GitHub's IP.")
    elif code == 401:
        print("   -> Wrong email or password.")
    input("\nPress Enter to close")
    raise SystemExit
print("   OK")
ticket, account = res["ticket"], res.get("userId") or res.get("profileId")

print("2/3 Nadeo token …")
code, res = call("https://prod.trackmania.core.nadeo.online/v2/authentication/token/ubiservices",
                 {"Authorization": f"ubi_v1 t={ticket}"}, {"audience": "NadeoServices"})
if code != 200:
    print(f"   FAILED: HTTP {code}: {res}")
    input("\nPress Enter to close")
    raise SystemExit
print("   OK")
token = res["accessToken"]

print("3/3 Club tag request …")
code, res = call(f"https://prod.trackmania.core.nadeo.online/accounts/clubTags/?accountIdList={account}",
                 {"Authorization": f"nadeo_v1 t={token}"}, method="GET")
if code != 200:
    print(f"   FAILED: HTTP {code}: {res}")
else:
    print(f"   OK: {res}")
    print("\nEverything works from this computer: the block on GitHub is about its IP addresses.")
input("\nPress Enter to close")
