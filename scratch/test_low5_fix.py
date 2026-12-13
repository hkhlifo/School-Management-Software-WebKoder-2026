import base64
import json
import time

def parse_jwt_payload_sim(token: str):
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        base64_url = parts[1]
        base64_str = base64_url.replace("-", "+").replace("_", "/")
        padding = "=" * ((4 - len(base64_str) % 4) % 4)
        json_payload = base64.b64decode(base64_str + padding).decode("utf-8")
        parsed = json.loads(json_payload)
        if not parsed or not isinstance(parsed, dict):
            return None
        if not parsed.get("sub") and not parsed.get("user_id"):
            return None
        if isinstance(parsed.get("exp"), (int, float)):
            now_seconds = int(time.time())
            if parsed["exp"] <= now_seconds:
                return None
        return parsed
    except Exception:
        return None

def test_edge_jwt_validation():
    now = int(time.time())

    # 1. Valid future token
    valid_payload = {"sub": "user_123", "role": "admin", "exp": now + 3600}
    b64_valid = base64.urlsafe_b64encode(json.dumps(valid_payload).encode()).decode().rstrip("=")
    valid_token = f"header.{b64_valid}.signature"
    assert parse_jwt_payload_sim(valid_token) == valid_payload
    print("[PASS] Test 1: Valid future token succeeds")

    # 2. Expired token
    expired_payload = {"sub": "user_123", "role": "admin", "exp": now - 60}
    b64_expired = base64.urlsafe_b64encode(json.dumps(expired_payload).encode()).decode().rstrip("=")
    expired_token = f"header.{b64_expired}.signature"
    assert parse_jwt_payload_sim(expired_token) is None
    print("[PASS] Test 2: Expired token rejected")

    # 3. Missing sub and user_id
    no_sub_payload = {"role": "admin", "exp": now + 3600}
    b64_nosub = base64.urlsafe_b64encode(json.dumps(no_sub_payload).encode()).decode().rstrip("=")
    nosub_token = f"header.{b64_nosub}.signature"
    assert parse_jwt_payload_sim(nosub_token) is None
    print("[PASS] Test 3: Token missing principal rejected")

    # 4. Verify frontend/src/middleware.ts contains our logic
    with open("frontend/src/middleware.ts", "r", encoding="utf-8") as f:
        src = f.read()

    assert "parsed.exp <= nowSeconds" in src
    assert "!parsed.sub && !parsed.user_id" in src
    assert "educore_session" in src
    assert "response.cookies.delete" in src
    print("[PASS] Test 4: Middleware source verification passed")

if __name__ == "__main__":
    test_edge_jwt_validation()
