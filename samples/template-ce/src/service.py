# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""gRPC service for Template CE Cognition Engine.

Implements the ioc.ce.v1.CognitionEngine service.
"""
import asyncio
import logging
import json
import os
from concurrent import futures
from datetime import datetime, timezone
import uuid

import grpc
from google.protobuf import struct_pb2
from grpc_reflection.v1alpha import reflection

from generated import ce_pb2, ce_pb2_grpc
from cognition_store import (
    get_cognition_store_client,
    shutdown_cognition_store_client,
    CEFinding,
)

logger = logging.getLogger(__name__)

DEFAULT_PORT = 50051


class CognitionEngineServicer(ce_pb2_grpc.CognitionEngineServicer):
    """Implementation of the ioc.ce.v1.CognitionEngine gRPC service."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._decision = os.environ.get("TEMPLATE_CE_DECISION", "allow").strip().lower()
        if self._decision not in {"allow", "deny"}:
            raise ValueError("TEMPLATE_CE_DECISION must be 'allow' or 'deny'")

    def _run_async(self, coro):
        """Run an async coroutine from sync context using a persistent event loop."""
        return self._loop.run_until_complete(coro)

    def Evaluate(self, request: ce_pb2.EvaluateRequest, context) -> ce_pb2.EvaluateResponse:
        """
        ioc.ce.v1.Evaluate RPC - authorization decision for in-scope MAS actions.

        Flow:
        1. Read prior CE findings from Cognition Store (for MAS-level context)
        2. Return the configured demonstration decision
        3. Store current finding in Cognition Store
        4. Return decision
        """
        try:
            try:
                protocol_name = ce_pb2.InteractionProtocol.Name(request.protocol)
            except ValueError:
                protocol_name = str(request.protocol)
            try:
                direction_name = ce_pb2.Direction.Name(request.direction)
            except ValueError:
                direction_name = str(request.direction)
            logger.info(
                f"[Evaluate] Received request: mas_id={request.mas_id} "
                f"source={request.source_agent_id} -> dest={request.destination_id} "
                f"action_class={ce_pb2.ActionClass.Name(request.action_class)} "
                f"direction={direction_name} "
                f"protocol={protocol_name} "
                f"trace_id={request.trace_id} span_id={request.span_id} session_id={request.session_id} "
                f"application_id={request.application_id}"
            )

            # Receipt evidence contains selected identifiers/decisions, never policy contents.
            if request.HasField("policy_selection"):
                def identifiers(application):
                    policy_id = application.policy.fields.get("id")
                    return {
                        "assignment_id": application.assignment_id,
                        "effect": application.effect,
                        "policy_id": policy_id.string_value if policy_id is not None else "",
                        "exceptions": [identifiers(child) for child in application.exceptions],
                    }
                selection = request.policy_selection
                logger.info("[Evaluate] Policy selection: %s", json.dumps({
                    "schema_version": selection.schema_version,
                    "status": selection.status,
                    "policies": [identifiers(item) for item in selection.policies],
                    "trace_id": request.trace_id,
                    "span_id": request.span_id,
                }, ensure_ascii=True))
            else:
                logger.info("[Evaluate] Policy selection: legacy_absent trace_id=%s span_id=%s",
                            request.trace_id, request.span_id)

            # 1. Read prior findings from Cognition Store
            client = get_cognition_store_client()
            if client:
                logger.info(f"[Evaluate] Fetching prior findings from Cognition Store for mas_id={request.mas_id} session_id={request.session_id}")
                prior_findings = self._run_async(
                    client.get_prior_findings(request.mas_id, request.trace_id, request.session_id)
                )
                num_findings = len(prior_findings.findings) if prior_findings else 0
                logger.info(f"[Evaluate] Retrieved {num_findings} prior findings, context_complete={prior_findings.context_complete if prior_findings else 'N/A'}")
                if prior_findings and prior_findings.findings:
                    for f in prior_findings.findings:
                        logger.info(
                            f"[Evaluate]   - {f.finding_id}: {f.outcome} "
                            f"({f.source_agent_id} -> {f.destination_agent_id}) "
                            f"reason={f.reason!r} timestamp={f.timestamp}"
                        )
            else:
                logger.info("[Evaluate] Cognition Store not configured, skipping prior findings fetch")

            # TODO: Query Analytics APIs (from OXP) for context (once ready):
            # - Original intent, LLM traces, tool selections, trajectories, knowledge graph

            # 2. Return a deterministic demonstration decision.
            logger.info("[Evaluate] Making authorization decision...")
            deny = self._decision == "deny"
            response = ce_pb2.EvaluateResponse(
                outcome=ce_pb2.DECISION_DENY if deny else ce_pb2.DECISION_ALLOW,
                reason=(
                    "Configured demo policy: DENY (simulated intent deviation)"
                    if deny else "Configured demo policy: ALLOW"
                ),
                trace_id=request.trace_id,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            response.details.CopyFrom(struct_pb2.Struct())
            response.details.update({
                "schema": "template-ce.v1",
                "mode": "forced",
                "configured_decision": self._decision,
            })
            logger.info(f"[Evaluate] Decision: {ce_pb2.Decision.Name(response.outcome)} - {response.reason}")

            # 3. Store finding in Cognition Store
            if client:
                # Strip DECISION_ prefix for OXP API (expects ALLOW/DENY/MODIFY)
                outcome_name = ce_pb2.Decision.Name(response.outcome).removeprefix("DECISION_")
                finding = CEFinding(
                    finding_id=str(uuid.uuid4()),
                    mas_id=request.mas_id,
                    trace_id=request.trace_id,
                    session_id=request.session_id,
                    outcome=outcome_name,
                    reason=response.reason,
                    source_agent_id=request.source_agent_id,
                    destination_agent_id=request.destination_id,
                    action_class=ce_pb2.ActionClass.Name(request.action_class),
                    direction=ce_pb2.Direction.Name(request.direction),
                    timestamp=response.timestamp,
                )
                logger.info(f"[Evaluate] Storing finding in Cognition Store: finding_id={finding.finding_id}")
                stored = self._run_async(client.store_finding(finding))
                if stored:
                    logger.info("[Evaluate] Finding stored successfully")
                else:
                    logger.warning("[Evaluate] Failed to store finding in Cognition Store")
            else:
                logger.info("[Evaluate] Cognition Store not configured, skipping finding storage")

            logger.info(f"[Evaluate] Complete: outcome={ce_pb2.Decision.Name(response.outcome)} trace_id={request.trace_id}")
            return response

        except Exception as e:
            logger.error(f"Evaluate error: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return ce_pb2.EvaluateResponse()

    def GetInfo(self, request: ce_pb2.GetInfoRequest, context) -> ce_pb2.GetInfoResponse:
        """ioc.ce.v1.GetInfo RPC - returns CE capabilities."""
        return ce_pb2.GetInfoResponse(
            ce_type="CASA",
            version="1.0.0",
            matcher_strategy="hybrid",
        )


def serve(port: int = DEFAULT_PORT, max_workers: int = 10):
    """Start the gRPC server."""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    ce_pb2_grpc.add_CognitionEngineServicer_to_server(CognitionEngineServicer(), server)

    # Enable reflection for grpcurl/grpcui
    SERVICE_NAMES = (
        ce_pb2.DESCRIPTOR.services_by_name['CognitionEngine'].full_name,
        reflection.SERVICE_NAME,
    )
    reflection.enable_server_reflection(SERVICE_NAMES, server)

    server.add_insecure_port(f"[::]:{port}")
    server.start()
    logger.info(f"Template CE gRPC server started on port {port}")
    return server


async def serve_async(port: int = DEFAULT_PORT):
    """Start health endpoint, gRPC server, notification server, and register with CFN."""
    from health import get_health_port, start_health_server
    from registration import register_template_ce, shutdown_lifecycle_client
    from notification_server import get_http_port, start_notification_server, shutdown_notification_server

    # Validate both HTTP ports before binding anything. An invalid HEALTH_PORT or HTTP_PORT
    # stops startup here, before gRPC or registration.
    health_port = get_health_port()
    http_port = get_http_port()
    health_server = start_health_server(health_port)
    server = None
    notification_runner = None

    try:
        # Start gRPC server
        server = serve(port)

        # Start notification HTTP server
        notification_runner = await start_notification_server(http_port)

        # Register with CFN
        await register_template_ce()

        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Shutting down Template CE...")
    finally:
        health_server.close()
        await shutdown_lifecycle_client()
        await shutdown_cognition_store_client()
        if notification_runner is not None:
            await shutdown_notification_server(notification_runner)
        if server is not None:
            server.stop(grace=5)
        logger.info("Template CE stopped")
