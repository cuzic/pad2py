"""Windows の資格情報マネージャーの部品(pywin32)。"""

from typing import TypedDict

import pywintypes
import win32cred


class _Credential(TypedDict):  # CredRead の辞書のうち、生成コードが読む項目
    UserName: str
    CredentialBlob: bytes


# 戻り値の型は 1 ファイルの出力では読まない(文字列の注釈。_Credential を埋めない)
def _win32_cred_read(target_name: str, cred_type: int) -> "_Credential | None":
    try:
        return win32cred.CredRead(Type=cred_type, TargetName=target_name)
    except pywintypes.error as e:
        if e.winerror == 1168:
            return None
        raise


# 公開の名前(生成コードは `from pad2py_runtime import credentials` で `credentials.<名前>` と使う)
Credential = _Credential
win32_cred_read = _win32_cred_read
