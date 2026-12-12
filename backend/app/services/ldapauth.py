"""Active Directory / LDAP sign-in.

Users type their domain username and password into the normal login form. The
server verifies them with an LDAP bind against the domain controller, reads the
display name, e-mail, employee number and group memberships, maps groups to an
application role (``JPMS_LDAP_GROUP_MAP``) and creates / updates the local user
record. No domain password is ever stored. A disabled or locked AD account
cannot bind, so it cannot sign in.

Requires the pure-Python ``ldap3`` package. Prefer ``ldaps://`` (or StartTLS):
a plain ``ldap://`` bind sends the password unencrypted.
"""
from __future__ import annotations

import json
import logging
import ssl
from dataclasses import dataclass, field

from ..config import settings
from ..security import ROLE_RANK

log = logging.getLogger("jpms.ldap")

# Overridable in tests (ldap3's in-memory MOCK_SYNC strategy).
CLIENT_STRATEGY: str | None = None


class LdapUnavailable(Exception):
    """The directory could not be reached / is misconfigured (not a wrong password)."""


@dataclass
class DirectoryUser:
    username: str
    full_name: str = ""
    email: str = ""
    employee_no: str = ""
    external_id: str = ""
    groups: list[str] = field(default_factory=list)
    role: str = "employee"


def enabled() -> bool:
    return bool(settings.ldap_url and (settings.ldap_base_dn or settings.ldap_domain))


def _ldap3():
    try:
        import ldap3
    except ImportError as exc:  # pragma: no cover
        raise LdapUnavailable("The 'ldap3' package is not installed") from exc
    return ldap3


def _server(ldap3, url: str):
    tls = None
    if url.lower().startswith("ldaps://") or settings.ldap_start_tls:
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED if settings.ldap_tls_verify else ssl.CERT_NONE,
                        ca_certs_file=settings.ldap_ca_file or None)
    host = url.split("://", 1)[-1]
    return ldap3.Server(host, use_ssl=url.lower().startswith("ldaps://"), tls=tls, get_info=ldap3.NONE,
                        connect_timeout=settings.ldap_timeout)


def _connect(ldap3, user: str, password: str):
    """Open + bind a connection; returns None when the credentials are refused, raises LdapUnavailable on infrastructure errors."""
    last_error: Exception | None = None
    for url in [u.strip() for u in settings.ldap_url.split(",") if u.strip()]:
        try:
            server = _SERVERS.get(url) if CLIENT_STRATEGY else _server(ldap3, url)
            kwargs = {"client_strategy": CLIENT_STRATEGY} if CLIENT_STRATEGY else {"receive_timeout": settings.ldap_timeout}
            conn = ldap3.Connection(server, user=user, password=password, authentication=ldap3.SIMPLE, raise_exceptions=False, **kwargs)
            if settings.ldap_start_tls and not url.lower().startswith("ldaps://") and not CLIENT_STRATEGY:
                conn.open()
                conn.start_tls()
            if conn.bind():
                return conn
            result = conn.result or {}
            if result.get("description") in ("invalidCredentials", "unwillingToPerform", "insufficientAccessRights", "authMethodNotSupported") \
                    or result.get("result") in (49,):
                return None
            last_error = LdapUnavailable(f"bind failed: {result.get('description') or result}")
        except Exception as exc:  # network, TLS, DNS...
            last_error = exc
            log.warning("LDAP server %s unreachable: %s", url, exc)
    raise LdapUnavailable(str(last_error) if last_error else "no LDAP server configured")


_SERVERS: dict = {}  # tests register ldap3 mock servers here, keyed by URL


def _principal(username: str) -> str:
    """The name to bind with when no service account is configured."""
    if "@" in username or "\\" in username or "=" in username or not settings.ldap_domain:
        return username
    return f"{username}@{settings.ldap_domain}"


def _first(value) -> str:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value or "").strip()


def _group_cn(dn: str) -> str:
    first = dn.split(",", 1)[0]
    return first.split("=", 1)[1] if "=" in first else dn


def role_for(groups: list[str]) -> str | None:
    """Highest role granted by the user's groups; the default role if none matches; None = refuse."""
    mapping = {k.strip().lower(): v for k, v in json.loads(settings.ldap_group_map or "{}").items()}
    best = None
    for dn in groups:
        for key in (dn.lower(), _group_cn(dn).lower()):
            role = mapping.get(key)
            if role in ROLE_RANK and (best is None or ROLE_RANK[role] > ROLE_RANK[best]):
                best = role
    if best:
        return best
    default = (settings.ldap_default_role or "employee").strip().lower()
    return None if default in ("none", "deny", "") else (default if default in ROLE_RANK else "employee")


