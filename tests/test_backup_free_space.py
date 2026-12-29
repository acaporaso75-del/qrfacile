import argparse
from importlib import import_module
from types import SimpleNamespace

import pytest

from scripts import check_operational_readiness as readiness
from scripts import run_operational_monitor as monitor


BASE_CHECKS = ["transactional_email", "paypal_webhook_queue", "privacy_sla", "payment_reconciliation"]


@pytest.fixture
def probe():
    return import_module("scripts.check_backup_free_space")


def _parse(argv):
    parser = argparse.ArgumentParser()
    readiness.add_check_arguments(parser)
    args = parser.parse_args(argv)
    readiness.validate_check_arguments(parser, args)
    return args


@pytest.mark.parametrize(("free", "expected"), [(0, 1), (1023, 1), (1024, 1), (1025, 0)])
def test_alert_at_or_below_the_floor(probe, tmp_path, monkeypatch, capsys, free, expected):
    asked = []

    def disk_usage(path):
        asked.append(path)
        return SimpleNamespace(free=free)

    monkeypatch.setattr(probe.shutil, "disk_usage", disk_usage)
    assert probe.main([str(tmp_path), "1024"]) == expected
    assert asked == [tmp_path]
    output = capsys.readouterr()
    assert str(tmp_path) not in output.out + output.err


def test_unreadable_space_or_bad_values_are_errors_not_green(probe, tmp_path, monkeypatch):
    assert probe.main([str(tmp_path / "missing"), "0"]) == 2
    assert probe.main([".", "0"]) == 2
    assert probe.main([str(tmp_path), "-1"]) == 2

    def fail(_path):
        raise PermissionError

    monkeypatch.setattr(probe.shutil, "disk_usage", fail)
    assert probe.main([str(tmp_path), "0"]) == 2


@pytest.mark.parametrize("module", [readiness, monitor])
def test_check_is_off_until_both_options_are_given(module, tmp_path, monkeypatch, capsys):
    planned = []

    def fake_execute(checks, *, timeout):
        planned.append([check.name for check in checks])
        return {check.name: "ok" for check in checks}

    monkeypatch.setattr(module, "execute_checks", fake_execute)
    assert module.main([]) == 0
    assert "backup_free_space" not in capsys.readouterr().out
    assert module.main(["--backup-space-path", str(tmp_path), "--backup-space-floor-bytes", "0"]) == 0
    assert "name=backup_free_space status=ok" in capsys.readouterr().out
    assert planned == [BASE_CHECKS, [*BASE_CHECKS, "backup_free_space"]]


def test_real_probe_result_reaches_the_monitor(tmp_path):
    def status(directory, floor):
        args = _parse(["--backup-space-path", str(directory), "--backup-space-floor-bytes", str(floor)])
        return readiness.execute_checks((readiness.build_checks(args)[-1],), timeout=30)

    assert status(tmp_path, 0) == {"backup_free_space": "ok"}
    assert status(tmp_path, 2**80) == {"backup_free_space": "alert"}
    assert status(tmp_path / "missing", 0) == {"backup_free_space": "error"}


@pytest.mark.parametrize(("argv", "message"), [
    (["--backup-space-path", "."], "insieme"),
    (["--backup-space-floor-bytes", "1"], "insieme"),
    (["--backup-space-path", ".", "--backup-space-floor-bytes", "1"], "percorso assoluto"),
    (["--backup-space-path", "ABSOLUTE", "--backup-space-floor-bytes", "-1"], "non negativa"),
])
def test_incomplete_or_invalid_options_are_refused(argv, message, tmp_path, capsys):
    with pytest.raises(SystemExit) as refused:
        _parse([str(tmp_path) if value == "ABSOLUTE" else value for value in argv])
    assert refused.value.code == 2
    assert message in capsys.readouterr().err
