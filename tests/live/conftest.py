from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import pytest

import monarch_api as api

from .guard import Incompatible, Unavailable, install_guard


@pytest.fixture(scope="package", autouse=True)
def session(pytestconfig):
    # Also guard explicit file/node selections that bypass pytest_ignore_collect.
    if not pytestconfig.getoption("live"):
        pytest.skip("Live tests require --live")
    with pytest.MonkeyPatch.context() as patch:
        install_guard(patch)
        try:
            saved = api.load_session(
                pytestconfig.getoption("session_path").expanduser()
            )
        except (OSError, ValueError, TypeError):
            raise Unavailable(
                "Cannot load a saved Monarch session. Check --session-path."
            ) from None
        yield saved


@pytest.fixture(scope="session")
def period():
    """One complete calendar month, independent of the current day."""
    end = date.today().replace(day=1) - timedelta(days=1)
    return end.replace(day=1).isoformat(), end.isoformat()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    # Pytest normally interpolates actual values (including dataclass raw data)
    # into assertion failures. Retain only a safe reason and source location.
    report.sections.clear()
    if report.failed and call.excinfo:
        error = call.excinfo.value
        if isinstance(error, Unavailable):
            item.session.shouldfail = str(error)
            report.when = "setup"
        elif report.when == "setup" and isinstance(
            error, (Incompatible, api.MonarchError, ValueError, KeyError, TypeError)
        ):
            # A shared list fixture executes real client code too.
            report.when = "call"
        frame = call.excinfo.traceback[-1]
        location = f"{Path(str(frame.path)).name}:{frame.lineno + 1}"
        message = (
            str(error)
            if isinstance(error, (Incompatible, Unavailable))
            else type(error).__name__
        )
        report.longrepr = f"{item.name}: {message} ({location})"
    return report


def pytest_terminal_summary(terminalreporter, config):
    if not config.getoption("live"):
        return
    groups = defaultdict(Counter)
    notes = []
    for outcome in ("passed", "failed", "skipped", "error"):
        for result in terminalreporter.stats.get(outcome, []):
            if not result.nodeid.startswith("tests/live/"):
                continue
            module, name = result.nodeid.split("::", 1)
            group = Path(module).stem.removeprefix("test_")
            groups[group][outcome] += 1
            if result.skipped:
                notes.append(f"{group}.{name}: {result.longrepr[2]}")
    if groups:
        terminalreporter.write_sep("=", "Monarch read-only compatibility")
        terminalreporter.write_line(f"{'Group':20} PASS  FAIL  SKIP  ERROR")
        for group, counts in sorted(groups.items()):
            terminalreporter.write_line(
                f"{group:20} {counts['passed']:4}  {counts['failed']:4}"
                f"  {counts['skipped']:4}  {counts['error']:5}"
            )
        for note in notes:
            terminalreporter.write_line(note)
