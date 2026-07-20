from __future__ import annotations

from contextlib import contextmanager
import warnings


@contextmanager
def _suppress_pypdf_arc4_deprecation_warning():
    with warnings.catch_warnings():
        try:
            from cryptography.utils import CryptographyDeprecationWarning
        except Exception:
            yield
            return
        warnings.filterwarnings(
            "ignore",
            message=r".*ARC4 has been moved to cryptography\.hazmat\.decrepit\.ciphers\.algorithms\.ARC4.*",
            category=CryptographyDeprecationWarning,
        )
        yield


def import_pdf_reader():
    with _suppress_pypdf_arc4_deprecation_warning():
        from pypdf import PdfReader

    return PdfReader
