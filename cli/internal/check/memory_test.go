package check

import (
	"bytes"
	"math"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

func TestValidateAndResolvePackMemoryBy(t *testing.T) {
	for _, mode := range []string{"request", "usage-p99", "usage-peak", "limit"} {
		if err := ValidatePackMemoryBy(mode); err != nil {
			t.Fatalf("ValidatePackMemoryBy(%q): %v", mode, err)
		}
	}
	err := ValidatePackMemoryBy("median")
	if err == nil {
		t.Fatal("expected error for invalid mode")
	}
	for _, token := range []string{"median", "request", "usage-p99", "usage-peak", "limit"} {
		if !strings.Contains(err.Error(), token) {
			t.Fatalf("error %q missing %q", err.Error(), token)
		}
	}

	got, err := ResolvePackMemoryBy("", "")
	if err != nil || got != "request" {
		t.Fatalf("ResolvePackMemoryBy(\"\", \"\") = %q, %v; want request", got, err)
	}
	got, err = ResolvePackMemoryBy("", "usage-p99")
	if err != nil || got != "usage-p99" {
		t.Fatalf("ResolvePackMemoryBy(\"\", \"usage-p99\") = %q, %v", got, err)
	}
	got, err = ResolvePackMemoryBy("limit", "usage-p99")
	if err != nil || got != "limit" {
		t.Fatalf("flag mode should override blueprint mode, got %q, %v", got, err)
	}
}

func TestPackedRAMAllModesAndFallbacks(t *testing.T) {
	podWithAll := UnrolledPod{
		Identity:     "app/web-0",
		Requests:     ir.Vector8D{ir.DimCPU: 1, ir.DimRAM: 4},
		LimitsRAM:    8,
		HasLimitsRAM: true,
		Usage: &ir.Usage{
			P99:  &ir.Resources{RAM: 6},
			Peak: &ir.Resources{RAM: 7},
		},
	}
	assertPackedRAM(t, podWithAll, "request", 4, "")
	assertPackedRAM(t, podWithAll, "usage-p99", 6, "")
	assertPackedRAM(t, podWithAll, "usage-peak", 7, "")
	assertPackedRAM(t, podWithAll, "limit", 8, "")

	podLowerUsage := UnrolledPod{
		Identity:     "app/low-0",
		Requests:     ir.Vector8D{ir.DimRAM: 4},
		LimitsRAM:    2,
		HasLimitsRAM: true,
		Usage: &ir.Usage{
			P99:  &ir.Resources{RAM: 2},
			Peak: &ir.Resources{RAM: 3},
		},
	}
	assertPackedRAM(t, podLowerUsage, "usage-p99", 4, "")
	assertPackedRAM(t, podLowerUsage, "usage-peak", 4, "")
	assertPackedRAM(t, podLowerUsage, "limit", 4, "")

	podNoExtras := UnrolledPod{Identity: "app/bare-0", Requests: ir.Vector8D{ir.DimRAM: 4}}
	assertPackedRAM(t, podNoExtras, "usage-p99", 4, "")
	assertPackedRAM(t, podNoExtras, "usage-peak", 4, "")
	assertPackedRAM(
		t,
		podNoExtras,
		"limit",
		4,
		"Warning: Pod app/bare-0 has no limits.ram; using requests.ram for --pack-memory-by limit",
	)
}

func assertPackedRAM(t *testing.T, pod UnrolledPod, mode string, wantRAM float64, wantWarn string) {
	t.Helper()
	ram, warn := PackedRAM(pod, mode)
	if math.Abs(ram-wantRAM) > 1e-9 || warn != wantWarn {
		t.Fatalf("PackedRAM(%s, %q) = (%v, %q); want (%v, %q)", pod.Identity, mode, ram, warn, wantRAM, wantWarn)
	}
}

func TestSixteenPodsOnSixtyFourGiBNodeRequestVsLimit(t *testing.T) {
	infraYAML := `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: node-a
    allocatable: { cpu: 32, ram: 64Gi }
`
	wlYAML := `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  app:
    - name: worker
      replicas: 16
      requests: { cpu: 1, ram: 4Gi }
      limits: { ram: 8Gi }
`
	bpYAML := buildSixteenPodBlueprintYAML("")
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)

	pods, err := UnrollWorkloads(wl)
	if err != nil {
		t.Fatalf("UnrollWorkloads: %v", err)
	}
	if pods[0].Requests[ir.DimRAM] != 4 || !pods[0].HasLimitsRAM || pods[0].LimitsRAM != 8 {
		t.Fatalf("UnrollWorkloads mutated Requests or missed LimitsRAM: %+v", pods[0])
	}

	reqReport, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: "request"})
	if err != nil {
		t.Fatalf("EvaluateWithOptions request: %v", err)
	}
	if reqReport.HasHardViolations() {
		t.Fatalf("request mode must be feasible, got %+v", reqReport)
	}
	if len(reqReport.OvercommittedNodes) != 1 || reqReport.OvercommittedNodes[0] != "node-a" {
		t.Fatalf("OvercommittedNodes = %v, want [node-a]", reqReport.OvercommittedNodes)
	}
	if got := reqReport.MemoryLimits["node-a"]; got.Limits != 128 || got.Allocatable != 64 || !got.Overcommitted {
		t.Fatalf("MemoryLimits[node-a] = %+v, want limits=128 allocatable=64 overcommitted=true", got)
	}
	assertFormattedReportContains(t, reqReport, []string{
		"Memory overcommit: 1 node has memory limits above allocatable RAM (node-a)",
		"Check passed: 0 hard constraint violations.",
	})

	limitReport, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: "limit"})
	if err != nil {
		t.Fatalf("EvaluateWithOptions limit: %v", err)
	}
	if !limitReport.HasHardViolations() || math.Abs(limitReport.CapacityOverflow[ir.DimRAM]-64) > 1e-9 {
		t.Fatalf("limit mode should overflow RAM by 64, got overflow=%v", limitReport.CapacityOverflow[ir.DimRAM])
	}
}

