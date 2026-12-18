"""Password protection with pikepdf (AES-256, PDF 2.0 R6 security handler)."""

import secrets
from pathlib import Path

import pikepdf

from app.engine.errors import EngineError
from app.engine.options import ProtectOptions, UnlockOptions
from app.engine.pdf import open_pdf

MIN_PASSWORD = 4


def protect(inputs: list[Path], opts: ProtectOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    if len(opts.password) < MIN_PASSWORD:
        raise EngineError(f"Use a password of at least {MIN_PASSWORD} characters.")
    allow = pikepdf.Permissions(
        print_lowres=opts.allow_print,
        print_highres=opts.allow_print,
        extract=opts.allow_copy,
        accessibility=True,  # screen readers keep working
        modify_annotation=opts.allow_edit,
        modify_assembly=opts.allow_edit,
        modify_form=opts.allow_edit,
        modify_other=opts.allow_edit,
    )
    # A random owner password: the open password alone can't lift the restrictions in viewers
    # that honour them. Our own Unlock tool removes everything with the open password.
    encryption = pikepdf.Encryption(
        owner=secrets.token_urlsafe(24), user=opts.password, R=6, allow=allow
    )
    dest = out_dir / "result.pdf"
    with open_pdf(path) as pdf:
        pdf.save(dest, encryption=encryption, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return [dest]


def unlock(inputs: list[Path], opts: UnlockOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    try:
        pdf = pikepdf.open(path, password=opts.password)
    except pikepdf.PasswordError:
        if opts.password:
            raise EngineError("That password is not correct.") from None
        raise EngineError("This PDF needs its password to open. Enter it and try again.") from None
    except pikepdf.PdfError:
        raise EngineError("This file is damaged or is not a valid PDF.") from None
    with pdf:
        if not pdf.is_encrypted:
            raise EngineError("This PDF has no password or restrictions.")
        dest = out_dir / "result.pdf"
        pdf.save(dest, encryption=False, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return [dest]
