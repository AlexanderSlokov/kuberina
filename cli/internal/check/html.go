package check

import (
	"bytes"
	"fmt"
	"html/template"
	"math"
	"os"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

type htmlReportData struct {
	TotalNodes         int
	ActiveNodes        int
	PlacedPods         int
	CPUOverflow        string
	CPUOverflowClass   string
	SelectorViolations int
	SelectorClass      string
	UnassignedPods     int
	UnassignedClass    string
	HasUsage           bool
	ClusterCPUUsage    string
	ClusterCPUClass    string
	ClusterRAMUsage    string
	ClusterRAMClass    string
	Cards              []htmlNodeCard
}

type htmlNodeCard struct {
	Name            string
	Tier            string
	CPUUsed         string
	CPUCap          string
	CPUPct          string
	CPUBarWidth     string
	CPUColor        string
	RAMUsed         string
	RAMCap          string
	RAMColor        string
	GPUUsed         string
	GPUCap          string
	CardBg          string
	Pods            []string
	HasDivergence   bool
	ShowNoUsage     bool
	DivCPUReq       string
	DivCPUUsage     string
	DivCPUDelta     string
	DivCPUColor     string
	DivCPUBarWidth  string
	DivRAMReq       string
	DivRAMUsage     string
	DivRAMDelta     string
	DivRAMColor     string
	DivRAMBarWidth  string
	HasPeakRAM      bool
	DivPeakRAM      string
	HasExceededPods bool
	DivExceededPods int
}

// WriteHTML renders an interactive ASD-STE100 node utilization heatmap to path.
//
// Example:
//
//	err := check.WriteHTML("dashboard.html", report)
func WriteHTML(path string, r *Report) error {
	tmpl, err := template.New("heatmap").Parse(heatmapHTML)
	if err != nil {
		return fmt.Errorf("parsing heatmap template: %w", err)
	}
	var buf bytes.Buffer
	if err := tmpl.Execute(&buf, buildHTMLData(r)); err != nil {
		return fmt.Errorf("rendering heatmap HTML: %w", err)
	}
	if err := os.WriteFile(path, buf.Bytes(), 0o644); err != nil {
		return fmt.Errorf("writing heatmap %s: %w", path, err)
	}
	return nil
}

func buildHTMLData(r *Report) htmlReportData {
	cpuOver := r.CapacityOverflow[ir.DimCPU]
	out := htmlReportData{
		TotalNodes:         r.TotalNodes,
		ActiveNodes:        r.ActiveNodes,
		PlacedPods:         r.PlacedPods,
		CPUOverflow:        fmt.Sprintf("%.2f", cpuOver),
		CPUOverflowClass:   metricClass(cpuOver > floatTolerance),
		SelectorViolations: r.SelectorViolations,
		SelectorClass:      metricClass(r.SelectorViolations > 0),
		UnassignedPods:     r.UnassignedPods,
		UnassignedClass:    metricClass(r.UnassignedPods > 0),
		Cards:              buildNodeCards(r),
	}
	applyClusterDivergence(&out, r)
	return out
}

func buildNodeCards(r *Report) []htmlNodeCard {
	cards := make([]htmlNodeCard, 0, len(r.Nodes))
	for _, node := range r.Nodes {
		card := buildNodeCard(node, r.NodeLoads[node.Name])
		applyCardDivergence(&card, r, node.Name)
		cards = append(cards, card)
	}
	return cards
}

func applyClusterDivergence(out *htmlReportData, r *Report) {
	if !r.HasUsage {
		return
	}
	c := r.ClusterDivergence
	out.HasUsage = true
	out.ClusterCPUUsage = fmt.Sprintf(
		"%.1f / %.1f (%s)", c.UsageCPU, c.RequestCPU, formatSignedDelta(c.DeltaCPU, c.DeltaCPUPct, ""),
	)
	out.ClusterCPUClass = divergenceClass(c.DeltaCPU)
	out.ClusterRAMUsage = fmt.Sprintf(
		"%.1f / %.1f GiB (%s)", c.UsageRAM, c.RequestRAM, formatSignedDelta(c.DeltaRAM, c.DeltaRAMPct, " GiB"),
	)
	out.ClusterRAMClass = divergenceClass(c.DeltaRAM)
}

func applyCardDivergence(card *htmlNodeCard, r *Report, nodeName string) {
	if !r.HasUsage {
		return
	}
	nodeDiv := r.NodeDivergence[nodeName]
	if !nodeDiv.HasData {
		card.ShowNoUsage = true
		return
	}
	card.HasDivergence = true
	card.DivCPUReq = fmt.Sprintf("%.1f", nodeDiv.RequestCPU)
	card.DivCPUUsage = fmt.Sprintf("%.1f", nodeDiv.UsageCPU)
	card.DivCPUDelta = formatSignedDelta(nodeDiv.DeltaCPU, nodeDiv.DeltaCPUPct, "")
	card.DivCPUColor = divergenceColor(nodeDiv.DeltaCPU, nodeDiv.DeltaCPUPct)
	card.DivCPUBarWidth = divergenceBarWidth(nodeDiv.RequestCPU, nodeDiv.UsageCPU)
	applyCardRAMDivergence(card, nodeDiv)
}

func applyCardRAMDivergence(card *htmlNodeCard, nodeDiv NodeDivergence) {
	card.DivRAMReq = fmt.Sprintf("%.1f", nodeDiv.RequestRAM)
	card.DivRAMUsage = fmt.Sprintf("%.1f", nodeDiv.UsageRAM)
	card.DivRAMDelta = formatSignedDelta(nodeDiv.DeltaRAM, nodeDiv.DeltaRAMPct, " GiB")
	card.DivRAMColor = divergenceColor(nodeDiv.DeltaRAM, nodeDiv.DeltaRAMPct)
	card.DivRAMBarWidth = divergenceBarWidth(nodeDiv.RequestRAM, nodeDiv.UsageRAM)
	card.HasPeakRAM = nodeDiv.PeakRAM > 0
	card.DivPeakRAM = fmt.Sprintf("%.1f", nodeDiv.PeakRAM)
	card.HasExceededPods = nodeDiv.ExceededPods > 0
	card.DivExceededPods = nodeDiv.ExceededPods
}

func formatSignedDelta(delta, deltaPct float64, unit string) string {
	if math.Abs(delta) < 0.05 {
		delta = 0
	}
	if math.Abs(deltaPct) < 0.5 {
		deltaPct = 0
	}
	return fmt.Sprintf("%+.1f%s, %+.0f%%", delta, unit, deltaPct)
}

func divergenceClass(delta float64) string {
	if delta > floatTolerance {
		return "error-value"
	}
	return "success-value"
}

func divergenceColor(delta, deltaPct float64) string {
	if delta > floatTolerance {
		return "#ef4444"
	}
	if deltaPct < -50 {
		return "#f59e0b"
	}
	return "#10b981"
}

func divergenceBarWidth(request, usage float64) string {
	if request <= 0 && usage > 0 {
		return "100.0"
	}
	if request <= 0 {
		return "0.0"
	}
	pct := math.Min(100, math.Max(0, usage/request*100))
	return fmt.Sprintf("%.1f", pct)
}

func buildNodeCard(node EffectiveNode, load *NodeLoad) htmlNodeCard {
	used, pods, tier := extractNodeLoadDetails(node, load)
	cpuPct := utilizationPct(used[ir.DimCPU], node.Capacity[ir.DimCPU])
	ramPct := utilizationPct(used[ir.DimRAM], node.Capacity[ir.DimRAM])
	cpuColor := pctColor(cpuPct)
	return htmlNodeCard{
		Name: node.Name, Tier: tier,
		CPUUsed: fmt.Sprintf("%.1f", used[ir.DimCPU]), CPUCap: formatCap(node.Capacity[ir.DimCPU], "%.1f"),
		CPUPct: fmt.Sprintf("%.0f", cpuPct), CPUBarWidth: fmt.Sprintf("%.1f", math.Min(100, cpuPct)),
		CPUColor: cpuColor, RAMUsed: fmt.Sprintf("%.1f", used[ir.DimRAM]),
		RAMCap: formatCap(node.Capacity[ir.DimRAM], "%.1f"), RAMColor: pctColor(ramPct),
		GPUUsed: fmt.Sprintf("%.0f", used[ir.DimGPU]), GPUCap: formatCap(node.Capacity[ir.DimGPU], "%.0f"),
		CardBg: rgbaTint(cpuColor, cpuPct), Pods: pods,
	}
}

func extractNodeLoadDetails(node EffectiveNode, load *NodeLoad) (ir.Vector8D, []string, string) {
	var used ir.Vector8D
	var pods []string
	if load != nil {
		used = load.Used
		pods = load.Pods
	}
	tier := node.Labels["tier"]
	if tier == "" {
		tier = "unlabeled"
	}
	return used, pods, tier
}

func utilizationPct(used, capVal float64) float64 {
	if capVal <= 0 || math.IsInf(capVal, 1) {
		return 0
	}
	return used / capVal * 100
}

func formatCap(val float64, format string) string {
	if math.IsInf(val, 1) {
		return "unconstrained"
	}
	return fmt.Sprintf(format, val)
}

func metricClass(failed bool) string {
	if failed {
		return "error-value"
	}
	return "success-value"
}

func pctColor(pct float64) string {
	switch {
	case pct < 50:
		return "#10b981"
	case pct < 85:
		return "#f59e0b"
	case pct < 100:
		return "#f97316"
	default:
		return "#ef4444"
	}
}

func rgbaTint(hex string, pct float64) string {
	var r, g, b int
	fmt.Sscanf(hex, "#%02x%02x%02x", &r, &g, &b)
	opacity := math.Min(0.8, math.Max(0.1, pct/100.0)) * 0.4
	return fmt.Sprintf("rgba(%d, %d, %d, %.3f)", r, g, b, opacity)
}

const heatmapHTML = `<!DOCTYPE html>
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
{{- if .HasUsage}}
.div-label { font-size: 0.72rem; color: #94a3b8; margin-top: 4px; text-transform: uppercase; letter-spacing: 0.04em; }
.div-meta { font-size: 0.73rem; color: #cbd5e1; }
{{- end}}
</style>
</head>
<body>
<h1>Kuberina Blueprint Check</h1>
<div class="summary-bar">
  <div class="stat"><span class="stat-label">Total Nodes</span><span class="stat-value">{{.TotalNodes}}</span></div>
  <div class="stat"><span class="stat-label">Active Nodes</span><span class="stat-value">{{.ActiveNodes}}</span></div>
  <div class="stat"><span class="stat-label">Placed Pods</span><span class="stat-value">{{.PlacedPods}}</span></div>
  <div class="stat"><span class="stat-label">CPU Overflow</span><span class="stat-value {{.CPUOverflowClass}}">{{.CPUOverflow}}</span></div>
  <div class="stat"><span class="stat-label">Selector Violations</span><span class="stat-value {{.SelectorClass}}">{{.SelectorViolations}}</span></div>
  <div class="stat"><span class="stat-label">Unassigned Pods</span><span class="stat-value {{.UnassignedClass}}">{{.UnassignedPods}}</span></div>
{{- if .HasUsage}}
  <div class="stat"><span class="stat-label">CPU Requests vs Usage</span><span class="stat-value {{.ClusterCPUClass}}">{{.ClusterCPUUsage}}</span></div>
  <div class="stat"><span class="stat-label">RAM Requests vs Usage</span><span class="stat-value {{.ClusterRAMClass}}">{{.ClusterRAMUsage}}</span></div>
{{- end}}
</div>
<div class="grid">
{{- range .Cards}}
  <div class="node-card" style="background: {{.CardBg}}; border-top: 3px solid {{.CPUColor}}">
    <h3 class="node-name">{{.Name}}</h3>
    <span class="node-tier">{{.Tier}}</span>
    <div style="font-size: 0.75rem; margin-top: 6px;">CPU: {{.CPUUsed}} / {{.CPUCap}} ({{.CPUPct}}%)</div>
    <div class="bar-wrap"><div class="bar" style="width: {{.CPUBarWidth}}%; background-color: {{.CPUColor}}"></div></div>
{{- if .HasDivergence}}
    <div class="div-label">Requests vs Usage:</div>
    <div class="div-meta">CPU: {{.DivCPUUsage}} / {{.DivCPUReq}} ({{.DivCPUDelta}})</div>
    <div class="bar-wrap"><div class="bar" style="width: {{.DivCPUBarWidth}}%; background-color: {{.DivCPUColor}}"></div></div>
    <div class="div-meta">RAM: {{.DivRAMUsage}} / {{.DivRAMReq}} GiB ({{.DivRAMDelta}})</div>
    <div class="bar-wrap"><div class="bar" style="width: {{.DivRAMBarWidth}}%; background-color: {{.DivRAMColor}}"></div></div>
{{- end}}
{{- if .ShowNoUsage}}
    <div class="div-meta">Requests vs Usage: no usage data</div>
{{- end}}
    <div class="tooltip">
      <div class="row"><span>Node</span><span>{{.Name}} ({{.Tier}})</span></div>
      <div class="row"><span>CPU</span><span style="color: {{.CPUColor}}">{{.CPUUsed}} / {{.CPUCap}}</span></div>
      <div class="row"><span>RAM</span><span style="color: {{.RAMColor}}">{{.RAMUsed}} / {{.RAMCap}} GiB</span></div>
      <div class="row"><span>GPU</span><span>{{.GPUUsed}} / {{.GPUCap}}</span></div>
      <div class="row"><span>Pods</span><span>{{len .Pods}}</span></div>
{{- if .HasDivergence}}
      <div class="row"><span>CPU Requests vs Usage</span><span style="color: {{.DivCPUColor}}">{{.DivCPUUsage}} / {{.DivCPUReq}} ({{.DivCPUDelta}})</span></div>
      <div class="row"><span>RAM Requests vs Usage</span><span style="color: {{.DivRAMColor}}">{{.DivRAMUsage}} / {{.DivRAMReq}} GiB ({{.DivRAMDelta}})</span></div>
{{- if .HasPeakRAM}}
      <div class="row"><span>Peak RAM</span><span>{{.DivPeakRAM}} GiB</span></div>
{{- end}}
{{- if .HasExceededPods}}
      <div class="row"><span>Pods Above Request</span><span class="error-value">{{.DivExceededPods}}</span></div>
{{- end}}
{{- end}}
      <div class="pod-list">
        {{- if .Pods}}{{range .Pods}}<div class="pod-item">&bull; {{.}}</div>{{end}}{{else}}<i>Empty</i>{{end}}
      </div>
    </div>
  </div>
{{- end}}
</div>
</body>
</html>
`
