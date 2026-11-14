import sys; sys.path.insert(0,'/app/backend/tests')
from conftest import client_for, API
for kind in ("pro","starter"):
    s=client_for(kind)
    for c in s.get(f"{API}/clients").json():
        if c["first_name"].startswith("TEST_") and c["first_name"] in ("TEST_Pat","TEST_Uiwiz","TEST_Ann","TEST_Kid"):
            ss=s.get(f"{API}/sessions",params={"start":"2026-01-01","end":"2027-12-31"}).json()
            for x in ss:
                if x["client_id"]==c["id"]:
                    print(kind,"del session",x["date"],s.delete(f"{API}/sessions/{x['id']}").status_code)
            print(kind,"archive",c["first_name"],s.delete(f"{API}/clients/{c['id']}").status_code)
