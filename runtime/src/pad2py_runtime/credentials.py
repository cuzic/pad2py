"""Windows の資格情報マネージャーの部品(pywin32)。"""

import pywintypes
import win32cred


def _win32_cred_read(target_name, cred_type):
    try:
        return win32cred.CredRead(Type=cred_type, TargetName=target_name)
    except pywintypes.error as e:
        if e.winerror == 1168:
            return None
        raise
