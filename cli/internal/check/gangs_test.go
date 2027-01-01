package check

import (
	"bytes"
	"reflect"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

type gangResolutionErrorCase struct {
	label  string
	pods   []UnrolledPod
	groups []ir.Group
	want   string
}

const gangEvalInfraYAML = `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n1
    labels: { pool: fast }
    allocatable: { cpu: 8, ram: 32Gi }
  - name: n2
    labels: { pool: fast }
    allocatable: { cpu: 8, ram: 32Gi }
`

const gangEvalWorkloadsYAML = `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ml:
    - name: worker
      replicas: 2
      requests: { cpu: 2, ram: 4Gi }
groups:
  - name: train
    members: ["ml/worker"]
    min_members: 2
    colocate: true
    nodeSelector: { pool: fast }
`

func sampleGangPods() []UnrolledPod {
	return []UnrolledPod{
		{Identity: "ml/worker-0000", Declaration: "ml/worker"},
		{Identity: "ml/worker-0001", Declaration: "ml/worker"},
		{Identity: "ml/driver-0", Declaration: "ml/driver"},
		{Identity: "ml/cache-0", Declaration: "ml/cache"},
	}
}

func TestResolveGroupsExplicitAndDefaults(t *testing.T) {
	groups := []ir.Group{
		{Name: "workers", Members: []string{"ml/worker"}},
		{
			Name: "control", Members: []string{"ml/driver", "ml/cache"},
			MinMembers: 1, Colocate: true, NodeSelector: map[string]string{"gpu": "a100"},
		},
	}
	got, err := ResolveGroups(sampleGangPods(), groups)
	if err != nil {
		t.Fatalf("ResolveGroups: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d groups, want 2", len(got))
	}
	assertResolvedGroup(t, got[0], "control", []string{"ml/driver-0", "ml/cache-0"}, 1, true)
	assertResolvedGroup(t, got[1], "workers", []string{"ml/worker-0000", "ml/worker-0001"}, 2, false)
	if !reflect.DeepEqual(got[0].NodeSelector, map[string]string{"gpu": "a100"}) {
		t.Fatalf("NodeSelector = %v, want {gpu: a100}", got[0].NodeSelector)
	}
}

func TestResolveGroupsInlineAndExplicitPrecedence(t *testing.T) {
	pods := []UnrolledPod{
		{Identity: "ml/train-0000", Declaration: "ml/train", Gang: "train"},
		{Identity: "ml/train-0001", Declaration: "ml/train", Gang: "train"},
		{Identity: "ml/sidecar-0", Declaration: "ml/sidecar", Gang: "train"},
		{Identity: "ml/infer-0000", Declaration: "ml/infer", Gang: "infer"},
		{Identity: "ml/infer-0001", Declaration: "ml/infer", Gang: "infer"},
	}
	groups := []ir.Group{{Name: "train", Members: []string{"ml/train"}, MinMembers: 1, Colocate: true}}
	got, err := ResolveGroups(pods, groups)
	if err != nil {
		t.Fatalf("ResolveGroups: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d groups, want 2", len(got))
	}
	assertResolvedGroup(t, got[0], "infer", []string{"ml/infer-0000", "ml/infer-0001"}, 2, false)
	assertResolvedGroup(t, got[1], "train", []string{"ml/train-0000", "ml/train-0001"}, 1, true)
}

func TestResolveGroupsValidationErrors(t *testing.T) {
	cases := append(gangNameAndMemberErrorCases(), gangBoundsAndClaimErrorCases()...)
	for _, tc := range cases {
		assertResolveGroupsFails(t, tc)
	}
}

func gangNameAndMemberErrorCases() []gangResolutionErrorCase {
	pods := sampleGangPods()
	return []gangResolutionErrorCase{
		{label: "empty group name", pods: pods, groups: []ir.Group{{Name: "", Members: []string{"ml/driver"}}}, want: "empty name"},
		{
			label: "duplicate group name", pods: pods,
			groups: []ir.Group{{Name: "dup", Members: []string{"ml/driver"}}, {Name: "dup", Members: []string{"ml/cache"}}},
			want:   "declared more than once",
		},
		{label: "unknown member", pods: pods, groups: []ir.Group{{Name: "missing", Members: []string{"ml/ghost"}}}, want: "matches no declaration"},
	}
}

func gangBoundsAndClaimErrorCases() []gangResolutionErrorCase {
	pods := sampleGangPods()
	return []gangResolutionErrorCase{
		{label: "negative min_members", pods: pods, groups: []ir.Group{{Name: "neg", Members: []string{"ml/worker"}, MinMembers: -1}}, want: "1..=2"},
		{label: "min_members exceeds count", pods: pods, groups: []ir.Group{{Name: "high", Members: []string{"ml/worker"}, MinMembers: 3}}, want: "1..=2"},
		{
			label: "pod claimed by two groups", pods: pods,
			groups: []ir.Group{{Name: "g1", Members: []string{"ml/worker"}}, {Name: "g2", Members: []string{"ml/worker"}}},
			want:   "claimed by both group",
		},
		{
			label:  "pod claimed by group and inline gang",
			pods:   []UnrolledPod{{Identity: "ml/worker-0", Declaration: "ml/worker", Gang: "inline-g"}},
			groups: []ir.Group{{Name: "explicit-g", Members: []string{"ml/worker"}}},
			want:   "claimed by both group",
		},
	}
}

func assertResolveGroupsFails(t *testing.T, tc gangResolutionErrorCase) {
	t.Helper()
	_, err := ResolveGroups(tc.pods, tc.groups)
	if err == nil {
		t.Fatalf("%s: expected error containing %q, got nil", tc.label, tc.want)
	}
	if !strings.Contains(err.Error(), tc.want) {
		t.Fatalf("%s: error = %q, want substring %q", tc.label, err.Error(), tc.want)
	}
}

func assertResolvedGroup(t *testing.T, got ResolvedGroup, name string, ids []string, min int, colocate bool) {
	t.Helper()
	if got.Name != name || got.MinMembers != min || got.Colocate != colocate {
		t.Fatalf("got %+v, want name=%q min=%d colocate=%v", got, name, min, colocate)
	}
	if !reflect.DeepEqual(got.PodIDs, ids) {
		t.Fatalf("group %q PodIDs = %v, want %v", name, got.PodIDs, ids)
	}
}

func TestVerifyGangsMinMembersMandatory(t *testing.T) {
	nodes := []EffectiveNode{{Name: "n1"}, {Name: "n2"}}
	groups := []ResolvedGroup{{Name: "train", PodIDs: []string{"ml/a-0", "ml/a-1"}, MinMembers: 2}}

	zero := VerifyGangs(groups, nodes, map[string]string{}, "")
	if len(zero) != 1 || !strings.Contains(zero[0], "placed 0 members") {
		t.Fatalf("placed=0 mandatory violations = %v, want 1 violation", zero)
	}
	partial := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1"}, "")
	if len(partial) != 1 || !strings.Contains(partial[0], "placed 1 members") {
		t.Fatalf("placed=1 mandatory violations = %v, want 1 violation", partial)
	}
	full := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1", "ml/a-1": "n2"}, "")
	if len(full) != 0 {
		t.Fatalf("placed=2 mandatory violations = %v, want none", full)
	}
}

func TestVerifyGangsMinMembersAdmission(t *testing.T) {
	nodes := []EffectiveNode{{Name: "n1"}, {Name: "n2"}}
	groups := []ResolvedGroup{{Name: "train", PodIDs: []string{"ml/a-0", "ml/a-1"}, MinMembers: 2}}
	for _, mode := range []string{"free", "in-order"} {
		assertAdmissionMinMembers(t, groups, nodes, mode)
	}
}

func assertAdmissionMinMembers(t *testing.T, groups []ResolvedGroup, nodes []EffectiveNode, mode string) {
	t.Helper()
	if declined := VerifyGangs(groups, nodes, map[string]string{}, mode); len(declined) != 0 {
		t.Fatalf("mode %q placed=0 got %v, want 0 violations", mode, declined)
	}
	partial := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1"}, mode)
	if len(partial) != 1 || !strings.Contains(partial[0], "requires 0 or at least 2") {
		t.Fatalf("mode %q placed=1 got %v, want partial violation", mode, partial)
	}
	if full := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1", "ml/a-1": "n2"}, mode); len(full) != 0 {
		t.Fatalf("mode %q placed=2 got %v, want 0 violations", mode, full)
	}
}

