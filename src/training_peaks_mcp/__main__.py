"""Entry point for running the MCP server."""

import os
import sys


def main() -> None:
    if "--auth" in sys.argv:
        from training_peaks_mcp.auth import browser_login
        browser_login()
    elif "--auth-clear" in sys.argv:
        from training_peaks_mcp.auth import clear_credentials
        clear_credentials()
        print("Credentials cleared.")
    elif "--auth-status" in sys.argv:
        from training_peaks_mcp.auth import load_credentials, _verify_cookie
        creds = load_credentials()
        if not creds or not creds.get("cookie"):
            print("Not authenticated.")
        else:
            try:
                _verify_cookie(creds["cookie"])
                print("Authenticated (cookie valid)")
                if creds.get("username"):
                    print(f"  Username: {creds['username']}")
                print("  Auto-refresh: " + ("yes" if creds.get("password") else "no"))
            except Exception:
                print("Cookie expired.")
                if creds.get("username") and creds.get("password"):
                    print("  Will auto-refresh on next use.")
                else:
                    print("  Run the server to re-authenticate.")
    else:
        from training_peaks_mcp.server import mcp
        
        port = int(os.environ.get("PORT", "10000"))

        mcp.run(
            transport="http",
            host="0.0.0.0",
            port=port,
        )

if __name__ == "__main__":
    main()
