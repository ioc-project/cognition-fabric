// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package app

import (
	"context"
	"errors"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"
	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"github.com/ioc-project/cognition-fabric/api/destination"
	enforcementv1 "github.com/ioc-project/cognition-fabric/api/enforcement/v1"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/audit"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/casa"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/database"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/mgmt"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/policy"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
	"gorm.io/datatypes"
)

// systemActorID is used as created_by/last_modified_by for audit events CFN
// writes about its own actions, since there is no human actor. It's the same
// all-zero UUID the Mgmt UI already special-cases and renders as "Admin".
var systemActorID = uuid.MustParse("00000000-0000-0000-0000-000000000000")

// enforcementServer implements the EnforcementServer interface.
type enforcementServer struct {
	enforcementv1.UnimplementedEnforcementServer
	db        database.Store
	ceTimeout time.Duration
	// auditWG tracks in-flight fire-and-forget audit writes so Stop() can wait
	// for them before closing the database connection out from under them.
	auditWG sync.WaitGroup
}

// newEnforcementServer creates a new enforcement gRPC server.
func newEnforcementServer(db database.Store) *enforcementServer {
	return &enforcementServer{db: db, ceTimeout: ceEnforcementTimeoutFromEnv()}
}

const (
	defaultCEEnforcementTimeout = 30 * time.Second
	maxCEEnforcementTimeout     = 600 * time.Second
)

func ceEnforcementTimeoutFromEnv() time.Duration {
	raw := getEnvOrDefault("CE_ENFORCEMENT_TIMEOUT_SECONDS", "")
	if raw == "" {
		return defaultCEEnforcementTimeout
	}
	secs, err := strconv.ParseFloat(raw, 64)
	d := time.Duration(secs * float64(time.Second))
	if err != nil || d <= 0 || d > maxCEEnforcementTimeout {
		getLogger().Warnf("invalid CE_ENFORCEMENT_TIMEOUT_SECONDS, using %s: must be a number greater than 0 and at most %s, got %q", defaultCEEnforcementTimeout, maxCEEnforcementTimeout, raw)
		return defaultCEEnforcementTimeout
	}
	return d
}

// WaitTimeout blocks until all in-flight audit writes have completed, or the
// given timeout elapses. Returns false on timeout, so a hung/unreachable DB
// during shutdown can't block the process from exiting forever.
func (s *enforcementServer) WaitTimeout(timeout time.Duration) bool {
	done := make(chan struct{})
	go func() {
		s.auditWG.Wait()
		close(done)
	}()

	select {
	case <-done:
		return true
	case <-time.After(timeout):
		return false
	}
}

