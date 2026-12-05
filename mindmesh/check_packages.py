for mod in ["google.auth", "google.oauth2.id_token", "jwt", "jose", "authlib", "cryptography", "requests", "httpx"]:
    try:
        __import__(mod)
        print(f"[OK] {mod}")
    except ImportError:
        print(f"[MISSING] {mod}")
