"""Removable drives: what kind a volume is, and the "Safely Remove Hardware" eject (Windows; ctypes only, private
DLL handles like library/cdrom.py).

  drive_kind(root)   -> "removable" (USB stick, SD card), "usb" (a disk on the USB bus: external HDD / SSD),
                        "fixed" (an internal disk), "network", "other"
  is_ejectable(root) -> True for removable and usb only; never for fixed internal drives, network drives, folders
  eject_volume(root) -> an EjectResult, a str that is one of
        EJECTED   the device was ejected: it can be unplugged
        WRITTEN   everything is flushed (and the volume dismounted) but Windows did not detach the device:
                  the user must use Safely Remove Hardware before unplugging it
        IN_USE    another program holds the drive (a veto from Windows, or the volume cannot be locked)
        DENIED    Windows did not allow it (access denied)
        FAILED    anything else
      Never raises. `.detail` holds the name Windows gave for a veto.

The eject is the same path as the tray's Safely Remove: flush, (lock + dismount when possible), find the disk through
the volume's device number (IOCTL_STORAGE_GET_DEVICE_NUMBER + SetupDi), walk up to the removable device node with
CM_Get_Parent and ask CM_Request_Device_EjectW. That last call needs no administrator rights. The caller uses
eject_volume on a worker thread after an export; nothing else here writes.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes

DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE = 2, 3, 4
BUS_USB = 7
FSCTL_LOCK_VOLUME = 0x00090018
FSCTL_DISMOUNT_VOLUME = 0x00090020
IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x002D1080
IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value
ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION, ERROR_BUSY = 5, 32, 33, 170
CR_SUCCESS, CR_REMOVE_VETOED, CR_ACCESS_DENIED = 0x0, 0x17, 0x33
CM_DRP_COMPATIBLEIDS, CM_DRP_SERVICE = 0x03, 0x05
CM_DRP_CAPABILITIES, CM_DEVCAP_REMOVABLE = 0x10, 0x04       # (SPDRP_CAPABILITIES is 0x0F: the CM_DRP_ ids are one higher)
CLASS_HUB = "USB" + chr(92) + "CLASS_09"        # compatible id of a USB hub
MAX_DEPTH = 2          # disk (0), its parent (1), the grandparent (2, only behind a USB interface node)
HUB_SERVICES = {"usbhub", "usbhub3", "iusb3hub", "usbxhci", "usbehci", "usbohci", "usbuhci"}
DIGCF_PRESENT, DIGCF_DEVICEINTERFACE = 0x02, 0x10

EJECTED, WRITTEN, IN_USE, DENIED, FAILED = "ejected", "written", "in_use", "denied", "failed"


class EjectResult(str):
    """One of the states above (compares equal to its name); `.detail` is the veto name Windows gave, if any."""
    detail: str = ""

    def __new__(cls, state: str, detail: str = ""):
        o = super().__new__(cls, state)
        o.detail = detail
        return o


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


GUID_DEVINTERFACE_DISK = GUID(0x53F56307, 0xB6BF, 0x11D0, (ctypes.c_ubyte * 8)(0x94, 0xF2, 0x00, 0xA0, 0xC9, 0x1E, 0xFB, 0x8B))


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID), ("Flags", wintypes.DWORD),
                ("Reserved", ctypes.c_size_t)]


class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("ClassGuid", GUID), ("DevInst", wintypes.DWORD),
                ("Reserved", ctypes.c_size_t)]


_libs_cache: dict = {}


def _libs():
    """(kernel32, setupapi, cfgmgr32): private handles (use_last_error), argument types set on these only."""
    if not _libs_cache:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.HANDLE]
        k.DeviceIoControl.restype = wintypes.BOOL
        k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.FlushFileBuffers.restype = wintypes.BOOL
        k.FlushFileBuffers.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.GetDriveTypeW.restype = wintypes.UINT
        k.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        s = ctypes.WinDLL("setupapi", use_last_error=True)
        s.SetupDiGetClassDevsW.restype = wintypes.HANDLE
        s.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
        s.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
        s.SetupDiEnumDeviceInterfaces.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD,
                                                  ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
        s.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
        s.SetupDiGetDeviceInterfaceDetailW.argtypes = [wintypes.HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                                       ctypes.POINTER(SP_DEVINFO_DATA)]
        s.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
        s.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]
        c = ctypes.WinDLL("cfgmgr32")
        c.CM_Get_Parent.restype = wintypes.DWORD
        c.CM_Get_Parent.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, wintypes.ULONG]
        c.CM_Get_DevNode_Registry_PropertyW.restype = wintypes.DWORD
        c.CM_Get_DevNode_Registry_PropertyW.argtypes = [wintypes.DWORD, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG),
                                                        ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]
        c.CM_Get_Device_IDW.restype = wintypes.DWORD
        c.CM_Get_Device_IDW.argtypes = [wintypes.DWORD, wintypes.LPWSTR, wintypes.ULONG, wintypes.ULONG]
        c.CM_Request_Device_EjectW.restype = wintypes.DWORD
        c.CM_Request_Device_EjectW.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.ULONG), wintypes.LPWSTR,
                                               wintypes.ULONG, wintypes.ULONG]
        _libs_cache["all"] = (k, s, c)
    return _libs_cache["all"]


def drive_letter(root: str) -> str:
    """"E:" from "E:\\" / "E:/music" ("" for a UNC path or a path without a drive)."""
    d = os.path.splitdrive(str(root))[0]
    return d if len(d) == 2 and d[1] == ":" else ""


def _open(path: str, access: int = 0):
    """A handle to a volume / disk path, or None."""
    k = _libs()[0]
    h = k.CreateFileW(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
    return None if h in (None, INVALID_HANDLE) else h


def _query_bus(handle, property_id: int, offset: int) -> int:
    k = _libs()[0]
    query = (ctypes.c_ubyte * 12)(property_id, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)     # standard query
    out = (ctypes.c_ubyte * 1024)()
    got = wintypes.DWORD(0)
    if not k.DeviceIoControl(handle, IOCTL_STORAGE_QUERY_PROPERTY, query, 12, out, 1024, ctypes.byref(got), None):
        return 0
    return out[offset] if got.value > offset else 0


def _bus_type(letter: str) -> int:
    """The storage bus of "E:" (7 = USB); 0 when it cannot be asked. The device descriptor (BusType at offset 28)
    first - it says USB for UASP enclosures too - then the adapter descriptor (offset 24)."""
    h = _open(f"\\\\.\\{letter}")
    if h is None:
        return 0
    k = _libs()[0]
    try:
        bus = _query_bus(h, 0, 28)
        if bus in (0, 1):                      # unknown / SCSI: ask the adapter too
            bus = _query_bus(h, 1, 24) or bus
        return bus
    finally:
        k.CloseHandle(h)


def _drive_type(letter: str) -> int:
    return int(_libs()[0].GetDriveTypeW(letter + "\\"))


def drive_kind(root: str) -> str:
    if sys.platform != "win32":
        return "other"
    letter = drive_letter(root)
    if not letter:
        return "network" if str(root).startswith("\\\\") else "other"
    try:
        t = _drive_type(letter)
        if t == DRIVE_REMOVABLE:
            return "removable"
        if t == DRIVE_REMOTE:
            return "network"
        if t == DRIVE_FIXED:
            return "usb" if _bus_type(letter) == BUS_USB else "fixed"
    except (OSError, AttributeError, ctypes.ArgumentError):
        pass
    return "other"


def is_ejectable(root: str) -> bool:
    return drive_kind(root) in ("removable", "usb")


# ---- the steps of an eject (each one is replaced by a fake in the tests) ----------------------------------------------
def _flush_and_dismount(letter: str, attempts: int, pause: float) -> tuple[bool, int]:
    """Flush the volume; lock + dismount it when Windows lets us. (dismounted, last error of the lock: 0 = none).
    The handle is closed again before the device is ejected (a lock of ours would veto it)."""
    k = _libs()[0]
    h = _open(f"\\\\.\\{letter}", GENERIC_READ | GENERIC_WRITE)
    if h is None:
        return False, ctypes.get_last_error()
    try:
        k.FlushFileBuffers(h)
        got = wintypes.DWORD(0)
        err = 0
        for i in range(max(1, attempts)):          # a virus scanner may hold the volume for a moment
            if k.DeviceIoControl(h, FSCTL_LOCK_VOLUME, None, 0, None, 0, ctypes.byref(got), None):
                err = 0
                break
            err = ctypes.get_last_error()
            if err == ERROR_ACCESS_DENIED:         # a standard user cannot lock a fixed volume: no point in waiting
                break
            if i + 1 < attempts:
                time.sleep(pause)
        else:
            err = err or ERROR_BUSY
        if err:
            return False, err
        ok = bool(k.DeviceIoControl(h, FSCTL_DISMOUNT_VOLUME, None, 0, None, 0, ctypes.byref(got), None))
        return ok, 0 if ok else ctypes.get_last_error()
    finally:
        k.CloseHandle(h)


def _device_number(path: str) -> tuple[int, int] | None:
    """(device type, device number) of a volume / disk path (IOCTL_STORAGE_GET_DEVICE_NUMBER), or None."""
    k = _libs()[0]
    h = _open(path)
    if h is None:
        return None
    try:
        out = (wintypes.DWORD * 3)()
        got = wintypes.DWORD(0)
        if not k.DeviceIoControl(h, IOCTL_STORAGE_GET_DEVICE_NUMBER, None, 0, out, 12, ctypes.byref(got), None):
            return None
        return int(out[0]), int(out[1])
    finally:
        k.CloseHandle(h)


def _find_disk_devinst(devnum: tuple[int, int]) -> int | None:
    """The device node of the disk with this device number: walk the disk interfaces (SetupDi) and compare."""
    s = _libs()[1]
    hdev = s.SetupDiGetClassDevsW(ctypes.byref(GUID_DEVINTERFACE_DISK), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if hdev in (None, INVALID_HANDLE):
        return None
    try:
        i = 0
        while True:
            ifd = SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = ctypes.sizeof(ifd)
            if not s.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(GUID_DEVINTERFACE_DISK), i, ctypes.byref(ifd)):
                return None
            i += 1
            need = wintypes.DWORD(0)
            s.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
            if need.value < 8:
                continue
            buf = ctypes.create_string_buffer(need.value)
            ctypes.c_uint32.from_buffer(buf).value = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6   # cbSize
            info = SP_DEVINFO_DATA()
            info.cbSize = ctypes.sizeof(info)
            if not s.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), buf, need.value, None, ctypes.byref(info)):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if _device_number(path) == devnum:
                return int(info.DevInst)
    finally:
        s.SetupDiDestroyDeviceInfoList(hdev)


def _is_removable_node(inst: int) -> bool:
    c = _libs()[2]
    val, size, kind = wintypes.ULONG(0), wintypes.ULONG(4), wintypes.ULONG(0)
    if c.CM_Get_DevNode_Registry_PropertyW(inst, CM_DRP_CAPABILITIES, ctypes.byref(kind), ctypes.byref(val),
                                           ctypes.byref(size), 0) != CR_SUCCESS:
        return False
    return bool(val.value & CM_DEVCAP_REMOVABLE)


def _parent(inst: int) -> int | None:
    c = _libs()[2]
    parent = wintypes.DWORD(0)
    return int(parent.value) if c.CM_Get_Parent(ctypes.byref(parent), inst, 0) == CR_SUCCESS else None


def _node_id(inst: int) -> str:
    """The device instance id (for example the USB composite interface "...&MI_00"), "" when it cannot be read."""
    c = _libs()[2]
    buf = ctypes.create_unicode_buffer(512)
    return buf.value if c.CM_Get_Device_IDW(inst, buf, 512, 0) == CR_SUCCESS else ""


def _node_strings(inst: int, prop: int) -> list[str]:
    """A string / multi-string registry property of a device node (empty list when it cannot be read)."""
    c = _libs()[2]
    buf = ctypes.create_unicode_buffer(1024)
    size, kind = wintypes.ULONG(2048), wintypes.ULONG(0)
    if c.CM_Get_DevNode_Registry_PropertyW(inst, prop, ctypes.byref(kind), buf, ctypes.byref(size), 0) != CR_SUCCESS:
        return []
    return [x for x in buf[:size.value // 2].split(chr(0)) if x]


def _node_service(inst: int) -> str:
    return (_node_strings(inst, CM_DRP_SERVICE) or [""])[0]


def _node_compatible_ids(inst: int) -> list[str]:
    return _node_strings(inst, CM_DRP_COMPATIBLEIDS)


def _is_bus_node(inst: int) -> bool:
    """A USB hub, a USB host controller or a PCI device: ejecting one would take every device behind it along."""
    if _node_id(inst).upper().startswith("PCI\\"):
        return True
    if _node_service(inst).lower() in HUB_SERVICES:
        return True
    return any(x.upper().startswith(CLASS_HUB) for x in _node_compatible_ids(inst))


def _eject_candidates(devinst: int) -> list[int]:
    """The device nodes Windows may be asked to eject, in order: the disk's own node (when it is removable) and the
    nearest removable ancestor. The walk is bounded: the disk, its parent, and the grandparent only when the parent
    is a USB interface of a composite device ("&MI_" in its id); it stops at a hub, host controller or PCI node
    without taking it. Nothing is returned when no node qualifies."""
    out, inst, depth = [], devinst, 0
    while True:
        if depth > 0 and _is_bus_node(inst):
            break
        if _is_removable_node(inst):
            out.append(inst)
            if depth > 0:
                break                      # the nearest removable ancestor: never anything above it
        if depth >= MAX_DEPTH or (depth == 1 and "&MI_" not in _node_id(inst).upper()):
            break
        inst = _parent(inst)
        if inst is None:
            break
        depth += 1
    return out


def _request_eject(inst: int) -> tuple[int, str]:
    """CM_Request_Device_EjectW: (CONFIGRET, the veto name Windows gives when something refuses)."""
    c = _libs()[2]
    veto_type = wintypes.ULONG(0)
    name = ctypes.create_unicode_buffer(260)
    cr = int(c.CM_Request_Device_EjectW(inst, ctypes.byref(veto_type), name, 260, 0))
    return cr, name.value


def _lock_error_state(err: int) -> str:
    if err == ERROR_ACCESS_DENIED:
        return DENIED
    if err in (ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION, ERROR_BUSY):
        return IN_USE
    return FAILED


def eject_volume(root: str, attempts: int = 3, pause: float = 0.7) -> EjectResult:
    """Flush, lock + dismount when possible, then ask Windows to eject the device that holds `root` (see the top)."""
    if sys.platform != "win32":
        return EjectResult(FAILED)
    letter = drive_letter(root)
    if not letter:
        return EjectResult(FAILED)
    try:
        devnum = _device_number(f"\\\\.\\{letter}")          # before the volume is dismounted
        dismounted, lock_err = _flush_and_dismount(letter, attempts, pause)
        devinst = _find_disk_devinst(devnum) if devnum is not None else None
        denied = False
        for node in (_eject_candidates(devinst) if devinst is not None else []):
            cr, veto = _request_eject(node)
            if cr == CR_SUCCESS:
                return EjectResult(EJECTED)
            if cr == CR_REMOVE_VETOED:
                return EjectResult(IN_USE, veto)         # another program (or Windows) refuses: report it
            if cr == CR_ACCESS_DENIED:
                denied = True
                break
        if dismounted:
            return EjectResult(WRITTEN)                  # flushed and dismounted, but still plugged in as far as Windows knows
        if denied:
            return EjectResult(DENIED)
        return EjectResult(_lock_error_state(lock_err))
    except (OSError, AttributeError, ctypes.ArgumentError):
        return EjectResult(FAILED)
