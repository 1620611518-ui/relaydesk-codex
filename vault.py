"""Windows Credential Manager. No file, command-line or environment fallback."""
import ctypes as c
from ctypes import wintypes as w

TARGET = 'Codex-DeepSeek/local-team-v1'
GENERIC, LOCAL_MACHINE, NOT_FOUND = 1, 2, 1168

class Credential(c.Structure):
    _fields_ = [('Flags',w.DWORD),('Type',w.DWORD),('TargetName',w.LPWSTR),
                ('Comment',w.LPWSTR),('LastWritten',w.FILETIME),
                ('CredentialBlobSize',w.DWORD),('CredentialBlob',c.c_void_p),
                ('Persist',w.DWORD),('AttributeCount',w.DWORD),
                ('Attributes',c.c_void_p),('TargetAlias',w.LPWSTR),('UserName',w.LPWSTR)]

P = c.POINTER(Credential)
lib = c.WinDLL('Advapi32.dll', use_last_error=True)
lib.CredWriteW.argtypes = [P,w.DWORD]
lib.CredReadW.argtypes = [w.LPCWSTR,w.DWORD,w.DWORD,c.POINTER(P)]
lib.CredFree.argtypes = [c.c_void_p]
lib.CredFree.restype = None
lib.CredDeleteW.argtypes = [w.LPCWSTR,w.DWORD,w.DWORD]

def save(key):
    buf = c.create_string_buffer(key.encode('ascii'))
    item = Credential(Type=GENERIC, TargetName=TARGET, UserName='DeepSeek API',
                      Persist=LOCAL_MACHINE, CredentialBlobSize=len(buf)-1,
                      CredentialBlob=c.addressof(buf))
    try:
        if not lib.CredWriteW(c.byref(item),0):
            raise c.WinError(c.get_last_error())
    finally:
        c.memset(buf,0,len(buf))

def read(status_only=False):
    ptr = P()
    if not lib.CredReadW(TARGET,GENERIC,0,c.byref(ptr)):
        err = c.get_last_error()
        if err == NOT_FOUND:
            return None
        raise c.WinError(err)
    try:
        if status_only:
            return True
        item = ptr.contents
        return c.string_at(item.CredentialBlob,item.CredentialBlobSize).decode('ascii')
    finally:
        lib.CredFree(ptr)

def forget():
    if not lib.CredDeleteW(TARGET,GENERIC,0):
        err = c.get_last_error()
        if err != NOT_FOUND:
            raise c.WinError(err)