// GetDisposition handles enforcement requests from the Enforcement Proxy.
// This is a blocking/synchronous call on the live agent conversation path.
func (s *enforcementServer) GetDisposition(ctx context.Context, req *enforcementv1.GetDispositionRequest) (response *enforcementv1.GetDispositionResponse, returnErr error) {
	log := getLogger()
	payload := req.GetPayload()
	effectiveDestination, destinationErr := destination.Resolve(payload.GetDestinationId(), payload.GetDestinationAgentId())
	ceProtocol, protocolName := mapInteractionProtocol(payload.GetProtocol())
	ceDirection, directionName := mapInteractionDirection(payload.GetDirection())
	info := audit.DispositionInformation{
		Action:             audit.DispositionAction,
		MASID:              payload.GetMasId(),
		SourceAgentID:      payload.GetSourceAgentId(),
		DestinationAgentID: payload.GetDestinationAgentId(),
		DestinationID:      payload.GetDestinationId(),
		TraceID:            payload.GetTraceId(),
		SpanID:             payload.GetSpanId(),
		Protocol:           protocolName,
		Direction:          directionName,
		FailureCategory:    audit.FailureInvalidRequest,
	}
	var selectedCEID string
	if destinationErr == nil {
		info.DestinationID, info.DestinationAgentID = effectiveDestination, effectiveDestination
	}
	defer func() { s.auditDisposition(selectedCEID, info, response, returnErr) }()

	// Validate request
	if payload == nil {
		return nil, status.Error(codes.InvalidArgument, "payload is required")
	}
	if req.Payload.MasId == "" {
		return nil, status.Error(codes.InvalidArgument, "mas_id is required")
	}
	if req.Payload.SourceAgentId == "" {
		return nil, status.Error(codes.InvalidArgument, "source_agent_id is required")
	}
	if effectiveDestination == "" && destinationErr == nil {
		return nil, status.Error(codes.InvalidArgument, "destination_id or destination_agent_id is required")
	}
	if req.Payload.TraceId == "" {
		return nil, status.Error(codes.InvalidArgument, "trace_id is required")
	}
	if req.Payload.SpanId == "" {
		return nil, status.Error(codes.InvalidArgument, "span_id is required")
	}
	if destinationErr != nil {
		return nil, status.Error(codes.InvalidArgument, destinationErr.Error())
	}

	log.Infof("enforcement request: mas_id=%s source=%s dest=%s trace_id=%s span_id=%s",
		req.Payload.MasId, req.Payload.SourceAgentId, effectiveDestination, req.Payload.TraceId, req.Payload.SpanId)

	mas, workspaceID, err := fetchMASForRequest(ctx, req.Payload.MasId)
	if err != nil {
		switch {
		case errors.Is(err, errMgmtURLNotConfigured), errors.Is(err, errSnapshotUnavailable):
			info.FailureCategory = audit.FailureConfiguration
		case errors.Is(err, errMASNotAssigned), errors.Is(err, errMASNotFound):
			info.FailureCategory = audit.FailureMASNotFound
		default:
			info.FailureCategory = audit.FailureManagementLookup
		}
		return nil, mapFetchMASError(err, req.Payload.MasId)
	}

	log.Debugf("fetched MAS from management plane: mas_id=%s workspace_id=%s mas_name=%s",
		mas.ID, workspaceID, mas.Name)

	info.FailureCategory = audit.FailurePolicyContext
	if mas.ID != req.Payload.MasId || mas.WorkspaceID != workspaceID {
		return nil, status.Error(codes.Internal, "management MAS identity mismatch")
	}
	// Infer only an omitted/zero protocol; explicit and unknown enum values keep
	// their existing handling. Infer after validating MAS identity so subsequent
	// policy-context failures retain trusted classification in our own audit.
	if payload.GetProtocol() == enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED {
		kind, err := mas.ClassifyDestination(effectiveDestination)
		if err != nil {
			log.Warnf("protocol inference unavailable: mas_id=%s error=%v", mas.ID, err)
		} else {
			switch kind {
			case mgmt.DestinationAgent:
				ceProtocol, info.Protocol = mapInteractionProtocol(enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_A2A)
			case mgmt.DestinationMCPServer:
				ceProtocol, info.Protocol = mapInteractionProtocol(enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_MCP)
			}
		}
	}
	policySnapshot, err := policy.Decode(req.Payload.MasId, mas.PolicyContext, mas.Agents, mas.MCPServers)
	if err != nil {
		return nil, status.Error(codes.Internal, "management policy context is missing, incompatible or invalid")
	}

	// Find CASA CEs for this MAS
	casaCEs := mas.FindCASACEs()
	if len(casaCEs) == 0 {
		info.FailureCategory = audit.FailureNoAssociatedCE
		log.Warnf("enforcement request failed: no CASA CE associated with MAS: mas_id=%s", req.Payload.MasId)
		return nil, status.Errorf(codes.NotFound, "no CASA CE associated with MAS: %s", req.Payload.MasId)
	}

	// Find first online and enabled CASA CE, tracking why others were skipped
	var casaCE *mgmt.MASCognitionEngine
	var disabledCount, offlineCount, noEnforcingEndpointCount int
	for _, ce := range casaCEs {
		if !ce.Enabled {
			disabledCount++
			continue
		}
		if ce.Status != "online" {
			offlineCount++
			continue
		}
		if ce.EnforcingURL == "" {
			noEnforcingEndpointCount++
			continue
		}
		casaCE = ce
		break
	}
	if casaCE == nil {
		info.EligibilityCounts = &audit.EligibilityCounts{
			Disabled: disabledCount, Offline: offlineCount, NoEnforcingEndpoint: noEnforcingEndpointCount,
		}
		info.FailureCategory = audit.FailureNoEligibleCE
		switch len(casaCEs) {
		case disabledCount:
			info.FailureCategory = audit.FailureCEDisabled
		case offlineCount:
			info.FailureCategory = audit.FailureCEOffline
		case noEnforcingEndpointCount:
			info.FailureCategory = audit.FailureCENoEnforcingEndpoint
		}
		// Provide specific error based on why no CE was available
		if disabledCount > 0 && offlineCount == 0 {
			log.Warnf("enforcement request failed: all CASA CEs disabled for MAS: mas_id=%s (disabled=%d)", req.Payload.MasId, disabledCount)
			return nil, status.Errorf(codes.Unavailable, "all CASA CEs are disabled for MAS: %s", req.Payload.MasId)
		}
		if offlineCount > 0 && disabledCount == 0 {
			log.Warnf("enforcement request failed: all CASA CEs offline for MAS: mas_id=%s (offline=%d)", req.Payload.MasId, offlineCount)
			return nil, status.Errorf(codes.Unavailable, "all CASA CEs are offline for MAS: %s", req.Payload.MasId)
		}
		log.Warnf("enforcement request failed: no healthy CASA CE for MAS: mas_id=%s (disabled=%d, offline=%d)", req.Payload.MasId, disabledCount, offlineCount)
		return nil, status.Errorf(codes.Unavailable, "no healthy CASA CE available for MAS: %s (disabled=%d, offline=%d)", req.Payload.MasId, disabledCount, offlineCount)
	}

	selectedCEID = casaCE.CEID
	info.CEName, info.CEVersion = casaCE.Name, casaCE.Version
	info.FailureCategory = audit.FailureCEConnection
	log.Infof("calling CASA CE: ce_id=%s enforcing_url=%s enforcing_endpoint=%s", casaCE.CEID, casaCE.EnforcingURL, casaCE.EnforcingEndpoint)

	// Build Evaluate request
	applicationID := req.Payload.MasId
	if mas.ApplicationID != nil && strings.TrimSpace(*mas.ApplicationID) != "" {
		applicationID = *mas.ApplicationID
	}
	casaReq := &cev1.EvaluateRequest{
		ApplicationId:      proto.String(applicationID),
		MasId:              req.Payload.MasId,
		SourceAgentId:      req.Payload.SourceAgentId,
		DestinationAgentId: effectiveDestination, //nolint:staticcheck // Dual-write the deprecated alias for existing CE implementations.
		DestinationId:      proto.String(effectiveDestination),
		TraceId:            req.Payload.TraceId,
		SpanId:             req.Payload.SpanId,
		WorkspaceId:        workspaceID,
		Extra:              req.Extra,
		Protocol:           ceProtocol,
		Direction:          ceDirection,
		PolicySelection:    policySnapshot.Select(ceProtocol, ceDirection, req.Payload.SourceAgentId, effectiveDestination),
	}

	info.FailureCategory = audit.FailurePolicyPreparation
	if proto.Size(casaReq) > policy.MaxRequestBytes {
		return nil, status.Error(codes.ResourceExhausted, "prepared CE request exceeds size limit")
	}
	// Preflight serialization before marking CE_INVOKED. Size alone does not
	// detect invalid text in other request metadata.
	if _, err := proto.Marshal(casaReq); err != nil {
		return nil, status.Error(codes.Internal, "could not serialize prepared CE request")
	}
	if err := info.CapturePolicySelection(casaReq.PolicySelection, policySnapshot.AssignmentScope); err != nil {
		return nil, status.Error(codes.Internal, "could not prepare policy selection audit")
	}
	info.FailureCategory = audit.FailureCEConnection
	// Create CASA CE gRPC client
	// EnforcingURL is the gRPC address (e.g., "casa-ce:50051")
	// EnforcingEndpoint is the gRPC service name (e.g., "ioc.ce.v1.CognitionEngine") - reserved for future use
	casaClient := casa.New(casaCE.EnforcingURL, casaCE.EnforcingEndpoint, s.ceTimeout)

	// Connect to CASA CE
	if err := casaClient.Connect(ctx); err != nil {
		log.Errorf("failed to connect to CASA CE: ce_id=%s error=%v", casaCE.CEID, err)
		return nil, status.Errorf(codes.Unavailable, "failed to connect to CASA CE: %v", err)
	}
	defer casaClient.Close()

	// Call CASA CE Evaluate RPC
	info.CEInvoked = true
	info.FailureCategory = audit.FailureCEEvaluation
	casaResp, err := casaClient.Evaluate(ctx, casaReq)
	if err != nil {
		log.Errorf("CASA CE Evaluate failed: ce_id=%s error=%v", casaCE.CEID, err)
		info.Reason = err.Error()
		return nil, status.Errorf(codes.Internal, "CASA CE Evaluate failed: %v", err)
	}

	log.Infof("CASA CE response: ce_id=%s outcome=%s reason=%s", casaCE.CEID, casaResp.Outcome, casaResp.Reason)
	if err := info.CaptureResponse(casaResp); err != nil {
		log.Warnf("omitted optional CE audit details: ce_id=%s error=%v", casaCE.CEID, err)
	}
	info.FailureCategory = ""

	// Map CASA CE decision to enforcement action
	action := mapCEDecisionToAction(casaResp.Outcome)

	// Determine modify flag based on outcome
	modify := casaResp.Outcome == cev1.Decision_DECISION_MODIFY

	return &enforcementv1.GetDispositionResponse{
		Action: action,
		Modify: modify,
	}, nil
}

