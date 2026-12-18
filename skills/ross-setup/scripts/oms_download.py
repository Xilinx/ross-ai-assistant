#!/usr/bin/env python3
#
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
"""Download files (e.g. SFD tars) from AMD OMS the same way the AMD web installer does.

Before you start, create an authentication token with the installer:
    xsetup -b AuthTokenGen
It asks for your AMD account e-mail address and password and writes
~/.Xilinx/wi_authentication_key. The token is valid for 7 days. "~" here is the home folder
xsetup's Java sees, which on Linux and macOS is the one in the password database even when
$HOME points elsewhere; see installer_home().

Flow (same calls as the installer, src/main/java/com/xilinx/installer/...):
  1. Read the token file ({"username", "token", "expiration"}).
  2. POST https://www.xilinx.com/bin/public/webinstall/oauth/validate
     ?xilinxUserId=<user>&oauthToken=<token>  -> {"status": "success", "omsToken": ...}
     (AuthenticatorWithToken / WebServiceHandler.requests)
  3. POST https://amd.entitlenow.com/wi/v1/downloadlink  (OMSHelper.getOMSDownloadLinks)
     {"token": omsToken, "files": [...], "metadata": {"product_version": <--version>, ...}}
     -> {"success": true, "downloads": {"session_id", "urls": [{"filename", "download_link"}]}}
  4. Plain GET of each pre-signed download_link (no auth header).
     Prints the size, MD5 and SHA256 of each file.

Notes:
  - OMS does not serve the .sig/.digests files (error 409). Get them from
    https://download.amd.com/opendownload/installer/<TA>/<file>.sig and .digests
  - No retry or resume. MD5/SHA256 are printed, not checked against anything.
  - Tokens and the signed part (query string) of download links are never printed.

Examples:
  python3 oms_download.py --version 2026.1.1 --links-only <file name>
  python3 oms_download.py --version 2026.1.1 --out <new dir> <file name> [<file name> ...]

Exit status: 0 OK, 1 no token file, token validation or download failed, 2 bad arguments or
OMS refused the request.
"""
import argparse
import datetime
import hashlib
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

# Common Linux CA bundle paths used as a fallback when an embedded Python
# (such as Vivado's RHEL-built Python 3.13 running on Ubuntu/Debian/SUSE)
# has no default CA file or directory.
CA_BUNDLE_FALLBACKS = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian / Ubuntu
    "/etc/pki/tls/certs/ca-bundle.crt",    # RHEL / CentOS / Rocky / Fedora
    "/etc/ssl/ca-bundle.pem",              # openSUSE / SLES
    "/etc/ssl/cert.pem",                   # Alpine / macOS
)

VALIDATE_URL = "https://www.xilinx.com/bin/public/webinstall/oauth/validate"
DOWNLOADLINK_URL = "https://amd.entitlenow.com/wi/v1/downloadlink"
OMS_ERRORS = {
    401: "MissingRequiredToken", 402: "MissingRequiredFilenames", 403: "InvalidToken",
    404: "TimedOutToken", 405: "UnknownXilinxUser", 406: "ExportComplianceDenied",
    407: "WIVersionNotSupported", 408: "FileNotFound (not all requested files found)",
    409: "ProductNotAvailable ([part_number, revision] not in Available state)",
    410: "XilinxUserNotActive",
}


def installer_home():
    """Return the home folder xsetup saves the token under (it writes <home>/.Xilinx/...).

    xsetup is a Java program, and on Linux and macOS Java takes user.home from the password
    database, not from $HOME; the xsetup launcher passes no -Duser.home (checked on the 2026.2
    installer and its JRE 11: with HOME=/tmp/x, user.home is still the real home). An agent
    client, container or test harness that sets its own $HOME must therefore still look in the
    password-database home, or it never finds the token it just signed in for. On Windows Java
    uses the user profile, which expanduser also returns. A user with no password-database entry
    (some containers) falls back to $HOME.
    """
    if os.name == "nt":
        return os.path.expanduser("~")
    import pwd  # Unix only
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


DEFAULT_TOKEN_FILE = os.path.join(installer_home(), ".Xilinx", "wi_authentication_key")


def redact(url):
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}" + ("?<signed query redacted>" if p.query else "")


def _ssl_context(url):
    """Return an SSLContext using a system CA bundle when Python's default CA paths are missing."""
    if not str(url).startswith("https://"):
        return None
    vp = ssl.get_default_verify_paths()
    if vp.cafile or vp.capath:
        return None
    if os.environ.get(vp.openssl_cafile_env) or os.environ.get(vp.openssl_capath_env):
        return None
    for path in CA_BUNDLE_FALLBACKS:
        if os.path.isfile(path):
            return ssl.create_default_context(cafile=path)
    return None


