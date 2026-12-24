"""Runs the web app over HTTPS, with a certificate that is created on first use."""
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile

from werkzeug.serving import ThreadedWSGIServer

VALID_DAYS = 825
WARN_DAYS = 30
CONNECT_TIMEOUT = 10    # seconds a client has to set up the encrypted connection


class _TLSSocket(ssl.SSLSocket):
    """Reports a client that went away the way plain sockets do, which werkzeug handles quietly."""

    def sendall(self, data, flags=0):
        try:
            return super().sendall(data, flags)
        except ssl.SSLError as e:
            raise ConnectionAbortedError("client disconnected") from e

    def recv_into(self, buffer, nbytes=None, flags=0):
        try:
            return super().recv_into(buffer, nbytes, flags)
        except ssl.SSLError as e:
            raise ConnectionAbortedError("client disconnected") from e


def _create_certificate(cert_file: str, key_file: str) -> None:
    # Made for names and not for the IP address, because DHCP can change that
    host = socket.gethostname()
    config = f"""[req]
prompt = no
distinguished_name = name
x509_extensions = ext
[name]
CN = {host}.local
[ext]
subjectAltName = DNS:{host}.local, DNS:{host}, DNS:localhost
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
"""
    folder = os.path.dirname(key_file)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="cert-", dir=folder)      # only this user can open it
    try:
        paths = [os.path.join(tmp, n) for n in ("openssl.cnf", "key.pem", "cert.pem")]
        with open(paths[0], "w") as f:
            f.write(config)
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc", "-sha256",
             "-days", str(VALID_DAYS), "-config", paths[0], "-keyout", paths[1], "-out", paths[2]],
            check=True, capture_output=True, text=True)
        os.chmod(paths[1], 0o600)
        os.replace(paths[1], key_file)
        os.replace(paths[2], cert_file)
    finally:
        shutil.rmtree(tmp)


def ensure_certificate(cert_file: str, key_file: str) -> ssl.SSLContext:
    """Load the certificate, creating it if there is none. Exits if it can't be used."""
    have = [os.path.exists(f) for f in (cert_file, key_file)]
    if have == [False, False]:
        try:
            _create_certificate(cert_file, key_file)
        except subprocess.CalledProcessError as e:
            raise SystemExit(f"Could not create an HTTPS certificate:\n{e.stderr}")
        except OSError as e:
            raise SystemExit(f"Could not create an HTTPS certificate: {e}")
        print(f"Created an HTTPS certificate: {cert_file}")
    elif not all(have):
        missing, found = (cert_file, key_file) if have[1] else (key_file, cert_file)
        raise SystemExit(f"{missing} is missing, but {found} exists. Restore the missing file, "
                         "or move the other one away to create a new certificate.")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.sslsocket_class = _TLSSocket
    try:
        context.load_cert_chain(cert_file, key_file, password="")
    except (OSError, ValueError) as e:      # includes ssl.SSLError
        raise SystemExit(f"Could not use the HTTPS certificate {cert_file} with the key {key_file}: {e}")

    def openssl(*args):
        return subprocess.run(["openssl", "x509", "-in", cert_file, "-noout", *args], capture_output=True, text=True)
    print(openssl("-fingerprint", "-sha256", "-enddate").stdout.strip()
          .replace("sha256 Fingerprint=", "HTTPS certificate SHA-256 fingerprint: ")
          .replace("notAfter=", "HTTPS certificate valid until: "))
    if openssl("-checkend", str(WARN_DAYS * 86400)).returncode != 0:
        print(f"WARNING: the HTTPS certificate has expired or will within {WARN_DAYS} days. To create a new one, "
              f"move {cert_file} and {key_file} away and restart.")
    return context


class _HTTPSServer(ThreadedWSGIServer):
    """Sets up encryption in each connection's own thread.

    Werkzeug's own ssl_context option does it in the main thread, where one client
    that connects and sends nothing blocks everyone else.
    """

    def __init__(self, host, port, app, context):
        super().__init__(host, port, app)
        self.ssl_context = context      # so that requests are marked as https

    def finish_request(self, request, client_address):
        try:
            request.settimeout(CONNECT_TIMEOUT)
            first = request.recv(1, socket.MSG_PEEK)
            if not first:
                return
            if first != b"\x16":        # every TLS connection starts with this byte
                self._redirect(request)
                return
            connection = self.ssl_context.wrap_socket(request, server_side=True)
        except OSError:
            return      # normal while a browser is showing its certificate warning
        try:
            connection.settimeout(None)
            super().finish_request(connection, client_address)
        finally:
            self.shutdown_request(connection)

    @staticmethod
    def _redirect(request):
        """Answer a plain http:// request with the https:// address."""
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 16384:
            data = request.recv(4096)
            if not data:
                break
            head += data
        target = re.match(rb"[A-Z]+ (/[!-~]*) HTTP/1\.[01]\r\n", head)
        host = re.search(rb"\r\nHost:[ \t]*([A-Za-z0-9.:\[\]-]+)[ \t]*\r\n", head, re.IGNORECASE)
        if target and host:
            # Temporary, so that browsers don't remember it
            status = b"307 Temporary Redirect\r\nLocation: https://" + host.group(1) + target.group(1)
        else:
            status = b"400 Bad Request"
        request.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")


def run_https(app, host: str, port: int, context: ssl.SSLContext) -> None:
    server = _HTTPSServer(host, port, app, context)
    print(f"Running on https://{socket.gethostname()}.local:{server.port} (press Ctrl+C to quit)", flush=True)
    server.serve_forever()
