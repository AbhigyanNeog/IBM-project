"""
SSL Certificate Management Utility for Module 1.

Generates and maintains self-signed X.509 v3 certificates with full
Subject Alternative Name (SAN) support for local LAN IP addresses,
enabling mobile browsers (Android Chrome, iOS Safari) to grant
camera permissions via getUserMedia() over HTTPS.
"""

from __future__ import annotations

import datetime
import ipaddress
import logging
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

logger = logging.getLogger("module1.ssl_cert")

DEFAULT_CERTS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "certs"


def get_all_lan_ips() -> List[str]:
    """Discovers all possible LAN IPv4 addresses on this machine."""
    ips = set()
    # 1. Environment variables
    for env_k in ["HOST_LAN_IP", "HOST_IP", "LAN_IP"]:
        val = os.environ.get(env_k)
        if val and val.strip():
            ips.add(val.strip())

    # 2. UDP socket probe
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        detected = s.getsockname()[0]
        s.close()
        if not (detected.startswith("172.17.") or detected.startswith("172.18.")):
            ips.add(detected)
    except Exception:
        pass

    # 3. Known project default
    ips.add("172.16.214.161")
    ips.add("127.0.0.1")
    return sorted(list(ips))


def check_cert_validity(cert_path: Path, required_ip: str) -> bool:
    """Checks if an existing certificate is valid and includes required_ip in its SAN."""
    if not cert_path.exists():
        return False
    try:
        from cryptography import x509
        cert_bytes = cert_path.read_bytes()
        cert = x509.load_pem_x509_certificate(cert_bytes)

        # Check expiration (give 7 days buffer)
        now = datetime.datetime.now(datetime.timezone.utc)
        if cert.not_valid_after_utc < now + datetime.timedelta(days=7):
            logger.info("Certificate at %s is near expiration; will regenerate.", cert_path)
            return False

        # Check SAN
        try:
            san_ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
            san_ips = [str(ip) for ip in san_ext.value.get_values_for_type(x509.IPAddress)]
            if required_ip in san_ips:
                return True
            logger.info("Certificate missing IP %s in SAN (%s); will regenerate.", required_ip, san_ips)
            return False
        except x509.ExtensionNotFound:
            logger.info("Certificate has no SAN extension; will regenerate.")
            return False
    except ImportError:
        # Fallback to openssl CLI inspection if cryptography is not installed
        openssl_bin = shutil.which("openssl") or r"C:\msys64\ucrt64\bin\openssl.exe"
        if openssl_bin and Path(openssl_bin).exists():
            try:
                res = subprocess.run(
                    [str(openssl_bin), "x509", "-in", str(cert_path), "-noout", "-text"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0 and f"IP Address:{required_ip}" in res.stdout:
                    return True
            except Exception:
                pass
        return False
    except Exception as exc:
        logger.warning("Could not parse existing certificate (%s); will regenerate: %s", cert_path, exc)
        return False


def generate_cert_cryptography(
    cert_path: Path,
    key_path: Path,
    ip_addresses: List[str],
    dns_names: Optional[List[str]] = None,
) -> bool:
    """Generates RSA private key and self-signed X.509 v3 cert using pure Python cryptography."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        logger.info("Generating 2048-bit RSA key and self-signed X.509 v3 certificate via cryptography...")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        primary_ip = ip_addresses[0] if ip_addresses else "172.16.214.161"
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, primary_ip),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NEXORA Surveillance Platform"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Module 1 Trusted Acquisition"),
        ])

        # SAN list
        san_items: List[x509.GeneralName] = []
        for ip_str in ip_addresses:
            try:
                san_items.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
            except ValueError:
                pass

        all_dns = set(dns_names or [])
        all_dns.update(["localhost", "module1", primary_ip])
        for dns_str in all_dns:
            san_items.append(x509.DNSName(dns_str))

        now = datetime.datetime.now(datetime.timezone.utc)
        # Chrome requires max validity <= 825 days for SSL certificates
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(san_items), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.ExtendedKeyUsage([
                    ExtendedKeyUsageOID.SERVER_AUTH,
                    ExtendedKeyUsageOID.CLIENT_AUTH,
                ]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )

        cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        key_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )

        cert_path.parent.mkdir(parents=True, exist_ok=True)
        key_path.parent.mkdir(parents=True, exist_ok=True)

        cert_path.write_bytes(cert_pem)
        key_path.write_bytes(key_pem)
        logger.info("Successfully generated SAN certificate at %s", cert_path)
        return True
    except Exception as exc:
        logger.error("Failed to generate certificate via cryptography: %s", exc)
        return False


def generate_cert_openssl(
    cert_path: Path,
    key_path: Path,
    ip_addresses: List[str],
    dns_names: Optional[List[str]] = None,
) -> bool:
    """Generates self-signed certificate using OpenSSL CLI with temporary SAN config."""
    openssl_bin = shutil.which("openssl") or r"C:\msys64\ucrt64\bin\openssl.exe"
    if not Path(openssl_bin).exists():
        logger.error("OpenSSL binary not found on system.")
        return False

    primary_ip = ip_addresses[0] if ip_addresses else "172.16.214.161"
    config_path = cert_path.parent / "temp_openssl.cnf"
    config_path.parent.mkdir(parents=True, exist_ok=True)

    alt_names_lines = []
    ip_idx = 1
    for ip_str in ip_addresses:
        alt_names_lines.append(f"IP.{ip_idx} = {ip_str}")
        ip_idx += 1

    dns_idx = 1
    all_dns = set(dns_names or [])
    all_dns.update(["localhost", "module1", primary_ip])
    for d in all_dns:
        alt_names_lines.append(f"DNS.{dns_idx} = {d}")
        dns_idx += 1

    alt_names_section = "\n".join(alt_names_lines)
    cnf_content = f"""[req]
distinguished_name = req_distinguished_name
x509_extensions = v3_req
prompt = no

[req_distinguished_name]
CN = {primary_ip}
O = NEXORA Surveillance Platform
OU = Module 1 Trusted Acquisition

[v3_req]
keyUsage = keyEncipherment, dataEncipherment, digitalSignature
extendedKeyUsage = serverAuth, clientAuth
subjectAltName = @alt_names

[alt_names]
{alt_names_section}
"""
    config_path.write_text(cnf_content, encoding="utf-8")

    cmd = [
        str(openssl_bin),
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(key_path),
        "-out",
        str(cert_path),
        "-days",
        "825",
        "-config",
        str(config_path),
        "-extensions",
        "v3_req",
    ]

    try:
        res = subprocess.run(cmd, check=True, capture_output=True, text=True)
        config_path.unlink(missing_ok=True)
        logger.info("Successfully generated SAN certificate via OpenSSL CLI: %s", cert_path)
        return True
    except subprocess.CalledProcessError as exc:
        logger.error("OpenSSL generation failed: %s (stderr: %s)", exc, exc.stderr)
        config_path.unlink(missing_ok=True)
        return False


def ensure_ssl_certificates(
    cert_path: Optional[Path | str] = None,
    key_path: Optional[Path | str] = None,
    target_ip: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Ensures that a valid, compliant SSL certificate with SAN entries exists.
    Returns (cert_path_str, key_path_str).
    Raises RuntimeError if generation fails.
    """
    certs_dir = DEFAULT_CERTS_DIR
    certs_dir.mkdir(parents=True, exist_ok=True)

    c_path = Path(cert_path) if cert_path else certs_dir / "cert.pem"
    k_path = Path(key_path) if key_path else certs_dir / "key.pem"

    lan_ips = get_all_lan_ips()
    primary_ip = target_ip or lan_ips[0]
    if primary_ip not in lan_ips:
        lan_ips.insert(0, primary_ip)

    if check_cert_validity(c_path, primary_ip) and k_path.exists():
        logger.info("Existing SSL certificate verified for %s at %s", primary_ip, c_path)
        return str(c_path.resolve()), str(k_path.resolve())

    # Generate via cryptography or OpenSSL
    success = generate_cert_cryptography(c_path, k_path, lan_ips)
    if not success:
        success = generate_cert_openssl(c_path, k_path, lan_ips)

    if not success or not c_path.exists() or not k_path.exists():
        raise RuntimeError(
            f"Failed to generate SSL certificate with SAN for IP {primary_ip}. "
            "Please check cryptography or openssl availability."
        )

    return str(c_path.resolve()), str(k_path.resolve())