func TestVerifyGangsColocate(t *testing.T) {
	nodes := []EffectiveNode{{Name: "n1"}, {Name: "n2"}}
	groups := []ResolvedGroup{{Name: "sync", PodIDs: []string{"ml/a-0", "ml/a-1"}, MinMembers: 2, Colocate: true}}

	sameNode := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1", "ml/a-1": "n1"}, "")
	if len(sameNode) != 0 {
		t.Fatalf("same-node colocate violations = %v, want none", sameNode)
	}
	split := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "n1", "ml/a-1": "n2"}, "")
	if len(split) != 1 || !strings.Contains(split[0], "colocate: true spans 2 nodes") {
		t.Fatalf("split colocate violations = %v, want 1 span violation", split)
	}
}

func TestVerifyGangsNodeSelector(t *testing.T) {
	nodes := []EffectiveNode{
		{Name: "gpu-1", Labels: map[string]string{"gpu": "a100"}},
		{Name: "cpu-1", Labels: map[string]string{"gpu": "none"}},
	}
	groups := []ResolvedGroup{{
		Name: "train", PodIDs: []string{"ml/a-0", "ml/a-1"}, MinMembers: 2,
		NodeSelector: map[string]string{"gpu": "a100"},
	}}
	ok := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "gpu-1", "ml/a-1": "gpu-1"}, "")
	if len(ok) != 0 {
		t.Fatalf("matching nodeSelector violations = %v, want none", ok)
	}
	bad := VerifyGangs(groups, nodes, map[string]string{"ml/a-0": "gpu-1", "ml/a-1": "cpu-1"}, "")
	if len(bad) != 1 || !strings.Contains(bad[0], "does not match group nodeSelector") {
		t.Fatalf("mismatched nodeSelector violations = %v, want 1 mismatch", bad)
	}
}

