# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for Template CE gRPC service."""
import logging
import pytest
from uuid import uuid4
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

import grpc
from concurrent import futures

from generated import ce_pb2, ce_pb2_grpc
from google.protobuf import descriptor_pool, descriptor_pb2, message_factory
from service import CognitionEngineServicer


@pytest.fixture
def grpc_server():
    """Create a test gRPC server."""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    ce_pb2_grpc.add_CognitionEngineServicer_to_server(
        CognitionEngineServicer(), server
    )
    port = server.add_insecure_port('[::]:0')
    server.start()
    yield f'localhost:{port}'
    server.stop(grace=0)


@pytest.fixture
def stub(grpc_server):
    """Create a CognitionEngine stub."""
    channel = grpc.insecure_channel(grpc_server)
    yield ce_pb2_grpc.CognitionEngineStub(channel)
    channel.close()


def make_request(**kwargs) -> ce_pb2.EvaluateRequest:
    """Helper to create EvaluateRequest."""
    defaults = {
        "mas_id": str(uuid4()),
        "source_agent_id": "agent-1",
        "destination_id": "agent-2",
        "trace_id": f"trace-{uuid4().hex[:8]}",
        "action_class": ce_pb2.ACTION_CLASS_A2A_DELEGATION,
        "direction": ce_pb2.DIRECTION_REQUEST,
    }
    defaults.update(kwargs)
    return ce_pb2.EvaluateRequest(**defaults)


class TestEvaluateRPC:
    """Test Evaluate RPC."""

    def test_returns_allow(self, stub):
        """Test Evaluate returns ALLOW."""
        response = stub.Evaluate(make_request())
        assert response.outcome == ce_pb2.DECISION_ALLOW

    def test_echoes_trace_id(self, stub):
        """Test Evaluate echoes trace_id."""
        response = stub.Evaluate(make_request(trace_id="test-trace-123"))
        assert response.trace_id == "test-trace-123"

    @pytest.mark.parametrize("span_id", ["160e9f7d67d9173e", ""])
    @pytest.mark.parametrize("protocol,expected_protocol", [
        (None, "INTERACTION_PROTOCOL_UNSPECIFIED"),
        (ce_pb2.INTERACTION_PROTOCOL_LLM, "INTERACTION_PROTOCOL_LLM"),
        (ce_pb2.INTERACTION_PROTOCOL_A2A, "INTERACTION_PROTOCOL_A2A"),
        (ce_pb2.INTERACTION_PROTOCOL_MCP, "INTERACTION_PROTOCOL_MCP"),
        (99, "99"),
    ])
    def test_logs_request_metadata(self, stub, caplog, span_id, protocol, expected_protocol):
        """Expose received protocol with correlation IDs without rejecting future values."""
        assert ce_pb2.EvaluateRequest.DESCRIPTOR.fields_by_name["span_id"].number == 18
        fields = {"span_id": span_id}
        if protocol is not None:
            fields["protocol"] = protocol
        request = make_request(**fields)
        with caplog.at_level(logging.INFO, logger="service"):
            response = stub.Evaluate(request, timeout=5)

        assert response.outcome == ce_pb2.DECISION_ALLOW
        assert response.trace_id == request.trace_id
        receipt_logs = [
            record.getMessage() for record in caplog.records
            if record.name == "service" and "[Evaluate] Received request:" in record.getMessage()
        ]
        assert len(receipt_logs) == 1
        assert f"protocol={expected_protocol} " in receipt_logs[0]
        assert f"trace_id={request.trace_id} span_id={span_id} session_id=" in receipt_logs[0]

    def test_includes_timestamp(self, stub):
        """Test Evaluate includes timestamp."""
        response = stub.Evaluate(make_request())
        assert response.timestamp != ""

    @pytest.mark.parametrize("direction,expected", [
        (ce_pb2.DIRECTION_UNSPECIFIED, "DIRECTION_UNSPECIFIED"),
        (ce_pb2.DIRECTION_REQUEST, "DIRECTION_REQUEST"),
        (ce_pb2.DIRECTION_RESPONSE, "DIRECTION_RESPONSE"),
        (99, "99"),
    ])
    def test_logs_received_direction(self, stub, caplog, direction, expected):
        request = make_request(direction=direction)
        with caplog.at_level(logging.INFO, logger="service"):
            response = stub.Evaluate(request, timeout=5)
        assert response.outcome == ce_pb2.DECISION_ALLOW
        assert f"direction={expected} " in caplog.text
        assert f"trace_id={request.trace_id}" in caplog.text

    def test_mcp_tool_call(self, stub):
        """Test Evaluate with MCP_TOOL_CALL."""
        response = stub.Evaluate(make_request(
            action_class=ce_pb2.ACTION_CLASS_MCP_TOOL_CALL,
            direction=ce_pb2.DIRECTION_REQUEST,
        ))
        assert response.outcome == ce_pb2.DECISION_ALLOW

    def test_agent_response(self, stub):
        """Test Evaluate with AGENT_RESPONSE."""
        response = stub.Evaluate(make_request(
            action_class=ce_pb2.ACTION_CLASS_AGENT_RESPONSE,
            direction=ce_pb2.DIRECTION_RESPONSE,
        ))
        assert response.outcome == ce_pb2.DECISION_ALLOW


