import logging

import pytest

from edge import logging_setup


@pytest.fixture
def restore_levels():
    names = ("", "edge", *logging_setup.NOISY_LOGGERS)
    saved = {n: logging.getLogger(n).level for n in names}
    yield
    for n, lvl in saved.items():
        logging.getLogger(n).setLevel(lvl)


def test_noisy_library_loggers_are_warning(restore_levels):
    logging.getLogger().setLevel(logging.INFO)
    logging_setup.quiet_noisy_loggers(logging.INFO)
    for name in ("autogen_core", "autogen_core.events", "autogen_agentchat", "httpx", "mcp"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING, name
    # Our own logs are untouched.
    assert logging.getLogger("edge").isEnabledFor(logging.INFO)
    assert logging.getLogger("edge.request").isEnabledFor(logging.INFO)


def test_stricter_root_level_also_applies_to_libraries(restore_levels):
    logging_setup.quiet_noisy_loggers(logging.ERROR)
    assert not logging.getLogger("autogen_core").isEnabledFor(logging.WARNING)


def test_configure_logging_quiets_libraries(restore_levels):
    logging.getLogger("autogen_core").setLevel(logging.NOTSET)
    logging_setup.configure_logging("INFO")
    assert not logging.getLogger("autogen_core.events").isEnabledFor(logging.INFO)
    assert logging.getLogger("edge").isEnabledFor(logging.INFO)
