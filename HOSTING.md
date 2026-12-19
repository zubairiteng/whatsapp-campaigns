# Single-client test deployment

Run on an always-on Docker host with encrypted storage and Chromium sandbox support. Each client needs an isolated stack. The volume holds SQLite, uploads, tokens and a browser profile. Limit host access, back up securely and unlink test devices after testing.

1. Configure a remotely managed Cloudflare Tunnel with an HTTPS hostname pointing to http://campaigns:8080. Preserve the public Host header, enforce HTTPS and disable caching. Rate limit login attempts. Do not expose the origin directly.
2. Set TUNNEL_TOKEN and a new random CLIENT_PASSWORD (32 random bytes encoded as hex) in the host secret store. Run `docker compose up --build -d`. Sign in as client. Verify anonymous requests to /api/settings return 401.
3. Configure Meta Cloud API credentials in Settings. Set the app secret before subscribing to messages at /webhook with the displayed verification token. Test one approved template with a consenting recipient and check delivery status.
4. For QR, open WhatsApp in Settings and scan from Linked devices on a test phone. Check connection and unlink afterwards. Unofficial Web automation risks account restrictions. Use Meta for campaigns.

Run offline checks with python -m tests.test_hosted, python -m tests.test_flow and python -m tests.test_qr in separate processes. These use temporary storage and simulated provider interactions.
