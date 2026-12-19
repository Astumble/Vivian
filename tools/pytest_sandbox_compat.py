"""Environment compat shim: run Python test suites under the DSH Windows file sandbox.

Why this exists (evidence in docs/m2-takeover-verification.md):

  * CPython on Windows normally ignores the `mode` argument of os.mkdir / tempfile.mkdtemp.
  * In the current DSH sandbox an EXPLICIT non-default mode (0o700) produces a security
    descriptor the creating process itself cannot write to:
        tempfile.mkdtemp(dir=...)             -> PermissionError on writing inside it
        os.mkdir(p, 0o700)                    -> PermissionError on writing inside it
        os.mkdir(p) / os.makedirs(p)          -> works
  * pytest creates its tmp dirs with mode=0o700 on win32 (getbasetemp / make_numbered_dir),
    so every test that requests tmp_path errors out at setup with
    `PermissionError: [WinError 5] ... pytest-of-<user>`.

The shim restores the standard Windows behaviour by dropping the explicit mode, which is
exactly what CPython does on Windows outside this sandbox. It changes no project code and
lives outside the repository; load it with `-p pytest_sandbox_compat`.
"""

import os
import sys

_real_mkdir = os.mkdir


def _mkdir_without_explicit_mode(path, *args, **kwargs):
    return _real_mkdir(path)


if sys.platform == 'win32':
    os.mkdir = _mkdir_without_explicit_mode

    def pytest_configure(config):
        config.issue_config_time_warning(
            UserWarning('pytest_sandbox_compat: os.mkdir modes are ignored (DSH sandbox compat)'),
            stacklevel=2,
        )
