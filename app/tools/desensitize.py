"""脱敏：买卖家的姓名、电话、地址、邮箱。放在接口层，模型看到的本来就是脱敏数据。"""
from __future__ import annotations

import re
from typing import Any

PHONE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
EMAIL = re.compile(r"([A-Za-z0-9])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")

PHONE_KEYS = {"phone", "mobile", "receiver_phone", "buyer_phone", "seller_phone"}
EMAIL_KEYS = {"email", "buyer_email", "seller_email"}
NAME_KEYS = {"name", "receiver_name", "buyer_name", "seller_name"}
ADDR_KEYS = {"address", "receiver_address", "buyer_address", "seller_address"}


def mask_text(s: str) -> str:
    s = PHONE.sub(r"\1****\2", s)
    return EMAIL.sub(r"\1***@\2", s)


def mask_name(v: str) -> str:
    return v if not v else v[0] + "*" * (len(v) - 1)


def mask_addr(v: str) -> str:
    return v if not v else (v[:6] + "***" if len(v) > 6 else v[:2] + "***")


def desensitize(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, str) and k in PHONE_KEYS:
                out[k] = PHONE.sub(r"\1****\2", v)
            elif isinstance(v, str) and k in EMAIL_KEYS:
                out[k] = EMAIL.sub(r"\1***@\2", v)
            elif isinstance(v, str) and k in NAME_KEYS:
                out[k] = mask_name(v)
            elif isinstance(v, str) and k in ADDR_KEYS:
                out[k] = mask_addr(v)
            else:
                out[k] = desensitize(v)
        return out
    if isinstance(obj, list):
        return [desensitize(x) for x in obj]
    if isinstance(obj, str):
        return mask_text(obj)
    return obj
