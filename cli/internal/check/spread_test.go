package check

import (
	"bytes"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/convert"
	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/k8s"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

func TestResolveTopologyDomainZoneAndRack(t *testing.T) {
	nodeBoth := EffectiveNode{
		Name: "n1", Zone: "zone-field", Rack: "rack-field",
		Labels: map[string]string{
			"topology.kubernetes.io/zone": "zone-label",
			"topology.kubernetes.io/rack": "rack-label",
			"kuberina.io/rack":            "rack-legacy",
		},
	}
	assertDomain(t, nodeBoth, "zone", "zone-field")
	assertDomain(t, nodeBoth, "topology.kubernetes.io/zone", "zone-field")
	assertDomain(t, nodeBoth, "rack", "rack-field")
	assertDomain(t, nodeBoth, "topology.kubernetes.io/rack", "rack-field")
	assertDomain(t, nodeBoth, "kuberina.io/rack", "rack-field")
}

func TestResolveTopologyDomainFallbacks(t *testing.T) {
	nodeFallback := EffectiveNode{
		Name: "n2",
		Labels: map[string]string{
			"topology.kubernetes.io/zone": "az-2",
			"kuberina.io/rack":            "r22",
		},
	}
	assertDomain(t, nodeFallback, "zone", "az-2")
	assertDomain(t, nodeFallback, "topology.kubernetes.io/zone", "az-2")
	assertDomain(t, nodeFallback, "rack", "r22")
	assertDomain(t, nodeFallback, "topology.kubernetes.io/rack", "r22")
}

func TestResolveTopologyDomainHostnameAndCustomKeys(t *testing.T) {
	nodeLabeled := EffectiveNode{
		Name: "n1",
		Labels: map[string]string{
			"kubernetes.io/hostname":        "host-a",
			"topology.kubernetes.io/region": "eu-west",
			"topology.kubernetes.io/rack":   "r10",
			"kuberina.io/rack":              "r99",
		},
	}
	assertDomain(t, nodeLabeled, "kubernetes.io/hostname", "host-a")
	assertDomain(t, nodeLabeled, "topology.kubernetes.io/region", "eu-west")
	assertDomain(t, nodeLabeled, "topology.kubernetes.io/rack", "r10")
	assertDomain(t, nodeLabeled, "missing-key", "")
	assertDomain(t, nodeLabeled, "", "")
	assertDomain(t, EffectiveNode{Name: "gpu-01"}, "kubernetes.io/hostname", "gpu-01")
}

func assertDomain(t *testing.T, node EffectiveNode, key, want string) {
	t.Helper()
	if got := ResolveTopologyDomain(node, key); got != want {
		t.Fatalf("ResolveTopologyDomain(%s, %q) = %q, want %q", node.Name, key, got, want)
	}
}

func TestEvaluateTopologySpreadEmptyDomainsAndKeys(t *testing.T) {
	nodes := spreadFixtureNodes()
	pods := spreadFixturePods()
	sol := map[string]string{
		"ns/a-0000": "n1", "ns/a-0001": "n1",
		"ns/b-0000": "n1", "ns/b-0001": "n2",
		"ns/c-0000": "n1", "ns/c-0001": "n2", "ns/c-0002": "n3",
	}
	got, err := EvaluateTopologySpread(nodes, pods, sol)
	if err != nil {
		t.Fatalf("EvaluateTopologySpread: %v", err)
	}
	assertSpreadGroup(t, got[0], "ns/a", "topology.kubernetes.io/zone", 2, 1, 1)
	assertSpreadGroup(t, got[1], "ns/b", "kubernetes.io/hostname", 1, 1, 0)
	assertSpreadGroup(t, got[2], "ns/c", "pool", 0, 0, 0)
}

func spreadFixtureNodes() []EffectiveNode {
	return []EffectiveNode{
		{Name: "n1", Zone: "az-1", Labels: map[string]string{"pool": "a"}},
		{Name: "n2", Zone: "az-2", Labels: map[string]string{"pool": "b"}},
		{Name: "n3", Zone: "az-3", Labels: map[string]string{"pool": "c"}},
	}
}

func spreadFixturePods() []UnrolledPod {
	zoneTS := &ir.TopologySpread{MaxSkew: 1, TopologyKey: "topology.kubernetes.io/zone"}
	hostTS := &ir.TopologySpread{MaxSkew: 1, TopologyKey: "kubernetes.io/hostname"}
	poolTS := &ir.TopologySpread{MaxSkew: 0, TopologyKey: "pool"}
	return []UnrolledPod{
		{Identity: "ns/a-0000", Declaration: "ns/a", TopologySpread: zoneTS},
		{Identity: "ns/a-0001", Declaration: "ns/a", TopologySpread: zoneTS},
		{Identity: "ns/b-0000", Declaration: "ns/b", TopologySpread: hostTS},
		{Identity: "ns/b-0001", Declaration: "ns/b", TopologySpread: hostTS},
		{Identity: "ns/c-0000", Declaration: "ns/c", TopologySpread: poolTS},
		{Identity: "ns/c-0001", Declaration: "ns/c", TopologySpread: poolTS},
		{Identity: "ns/c-0002", Declaration: "ns/c", TopologySpread: poolTS},
	}
}

func TestEvaluateTopologySpreadRejectsEmptyKey(t *testing.T) {
	nodes := []EffectiveNode{{Name: "n1", Zone: "az-1"}}
	pods := []UnrolledPod{{
		Identity:       "ns/a-0",
		Declaration:    "ns/a",
		TopologySpread: &ir.TopologySpread{MaxSkew: 1, TopologyKey: ""},
	}}
	_, err := EvaluateTopologySpread(nodes, pods, map[string]string{"ns/a-0": "n1"})
	if err == nil || !strings.Contains(err.Error(), "ns/a-0") || !strings.Contains(err.Error(), "topologyKey") {
		t.Fatalf("expected error naming Pod and topologyKey, got %v", err)
	}
}

func TestEvaluateManifestFixtureTopologySpreadSkew(t *testing.T) {
	converted := loadConvertedManifestFixture(t)
	bp := &ir.Blueprint{
		APIVersion: ir.APIVersion,
		Kind:       ir.KindBlueprint,
		Metadata:   ir.BlueprintMetadata{Feasible: true, Pods: 3, ActiveNodes: 2},
		Solution: map[string]string{
			"ai/trainer-0000":       "gpu-b",
			"ai/trainer-0001":       "gpu-b",
			"ai/parameter-server-0": "std-a",
		},
	}
	report, err := Evaluate(converted.Infra, converted.Workloads, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	assertManifestSpreadReport(t, report)
}

func loadConvertedManifestFixture(t *testing.T) *convert.Result {
	t.Helper()
	objects, err := k8s.Load([]k8s.Source{"../../testdata/manifests"}, nil)
	if err != nil {
		t.Fatalf("k8s.Load: %v", err)
	}
	converted, err := convert.Convert(objects)
	if err != nil {
		t.Fatalf("convert.Convert: %v", err)
	}
	return converted
}

func assertManifestSpreadReport(t *testing.T, report *Report) {
	t.Helper()
	if report.HasHardViolations() {
		t.Fatalf("expected 0 hard violations, got %+v", report)
	}
	if len(report.TopologySpreads) != 1 {
		t.Fatalf("got %d spread groups, want 1", len(report.TopologySpreads))
	}
	assertSpreadGroup(t, report.TopologySpreads[0], "ai/trainer", "topology.kubernetes.io/zone", 2, 1, 1)
	var buf bytes.Buffer
	FormatReport(&buf, report, "", termstyle.Palette{Color: false})
	out := buf.String()
	wantLine := "Topology spread: ai/trainer (topology.kubernetes.io/zone) actual skew 2, maxSkew 1"
	if !strings.Contains(out, wantLine) || !strings.Contains(out, "Check passed: 0 hard constraint violations.") {
		t.Fatalf("unexpected FormatReport output:\n%s", out)
	}
}

func assertSpreadGroup(t *testing.T, g TopologySpreadGroup, decl, key string, skew, maxSkew, penalty int) {
	t.Helper()
	if g.Declaration != decl || g.TopologyKey != key || g.ActualSkew != skew || g.MaxSkew != maxSkew || g.Penalty != penalty {
		t.Fatalf("got %+v, want {Declaration:%s TopologyKey:%s ActualSkew:%d MaxSkew:%d Penalty:%d}",
			g, decl, key, skew, maxSkew, penalty)
	}
}
