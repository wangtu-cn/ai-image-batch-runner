"""System credential storage, adapted from Xingtu dyops for a separate image namespace."""
import ctypes
from ctypes import wintypes
import subprocess
import os
import sys

PRODUCT_NAME = "Xingtu Images"
ORIGIN = "https://www.xingtudeep.cloud"
STORE_ERROR = "系统凭据库不可用。请解锁本机凭据库后继续，不要把密钥发到对话。"
GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD), ("type", wintypes.DWORD), ("target", wintypes.LPWSTR),
        ("comment", wintypes.LPWSTR), ("last_written", wintypes.FILETIME),
        ("size", wintypes.DWORD), ("blob", ctypes.POINTER(ctypes.c_ubyte)),
        ("persist", wintypes.DWORD), ("count", wintypes.DWORD), ("attributes", wintypes.LPVOID),
        ("alias", wintypes.LPWSTR), ("username", wintypes.LPWSTR),
    ]


def library():
    dll = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    pointer = ctypes.POINTER(Credential)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pointer)]
    dll.CredWriteW.argtypes = [pointer, wintypes.DWORD]
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredFree.argtypes = [wintypes.LPVOID]
    dll.CredFree.restype = None
    return dll


def read(service):
    dll = library()
    record = ctypes.POINTER(Credential)()
    if not dll.CredReadW(service + "/" + ORIGIN, GENERIC, 0, ctypes.byref(record)):
        if ctypes.get_last_error() == NOT_FOUND:
            return ""
        raise RuntimeError(STORE_ERROR)
    try:
        secret = ctypes.string_at(record.contents.blob, record.contents.size)
        return secret.decode("utf-8").strip()
    except UnicodeError:
        raise RuntimeError(STORE_ERROR) from None
    finally:
        dll.CredFree(record)


def store(secret, service):
    raw = secret.encode("utf-8")
    if len(raw) > 2560:
        raise ValueError("provider key exceeds the credential store length limit")
    buffer = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    record = Credential(type=GENERIC, target=service + "/" + ORIGIN, size=len(raw), blob=buffer, persist=LOCAL_MACHINE,
                        username=PRODUCT_NAME)
    if not library().CredWriteW(ctypes.byref(record), 0):
        raise RuntimeError(STORE_ERROR)


def clear(service):
    if not library().CredDeleteW(service + "/" + ORIGIN, GENERIC, 0) and ctypes.get_last_error() != NOT_FOUND:
        raise RuntimeError(STORE_ERROR)


def mac_access(service, origin, action, secret=None):
    c = ctypes
    security = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    foundation = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ptr, size = c.c_void_p, c.c_uint32
    service, account = service.encode(), origin.encode()
    identity = (None, len(service), service, len(account), account)
    common = [ptr, size, c.c_char_p, size, c.c_char_p]
    find = security.SecKeychainFindGenericPassword
    find.argtypes = common + [c.POINTER(size), c.POINTER(ptr), c.POINTER(ptr)]
    security.SecKeychainAddGenericPassword.argtypes = common + [size, c.c_char_p, ptr]
    security.SecKeychainItemModifyAttributesAndData.argtypes = [ptr, ptr, size, c.c_char_p]
    security.SecKeychainItemDelete.argtypes = [ptr]
    security.SecKeychainItemFreeContent.argtypes = [ptr, ptr]
    foundation.CFRelease.argtypes = [ptr]
    foundation.CFRelease.restype = None
    item, buf, length = ptr(), ptr(), size()
    reading = action == "read"
    code = find(*identity, c.byref(length) if reading else None,
                c.byref(buf) if reading else None, c.byref(item))
    try:
        if code == -25300:  # errSecItemNotFound
            if action != "set":
                return ""
            raw = secret.encode()
            code = security.SecKeychainAddGenericPassword(*identity, len(raw), raw, None)
        elif code == 0:
            if action == "clear":
                code = security.SecKeychainItemDelete(item)
            elif action == "set":
                raw = secret.encode()
                code = security.SecKeychainItemModifyAttributesAndData(item, None, len(raw), raw)
            elif reading and buf.value:
                try:
                    return c.string_at(buf, length.value).decode("utf-8").strip()
                except UnicodeError:
                    raise RuntimeError(STORE_ERROR) from None
        if code:
            raise RuntimeError(STORE_ERROR)
        return ""
    finally:
        if buf.value:
            security.SecKeychainItemFreeContent(None, buf)
        if item.value:
            foundation.CFRelease(item)


def access(model, action, secret=None):
    origin = ORIGIN
    target = PRODUCT_NAME + "/" + model
    if sys.platform == "darwin":
        return mac_access(target, origin, action, secret)
    if os.name == "nt":
        if action == "read":
            return read(target)
        if action == "clear":
            return clear(target)
        return store(secret, target)
    # Linux desktops with Secret Service. Never use a file or argv as a fallback.
    command = {"set": ["store", "--label=" + PRODUCT_NAME], "read": ["lookup"], "clear": ["clear"]}[action]
    try:
        result = subprocess.run(["/usr/bin/secret-tool", *command, "service", target, "origin", origin],
                                input=(secret or "").encode(), capture_output=True, timeout=10)
    except FileNotFoundError:
        raise RuntimeError("需要系统密钥环和 secret-tool 才能在 Linux 上保存授权。") from None
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError(STORE_ERROR) from None
    if action == "read" and result.returncode == 1 and not result.stderr.strip():
        return ""
    if result.returncode != 0:
        raise RuntimeError(STORE_ERROR)
    if action == "read":
        try:
            return result.stdout.decode().strip()
        except UnicodeError:
            raise RuntimeError(STORE_ERROR) from None