// mapInteractionDirection never guesses a request/reply phase. Unknown enum
// values follow the same compatibility behavior as an omitted classification.
func mapInteractionDirection(direction enforcementv1.Direction) (cev1.Direction, string) {
	switch direction {
	case enforcementv1.Direction_DIRECTION_REQUEST:
		return cev1.Direction_DIRECTION_REQUEST, "request"
	case enforcementv1.Direction_DIRECTION_RESPONSE:
		return cev1.Direction_DIRECTION_RESPONSE, "response"
	default:
		return cev1.Direction_DIRECTION_UNSPECIFIED, ""
	}
}

// mapInteractionProtocol keeps the two public contracts independent and assigns
// only known classifications to CFN audit metadata. Other values are unspecified.
func mapInteractionProtocol(protocol enforcementv1.InteractionProtocol) (cev1.InteractionProtocol, string) {
	switch protocol {
	case enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED:
		return cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED, ""
	case enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_LLM:
		return cev1.InteractionProtocol_INTERACTION_PROTOCOL_LLM, "llm"
	case enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_A2A:
		return cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, "a2a"
	case enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_MCP:
		return cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, "mcp"
	default:
		return cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED, ""
	}
}

// auditDisposition snapshots one completed handler flow before scheduling a
// best-effort write. It never changes the response returned to the caller.
func (s *enforcementServer) auditDisposition(ceID string, info audit.DispositionInformation, response *enforcementv1.GetDispositionResponse, returnErr error) {
	if s.db == nil {
		getLogger().Error("cannot write disposition audit: audit store is unavailable")
		return
	}
	info.GRPCStatus = status.Code(returnErr).String()
	success := returnErr == nil && response != nil
	if returnErr != nil {
		info.Outcome = "ERROR"
		if info.Reason == "" {
			info.Reason = status.Convert(returnErr).Message()
		}
	} else if response != nil {
		action, modify := response.Action.String(), response.Modify
		info.ReturnedAction, info.ReturnedModify = &action, &modify
	}
	infoBytes, err := info.Encode()
	if err != nil {
		getLogger().Errorf("failed to marshal disposition audit: ce_id=%s error=%v", ceID, err)
		return
	}
	auditType := audit.AuditTypeCENotInvoked
	if info.CEInvoked {
		auditType = audit.AuditTypeCEInvoked
	}
	masAssociation := info.MASID
	if utf8.RuneCountInString(masAssociation) > 128 {
		masAssociation = ""
	}
	event := &audit.Audit{
		Source:                  audit.SourceCFN,
		ResourceType:            audit.ResourceTypeCognitionEngine,
		ResourceIdentifier:      ceID,
		AuditType:               auditType,
		AuditResourceIdentifier: masAssociation,
		AuditInformation:        datatypes.JSON(infoBytes),
		Success:                 &success,
		CreatedBy:               systemActorID,
		LastModifiedBy:          systemActorID,
	}
	audit.PopulateCFNOutcome(event)
	s.auditWG.Add(1)
	go func() {
		defer s.auditWG.Done()
		// Not the RPC's ctx: that gets cancelled the moment GetDisposition returns,
		// which would kill this write before it has a chance to run.
		if err := s.db.CreateAuditEvent(context.Background(), event); err != nil {
			getLogger().Errorf("failed to write disposition audit: ce_id=%s mas_id=%s error=%v", ceID, masAssociation, err)
		}
	}()
}

