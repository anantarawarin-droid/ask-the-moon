"""Public service-provider contact shown on the site.

PROVIDER_EMAIL is intentionally blank until a business mailbox is ready.
Set that one constant when the new address exists; pages pick it up from here.
"""

from __future__ import annotations

PROVIDER_NAME = "จิดาภา แจ่มจำรูญ"
PROVIDER_PHONE = "0933998992"
PROVIDER_EMAIL = ""  # Add the new business email here when it is ready.


def email() -> str:
    return (PROVIDER_EMAIL or "").strip()


def tel_href() -> str:
    return "tel:" + PROVIDER_PHONE


def contact_html(*, bilingual: bool = True) -> str:
    """Quiet footer block: name and phone. Email is omitted while PROVIDER_EMAIL is blank."""
    name_label = "ผู้ให้บริการ · Provider" if bilingual else "ผู้ให้บริการ"
    phone_label = "โทร · Phone" if bilingual else "โทร"
    bits = [
        f'<p class="foot-provider">{name_label}: {PROVIDER_NAME}</p>',
        f'<p class="foot-provider">{phone_label}: <a href="{tel_href()}">{PROVIDER_PHONE}</a></p>',
    ]
    addr = email()
    if addr:
        email_label = "อีเมล · Email" if bilingual else "อีเมล"
        bits.append(f'<p class="foot-provider">{email_label}: <a href="mailto:{addr}">{addr}</a></p>')
    return "\n    ".join(bits)


def billing_line_en() -> str:
    """Extra billing contact appended after the phone line. Empty while PROVIDER_EMAIL is blank."""
    addr = email()
    return f" You can also email {addr}." if addr else ""


def billing_line_th() -> str:
    """Extra billing contact appended after the phone line. Empty while PROVIDER_EMAIL is blank."""
    addr = email()
    return f" หรือส่งอีเมลถึง {addr}" if addr else ""