def http(req, timeout=120):
    ctx = _ssl_context(req.full_url if isinstance(req, urllib.request.Request) else req)
    kw = {"context": ctx} if ctx is not None else {}
    try:
        with urllib.request.urlopen(req, timeout=timeout, **kw) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def get_oms_token(token_file):
    """Validate the user's token file with AMD and return the OMS token.

    Exits with status 1 and a one-line [token] or [validate] message when there is no usable
    token, so the caller knows a new sign-in may help. The messages never include the file's
    contents: a JSON error message could quote part of the token.
    """
    try:
        with open(token_file) as f:
            d = json.load(f)
        user, token = d["username"], d["token"]
    except FileNotFoundError:
        sys.exit(f"[token] no token file at {token_file}; sign in for a new token")
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit(f"[token] cannot read a token from {token_file}; sign in for a new token")
    exp = d.get("expiration")
    print(f"[token] user file {token_file}, expiration {exp}")
    q = urllib.parse.urlencode({"xilinxUserId": user, "oauthToken": token})
    code, body = http(urllib.request.Request(f"{VALIDATE_URL}?{q}", method="POST"))
    try:
        j = json.loads(body)
    except ValueError:
        sys.exit(f"[validate] HTTP {code}, non-JSON reply ({len(body)} bytes)")
    if code != 200 or j.get("status") != "success" or not j.get("omsToken"):
        sys.exit(f"[validate] HTTP {code} status={j.get('status')} "
                 f"responseCode={j.get('responseCode')} errorDesc={j.get('errorDesc')}")
    print("[validate] OK, got omsToken")
    return j["omsToken"]


def get_links(oms_token, files, version, platform):
    body = {
        "token": oms_token,
        "files": files,
        "metadata": {
            "product_version": version,
            "install_type": "DownloadOnly",
            "edition": "SFD",
            "products": "SFDDownloadScript",
            "platform": platform,
            "number_parallel": 1,
            "add_ons": [],
            "devices": [],
        },
    }
    req = urllib.request.Request(DOWNLOADLINK_URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    code, txt = http(req)
    print(f"[downloadlink] product_version={version} files={len(files)} -> HTTP {code}")
    try:
        j = json.loads(txt)
    except ValueError:
        sys.exit(f"[downloadlink] non-JSON reply: {txt[:300]!r}")
    if not j.get("success"):
        ec = int(j.get("error_code", 0) or 0)
        print(f"[downloadlink] FAILED error_code={ec} ({OMS_ERRORS.get(ec, '?')}) message={j.get('message')!r}")
        return None
    dl = j["downloads"]
    print(f"[downloadlink] OK session_id={dl.get('session_id')}")
    links = {}
    for u in dl.get("urls", []):
        link = urllib.parse.unquote(u["download_link"], encoding="ISO-8859-1")
        links[u["filename"]] = link
        print(f"   {u['filename']} -> {redact(link)}")
    missing = [f for f in files if f not in links]
    if missing:
        print(f"[downloadlink] no link returned for: {missing}")
    return links


def download(name, link, out_dir):
    dest = os.path.join(out_dir, name)
    md5, sha256, n = hashlib.md5(), hashlib.sha256(), 0
    start = datetime.datetime.now()
    ctx = _ssl_context(link)
    kw = {"context": ctx} if ctx is not None else {}
    with urllib.request.urlopen(link, timeout=300, **kw) as r, open(dest + ".part", "wb") as f:
        print(f"[get] {name} HTTP {r.status} Content-Length={r.headers.get('Content-Length')}")
        while True:
            b = r.read(8 << 20)
            if not b:
                break
            f.write(b)
            md5.update(b)
            sha256.update(b)
            n += len(b)
    os.replace(dest + ".part", dest)
    secs = (datetime.datetime.now() - start).total_seconds() or 1
    print(f"[get] {name} {n} bytes in {secs:.0f}s ({n / secs / 1e6:.1f} MB/s)\n"
          f"      MD5    {md5.hexdigest()}\n      SHA256 {sha256.hexdigest()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+",
                    help="exact file names as uploaded to OMS (as on the download page)")
    ap.add_argument("--version", required=True,
                    help="release the files belong to, sent to OMS as product_version, e.g. 2026.1.1")
    ap.add_argument("--out",
                    help="directory to save the files in; created if missing, files with the same "
                         "name are overwritten. Required unless --links-only")
    ap.add_argument("--links-only", action="store_true",
                    help="only get the download links from OMS and list them; download nothing")
    ap.add_argument("--platform", default="LIN64",
                    help="platform reported to OMS in the request, like the installer does "
                         "(default: %(default)s)")
    ap.add_argument("--token-file", default=DEFAULT_TOKEN_FILE,
                    help="token file created by 'xsetup -b AuthTokenGen' (default: %(default)s, "
                         "under the home xsetup uses even when $HOME is changed)")
    a = ap.parse_args()
    if not a.links_only and not a.out:
        ap.error("--out is required unless --links-only")
    links = get_links(get_oms_token(a.token_file), a.files, a.version, a.platform)
    if links is None:
        sys.exit(2)
    if a.links_only:
        return
    os.makedirs(a.out, exist_ok=True)
    for name, link in links.items():
        download(name, link, a.out)


if __name__ == "__main__":
    main()