func buildSixteenPodBlueprintYAML(extraMeta string) string {
	var b strings.Builder
	b.WriteString("apiVersion: kuberina.io/v1\nkind: Blueprint\nmetadata:\n  feasible: true\n  pods: 16\n  activeNodes: 1\n")
	b.WriteString(extraMeta)
	b.WriteString("solution:\n")
	for i := 0; i < 16; i++ {
		b.WriteString("  app/")
		b.WriteString(ReplicaName("worker", i, 16))
		b.WriteString(": node-a\n")
	}
	return b.String()
}

func TestEvaluateMemoryLimitsUnconstrainedRAMGuard(t *testing.T) {
	nodes := []EffectiveNode{{
		Name:     "unconstrained",
		Capacity: ir.Vector8D{ir.DimCPU: 16, ir.DimRAM: math.Inf(1)},
	}}
	pods := []UnrolledPod{{
		Identity:     "app/p-0",
		Requests:     ir.Vector8D{ir.DimCPU: 1, ir.DimRAM: 4},
		LimitsRAM:    128,
		HasLimitsRAM: true,
	}}
	solution := map[string]string{"app/p-0": "unconstrained"}
	bpLimits := map[string]ir.NodeMemoryLimits{
		"unconstrained": {Limits: 128, Allocatable: 999, Overcommitted: false},
	}

	computed, overcommitted, problems := EvaluateMemoryLimits(nodes, pods, solution, bpLimits)
	if len(overcommitted) != 0 || len(problems) != 0 {
		t.Fatalf("unconstrained RAM should not overcommit or fail allocatable match: overcommitted=%v problems=%v", overcommitted, problems)
	}
	if entry := computed["unconstrained"]; entry.Limits != 128 || entry.Allocatable != 0 || entry.Overcommitted {
		t.Fatalf("computed[unconstrained] = %+v", entry)
	}
}

func TestEvaluateMemoryLimitsDetectsBlueprintMismatches(t *testing.T) {
	nodes := []EffectiveNode{
		{Name: "n1", Capacity: ir.Vector8D{ir.DimRAM: 64}},
		{Name: "n2", Capacity: ir.Vector8D{ir.DimRAM: 64}},
	}
	pods := []UnrolledPod{
		{Identity: "app/a-0", LimitsRAM: 80, HasLimitsRAM: true},
	}
	solution := map[string]string{"app/a-0": "n1"}

	exact := map[string]ir.NodeMemoryLimits{
		"n1": {Limits: 80.0000001, Allocatable: 64.0000001, Overcommitted: true},
	}
	_, overcommitted, problems := EvaluateMemoryLimits(nodes, pods, solution, exact)
	if len(problems) != 0 || len(overcommitted) != 1 {
		t.Fatalf("within 1e-6 tolerance should pass: overcommitted=%v problems=%v", overcommitted, problems)
	}

	mismatched := map[string]ir.NodeMemoryLimits{
		"n1": {Limits: 70, Allocatable: 32, Overcommitted: false},
		"n2": {Limits: 0, Allocatable: 64, Overcommitted: false},
	}
	_, _, problems = EvaluateMemoryLimits(nodes, pods, solution, mismatched)
	joined := strings.Join(problems, "\n")
	for _, want := range []string{"limits", "allocatable", "overcommitted", "inactive or unknown node n2"} {
		if !strings.Contains(joined, want) {
			t.Fatalf("missing %q in problems:\n%s", want, joined)
		}
	}

	missingActive := map[string]ir.NodeMemoryLimits{
		"n2": {Limits: 10, Allocatable: 64, Overcommitted: false},
	}
	_, _, problems = EvaluateMemoryLimits(nodes, pods, solution, missingActive)
	if !strings.Contains(strings.Join(problems, "\n"), "missing active node n1") {
		t.Fatalf("expected missing active node n1 problem, got %v", problems)
	}
}

