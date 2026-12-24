"""Windows の資格情報マネージャーの部品(pywin32)。"""

import pywintypes
import win32cred


def _win32_cred_read(target_name: str, cred_type: int):
    try:
        return win32cred.CredRead(Type=cred_type, TargetName=target_name)
    except pywintypes.error as e:
        if e.winerror == 1168:
            return None
        raise


# 公開の名前(生成コードは `from pad2py_runtime import credentials` で `credentials.<名前>` と使う)
win32_cred_read = _win32_cred_read
