# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A thin ctypes binding to libusb-1.0.

Both device detection and the PongoOS client need to enumerate Apple USB
devices and move control/bulk transfers. Rather than take a third-party
dependency, we bind the handful of libusb entry points we use directly. The
binding is deliberately small and loads the library lazily, so importing n0ir
never fails just because libusb is absent — only USB operations do.
"""
from __future__ import annotations

import ctypes as C
import functools
import glob
import time

from .errors import USBError

APPLE_VID = 0x05AC

# USB product IDs we care about, as reported in DFU/Recovery/PongoOS.
PID_DFU = 0x1227
PID_RECOVERY = 0x1281
PID_PONGO = 0x4141
PIDS_IOS = range(0x1290, 0x12B0)      # an iPhone, iPod or iPad that runs iOS


@functools.lru_cache(maxsize=1)
def libusb_path() -> str | None:
    """Locate a loadable libusb-1.0, or None. Cached for the process."""
    candidates = [
        "libusb-1.0.0.dylib", "libusb-1.0.dylib",     # macOS (DYLD search)
        "/opt/homebrew/lib/libusb-1.0.0.dylib",
        "/usr/local/lib/libusb-1.0.0.dylib",
        "libusb-1.0.so.0", "libusb-1.0.so",            # Linux
    ]
    candidates += glob.glob("/opt/homebrew/Cellar/libusb/*/lib/libusb-1.0.0.dylib")
    for name in candidates:
        try:
            C.CDLL(name)
            return name
        except OSError:
            continue
    return None


@functools.lru_cache(maxsize=1)
def _lib() -> C.CDLL:
    path = libusb_path()
    if path is None:
        raise USBError(
            "libusb-1.0 not found — needed to talk to the device over USB.\n"
            "    Install: brew install libusb (macOS) / apt install libusb-1.0-0 (Linux)"
        )
    lib = C.CDLL(path)
    p = C.c_void_p
    lib.libusb_init.argtypes = [C.POINTER(p)]
    lib.libusb_exit.argtypes = [p]
    lib.libusb_get_device_list.argtypes = [p, C.POINTER(C.POINTER(p))]
    lib.libusb_get_device_list.restype = C.c_ssize_t
    lib.libusb_free_device_list.argtypes = [C.POINTER(p), C.c_int]
    lib.libusb_get_device_descriptor.argtypes = [p, C.c_void_p]
    lib.libusb_get_bus_number.argtypes = [p]
    lib.libusb_get_bus_number.restype = C.c_uint8
    lib.libusb_get_device_address.argtypes = [p]
    lib.libusb_get_device_address.restype = C.c_uint8
    lib.libusb_open.argtypes = [p, C.POINTER(p)]
    lib.libusb_close.argtypes = [p]
    lib.libusb_open_device_with_vid_pid.argtypes = [p, C.c_uint16, C.c_uint16]
    lib.libusb_open_device_with_vid_pid.restype = p
    lib.libusb_claim_interface.argtypes = [p, C.c_int]
    lib.libusb_release_interface.argtypes = [p, C.c_int]
    lib.libusb_get_string_descriptor_ascii.argtypes = [p, C.c_uint8, C.c_char_p, C.c_int]
    lib.libusb_control_transfer.argtypes = [
        p, C.c_uint8, C.c_uint8, C.c_uint16, C.c_uint16, C.c_void_p, C.c_uint16, C.c_uint,
    ]
    lib.libusb_bulk_transfer.argtypes = [
        p, C.c_ubyte, C.c_void_p, C.c_int, C.POINTER(C.c_int), C.c_uint,
    ]
    lib.libusb_error_name.argtypes = [C.c_int]
    lib.libusb_error_name.restype = C.c_char_p
    return lib


class _Descriptor(C.Structure):
    # libusb_device_descriptor, truncated to the fields we read.
    _fields_ = [
        ("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
        ("bcdUSB", C.c_uint16), ("bDeviceClass", C.c_uint8),
        ("bDeviceSubClass", C.c_uint8), ("bDeviceProtocol", C.c_uint8),
        ("bMaxPacketSize0", C.c_uint8), ("idVendor", C.c_uint16),
        ("idProduct", C.c_uint16), ("bcdDevice", C.c_uint16),
        ("iManufacturer", C.c_uint8), ("iProduct", C.c_uint8),
        ("iSerialNumber", C.c_uint8), ("bNumConfigurations", C.c_uint8),
    ]


@functools.lru_cache(maxsize=1)
def _context() -> C.c_void_p:
    """The one libusb context of this process, never closed.

    detect() runs twice a second while waiting for DFU. With a context per call, libusb_exit
    once hung for good on macOS, just as the device changed mode.
    """
    ctx = C.c_void_p()
    if _lib().libusb_init(C.byref(ctx)):
        raise USBError("libusb failed to initialise")
    return ctx


def present() -> list[tuple[int, int, int]]:
    """(product id, bus, address) of every Apple device. Opens none, so it cannot disturb a program that talks to one."""
    lib = _lib()
    found = []
    lst = C.POINTER(C.c_void_p)()
    n = lib.libusb_get_device_list(_context(), C.byref(lst))
    if n < 0:
        raise USBError("libusb could not list devices")
    try:
        for i in range(n):
            desc = _Descriptor()
            if not lib.libusb_get_device_descriptor(lst[i], C.byref(desc)) and desc.idVendor == APPLE_VID:
                found.append((desc.idProduct, lib.libusb_get_bus_number(lst[i]), lib.libusb_get_device_address(lst[i])))
    finally:
        lib.libusb_free_device_list(lst, 1)
    return sorted(found)


def enumerate_apple() -> list[tuple[int, str]]:
    """Every Apple USB device present, as (product_id, serial_string).

    The serial string carries the DFU/Recovery identity (CPID, MODEL, SRTG…),
    which the device layer parses. Returns [] if none are attached.
    """
    lib = _lib()
    found: list[tuple[int, str]] = []
    ctx = _context()
    lst = C.POINTER(C.c_void_p)()
    n = lib.libusb_get_device_list(ctx, C.byref(lst))
    if n < 0:
        raise USBError("libusb could not list devices")
    try:
        for i in range(n):
            dev = lst[i]
            desc = _Descriptor()
            if lib.libusb_get_device_descriptor(dev, C.byref(desc)):
                continue
            if desc.idVendor != APPLE_VID:
                continue
            serial = ""
            handle = C.c_void_p()
            if lib.libusb_open(dev, C.byref(handle)) == 0:
                try:
                    buf = C.create_string_buffer(256)
                    got = lib.libusb_get_string_descriptor_ascii(
                        handle, desc.iSerialNumber, buf, len(buf))
                    if got > 0:
                        serial = buf.raw[:got].decode("ascii", "replace")
                finally:
                    lib.libusb_close(handle)
            found.append((desc.idProduct, serial))
    finally:
        lib.libusb_free_device_list(lst, 1)
    return found


class USBHandle:
    """An open claimed interface on one Apple device, for control/bulk I/O.

    Used by the PongoOS client. checkm8 itself runs inside gaster; we only open
    the device for the PongoOS command/upload protocol once it is up.
    """

    def __init__(self, pid: int, *, interface: int = 0):
        self._lib = _lib()
        self._ctx = _context()
        self._handle = None
        self._interface = interface
        self._pid = pid

    def open(self, timeout: float = 10.0) -> "USBHandle":
        deadline = time.time() + timeout
        while self._handle is None:
            h = self._lib.libusb_open_device_with_vid_pid(self._ctx, APPLE_VID, self._pid)
            if h:
                self._handle = h
                rc = self._lib.libusb_claim_interface(h, self._interface)
                if rc:
                    raise USBError(f"could not claim USB interface: {self._err(rc)}")
                return self
            if time.time() >= deadline:
                raise USBError(f"no Apple device with product id {self._pid:#06x} on USB")
            time.sleep(0.25)
        return self

    def _err(self, rc: int) -> str:
        return self._lib.libusb_error_name(rc).decode()

    def control(self, bm_request_type: int, b_request: int, value: int = 0,
                index: int = 0, data: bytes = b"", length: int = 0,
                timeout_ms: int = 5000) -> bytes:
        buf = C.create_string_buffer(data, max(len(data), length, 1))
        n = self._lib.libusb_control_transfer(
            self._handle, bm_request_type, b_request, value, index,
            buf, length or len(data), timeout_ms)
        if n < 0:
            raise USBError(f"control transfer failed: {self._err(n)}")
        return buf.raw[:n]

    def bulk_out(self, endpoint: int, data: bytes, timeout_ms: int = 60000) -> int:
        done = C.c_int(0)
        rc = self._lib.libusb_bulk_transfer(
            self._handle, endpoint, C.create_string_buffer(data, len(data)),
            len(data), C.byref(done), timeout_ms)
        if rc:
            raise USBError(f"bulk upload failed: {self._err(rc)}")
        return done.value

    def close(self) -> None:
        if self._handle is not None:
            self._lib.libusb_release_interface(self._handle, self._interface)
            self._lib.libusb_close(self._handle)
            self._handle = None

    def __enter__(self) -> "USBHandle":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()