def diagnose(username: str = "") -> dict:
    """For the admin 'Test directory' button: connect with the service account and, optionally, show what a
    user would get (groups -> role) without needing their password."""
    if not enabled():
        return {"ok": False, "message": "LDAP is not configured (set JPMS_LDAP_URL and JPMS_LDAP_BASE_DN / JPMS_LDAP_DOMAIN)."}
    if not settings.ldap_bind_dn:
        return {"ok": False, "message": "No service account configured (JPMS_LDAP_BIND_DN). Sign-in works by binding as the user, "
                                         "but group lookup tests need a read-only service account."}
    try:
        ldap3 = _ldap3()
        from ldap3.utils.conv import escape_filter_chars

        conn = _connect(ldap3, settings.ldap_bind_dn, settings.ldap_bind_password)
        if conn is None:
            return {"ok": False, "message": "The directory refused the service account credentials."}
        try:
            result = {"ok": True, "message": "Connected and signed in with the service account."}
            if username:
                bare = username.split("\\", 1)[-1].split("@", 1)[0]
                flt = settings.ldap_user_filter.replace("{username}", escape_filter_chars(username)).replace("{bare}", escape_filter_chars(bare))
                if conn.search(settings.ldap_base_dn, flt, attributes=["displayName", "mail", "memberOf", "sAMAccountName"], size_limit=2) and len(conn.entries) == 1:
                    e = conn.entries[0]
                    groups = [str(g) for g in (e["memberOf"].values if "memberOf" in e.entry_attributes else [])]
                    result["user"] = {"dn": str(e.entry_dn), "name": _first(e["displayName"].value) if "displayName" in e.entry_attributes else "",
                                      "groups": groups, "role": role_for(groups) or "no access"}
                    result["message"] += f" Found {username}: role would be {result['user']['role']}."
                else:
                    result["message"] += f" No unique user '{username}' found under {settings.ldap_base_dn}."
            return result
        finally:
            conn.unbind()
    except LdapUnavailable as exc:
        return {"ok": False, "message": f"Cannot reach the directory: {exc}"}


def authenticate(username: str, password: str) -> DirectoryUser | None:
    """Verify domain credentials. Returns the directory user, or None for a wrong password / unknown user /
    user without access. Raises LdapUnavailable when the directory cannot be reached."""
    username = (username or "").strip()
    if not enabled() or not username or not password:  # an empty password would be an anonymous bind = "success"
        return None
    ldap3 = _ldap3()
    from ldap3.utils.conv import escape_filter_chars

    attrs = list(dict.fromkeys(["distinguishedName", "displayName", "cn", "mail", "memberOf", "sAMAccountName", "userPrincipalName", settings.ldap_employee_attr, settings.ldap_id_attr]))
    bare = username.split("\\", 1)[-1].split("@", 1)[0]
    search_filter = settings.ldap_user_filter.replace("{username}", escape_filter_chars(username)).replace("{bare}", escape_filter_chars(bare))
    base = settings.ldap_base_dn
    conns = []
    try:
        if settings.ldap_bind_dn:
            service = _connect(ldap3, settings.ldap_bind_dn, settings.ldap_bind_password)
            if service is None:
                raise LdapUnavailable("The LDAP service account was refused - check JPMS_LDAP_BIND_DN / JPMS_LDAP_BIND_PASSWORD")
            conns.append(service)
            found = service.search(base, search_filter, attributes=attrs, size_limit=2)
            entries = service.entries if found else []
            if len(entries) != 1:
                return None  # unknown (or ambiguous) user
            entry = entries[0]
            user_dn = str(entry.entry_dn)
            checker = _connect(ldap3, user_dn, password)
            if checker is None:
                return None
            conns.append(checker)
            reader = service
        else:
            checker = _connect(ldap3, _principal(username), password)
            if checker is None:
                return None
            conns.append(checker)
            found = checker.search(base, search_filter, attributes=attrs, size_limit=2)
            entries = checker.entries if found else []
            if len(entries) != 1:
                return None
            entry = entries[0]
            user_dn = str(entry.entry_dn)
            reader = checker

        def attr(name: str) -> str:
            return _first(entry[name].value) if name in entry.entry_attributes else ""

        groups = [str(g) for g in (entry["memberOf"].values if "memberOf" in entry.entry_attributes else [])]
        if settings.ldap_nested_groups:
            nested_filter = f"(&(objectClass=group)(member:1.2.840.113556.1.4.1941:={escape_filter_chars(user_dn)}))"
            if reader.search(base, nested_filter, attributes=["distinguishedName"]):
                groups = list(dict.fromkeys([*groups, *[str(e.entry_dn) for e in reader.entries]]))
        role = role_for(groups)
        if role is None:
            log.info("LDAP user %s authenticated but is in no mapped group and the default role is 'none'", username)
            return None
        login = attr("sAMAccountName") or bare
        return DirectoryUser(username=login, full_name=attr("displayName") or attr("cn") or login, email=attr("mail"),
                             employee_no=attr(settings.ldap_employee_attr), external_id=attr(settings.ldap_id_attr) or "", groups=groups, role=role)
    finally:
        for c in conns:
            try:
                c.unbind()
            except Exception:  # pragma: no cover
                pass
