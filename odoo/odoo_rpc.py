"""Cliente JSON-RPC minimo de Odoo (el mismo contrato que usa Node-RED: /jsonrpc, execute_kw)."""
import json, urllib.request
URL, DB, USER, PWD = "http://localhost:8069/jsonrpc", "banco", "admin", "admin"
def rpc(service, method, *args):
    body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": {"service": service, "method": method, "args": list(args)}, "id": 1}).encode()
    r = json.load(urllib.request.urlopen(urllib.request.Request(URL, body, {"Content-Type": "application/json"}), timeout=60))
    if "error" in r: raise RuntimeError(r["error"]["data"]["message"])
    return r["result"]
def login(): return rpc("common", "login", DB, USER, PWD)
def ek(uid, model, method, *args, **kw): return rpc("object", "execute_kw", DB, uid, PWD, model, method, list(args), kw)