func TestEvaluateAndFormatReportGangViolation(t *testing.T) {
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: false, pods: 2, activeNodes: 2 }
solution:
  ml/worker-0000: n1
  ml/worker-0001: n2
`
	infra, wl, bp := parseFixture(t, gangEvalInfraYAML, gangEvalWorkloadsYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if !report.HasHardViolations() || len(report.GangViolations) != 1 {
		t.Fatalf("expected 1 gang violation and hard failure, got %+v", report.GangViolations)
	}
	assertFormattedReportContains(t, report, []string{
		"  ! Pod groups: 1 violation",
		`      ! gang "train" with colocate: true spans 2 nodes (n1, n2); expected 1 node`,
		"Check failed: hard constraint violations found.",
	})
}

func TestEvaluateAndFormatReportGangPass(t *testing.T) {
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 2, activeNodes: 1 }
solution:
  ml/worker-0000: n1
  ml/worker-0001: n1
`
	infra, wl, bp := parseFixture(t, gangEvalInfraYAML, gangEvalWorkloadsYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if report.HasHardViolations() || len(report.GangViolations) != 0 {
		t.Fatalf("expected 0 hard violations, got %+v", report.GangViolations)
	}
	var buf bytes.Buffer
	FormatReport(&buf, report, "", termstyle.Palette{Color: false})
	if strings.Contains(buf.String(), "Pod groups") || !strings.Contains(buf.String(), "Check passed: 0 hard constraint violations.") {
		t.Fatalf("unexpected formatted report:\n%s", buf.String())
	}
}

func TestFormatReportMultipleGangViolations(t *testing.T) {
	report := &Report{
		TotalNodes:     1,
		ActiveNodes:    1,
		PlacedPods:     1,
		GangViolations: []string{"first issue", "second issue"},
	}
	assertFormattedReportContains(t, report, []string{
		"  ! Pod groups: 2 violations",
		"      ! first issue",
		"      ! second issue",
	})
}

func assertFormattedReportContains(t *testing.T, report *Report, wants []string) {
	t.Helper()
	var buf bytes.Buffer
	FormatReport(&buf, report, "", termstyle.Palette{Color: false})
	out := buf.String()
	for _, want := range wants {
		if !strings.Contains(out, want) {
			t.Fatalf("report missing %q:\n%s", want, out)
		}
	}
}

func TestResolveGroupsAndEvaluateRejectNodeSelectorConflict(t *testing.T) {
	pods := []UnrolledPod{
		{Identity: "ml/worker-0000", Declaration: "ml/worker", NodeSelector: map[string]string{"pool": "slow"}},
		{Identity: "ml/worker-0001", Declaration: "ml/worker", NodeSelector: map[string]string{"pool": "slow"}},
	}
	groups := []ir.Group{{Name: "train", Members: []string{"ml/worker"}, NodeSelector: map[string]string{"pool": "fast"}}}
	_, err := ResolveGroups(pods, groups)
	assertSelectorConflictError(t, err)

	compat := []UnrolledPod{
		{Identity: "ml/worker-0000", Declaration: "ml/worker", NodeSelector: map[string]string{"pool": "fast", "disk": "nvme"}},
	}
	if _, err := ResolveGroups(compat, groups); err != nil {
		t.Fatalf("compatible selector should pass, got %v", err)
	}
	assertEvaluateConflictWhenUnplaced(t)
}

const gangConflictWorkloadsYAML = `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ml:
    - name: worker
      replicas: 2
      requests: { cpu: 2, ram: 4Gi }
      nodeSelector: { pool: slow }
groups:
  - name: train
    members: ["ml/worker"]
    min_members: 2
    nodeSelector: { pool: fast }
`

const gangConflictBlueprintYAML = `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 0, activeNodes: 0, admission: free, unplaced: 2 }
solution: {}
unplaced:
  - ml/worker-0000
  - ml/worker-0001
`

func assertEvaluateConflictWhenUnplaced(t *testing.T) {
	t.Helper()
	infra, wl, bp := parseFixture(t, gangEvalInfraYAML, gangConflictWorkloadsYAML, gangConflictBlueprintYAML)
	_, err := Evaluate(infra, wl, bp)
	assertSelectorConflictError(t, err)
}

func assertSelectorConflictError(t *testing.T, err error) {
	t.Helper()
	if err == nil {
		t.Fatal("expected nodeSelector conflict error, got nil")
	}
	for _, token := range []string{"ml/worker-0000", "train", "pool", "slow", "fast"} {
		if !strings.Contains(err.Error(), token) {
			t.Fatalf("error %q missing %q", err.Error(), token)
		}
	}
}
