from pathlib import Path


def pytest_addoption(parser):
    group = parser.getgroup("Monarch compatibility")
    group.addoption(
        "--live", action="store_true", help="Enable read-only Monarch tests."
    )
    group.addoption(
        "--session-path",
        type=Path,
        default=Path.home() / ".config/monarch/session.json",
        help="Saved Monarch session for --live (default: ~/.config/monarch/session.json).",
    )


def pytest_ignore_collect(collection_path, config):
    if collection_path == Path(__file__).parent / "live" and not config.getoption(
        "live"
    ):
        return True
