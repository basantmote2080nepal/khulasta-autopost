import io
import sys

from autopost.__main__ import _use_utf8_output


def test_output_survives_a_cp1252_console(monkeypatch):
    raw = io.BytesIO()
    fake = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", fake)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    _use_utf8_output()
    print("→ खुलस्त")
    sys.stdout.flush()
    assert "→ खुलस्त".encode("utf-8") in raw.getvalue()
