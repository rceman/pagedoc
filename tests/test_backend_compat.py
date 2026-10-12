"""WeasyPrint backend compatibility contract.

The adapter reads WeasyPrint's private box-tree surface
(``Page._page_box``). The supported-version list is explicit and the
probe performs a real render: a version-string check alone cannot catch
a changed private API.
"""

import pytest

from pagedoc.backends import weasyprint as backend
from pagedoc.errors import PageDocError


def test_supported_version_bounds():
    assert backend.supported_version("66.0")
    assert backend.supported_version("66.1")
    assert backend.supported_version("67.0")
    assert backend.supported_version("68.0")
    assert not backend.supported_version("65.9")
    assert not backend.supported_version("69.0")
    assert not backend.supported_version("70.0")
    assert not backend.supported_version("not-a-version")


def test_probe_passes_on_installed_version():
    backend._probe_done = False
    backend.ensure_backend_compatible()
    assert backend._probe_done is True


def test_probe_is_cached():
    backend._probe_done = True
    backend.ensure_backend_compatible()  # must not raise or re-render


def test_unsupported_version_fails_fast(monkeypatch):
    real = backend.weasyprint.__version__
    monkeypatch.setattr(backend.weasyprint, "__version__", "99.0")
    backend._probe_done = False
    with pytest.raises(PageDocError) as exc:
        backend.ensure_backend_compatible()
    message = exc.value.diagnostics[0].message
    assert "99.0" in message
    assert "66.x" in message and "68.x" in message
    monkeypatch.setattr(backend.weasyprint, "__version__", real)
    backend._probe_done = False
    backend.ensure_backend_compatible()  # restore for other tests
