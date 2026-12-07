from garmin_mcp.dashboard import STATIC_DIR, STATIC_FILES, static_file






def test_unknown_and_traversal_paths_are_refused():
    for path in (
        "/static/../dashboard.py",
        "/static/..%2fdashboard.py",
        "/static/%2e%2e/dashboard.py",
        "/static/",
        "/static/gefion.jpg",
        "/static/sub/gefion.webp",
        "/static//etc/passwd",
        "/dashboard.html",
    ):
        assert static_file(path) is None
