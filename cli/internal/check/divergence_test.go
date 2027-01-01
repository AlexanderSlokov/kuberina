package check

import (
	"bytes"
	stdhtml "html"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

const preK1CleanHTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kuberina Blueprint Check Report</title>
<style>
:root { --bg: #0f172a; --text: #f8fafc; --panel: rgba(30,41,59,0.7); --border: rgba(255,255,255,0.1); }
body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 2rem; line-height: 1.5; }
h1 { font-weight: 600; margin-bottom: 0.75rem; color: #38bdf8; }
.summary-bar { display: flex; flex-wrap: wrap; gap: 2rem; background: var(--panel); padding: 1.25rem 1.5rem; border-radius: 12px; border: 1px solid var(--border); margin-bottom: 2rem; }
.stat { display: flex; flex-direction: column; }
.stat-label { font-size: 0.8rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em; }
.stat-value { font-size: 1.4rem; font-weight: 600; }
.error-value { color: #ef4444; }
.success-value { color: #10b981; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 1rem; }
.node-card { position: relative; border: 1px solid var(--border); border-radius: 8px; padding: 1rem; display: flex; flex-direction: column; gap: 0.4rem; }
.node-card:hover { border-color: rgba(255,255,255,0.3); z-index: 10; }
.node-name { font-size: 0.9rem; font-weight: 600; margin: 0; }
.node-tier { font-size: 0.75rem; color: #cbd5e1; background: rgba(255,255,255,0.1); padding: 2px 6px; border-radius: 4px; align-self: flex-start; }
.bar-wrap { width: 100%; background: rgba(0,0,0,0.3); border-radius: 4px; height: 6px; overflow: hidden; }
.bar { height: 100%; border-radius: 4px; }
.tooltip { display: none; position: absolute; top: 100%; left: 50%; transform: translateX(-50%); margin-top: 8px; background: #1e293b; border: 1px solid var(--border); border-radius: 8px; padding: 0.9rem; min-width: 240px; box-shadow: 0 10px 25px rgba(0,0,0,0.5); z-index: 100; }
.node-card:hover .tooltip { display: block; }
.row { display: flex; justify-content: space-between; font-size: 0.85rem; margin-bottom: 4px; border-bottom: 1px solid rgba(255,255,255,0.05); padding-bottom: 4px; }
.pod-list { margin-top: 0.5rem; max-height: 150px; overflow-y: auto; font-size: 0.75rem; color: #94a3b8; background: rgba(0,0,0,0.2); padding: 0.5rem; border-radius: 4px; }
.pod-item { margin-bottom: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
</head>
<body>
<h1>Kuberina Blueprint Check</h1>
<div class="summary-bar">
  <div class="stat"><span class="stat-label">Total Nodes</span><span class="stat-value">2</span></div>
  <div class="stat"><span class="stat-label">Active Nodes</span><span class="stat-value">2</span></div>
  <div class="stat"><span class="stat-label">Placed Pods</span><span class="stat-value">3</span></div>
  <div class="stat"><span class="stat-label">CPU Overflow</span><span class="stat-value success-value">0.00</span></div>
  <div class="stat"><span class="stat-label">Selector Violations</span><span class="stat-value success-value">0</span></div>
  <div class="stat"><span class="stat-label">Unassigned Pods</span><span class="stat-value success-value">0</span></div>
</div>
<div class="grid">
  <div class="node-card" style="background: ZgotmplZ; border-top: 3px solid #f97316">
    <h3 class="node-name">gpu-a</h3>
    <span class="node-tier">gpu</span>
    <div style="font-size: 0.75rem; margin-top: 6px;">CPU: 8.0 / 9.0 (89%)</div>
    <div class="bar-wrap"><div class="bar" style="width: 88.9%; background-color: #f97316"></div></div>
    <div class="tooltip">
      <div class="row"><span>Node</span><span>gpu-a (gpu)</span></div>
      <div class="row"><span>CPU</span><span style="color: #f97316">8.0 / 9.0</span></div>
      <div class="row"><span>RAM</span><span style="color: #f59e0b">32.0 / 62.0 GiB</span></div>
      <div class="row"><span>GPU</span><span>1 / 2</span></div>
      <div class="row"><span>Pods</span><span>2</span></div>
      <div class="pod-list"><div class="pod-item">&bull; ai/trainer-0000</div><div class="pod-item">&bull; ai/trainer-0001</div>
      </div>
    </div>
  </div>
  <div class="node-card" style="background: ZgotmplZ; border-top: 3px solid #10b981">
    <h3 class="node-name">std-a</h3>
    <span class="node-tier">standard</span>
    <div style="font-size: 0.75rem; margin-top: 6px;">CPU: 2.0 / 7.0 (29%)</div>
    <div class="bar-wrap"><div class="bar" style="width: 28.6%; background-color: #10b981"></div></div>
    <div class="tooltip">
      <div class="row"><span>Node</span><span>std-a (standard)</span></div>
      <div class="row"><span>CPU</span><span style="color: #10b981">2.0 / 7.0</span></div>
      <div class="row"><span>RAM</span><span style="color: #10b981">8.0 / 30.0 GiB</span></div>
      <div class="row"><span>GPU</span><span>0 / 0</span></div>
      <div class="row"><span>Pods</span><span>1</span></div>
      <div class="pod-list"><div class="pod-item">&bull; ai/server-0</div>
      </div>
    </div>
  </div>
</div>
</body>
</html>
`

const preK1CleanConsole = `Kuberina checked the blueprint:
  + 3 Pods placed on 2 of 2 nodes.
  Warnings: 2 soft affinity rules unmet (preferences only).

─────────────────────────────────────────────────────────────────────────────

Check passed: 0 hard constraint violations.
Saved utilization heatmap to: report.html
`

func evaluateGoldenFixture(t *testing.T, wlYAML string) (string, string, *Report) {
	t.Helper()
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 3, activeNodes: 2 }
solution:
  ai/trainer-0000: gpu-a
  ai/trainer-0001: gpu-a
  ai/server-0: std-a
`
	infra, wl, bp := parseFixture(t, testInfraYAML, wlYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	htmlPath := filepath.Join(t.TempDir(), "report.html")
	if err := WriteHTML(htmlPath, report); err != nil {
		t.Fatalf("WriteHTML: %v", err)
	}
	raw, err := os.ReadFile(htmlPath)
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	var out bytes.Buffer
	FormatReport(&out, report, "report.html", termstyle.Palette{Color: false})
	return string(raw), out.String(), report
}

func TestByteIdenticalOutputWithoutUsage(t *testing.T) {
	gotHTML, gotConsole, report := evaluateGoldenFixture(t, testWorkloadsYAML)
	if report.HasUsage {
		t.Fatal("expected HasUsage == false when usage is absent")
	}
	if gotHTML != preK1CleanHTML {
		t.Fatalf("HTML mismatch without usage:\ngot:\n%s\nwant:\n%s", gotHTML, preK1CleanHTML)
	}
	if gotConsole != preK1CleanConsole {
		t.Fatalf("console mismatch without usage:\ngot:\n%q\nwant:\n%q", gotConsole, preK1CleanConsole)
	}
}

func TestByteIdenticalOutputWithWindowOnlyUsage(t *testing.T) {
	wlWindowOnly := testWorkloadsYAML + `      usage:
        window: 14d
`
	gotHTML, gotConsole, report := evaluateGoldenFixture(t, wlWindowOnly)
	if report.HasUsage {
		t.Fatal("expected HasUsage == false when usage has only window")
	}
	if gotHTML != preK1CleanHTML {
		t.Fatal("HTML differed when usage had only window and nil percentiles")
	}
	if gotConsole != preK1CleanConsole {
		t.Fatal("console differed when usage had only window and nil percentiles")
	}
}

func TestHasAnyUsage(t *testing.T) {
	if HasAnyUsage(nil) {
		t.Fatal("expected false for nil pods")
	}
	pods := []UnrolledPod{
		{Identity: "a/p-0", Usage: nil},
		{Identity: "a/p-1", Usage: &ir.Usage{Window: "7d"}},
	}
	if HasAnyUsage(pods) {
		t.Fatal("expected false when no percentile is present")
	}
	for _, u := range []*ir.Usage{
		{P50: &ir.Resources{CPU: 1}},
		{P95: &ir.Resources{CPU: 1}},
		{P99: &ir.Resources{CPU: 1}},
		{Peak: &ir.Resources{RAM: 2}},
	} {
		if !HasAnyUsage([]UnrolledPod{{Identity: "a/p-2", Usage: u}}) {
			t.Fatalf("expected true for usage %+v", u)
		}
	}
}

func TestSelectUsageVectorFallbackOrder(t *testing.T) {
	if _, ok := SelectUsageVector(nil); ok {
		t.Fatal("expected false for nil usage")
	}
	if _, ok := SelectUsageVector(&ir.Usage{Window: "7d"}); ok {
		t.Fatal("expected false for window-only usage")
	}
	cases := []struct {
		name string
		u    *ir.Usage
		want float64
	}{
		{"prefers p95", &ir.Usage{
			P50: &ir.Resources{CPU: 1}, P95: &ir.Resources{CPU: 2},
			P99: &ir.Resources{CPU: 3}, Peak: &ir.Resources{CPU: 4},
		}, 2},
		{"falls back to p99", &ir.Usage{
			P50: &ir.Resources{CPU: 1}, P99: &ir.Resources{CPU: 3}, Peak: &ir.Resources{CPU: 4},
		}, 3},
		{"falls back to p50", &ir.Usage{
			P50: &ir.Resources{CPU: 1}, Peak: &ir.Resources{CPU: 4},
		}, 1},
		{"falls back to peak", &ir.Usage{Peak: &ir.Resources{CPU: 4}}, 4},
	}
	for _, tc := range cases {
		vec, ok := SelectUsageVector(tc.u)
		if !ok || vec[ir.DimCPU] != tc.want {
			t.Fatalf("%s: got (%v, %v), want (%v, true)", tc.name, vec[ir.DimCPU], ok, tc.want)
		}
	}
}

func TestComputeDivergenceNodesAndZeroGuard(t *testing.T) {
	nodes := []EffectiveNode{
		{Name: "n-over"},
		{Name: "n-under"},
		{Name: "n-zero"},
	}
	pods := []UnrolledPod{
		{
			Identity: "ns/a-0",
			Requests: ir.Vector8D{ir.DimCPU: 4, ir.DimRAM: 16},
			Usage: &ir.Usage{
				P95:  &ir.Resources{CPU: 1, RAM: 8},
				Peak: &ir.Resources{RAM: 12},
			},
		},
		{
			Identity: "ns/b-0",
			Requests: ir.Vector8D{ir.DimCPU: 2, ir.DimRAM: 4},
			Usage: &ir.Usage{
				P95:                     &ir.Resources{CPU: 3, RAM: 6},
				Peak:                    &ir.Resources{RAM: 9},
				ExceededRequestFraction: 0.25,
			},
		},
		{
			Identity: "ns/c-0",
			Requests: ir.Vector8D{},
			Usage:    &ir.Usage{P50: &ir.Resources{CPU: 1.5, RAM: 2}},
		},
	}
	sol := map[string]string{"ns/a-0": "n-over", "ns/b-0": "n-under", "ns/c-0": "n-zero"}
	hasUsage, cluster, perNode := ComputeDivergence(nodes, pods, sol)
	if !hasUsage {
		t.Fatal("expected hasUsage == true")
	}
	assertNodeDiv(t, perNode["n-over"], 4, 1, -3, -75, 16, 8, 12, 0)
	assertNodeDiv(t, perNode["n-under"], 2, 3, 1, 50, 4, 6, 9, 1)
	assertNodeDiv(t, perNode["n-zero"], 0, 1.5, 1.5, 0, 0, 2, 0, 0)
	if math.Abs(cluster.DeltaCPU-(-0.5)) > 1e-9 || math.Abs(cluster.DeltaRAM-(-4.0)) > 1e-9 {
		t.Fatalf("unexpected cluster divergence: %+v", cluster)
	}
}

func assertNodeDiv(
	t *testing.T,
	nd NodeDivergence,
	reqCPU, useCPU, dCPU, dCPUPct, reqRAM, useRAM, peakRAM float64,
	exceeded int,
) {
	t.Helper()
	if !nd.HasData || nd.ExceededPods != exceeded {
		t.Fatalf("%s: HasData=%v ExceededPods=%d; want true, %d", nd.NodeName, nd.HasData, nd.ExceededPods, exceeded)
	}
	checks := [][2]float64{
		{nd.RequestCPU, reqCPU}, {nd.UsageCPU, useCPU}, {nd.DeltaCPU, dCPU}, {nd.DeltaCPUPct, dCPUPct},
		{nd.RequestRAM, reqRAM}, {nd.UsageRAM, useRAM}, {nd.PeakRAM, peakRAM},
	}
	for i, pair := range checks {
		if math.Abs(pair[0]-pair[1]) > 1e-9 {
			t.Fatalf("%s check %d: got %g, want %g", nd.NodeName, i, pair[0], pair[1])
		}
	}
}

func TestComputeDivergenceIgnoresPackMemoryMode(t *testing.T) {
	infraYAML := `nodes:
  - name: n1
    allocatable: { cpu: 16, ram: 64Gi }
`
	wlYAML := `namespaces:
  app:
    - name: svc
      requests: { cpu: 2, ram: 4Gi }
      limits: { ram: 12Gi }
      usage:
        p95: { cpu: 1, ram: 3Gi }
        p99: { cpu: 1.5, ram: 10Gi }
`
	bpYAML := `metadata: { feasible: true, pods: 1, activeNodes: 1, packMemoryBy: usage-p99 }
solution: { app/svc-0: n1 }
`
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	report, err := EvaluateWithOptions(infra, wl, bp, CheckOptions{PackMemoryBy: PackMemoryUsageP99})
	if err != nil {
		t.Fatalf("EvaluateWithOptions: %v", err)
	}
	nd := report.NodeDivergence["n1"]
	if math.Abs(nd.RequestRAM-4.0) > 1e-9 || math.Abs(nd.UsageRAM-3.0) > 1e-9 {
		t.Fatalf("expected declared request=4 and p95 usage=3, got %+v", nd)
	}
}

func TestWriteHTMLWithUsageRendersDivergence(t *testing.T) {
	infraYAML := `nodes:
  - name: n1
    labels: { tier: compute }
    allocatable: { cpu: 16, ram: 64Gi }
  - name: n2
    labels: { tier: spare }
    allocatable: { cpu: 8, ram: 32Gi }
`
	wlYAML := `namespaces:
  app:
    - name: api
      requests: { cpu: 4, ram: 8Gi }
      usage:
        p95: { cpu: 6, ram: 10Gi }
        peak: { ram: 14Gi }
        exceeded_request_fraction: 0.4
    - name: idle
      requests: { cpu: 1, ram: 2Gi }
`
	bpYAML := `metadata: { feasible: true, pods: 2, activeNodes: 2 }
solution:
  app/api-0: n1
  app/idle-0: n2
`
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	htmlPath := filepath.Join(t.TempDir(), "usage.html")
	if err := WriteHTML(htmlPath, report); err != nil {
		t.Fatalf("WriteHTML: %v", err)
	}
	raw, err := os.ReadFile(htmlPath)
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	rendered := stdhtml.UnescapeString(string(raw))
	for _, want := range []string{
		"CPU Requests vs Usage",
		"RAM Requests vs Usage",
		"Requests vs Usage:",
		"6.0 / 4.0 (+2.0, +50%)",
		"10.0 / 8.0 GiB (+2.0 GiB, +25%)",
		"Peak RAM",
		"14.0 GiB",
		"Pods Above Request",
		"Requests vs Usage: no usage data",
	} {
		if !strings.Contains(rendered, want) {
			t.Fatalf("expected HTML to contain %q\nHTML:\n%s", want, rendered)
		}
	}
}
