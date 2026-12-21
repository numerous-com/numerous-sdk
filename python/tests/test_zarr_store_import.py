from __future__ import annotations

import importlib
import subprocess
import sys

import pytest


def test_collections_package_does_not_import_zarr() -> None:
    code = "import sys, numerous.collections; print('zarr' in sys.modules)"
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False"


def test_zarr_store_without_zarr_explains_how_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "zarr", None)
    monkeypatch.setitem(sys.modules, "zarr.abc.store", None)
    monkeypatch.delitem(sys.modules, "numerous.collections.zarr_store", raising=False)

    with pytest.raises(ImportError, match=r"pip install 'numerous\[zarr\]'"):
        importlib.import_module("numerous.collections.zarr_store")
