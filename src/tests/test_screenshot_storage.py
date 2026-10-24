from src.services.screenshot_storage import save_screenshot, get_screenshot

def test_screenshot_storage_local_fallback(tmp_path, monkeypatch):
    # Set the upload directory to a temporary path to avoid cluttering local disk
    test_uploads_dir = tmp_path / "deposits"
    test_uploads_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("src.services.screenshot_storage.UPLOADS_DIR", test_uploads_dir)
    filename = "test_local.png"
    content = b"fake_png_data"

    # Test save
    save_screenshot(filename, content)
    local_file = test_uploads_dir / filename
    assert local_file.is_file()
    assert local_file.read_bytes() == content

    # Test get
    retrieved_content, mime = get_screenshot(filename)
    assert retrieved_content == content
    assert mime == "image/png"
