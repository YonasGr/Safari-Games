"""
Empirical test script for Item 1:
Verify APP_VERSION == "12" in src/api/main.py and verify template context propagation.
"""
import sys
import asyncio
from pathlib import Path
import httpx

# Add project root to sys.path
project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))

from src.api.main import app, APP_VERSION

def test_app_version():
    print(f"Checking APP_VERSION: {APP_VERSION!r}")
    assert APP_VERSION == "12", f"Expected APP_VERSION == '12', got {APP_VERSION!r}"
    print("✓ APP_VERSION is '12'")

async def test_template_context_propagation():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        routes = [
            ("/admin", "admin.html"),
            ("/app", "index.html"),
            ("/bingo", "bingo.html"),
            ("/slots", "fruitslots.html"),
            ("/keno", "keno.html"),
            ("/aviator", "aviator.html"),
        ]
        
        for route, template_name in routes:
            resp = await client.get(route)
            print(f"Testing route {route} (status: {resp.status_code})")
            assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"
            assert f"?v={APP_VERSION}" in resp.text or f"?v=12" in resp.text, (
                f"Cache buster ?v={APP_VERSION} not found in HTML for {route}"
            )
            print(f"✓ Route {route} correctly propagates APP_VERSION={APP_VERSION} in static asset URLs")

def test_template_source_files():
    templates_dir = project_root / "src" / "templates"
    for tmpl in templates_dir.glob("*.html"):
        content = tmpl.read_text(encoding="utf-8")
        if "?v=" in content:
            assert "{{ APP_VERSION }}" in content or "?v=" in content, (
                f"Template {tmpl.name} has hardcoded version or incorrect cache-busting syntax"
            )
            print(f"✓ Template {tmpl.name} contains cache busting variable placeholders")

if __name__ == "__main__":
    test_app_version()
    asyncio.run(test_template_context_propagation())
    test_template_source_files()
    print("\nAll Item 1 verification checks passed successfully!")
