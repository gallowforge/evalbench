"""Sets resource limits on itself, closes the network, then replaces itself with the script.

Called by runner.py as: launcher.py <cpu seconds> <memory MB> <max file bytes> <script>
Using exec instead of a preexec hook keeps limit-setting out of the threaded parent process."""

import os
import resource
import sys

NO_NETWORK = 97  # exit code: the network filter could not be installed, so nothing was run


def deny_network() -> bool:
    """Installs a seccomp filter that makes socket() fail with EPERM for this process and
    everything it becomes: the script cannot open a network socket of any family, to any address,
    whatever the machine or the container around it allows. io_uring_setup() is refused too,
    because a ring can create sockets without the socket() call. socketpair() stays, since a pair
    connects only to itself.

    Returns False on a platform the filter is not written for (not Linux, or not x86-64 or
    arm64); there the caller decides. Raises OSError when the kernel refuses the filter."""
    if not sys.platform.startswith("linux"):
        return False
    # (audit architecture, socket, io_uring_setup) per machine; numbers from the kernel's tables.
    arch = {"x86_64": (0xC000003E, 41, 425), "aarch64": (0xC00000B7, 198, 425)}.get(os.uname().machine)
    if arch is None:
        return False
    import ctypes
    import errno
    import struct

    audit, sys_socket, sys_io_uring_setup = arch
    allow, deny, kill = 0x7FFF0000, 0x00050000 | errno.EPERM, 0x80000000
    ld, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06  # BPF: load word, jump if equal, jump if >=, return
    program = [
        (ld, 0, 0, 4),  # the architecture the call was made for
        (jeq, 1, 0, audit),
        (ret, 0, 0, kill),  # a call through another ABI (32-bit on x86-64) would dodge the numbers below
        (ld, 0, 0, 0),  # the system call number
        (jge, 0, 1, 0x40000000),  # the x32 ABI numbers its calls from here up
        (ret, 0, 0, deny),
        (jeq, 0, 1, sys_socket),
        (ret, 0, 0, deny),
        (jeq, 0, 1, sys_io_uring_setup),
        (ret, 0, 0, deny),
        (ret, 0, 0, allow),
    ]
    code = b"".join(struct.pack("HBBI", *instruction) for instruction in program)
    filters = ctypes.create_string_buffer(code, len(code))

    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    # 38 = PR_SET_NO_NEW_PRIVS (needed to install a filter without privileges), 22 = PR_SET_SECCOMP, 2 = filter mode
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_NO_NEW_PRIVS) failed")
    prog = Program(len(program), ctypes.cast(filters, ctypes.c_void_p))
    if libc.prctl(22, 2, ctypes.addressof(prog), 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_SECCOMP) failed")
    return True


def main() -> None:
    cpu, memory_mb, file_limit, script = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    try:
        deny_network()
    except OSError as e:
        print(f"evalbench: the network filter could not be installed ({e})", file=sys.stderr)
        sys.exit(NO_NETWORK)
    memory = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # Last: from here on the process cannot fork or start threads.
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    os.execv(sys.executable, [sys.executable, "-I", "-B", script])


if __name__ == "__main__":
    main()
