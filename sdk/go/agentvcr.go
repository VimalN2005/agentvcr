package agentvcr

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"
)

// ProxyHealth reflects the /_agentvcr/health response payload.
type ProxyHealth struct {
	Status         string `json:"status"`
	Trace          string `json:"trace"`
	TraceID        string `json:"trace_id"`
	RemainingSteps int    `json:"remaining_steps"`
}

// RoundTripper routes outbound http.Client requests through an AgentVCR replay proxy.
type RoundTripper struct {
	ProxyBaseURL string
	Base         http.RoundTripper
}

// NewHTTPClient constructs an *http.Client that replays deterministically against proxyBaseURL.
func NewHTTPClient(proxyBaseURL string) *http.Client {
	return &http.Client{
		Transport: &RoundTripper{
			ProxyBaseURL: strings.TrimRight(proxyBaseURL, "/"),
			Base:         http.DefaultTransport,
		},
	}
}

// RoundTrip rewrites the outbound scheme and host to the local AgentVCR replay proxy.
func (rt *RoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	proxyURL, err := url.Parse(rt.ProxyBaseURL)
	if err != nil {
		return nil, fmt.Errorf("invalid proxy base url: %w", err)
	}
	cloned := req.Clone(req.Context())
	cloned.URL.Scheme = proxyURL.Scheme
	cloned.URL.Host = proxyURL.Host
	cloned.Host = proxyURL.Host
	base := rt.Base
	if base == nil {
		base = http.DefaultTransport
	}
	return base.RoundTrip(cloned)
}

// Reset rewinds the replay cursor on the running AgentVCR proxy.
func Reset(proxyBaseURL string) error {
	resp, err := http.Post(strings.TrimRight(proxyBaseURL, "/")+"/_agentvcr/reset", "application/json", nil)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 400 {
		return fmt.Errorf("agentvcr reset failed with status %d", resp.StatusCode)
	}
	return nil
}

// Health fetches remaining replay steps from /_agentvcr/health.
func Health(proxyBaseURL string) (*ProxyHealth, error) {
	resp, err := http.Get(strings.TrimRight(proxyBaseURL, "/") + "/_agentvcr/health")
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var out ProxyHealth
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	return &out, nil
}