class TestGetInfoRPC:
    """Test GetInfo RPC."""

    def test_returns_metadata(self, stub):
        """Test GetInfo returns CE metadata."""
        response = stub.GetInfo(ce_pb2.GetInfoRequest())

        assert response.ce_type == "CASA"
        assert response.version == "1.0.0"
        assert response.matcher_strategy == "hybrid"


@pytest.mark.parametrize("decision,expected", [("allow", ce_pb2.DECISION_ALLOW), ("deny", ce_pb2.DECISION_DENY)])
def test_neutral_response_and_legacy_consumer(monkeypatch, decision, expected):
    monkeypatch.setenv("TEMPLATE_CE_DECISION", decision)
    servicer = CognitionEngineServicer()
    class Context:
        def set_code(self, code):
            pytest.fail(f"unexpected gRPC error: {code}")
    try:
        response = servicer.Evaluate(make_request(trace_id="legacy-client-trace"), Context())
    finally:
        servicer._loop.close()
    assert response.outcome == expected
    assert response.details["schema"] == "template-ce.v1"
    assert response.details["configured_decision"] == decision
    for field in ("denial_reason", "missing_context_cause", "context_sufficiency"):
        assert not response.HasField(field)
    assert not response.checks_run
    # Frozen before this change; never regenerate it from the current contract.
    descriptors = descriptor_pb2.FileDescriptorSet.FromString(
        (Path(__file__).parent / "fixtures/legacy-ce.protoset").read_bytes()
    )
    pool = descriptor_pool.DescriptorPool()
    for descriptor in descriptors.file:
        pool.Add(descriptor)
    old_type = message_factory.GetMessageClass(pool.FindMessageTypeByName("ioc.ce.v1.EvaluateResponse"))
    old = old_type.FromString(response.SerializeToString())
    assert old.outcome == expected
    assert old.reason == response.reason
    assert old.trace_id == "legacy-client-trace"


@pytest.mark.parametrize("selection_status", ["matched", "none", "protocol_unresolved", None])
def test_policy_selection_receipt(stub, caplog, selection_status):
    import json

    request = make_request()
    if selection_status is not None:
        request.policy_selection.schema_version = "1"
        request.policy_selection.status = selection_status
        if selection_status == "matched":
            root = request.policy_selection.policies.add(assignment_id="root", coverage="any", effect="deny")
            root.policy.update({"id": "policy", "extensions": {"private": "do not log"}})
            child = root.exceptions.add(assignment_id="child", coverage="response", effect="allow")
            child.policy.update({"id": "exception"})
    original = request.SerializeToString()
    with caplog.at_level(logging.INFO, logger="service"):
        response = stub.Evaluate(request, timeout=5)
    assert response.outcome == ce_pb2.DECISION_ALLOW  # Receipt, not semantic evaluation.
    receipts = [record.getMessage() for record in caplog.records if "[Evaluate] Policy selection:" in record.getMessage()]
    assert len(receipts) == 1
    assert "do not log" not in receipts[0] and "extensions" not in receipts[0]
    if selection_status is None:
        assert "legacy_absent" in receipts[0]
    else:
        receipt = json.loads(receipts[0].split("Policy selection: ", 1)[1])
        assert receipt["schema_version"] == "1" and receipt["status"] == selection_status
        assert receipt["trace_id"] == request.trace_id
        if selection_status == "matched":
            assert receipt["policies"] == [{"assignment_id": "root", "effect": "deny", "policy_id": "policy", "exceptions": [
                {"assignment_id": "child", "effect": "allow", "policy_id": "exception", "exceptions": []}
            ]}]
        else:
            assert receipt["policies"] == []
    assert request.SerializeToString() == original
