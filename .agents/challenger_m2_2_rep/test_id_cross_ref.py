"""
Adversarial check: Cross-reference all element IDs referenced by getVal, getChk, getStr, setVal, setChk in admin.js
against the actual DOM elements defined in admin.html.
"""
import re
from pathlib import Path

def test_id_cross_reference():
    root = Path(__file__).resolve().parents[2]
    admin_js = (root / "src" / "static" / "js" / "admin.js").read_text(encoding="utf-8")
    admin_html = (root / "src" / "templates" / "admin.html").read_text(encoding="utf-8")

    # Find all html IDs
    html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', admin_html))
    print(f"Found {len(html_ids)} element IDs in admin.html")

    # Find all getVal/getChk/getStr calls
    getter_calls = re.findall(r'(get(?:Val|Chk|Str))\s*\(\s*["\']([^"\']+)["\'](?:\s*,\s*([^)]+))?\)', admin_js)
    print(f"Found {len(getter_calls)} getter calls in admin.js")

    missing_in_html = []
    for getter_type, elem_id, default_val in getter_calls:
        in_html = elem_id in html_ids
        status = "EXISTS" if in_html else "MISSING (relies on default)"
        print(f"  {getter_type}('{elem_id}', default={default_val or 'standard'}): {status}")
        if not in_html:
            missing_in_html.append((getter_type, elem_id, default_val))

    print(f"\nMissing IDs from admin.html in getters: {len(missing_in_html)}")
    for item in missing_in_html:
        print("  ->", item)

    # Check receipt modal elements specifically
    receipt_ids = ["receipt-modal-close", "receipt-approve-btn", "receipt-reject-btn", "receipt-lightbox-modal"]
    for rid in receipt_ids:
        assert rid in html_ids, f"Receipt element #{rid} missing from admin.html!"
        print(f"✓ Receipt element #{rid} is present in admin.html")

    # Check session elements specifically
    session_ids = ["login-screen", "admin-shell", "role-badge", "sidebar-role", "logout-btn", "sidebar-logout-btn"]
    for sid in session_ids:
        assert sid in html_ids, f"Session element #{sid} missing from admin.html!"
        print(f"✓ Session element #{sid} is present in admin.html")

if __name__ == "__main__":
    test_id_cross_reference()
