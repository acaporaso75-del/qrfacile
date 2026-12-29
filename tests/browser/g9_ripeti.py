"""TEMPORANEO: ripete ogni prova RIPETI volte nella stessa sessione."""
import os


def pytest_generate_tests(metafunc):
    metafunc.fixturenames.append("ripetizione")
    metafunc.parametrize("ripetizione", range(int(os.environ.get("RIPETI", "1"))))