func mapFetchMASError(err error, masID string) error {
	switch {
	case errors.Is(err, errMgmtURLNotConfigured):
		getLogger().Errorf("enforcement request failed: management plane URL not set")
		return status.Error(codes.Unavailable, "management plane URL not configured")
	case errors.Is(err, errSnapshotUnavailable):
		getLogger().Errorf("enforcement request failed: config snapshot unavailable: mas_id=%s", masID)
		return status.Error(codes.Unavailable, "config snapshot unavailable")
	case errors.Is(err, errMASNotAssigned), errors.Is(err, errMASNotFound):
		getLogger().Warnf("enforcement request failed: MAS not found: mas_id=%s", masID)
		return status.Errorf(codes.NotFound, "MAS not found: %s", masID)
	default:
		getLogger().Errorf("enforcement request failed: failed to fetch MAS: mas_id=%s error=%v", masID, err)
		return status.Errorf(codes.Internal, "failed to fetch MAS: %v", err)
	}
}

// mapCEDecisionToAction maps CASA CE decision enum to enforcement action enum.
func mapCEDecisionToAction(decision cev1.Decision) enforcementv1.GetDispositionResponse_Action {
	switch decision {
	case cev1.Decision_DECISION_ALLOW:
		return enforcementv1.GetDispositionResponse_ACTION_ALLOW
	case cev1.Decision_DECISION_DENY:
		return enforcementv1.GetDispositionResponse_ACTION_BLOCK
	case cev1.Decision_DECISION_MODIFY:
		return enforcementv1.GetDispositionResponse_ACTION_MODIFY
	default:
		return enforcementv1.GetDispositionResponse_ACTION_UNSPECIFIED
	}
}
