"""Apply the Linux worker sandbox before importing a native adapter."""

import ctypes
import errno
import os
import platform
import stat
import sysconfig
from pathlib import Path

# These syscall numbers are shared by Linux x86-64 and aarch64.
_CREATE_RULESET = 444
_ADD_RULE = 445
_RESTRICT_SELF = 446
_RULESET_VERSION = 1
_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS = 38
_READ_FILE = 1 << 2
_READ_DIR = 1 << 3
# ABI 3 covers reads, writes, file creation, cross-directory moves and truncation.
_FS_ABI3 = (1 << 15) - 1
_SCMP_ALLOW = 0x7FFF0000
_SCMP_DENY = 0x00050000 | errno.EPERM


class _PathRule(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def _check(result: int) -> int:
    if result == -1:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return result


def _runtime_paths() -> set[Path]:
    paths = sysconfig.get_paths()
    return {
        Path(__file__).resolve().parent,
        Path(paths["stdlib"]),
        Path(paths["platstdlib"]),
        Path(paths["purelib"]),
        Path(paths["platlib"]),
        Path("/lib"),
        Path("/usr/lib"),
        Path("/lib64"),
        Path("/usr/lib64"),
        Path("/etc/ld.so.cache"),
        Path("/etc/fonts"),
        Path("/usr/share/fonts"),
        Path("/dev/urandom"),
    }


def _restrict_filesystem() -> None:
    if platform.machine() not in {"x86_64", "aarch64"}:
        raise OSError("unsupported Linux worker architecture")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = _check(libc.syscall(_CREATE_RULESET, None, 0, _RULESET_VERSION))
    if abi < 3:
        raise OSError("Linux worker requires Landlock ABI 3 or newer")

    rights = ctypes.c_uint64(_FS_ABI3)
    ruleset = _check(
        libc.syscall(_CREATE_RULESET, ctypes.byref(rights), ctypes.sizeof(rights), 0)
    )
    try:
        for path in _runtime_paths():
            try:
                fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
            except FileNotFoundError:
                continue
            try:
                access = (
                    _READ_FILE | _READ_DIR
                    if stat.S_ISDIR(os.fstat(fd).st_mode)
                    else _READ_FILE
                )
                rule = _PathRule(access, fd)
                _check(
                    libc.syscall(
                        _ADD_RULE, ruleset, _PATH_BENEATH, ctypes.byref(rule), 0
                    )
                )
            finally:
                os.close(fd)
        _check(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
        _check(libc.syscall(_RESTRICT_SELF, ruleset, 0))
    finally:
        os.close(ruleset)


def _restrict_syscalls() -> None:
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_rule_add.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.restype = None
    policy = lib.seccomp_init(_SCMP_ALLOW)
    if not policy:
        raise OSError("could not create Linux worker filter")
    try:
        for name in (
            b"socket",
            b"socketpair",
            b"io_uring_setup",
            b"io_uring_enter",
            b"io_uring_register",
            b"ptrace",
            b"process_vm_readv",
            b"process_vm_writev",
            b"pidfd_getfd",
        ):
            number = lib.seccomp_syscall_resolve_name(name)
            if number < 0 or lib.seccomp_rule_add(policy, _SCMP_DENY, number, 0) != 0:
                raise OSError("could not configure Linux worker filter")
        if lib.seccomp_load(policy) != 0:
            raise OSError("could not apply Linux worker filter")
    finally:
        lib.seccomp_release(policy)


def restrict_linux_worker() -> None:
    # The inherited standard streams are the only descriptors available to the adapter.
    _restrict_syscalls()
    _restrict_filesystem()
