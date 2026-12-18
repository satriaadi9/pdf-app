from pathlib import Path

import pikepdf
import pytest

from app.engine.errors import EngineError
from app.engine.options import ProtectOptions, UnlockOptions
from app.engine.security import protect, unlock
from tests.samples import encrypted_pdf, render_hashes, text_pdf


def _out(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    return d


def test_protect_then_unlock_round_trip_is_pixel_identical(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 3)
    [locked] = protect([src], ProtectOptions(password="rahasia1"), _out(tmp_path, "a"))
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(locked)
    with pikepdf.open(locked, password="rahasia1") as pdf:
        assert pdf.is_encrypted and pdf.encryption.R == 6  # AES-256
        assert pdf.allow.print_highres and pdf.allow.extract
    [plain] = unlock([locked], UnlockOptions(password="rahasia1"), _out(tmp_path, "b"))
    with pikepdf.open(plain) as pdf:
        assert not pdf.is_encrypted
    assert render_hashes(plain) == render_hashes(src)


def test_protect_restrictions(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 1)
    opts = ProtectOptions(
        password="rahasia1", allow_print=False, allow_copy=False, allow_edit=False
    )
    [locked] = protect([src], opts, _out(tmp_path, "a"))
    with pikepdf.open(locked, password="rahasia1") as pdf:
        allow = pdf.allow
        assert not (allow.print_highres or allow.extract or allow.modify_other)
        assert allow.accessibility


def test_protect_rejects_short_password_and_locked_input(tmp_path: Path) -> None:
    with pytest.raises(EngineError, match="at least 4"):
        protect([text_pdf(tmp_path / "s.pdf", 1)], ProtectOptions(password="abc"), tmp_path)
    with pytest.raises(EngineError, match="Remove the password"):
        protect([encrypted_pdf(tmp_path / "e.pdf")], ProtectOptions(password="abcd"), tmp_path)


def test_unlock_errors(tmp_path: Path) -> None:
    locked = encrypted_pdf(tmp_path / "e.pdf")  # user password "secret"
    with pytest.raises(EngineError, match="not correct"):
        unlock([locked], UnlockOptions(password="wrong"), tmp_path)
    with pytest.raises(EngineError, match="needs its password"):
        unlock([locked], UnlockOptions(), tmp_path)
    with pytest.raises(EngineError, match="no password"):
        unlock([text_pdf(tmp_path / "p.pdf", 1)], UnlockOptions(), tmp_path)


def test_unlock_owner_only_restrictions_without_password(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 1)
    restricted = tmp_path / "r.pdf"
    with pikepdf.open(src) as pdf:
        no_print = pikepdf.Permissions(print_lowres=False, print_highres=False)
        pdf.save(restricted, encryption=pikepdf.Encryption(owner="owner", user="", allow=no_print))
    [plain] = unlock([restricted], UnlockOptions(), _out(tmp_path, "o"))
    with pikepdf.open(plain) as pdf:
        assert not pdf.is_encrypted
