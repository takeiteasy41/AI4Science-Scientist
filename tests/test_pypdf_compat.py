from __future__ import annotations

import builtins
import sys
import types
import warnings


def test_import_pdf_reader_suppresses_only_arc4_deprecation(monkeypatch):
    import core.pypdf_compat as pypdf_compat

    fake_cryptography = types.ModuleType("cryptography")
    fake_cryptography_utils = types.ModuleType("cryptography.utils")

    class FakeCryptographyDeprecationWarning(Warning):
        pass

    fake_cryptography_utils.CryptographyDeprecationWarning = (
        FakeCryptographyDeprecationWarning
    )
    monkeypatch.setitem(sys.modules, "cryptography", fake_cryptography)
    monkeypatch.setitem(sys.modules, "cryptography.utils", fake_cryptography_utils)

    fake_module = types.ModuleType("pypdf")
    fake_module.PdfReader = object()
    original_import = builtins.__import__

    def _fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "pypdf":
            warnings.warn(
                "ARC4 has been moved to cryptography.hazmat.decrepit.ciphers.algorithms.ARC4 and will be removed soon.",
                FakeCryptographyDeprecationWarning,
                stacklevel=1,
            )
            return fake_module
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fake_import)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        reader = pypdf_compat.import_pdf_reader()

    assert reader is fake_module.PdfReader
    assert not any("ARC4 has been moved" in str(item.message) for item in caught)


def test_import_pdf_reader_does_not_suppress_unrelated_cryptography_deprecations(
    monkeypatch,
):
    import core.pypdf_compat as pypdf_compat

    fake_cryptography = types.ModuleType("cryptography")
    fake_cryptography_utils = types.ModuleType("cryptography.utils")

    class FakeCryptographyDeprecationWarning(Warning):
        pass

    fake_cryptography_utils.CryptographyDeprecationWarning = (
        FakeCryptographyDeprecationWarning
    )
    monkeypatch.setitem(sys.modules, "cryptography", fake_cryptography)
    monkeypatch.setitem(sys.modules, "cryptography.utils", fake_cryptography_utils)

    fake_module = types.ModuleType("pypdf")
    fake_module.PdfReader = object()
    original_import = builtins.__import__

    def _fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "pypdf":
            warnings.warn(
                "A different cryptography deprecation warning.",
                FakeCryptographyDeprecationWarning,
                stacklevel=1,
            )
            return fake_module
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fake_import)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        reader = pypdf_compat.import_pdf_reader()

    assert reader is fake_module.PdfReader
    assert any(
        "different cryptography deprecation warning" in str(item.message)
        for item in caught
    )
