import sys
sys.path.insert(0, "/app/scripts")
from e2e_smoke import token_for, bapi
from dotenv import dotenv_values
base = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
uid, _ = token_for(sys.argv[1])
t = bapi("/sign_in_tokens", {"user_id": uid, "expires_in_seconds": 3600})["token"]
print(f"{base}/sign-in?__clerk_ticket={t}")