func TestFormatReportMemoryWarningsAndByteIdenticalWhenEmpty(t *testing.T) {
	base := &Report{
		TotalNodes:  2,
		ActiveNodes: 1,
		PlacedPods:  1,
	}
	var baselineBuf bytes.Buffer
	FormatReport(&baselineBuf, base, "", termstyle.Palette{Color: false})

	copyReport := *base
	copyReport.PackMemoryBy = "request"
	copyReport.MemoryLimits = map[string]ir.NodeMemoryLimits{"n1": {Limits: 4, Allocatable: 64, Overcommitted: false}}
	var sameBuf bytes.Buffer
	FormatReport(&sameBuf, &copyReport, "", termstyle.Palette{Color: false})
	if baselineBuf.String() != sameBuf.String() {
		t.Fatalf("expected byte-identical report when no warnings or overcommit:\nbaseline:\n%s\ngot:\n%s",
			baselineBuf.String(), sameBuf.String())
	}

	warnReport := *base
	warnReport.MemoryWarnings = []string{"Warning: Pod app/a-0 has no limits.ram; using requests.ram for --pack-memory-by limit"}
	warnReport.OvercommittedNodes = []string{"n1", "n2"}
	assertFormattedReportContains(t, &warnReport, []string{
		"  Warning: Pod app/a-0 has no limits.ram; using requests.ram for --pack-memory-by limit",
		"  Memory overcommit: 2 nodes have memory limits above allocatable RAM (n1, n2)",
		"Check passed: 0 hard constraint violations.",
	})
}

func TestEvaluateUsesBlueprintPackMemoryByWhenFlagOmitted(t *testing.T) {
	infraYAML := `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: node-a
    allocatable: { cpu: 16, ram: 10Gi }
`
	wlYAML := `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  app:
    - name: api
      requests: { cpu: 1, ram: 4Gi }
      usage:
        p99: { ram: 12Gi }
`
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: false
  pods: 1
  activeNodes: 1
  packMemoryBy: usage-p99
solution:
  app/api-0: node-a
`
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if report.PackMemoryBy != "usage-p99" {
		t.Fatalf("PackMemoryBy = %q, want usage-p99", report.PackMemoryBy)
	}
	if !report.HasHardViolations() || math.Abs(report.CapacityOverflow[ir.DimRAM]-2) > 1e-9 {
		t.Fatalf("expected RAM overflow of 2 under blueprint packMemoryBy: usage-p99, got %v", report.CapacityOverflow[ir.DimRAM])
	}
}

const inOrderLimitInfraYAML = `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n1
    allocatable: { cpu: 8, ram: 12Gi }
`

const inOrderLimitBlueprintYAML = `apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: true
  pods: 2
  activeNodes: 1
  admission: in-order
  unplaced: 1
solution:
  app/a-0: n1
  app/c-0: n1
unplaced:
  - app/b-0
`

func TestInOrderAdmissionRespectsPackMemoryByLimit(t *testing.T) {
	assertInOrderLimitCaseA(t, inOrderLimitInfraYAML, inOrderLimitBlueprintYAML)
	assertInOrderLimitCaseB(t, inOrderLimitInfraYAML, inOrderLimitBlueprintYAML)
}

func assertInOrderLimitCaseA(t *testing.T, infraYAML, bpYAML string) {
	t.Helper()
	wlYAML := inOrderLimitWorkloadsYAML("10Gi")
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	limitReport, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: PackMemoryLimit})
	if err != nil {
		t.Fatalf("EvaluateWithOptions limit: %v", err)
	}
	if limitReport.HasHardViolations() || len(limitReport.InOrderViolations) != 0 {
		t.Fatalf("expected 0 InOrderViolations under limit mode, got %+v", limitReport.InOrderViolations)
	}
	reqReport, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: PackMemoryRequest})
	if err != nil {
		t.Fatalf("EvaluateWithOptions request: %v", err)
	}
	if len(reqReport.InOrderViolations) != 1 || reqReport.InOrderViolations[0].Unplaced != "app/b-0" {
		t.Fatalf("expected request mode to flag app/b-0 -> app/c-0, got %+v", reqReport.InOrderViolations)
	}
}

func assertInOrderLimitCaseB(t *testing.T, infraYAML, bpYAML string) {
	t.Helper()
	wlYAML := inOrderLimitWorkloadsYAML("8Gi")
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	report, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: PackMemoryLimit})
	if err != nil {
		t.Fatalf("EvaluateWithOptions limit: %v", err)
	}
	if len(report.InOrderViolations) != 1 ||
		report.InOrderViolations[0].Unplaced != "app/b-0" ||
		report.InOrderViolations[0].Later != "app/c-0" {
		t.Fatalf("expected app/b-0 -> app/c-0 under limit mode, got %+v", report.InOrderViolations)
	}
}

func inOrderLimitWorkloadsYAML(bLimitRAM string) string {
	return `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  app:
    - name: a
      requests: { cpu: 1, ram: 4Gi }
      limits: { ram: 4Gi }
      arrival: 1
    - name: b
      requests: { cpu: 1, ram: 4Gi }
      limits: { ram: ` + bLimitRAM + ` }
      arrival: 2
    - name: c
      requests: { cpu: 1, ram: 4Gi }
      limits: { ram: 4Gi }
      arrival: 3
`
}
