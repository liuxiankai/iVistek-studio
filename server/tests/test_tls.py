import ipaddress
from datetime import UTC, datetime, timedelta

import grpc
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from ivistek_contracts.v1 import health_pb2 as messages
from ivistek_contracts.v1 import health_pb2_grpc as protocol
from ivistek_runtime.config import TLS, Endpoint, Node
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials


@pytest.fixture
def certificates(tmp_path):
    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    ca_path = tmp_path / "ca.pem"
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))

    def issue(identity, is_server=False, client_auth=False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        builder = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, identity)]))
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.ExtendedKeyUsage(
                    [
                        ExtendedKeyUsageOID.SERVER_AUTH
                        if is_server
                        else ExtendedKeyUsageOID.CLIENT_AUTH
                    ]
                    + ([ExtendedKeyUsageOID.CLIENT_AUTH] if is_server and client_auth else [])
                ),
                critical=False,
            )
        )
        if is_server:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                critical=False,
            )
        cert_path, key_path = tmp_path / f"{identity}.pem", tmp_path / f"{identity}.key"
        cert_path.write_bytes(
            builder.sign(ca_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
        )
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return TLS(ca=ca_path, certificate=cert_path, key=key_path)

    return issue


def test_mutual_tls_checks_client_identity(node, certificates):
    issue = certificates
    server = Node(
        service_id=node.service_id,
        data_dir=node.data_dir,
        endpoint=Endpoint(address=node.endpoint.address, tls=issue("server", True)),
        allowed_peers=["station-01"],
    )
    client = Endpoint(address=node.endpoint.address, tls=issue("station-01"))
    rejected = Endpoint(address=node.endpoint.address, tls=issue("wrong-station"))
    with serve("platform", server):
        with connect(client) as channel:
            assert (
                protocol.HealthStub(channel)
                .Check(
                    messages.HealthRequest(protocol_major=1),
                    metadata=credentials(client),
                    timeout=2,
                )
                .service_id
                == node.service_id
            )
        with connect(rejected) as channel, pytest.raises(grpc.RpcError) as denied:
            protocol.HealthStub(channel).Check(
                messages.HealthRequest(protocol_major=1), metadata=credentials(rejected), timeout=2
            )
        assert denied.value.code() == grpc.StatusCode.PERMISSION_DENIED
        with (
            grpc.secure_channel(
                node.endpoint.address,
                grpc.ssl_channel_credentials(server.endpoint.tls.ca.read_bytes()),
            ) as channel,
            pytest.raises(grpc.RpcError),
        ):
            protocol.HealthStub(channel).Check(
                messages.HealthRequest(protocol_major=1), metadata=credentials(client), timeout=1
            )


def test_pairing_code_does_not_bypass_client_certificate_identity(node, certificates):
    from ivistek_contracts.v1.pairing_pb2 import PairingRequest
    from ivistek_contracts.v1.pairing_pb2_grpc import (
        StationPairingStub,
        add_StationPairingServicer_to_server,
    )
    from ivistek_platform.modules.stations.pairing import Pairing

    node.endpoint.tls = certificates("pairing-server", True)
    node.allowed_peers = ["station-01", "station-02"]
    service = Pairing(node)
    code = service.issue()["code"]
    request = PairingRequest(code=code, platform_id=node.service_id, station_id="station-01")
    wrong = Endpoint(address=node.endpoint.address, tls=certificates("station-02"))
    correct = Endpoint(address=node.endpoint.address, tls=certificates("station-01"))
    with serve(
        "platform", node, lambda server: add_StationPairingServicer_to_server(service, server)
    ):
        with connect(wrong) as channel, pytest.raises(grpc.RpcError) as denied:
            StationPairingStub(channel).Exchange(request, timeout=2)
        assert denied.value.code() == grpc.StatusCode.PERMISSION_DENIED
        with (
            grpc.secure_channel(
                node.endpoint.address,
                grpc.ssl_channel_credentials(node.endpoint.tls.ca.read_bytes()),
            ) as channel,
            pytest.raises(grpc.RpcError),
        ):
            StationPairingStub(channel).Exchange(request, timeout=1)
        with connect(correct) as channel:
            assert (
                StationPairingStub(channel).Exchange(request, timeout=2).credential == service.token
            )
